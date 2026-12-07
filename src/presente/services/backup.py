"""Respaldos y restauración de la base de datos (PostgreSQL).

- Respaldo: `pg_dump -Fc` a la carpeta PRESENTE_BACKUP_DIR, con huella SHA-256 (`.sha256`).
- Verificación: huella + `pg_restore --list` (el archivo se puede leer completo).
- Restauración: SIEMPRE saca antes un respaldo de seguridad, pone el sistema en mantenimiento,
  restaura en una sola transacción (si falla, la base queda como estaba), aplica migraciones
  pendientes y deja constancia en la bitácora de la base y en `bitacora_respaldos.log`.
- La contraseña de la base viaja solo en la variable de entorno del proceso (PGPASSWORD),
  nunca en la línea de comandos ni en bitácoras.
- Los respaldos contienen datos personales: la carpeta debe tener acceso restringido.
- Nada aquí borra respaldos: la depuración (respetando la retención de 5 años) es manual.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import URL, make_url

from presente.config import Settings

# Mientras está activo, el portal responde "en mantenimiento" y las tareas programadas no corren.
MAINTENANCE = threading.Event()
_LOCK = threading.Lock()

NAME_RE = re.compile(r"^presente_\d{8}_\d{6}_[a-z0-9_-]{1,40}\.dump$")
LOG_NAME = "bitacora_respaldos.log"
TIMEOUT_S = 3600


class BackupError(RuntimeError):
    pass


@dataclass
class BackupFile:
    name: str
    path: Path
    size: int
    created: datetime
    reason: str
    has_hash: bool


# ------------------------------------------------------------------ utilidades

def _url(settings: Settings) -> URL:
    return make_url(settings.database_url)


def is_supported(settings: Settings) -> bool:
    return _url(settings).get_backend_name() == "postgresql"


def backup_dir(settings: Settings) -> Path:
    d = Path(settings.backup_dir).expanduser().resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(text_: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", text_.lower().strip()).strip("_")
    return (s or "manual")[:40]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def log_event(settings: Settings, event: dict) -> None:
    """Bitácora en archivo: sobrevive a una restauración de la base."""
    event = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **event}
    with (backup_dir(settings) / LOG_NAME).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def read_log(settings: Settings, limit: int = 50) -> list[dict]:
    p = backup_dir(settings) / LOG_NAME
    if not p.is_file():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()[-limit:]
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _env(url: URL) -> dict[str, str]:
    env = os.environ.copy()
    env["PGPASSWORD"] = url.password or ""
    # Si algo bloquea las tablas, falla en 30 s en lugar de quedarse esperando.
    env["PGOPTIONS"] = "-c lock_timeout=30000"
    env.setdefault("PGCLIENTENCODING", "UTF8")
    return env


def _conn_args(url: URL) -> list[str]:
    return ["-h", url.host or "localhost", "-p", str(url.port or 5432),
            "-U", url.username or "postgres", "-d", url.database or "presente"]


def _run(cmd: list[str], url: URL) -> subprocess.CompletedProcess:
    # Argumentos construidos por Presente (sin shell); la contraseña va en el entorno.
    return subprocess.run(cmd, env=_env(url), capture_output=True, text=True,  # noqa: S603
                          timeout=TIMEOUT_S, encoding="utf-8", errors="replace")


def _tool_major(path: str) -> int | None:
    try:
        out = subprocess.run([path, "--version"], capture_output=True, text=True,  # noqa: S603
                             timeout=20).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(r"(\d+)(?:\.\d+)?", out)
    return int(m.group(1)) if m else None


def server_major(settings: Settings) -> int:
    from presente.db import get_engine

    with get_engine().connect() as conn:
        num = int(conn.execute(text("select current_setting('server_version_num')")).scalar())
    return num // 10000


def find_tool(settings: Settings, tool: str, major: int) -> str:
    """Encuentra pg_dump/pg_restore compatibles con la versión del servidor."""
    exe = tool + (".exe" if sys.platform == "win32" else "")
    candidates: list[str] = []
    if settings.pg_bin_dir:
        candidates.append(str(Path(settings.pg_bin_dir) / exe))
    if found := shutil.which(tool):
        candidates.append(found)
    patterns = (["C:/Program Files/PostgreSQL/*/bin/" + exe] if sys.platform == "win32"
                else ["/usr/lib/postgresql/*/bin/" + tool, "/usr/pgsql-*/bin/" + tool,
                      "/opt/homebrew/opt/postgresql@*/bin/" + tool])
    for pat in patterns:
        candidates.extend(sorted(glob.glob(pat)))
    versions = {}
    for c in dict.fromkeys(candidates):
        if Path(c).is_file() and (v := _tool_major(c)) is not None:
            versions[c] = v
    exact = [c for c, v in versions.items() if v == major]
    if exact:
        return exact[0]
    newer = sorted((v, c) for c, v in versions.items() if v > major)
    if newer:
        return newer[0][1]
    if versions:
        have = ", ".join(f"{Path(c).name} v{v}" for c, v in versions.items())
        raise BackupError(f"El servidor es PostgreSQL {major} y solo se encontró {have}. Instala "
                          f"las herramientas de la versión {major} o define PRESENTE_PG_BIN_DIR.")
    raise BackupError(f"No se encontró {tool}. Define PRESENTE_PG_BIN_DIR con la carpeta 'bin' de "
                      f"PostgreSQL (por ejemplo C:\\Program Files\\PostgreSQL\\{major}\\bin).")


# ------------------------------------------------------------------ respaldos

def _info(path: Path) -> BackupFile:
    parts = path.stem.split("_", 3)
    created = datetime.strptime(parts[1] + parts[2], "%Y%m%d%H%M%S")  # noqa: DTZ007 (hora local)
    return BackupFile(name=path.name, path=path, size=path.stat().st_size, created=created,
                      reason=parts[3] if len(parts) > 3 else "",
                      has_hash=path.with_suffix(".dump.sha256").is_file())


def list_backups(settings: Settings) -> list[BackupFile]:
    d = backup_dir(settings)
    files = [p for p in d.glob("presente_*.dump") if NAME_RE.match(p.name)]
    return sorted((_info(p) for p in files), key=lambda b: b.name, reverse=True)


def resolve(settings: Settings, name: str) -> Path:
    if not NAME_RE.match(name or ""):
        raise BackupError("Nombre de respaldo no válido.")
    d = backup_dir(settings)
    p = (d / name).resolve()
    if p.parent != d or not p.is_file():
        raise BackupError("El respaldo no existe en la carpeta de respaldos.")
    return p


def create_backup(settings: Settings, reason: str, actor: str) -> BackupFile:
    if not is_supported(settings):
        raise BackupError("Los respaldos desde Presente solo están disponibles con PostgreSQL. "
                          "Con MySQL o SQL Server usa las herramientas de ese motor.")
    url = _url(settings)
    pg_dump = find_tool(settings, "pg_dump", server_major(settings))
    stamp = datetime.now(settings.tz).strftime("%Y%m%d_%H%M%S")
    final = backup_dir(settings) / f"presente_{stamp}_{_slug(reason)}.dump"
    partial = final.with_suffix(".partial")
    with _LOCK:
        r = _run([pg_dump, "-Fc", "--no-owner", "--no-privileges", "-f", str(partial),
                  *_conn_args(url)], url)
        if r.returncode != 0:
            partial.unlink(missing_ok=True)
            log_event(settings, {"event": "backup_failed", "actor": actor, "reason": reason,
                                 "error": r.stderr.strip()[-300:]})
            raise BackupError("pg_dump falló: " + (r.stderr.strip().splitlines() or ["sin detalle"])[-1])
        partial.replace(final)
        digest = _sha256(final)
        final.with_suffix(".dump.sha256").write_text(f"{digest}  {final.name}\n", encoding="ascii")
    log_event(settings, {"event": "backup", "actor": actor, "reason": reason, "file": final.name,
                         "bytes": final.stat().st_size, "sha256": digest})
    return _info(final)


def verify_backup(settings: Settings, name: str) -> tuple[bool, str]:
    path = resolve(settings, name)
    side = path.with_suffix(".dump.sha256")
    if side.is_file():
        expected = side.read_text(encoding="ascii").split()[0]
        if _sha256(path) != expected:
            return False, "La huella SHA-256 no coincide: el archivo está dañado o fue modificado."
        hash_msg = "Huella SHA-256 correcta"
    else:
        hash_msg = "Sin archivo de huella (.sha256)"
    url = _url(settings)
    try:
        pg_restore = find_tool(settings, "pg_restore", server_major(settings))
    except BackupError as exc:
        return False, str(exc)
    r = _run([pg_restore, "--list", str(path)], url)
    if r.returncode != 0:
        return False, "pg_restore no puede leer el archivo: " + r.stderr.strip()[-200:]
    tables = sum(1 for line in r.stdout.splitlines() if " TABLE DATA " in line)
    return side.is_file(), f"{hash_msg}; archivo legible con {tables} tablas de datos."


def restore_backup(settings: Settings, name: str, actor: str, reason: str) -> dict:
    """Restaura un respaldo. Antes saca un respaldo de seguridad del estado actual."""
    if not reason or len(reason.strip()) < 5:
        raise BackupError("Escribe el motivo de la restauración.")
    path = resolve(settings, name)
    ok, detail = verify_backup(settings, name)
    if not ok and "Sin archivo de huella" not in detail:
        raise BackupError(f"No se restaura un respaldo que no pasa la verificación: {detail}")
    safety = create_backup(settings, "antes_de_restaurar", actor)
    url = _url(settings)
    pg_restore = find_tool(settings, "pg_restore", server_major(settings))
    from presente.db import get_engine

    MAINTENANCE.set()
    try:
        get_engine().dispose()  # cierra conexiones del propio portal
        with _LOCK:
            r = _run([pg_restore, "--clean", "--if-exists", "--no-owner", "--no-privileges",
                      "--single-transaction", "--exit-on-error", *_conn_args(url), str(path)], url)
        if r.returncode != 0:
            log_event(settings, {"event": "restore_failed", "actor": actor, "file": name,
                                 "reason": reason, "error": r.stderr.strip()[-300:]})
            raise BackupError("La restauración falló y la base quedó como estaba. Detalle: "
                              + (r.stderr.strip().splitlines() or ["sin detalle"])[-1])
        get_engine().dispose()
        from presente.maintenance import ensure_system_accounts, upgrade_head

        upgrade_head(settings.database_url)
        ensure_system_accounts(settings)
        from presente import audit
        from presente.db import session_scope

        with session_scope() as s:
            audit.record(s, actor=actor, action="system.restore", entity="backup", entity_id=name,
                         payload={"reason": reason, "safety_backup": safety.name})
    finally:
        MAINTENANCE.clear()
    log_event(settings, {"event": "restore", "actor": actor, "file": name, "reason": reason,
                         "safety_backup": safety.name})
    return {"restored": name, "safety_backup": safety.name}


def disk_free(settings: Settings) -> int:
    return shutil.disk_usage(backup_dir(settings)).free
