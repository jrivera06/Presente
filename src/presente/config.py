"""Configuración 12-factor: todo se lee de variables de entorno o del archivo .env.

Nunca se escriben secretos en el código. Ver .env.example.
"""

from __future__ import annotations

from functools import lru_cache
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_RETENTION_YEARS = 5


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="PRESENTE_", extra="ignore", case_sensitive=False
    )

    # Base de datos (SQLAlchemy URL). PostgreSQL por defecto; MySQL o MSSQL al crecer.
    database_url: str = "postgresql+psycopg://presente:CAMBIAR@localhost:5432/presente"

    # Zona horaria del centro de trabajo; los datos se guardan en UTC.
    timezone: str = "America/Mexico_City"

    # Retención mínima legal/regulatoria (años). No se permite menos de 5.
    retention_years: int = MIN_RETENTION_YEARS

    # Web
    secret_key: str = Field(default="", description="Llave para firmar cookies de sesión")
    base_url: str = "http://localhost:8090"
    host: str = "127.0.0.1"
    port: int = 8090

    # Cuenta de sistema de Recursos Humanos (superadmin). Se crea sola con `presente migrar`.
    rh_email: str = "rh@presente.local"
    # Cuenta de sistema de Sistemas/TI (respaldos y contraseñas). Se crea con `presente migrar`.
    sis_email: str = "sistemas@presente.local"

    # Respaldos (solo PostgreSQL). La carpeta es relativa a donde se ejecuta Presente.
    backup_dir: str = "respaldos"
    backup_auto: bool = True
    backup_hour: str = "02:30"  # respaldo diario automático (hora local)
    pg_bin_dir: str = ""  # carpeta de pg_dump/pg_restore; vacío = detectar

    # Recordatorios
    reminder_entry_grace_minutes: int = 15
    reminder_exit_grace_minutes: int = 15
    scheduler_enabled: bool = True

    # Notificaciones: "console" o "teams_workflow"
    notifier: str = "console"
    teams_workflow_url: str = ""

    # Microsoft Graph / Teams Turnos (Shifts)
    graph_tenant_id: str = ""
    graph_client_id: str = ""
    graph_client_secret: str = ""
    shifts_team_ids: str = ""  # lista separada por comas
    shifts_acts_as_user_id: str = ""  # encabezado MS-APP-ACTS-AS (obsoleto, opcional)

    @field_validator("retention_years")
    @classmethod
    def _retention_minimum(cls, v: int) -> int:
        if v < MIN_RETENTION_YEARS:
            raise ValueError(f"La retención no puede ser menor a {MIN_RETENTION_YEARS} años")
        return v

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def team_ids(self) -> list[str]:
        return [t.strip() for t in self.shifts_team_ids.split(",") if t.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
