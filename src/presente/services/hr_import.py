"""Carga masiva de personas desde Excel (.xlsx) o CSV.

Flujo en dos pasos:
1. `analyze(...)`: lee y valida TODO el archivo sin guardar nada; devuelve qué pasaría con cada
   fila (nueva, actualizar, sin cambios o error).
2. `apply(...)`: solo si no hay errores; guarda todo en una sola transacción (todo o nada).

Reglas:
- La llave es el número de empleado: si existe se actualiza, si no se da de alta.
- Las personas que no vienen en el archivo no se modifican ni se dan de baja.
- No se importan contraseñas ni cuentas de sistema (RH, SIS), ni roles de administración.
- El jefe puede ser alguien que ya existe o alguien que viene en el mismo archivo con rol supervisor.
- La jornada se asigna con su fecha de vigencia (misma regla que en el portal: no dentro de un
  periodo ya firmado).
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from presente import audit
from presente.models import SYSTEM_ROLES, Employee, Role, WorkSchedule
from presente.services import hr
from presente.services.authority import SYSTEM_CODES

MAX_ROWS = 5000
MAX_BYTES = 5 * 1024 * 1024
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

COLUMNS = [
    ("numero_empleado", "Número de empleado (el mismo del reloj checador). Obligatorio."),
    ("nombre", "Nombre completo. Obligatorio."),
    ("correo", "Correo corporativo de Microsoft 365 (con el que entra a Teams). Obligatorio."),
    ("rol", "empleado o supervisor. Vacío = empleado."),
    ("correo_jefe", "Correo del jefe directo (debe existir o venir en el archivo como supervisor). "
                    "Vacío = sin jefe (lo atiende Recursos Humanos)."),
    ("jornada", "Nombre exacto de una jornada ya creada en Presente. Vacío = no cambia."),
    ("vigente_desde", "Fecha desde la que rige la jornada (AAAA-MM-DD o DD/MM/AAAA). Vacío = hoy."),
    ("id_entra", "ID de objeto de Entra ID (para Teams Turnos). Opcional."),
]
ALIASES = {
    "numero_empleado": {"numero_empleado", "numero_de_empleado", "no_empleado", "num_empleado",
                        "codigo", "code", "empleado", "id_empleado"},
    "nombre": {"nombre", "nombre_completo", "name", "full_name"},
    "correo": {"correo", "email", "correo_electronico", "upn", "mail"},
    "rol": {"rol", "role", "perfil"},
    "correo_jefe": {"correo_jefe", "jefe", "correo_del_jefe", "supervisor", "email_jefe", "jefe_directo"},
    "jornada": {"jornada", "horario", "schedule"},
    "vigente_desde": {"vigente_desde", "desde", "fecha_vigencia", "a_partir_de"},
    "id_entra": {"id_entra", "entra_id", "object_id", "id_de_entra", "objectid", "id_objeto"},
}
ROLES = {"empleado": Role.EMPLOYEE, "employee": Role.EMPLOYEE, "": Role.EMPLOYEE,
         "supervisor": Role.SUPERVISOR, "jefe": Role.SUPERVISOR}


class ImportError_(ValueError):
    """Error de formato del archivo completo (no de una fila)."""


@dataclass
class Row:
    line: int
    code: str
    name: str
    email: str
    role_text: str
    boss_email: str
    schedule_name: str
    valid_from_text: str
    entra_id: str
    role: Role | None = None
    valid_from: date | None = None
    action: str = ""  # nuevo | actualizar | sin_cambios | error
    changes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    rows: list[Row]
    file_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.file_errors and all(not r.errors for r in self.rows) and bool(self.rows)

    def count(self, action: str) -> int:
        return sum(1 for r in self.rows if r.action == action)


# ------------------------------------------------------------------ lectura

def _norm(h: str) -> str:
    h = unicodedata.normalize("NFKD", str(h or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", h.lower()).strip("_")


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read_table(filename: str, content: bytes) -> list[dict[str, str]]:
    if len(content) > MAX_BYTES:
        raise ImportError_("El archivo es demasiado grande (máximo 5 MB).")
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ImportError_("No se pudo abrir el Excel. Guárdalo como .xlsx e intenta de nuevo.") from exc
        ws = wb["Empleados"] if "Empleados" in wb.sheetnames else wb.worksheets[0]
        rows = [[_cell(v) for v in r] for r in ws.iter_rows(values_only=True)]
        wb.close()
    elif name.endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252")
        sample = text[:4096]
        delim = ";" if sample.count(";") > sample.count(",") else ","
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim)]
    else:
        raise ImportError_("Sube un archivo .xlsx (Excel) o .csv.")
    numbered = [(n, r) for n, r in enumerate(rows, start=1) if any(c for c in r)]
    if not numbered:
        raise ImportError_("El archivo está vacío.")
    header_line, header = numbered[0]
    headers = [_norm(h) for h in header]
    mapping: dict[int, str] = {}
    for i, h in enumerate(headers):
        for key, aliases in ALIASES.items():
            if h in aliases and key not in mapping.values():
                mapping[i] = key
    missing = [k for k in ("numero_empleado", "nombre", "correo") if k not in mapping.values()]
    if missing:
        raise ImportError_("Faltan columnas obligatorias: " + ", ".join(missing)
                           + ". Usa la plantilla de Presente.")
    if len(numbered) - 1 > MAX_ROWS:
        raise ImportError_(f"Máximo {MAX_ROWS} personas por archivo.")
    out = []
    for line, r in numbered[1:]:
        d = {k: "" for k in ALIASES}
        d["_line"] = str(line)
        for i, key in mapping.items():
            d[key] = r[i] if i < len(r) else ""
        out.append(d)
    return out


def _parse_date(text: str) -> date | None:
    text = text.strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(text[:10], fmt).date()  # noqa: DTZ007 (fecha sin hora)
        except ValueError:
            continue
    raise ValueError(text)


# ------------------------------------------------------------------ análisis

def analyze(session: Session, filename: str, content: bytes, today: date | None = None) -> Analysis:
    today = today or date.today()
    try:
        table = read_table(filename, content)
    except ImportError_ as exc:
        return Analysis(rows=[], file_errors=[str(exc)])

    rows = [Row(line=int(d["_line"]), code=d["numero_empleado"], name=d["nombre"],
                email=d["correo"].lower(), role_text=_norm(d["rol"]),
                boss_email=d["correo_jefe"].lower(), schedule_name=d["jornada"].strip(),
                valid_from_text=d["vigente_desde"], entra_id=d["id_entra"].strip())
            for d in table]
    existing = {e.code: e for e in session.scalars(select(Employee))}
    by_email = {e.email: e for e in existing.values()}
    by_entra = {e.entra_object_id: e for e in existing.values() if e.entra_object_id}
    schedules = {s.name: s for s in session.scalars(select(WorkSchedule))}
    seen_code: dict[str, int] = {}
    seen_email: dict[str, int] = {}
    seen_entra: dict[str, int] = {}

    for r in rows:
        e = r.errors
        if not r.code:
            e.append("Falta el número de empleado.")
        if not r.name:
            e.append("Falta el nombre.")
        if not EMAIL_RE.match(r.email):
            e.append("Correo no válido.")
        if r.code in SYSTEM_CODES:
            e.append(f"'{r.code}' es una cuenta de sistema y no se importa.")
        if r.role_text not in ROLES:
            e.append("Rol no válido: usa empleado o supervisor.")
        else:
            r.role = ROLES[r.role_text]
        for key, seen, label in ((r.code, seen_code, "número de empleado"),
                                 (r.email, seen_email, "correo"),
                                 (r.entra_id, seen_entra, "ID de Entra")):
            if key and key in seen:
                e.append(f"El {label} se repite en la fila {seen[key]}.")
            elif key:
                seen[key] = r.line
        other = by_email.get(r.email)
        if other is not None and other.code != r.code:
            e.append(f"El correo ya lo usa {other.full_name} ({other.code}).")
        if r.entra_id:
            if not UUID_RE.match(r.entra_id):
                e.append("ID de Entra no válido (formato 00000000-0000-0000-0000-000000000000).")
            elif (o := by_entra.get(r.entra_id)) is not None and o.code != r.code:
                e.append(f"El ID de Entra ya lo usa {o.full_name} ({o.code}).")
        current = existing.get(r.code)
        if current is not None and current.role in SYSTEM_ROLES:
            e.append("Esa persona tiene una cuenta de administración y no se modifica por archivo.")
        if r.schedule_name and r.schedule_name not in schedules:
            e.append(f"No existe la jornada '{r.schedule_name}'.")
        try:
            r.valid_from = _parse_date(r.valid_from_text) or today
        except ValueError:
            e.append(f"Fecha no válida en vigente_desde: '{r.valid_from_text}'.")

    file_sup = {r.email: r for r in rows if r.role == Role.SUPERVISOR}
    file_codes = {r.code for r in rows}
    for r in rows:
        if r.boss_email:
            if r.boss_email == r.email:
                r.errors.append("Una persona no puede ser su propio jefe.")
            elif r.boss_email in file_sup:
                pass
            elif (b := by_email.get(r.boss_email)) is None:
                r.errors.append(f"El jefe {r.boss_email} no existe ni viene en el archivo.")
            elif b.code in file_codes:
                r.errors.append(f"El jefe {r.boss_email} viene en el archivo pero no con rol supervisor.")
            elif b.role != Role.SUPERVISOR or not b.active:
                r.errors.append(f"{b.full_name} no es un supervisor activo.")

    # Ciclos en la cadena de mando resultante (incluye a quienes no vienen en el archivo).
    boss_of: dict[str, str | None] = {
        e.email: (e.supervisor.email if e.supervisor else None) for e in existing.values()}
    for r in rows:
        if not r.errors:
            current = existing.get(r.code)
            if current is not None and current.email != r.email:
                boss_of.pop(current.email, None)
            boss_of[r.email] = r.boss_email or None
    for r in rows:
        if r.errors or not r.boss_email:
            continue
        node, steps = r.boss_email, 0
        while node and steps < 10000:
            if node == r.email:
                r.errors.append("La cadena de jefes forma un círculo (A jefe de B y B jefe de A).")
                break
            node, steps = boss_of.get(node), steps + 1

    # Quien deja de ser supervisor no puede quedarse con equipo.
    final_boss = {r.email: r.boss_email for r in rows}
    for r in rows:
        current = existing.get(r.code)
        if r.errors or current is None or current.role != Role.SUPERVISOR or r.role != Role.EMPLOYEE:
            continue
        team = [m for m in existing.values() if m.supervisor_id == current.id and m.active
                and final_boss.get(m.email, current.email) == current.email]
        if team:
            r.errors.append(f"Deja de ser supervisor pero tiene {len(team)} persona(s) a cargo.")

    for r in rows:
        if r.errors:
            r.action = "error"
            continue
        current = existing.get(r.code)
        if current is None:
            r.action = "nuevo"
            r.changes = ["alta"] + ([f"jornada {r.schedule_name} desde {r.valid_from:%d/%m/%Y}"]
                                    if r.schedule_name else [])
            continue
        ch = []
        if current.full_name != r.name:
            ch.append(f"nombre: {current.full_name} → {r.name}")
        if current.email != r.email:
            ch.append(f"correo: {current.email} → {r.email}")
        if current.role != r.role:
            ch.append(f"rol: {current.role.value} → {r.role.value}")
        cur_boss = current.supervisor.email if current.supervisor else ""
        if cur_boss != r.boss_email:
            ch.append(f"jefe: {cur_boss or 'sin jefe'} → {r.boss_email or 'sin jefe'}")
        if r.entra_id and (current.entra_object_id or "") != r.entra_id:
            ch.append("ID de Entra")
        if not current.active:
            ch.append("reactivar")
        if r.schedule_name:
            on = hr.schedule_on(session, current, r.valid_from)
            if on is None or on.name != r.schedule_name:
                signed = hr.last_signed_day(session, current.id)
                if signed is not None and r.valid_from <= signed:
                    r.errors.append(f"La jornada no puede regir desde {r.valid_from:%d/%m/%Y}: el "
                                    f"periodo hasta {signed:%d/%m/%Y} ya está firmado.")
                    r.action = "error"
                    continue
                ch.append(f"jornada {r.schedule_name} desde {r.valid_from:%d/%m/%Y}")
        r.changes = ch
        r.action = "actualizar" if ch else "sin_cambios"
    return Analysis(rows=rows)


# ------------------------------------------------------------------ aplicar

def apply(session: Session, analysis: Analysis, actor: str, today: date | None = None) -> dict:
    """Guarda el resultado de `analyze`. Si algo falla, se lanza HRError y no queda nada."""
    if not analysis.ok:
        raise hr.HRError("El archivo tiene errores; corrígelos antes de importar.")
    today = today or date.today()
    schedules = {s.name: s for s in session.scalars(select(WorkSchedule))}
    rows = [r for r in analysis.rows if r.action in ("nuevo", "actualizar")]
    emps: dict[str, Employee] = {}
    # 1) Personas (sin jefe todavía), supervisores primero.
    for r in sorted(rows, key=lambda x: x.role != Role.SUPERVISOR):
        emp = session.scalar(select(Employee).where(Employee.code == r.code))
        if emp is None:
            emp = hr.create_employee(session, code=r.code, name=r.name, email=r.email, role=r.role,
                                     entra_id=r.entra_id or None, actor=actor)
        else:
            emp.full_name, emp.email, emp.role = r.name, r.email, r.role
            if r.entra_id:
                emp.entra_object_id = r.entra_id
            if not emp.active:
                emp.active = True
        emps[r.code] = emp
    session.flush()
    # 2) Jefes.
    for r in rows:
        emp = emps[r.code]
        boss = (session.scalar(select(Employee).where(Employee.email == r.boss_email))
                if r.boss_email else None)
        sup = hr._check_supervisor(session, emp, boss.id if boss else None)
        emp.supervisor_id = sup.id if sup else None
    session.flush()
    # 3) Jornadas con vigencia.
    for r in rows:
        if r.schedule_name:
            emp = emps[r.code]
            on = hr.schedule_on(session, emp, r.valid_from)
            if on is None or on.name != r.schedule_name:
                hr.assign_schedule(session, emp, schedules[r.schedule_name], r.valid_from, actor,
                                   today=today)
    summary = {"nuevos": analysis.count("nuevo"), "actualizados": analysis.count("actualizar"),
               "sin_cambios": analysis.count("sin_cambios")}
    for r in rows:
        if r.action == "actualizar":
            audit.record(session, actor=actor, action="employee.import_update", entity="employee",
                         entity_id=emps[r.code].id, payload={"cambios": r.changes})
    audit.record(session, actor=actor, action="employee.bulk_import", entity="import",
                 payload=summary)
    session.flush()
    return summary


# ------------------------------------------------------------------ plantilla

def template_xlsx(session: Session) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = "Empleados"
    navy = PatternFill("solid", fgColor="1F3864")
    ws.append([c for c, _ in COLUMNS])
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), navy
    sched = [s.name for s in session.scalars(select(WorkSchedule).order_by(WorkSchedule.name))]
    ejemplo = sched[0] if sched else "Oficina"
    monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7 or 7)
    ws.append(["S100", "Ana Ejemplo (borra esta fila)", "ana.ejemplo@tuempresa.com", "supervisor",
               "", ejemplo, monday.isoformat(), ""])
    ws.append(["E100", "Luis Ejemplo (borra esta fila)", "luis.ejemplo@tuempresa.com", "empleado",
               "ana.ejemplo@tuempresa.com", ejemplo, monday.isoformat(), ""])
    for col, width in zip("ABCDEFGH", (18, 34, 34, 12, 34, 18, 16, 40), strict=True):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=2, max_row=1000, min_col=1, max_col=1):
        for c in row:
            c.number_format = "@"  # número de empleado como texto (conserva ceros a la izquierda)
    dv = DataValidation(type="list", formula1='"empleado,supervisor"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add("D2:D5000")
    if sched:
        lst = wb.create_sheet("Jornadas")
        lst.append(["Jornadas registradas en Presente"])
        lst["A1"].font = Font(bold=True)
        for s in sched:
            lst.append([s])
        lst.column_dimensions["A"].width = 40
        dvj = DataValidation(type="list", formula1=f"=Jornadas!$A$2:$A${len(sched) + 1}",
                             allow_blank=True)
        ws.add_data_validation(dvj)
        dvj.add("F2:F5000")
    ins = wb.create_sheet("Instrucciones", 0)
    ins.append(["Carga masiva de personas en Presente"])
    ins["A1"].font = Font(bold=True, size=14, color="1F3864")
    ins.append([])
    for line in ("Llena la hoja 'Empleados' (una persona por fila) y súbela en Recursos Humanos > "
                 "Empleados > Carga masiva.",
                 "Si el número de empleado ya existe, se actualizan sus datos; si no, se da de alta.",
                 "Las personas que no vengan en el archivo no se modifican ni se dan de baja.",
                 "Antes de guardar, Presente muestra qué hará con cada fila. Solo si no hay errores "
                 "podrás confirmar, y se guarda todo junto.",
                 "No incluyas contraseñas: se asignan después desde el portal.",
                 "Borra las filas de ejemplo antes de subir el archivo."):
        ins.append(["• " + line])
    ins.append([])
    ins.append(["Columna", "Qué escribir"])
    for c in ins[ins.max_row]:
        c.font, c.fill = Font(bold=True, color="FFFFFF"), navy
    for col, desc in COLUMNS:
        ins.append([col, desc])
    ins.column_dimensions["A"].width = 20
    ins.column_dimensions["B"].width = 110
    for row in ins.iter_rows():
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.active = 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
