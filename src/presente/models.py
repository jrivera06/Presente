"""Modelo de datos de Presente.

Principios:
- Las checadas (punches) son inmutables: nunca se editan ni borran. Una corrección es una
  enmienda (Amendment) aprobada que genera una checada nueva con source="amendment".
- Toda acción relevante deja huella en AuditLog con encadenamiento de hashes.
- Los resúmenes (Statement) guardan una "foto" JSON con su SHA-256; las firmas apuntan a ese hash.
"""

from __future__ import annotations

import enum
from datetime import UTC, date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from presente.db import Base, UTCDateTime


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(enum.StrEnum):
    EMPLOYEE = "employee"
    SUPERVISOR = "supervisor"  # representante del patrón que aprueba
    ADMIN = "admin"  # Recursos Humanos / superadmin: sin jornada, aprueba en ausencia del jefe
    SYSTEMS = "systems"  # Sistemas / TI: respaldos y contraseñas; no aprueba ni ve reportes de RH


# Cuentas de sistema: no tienen jornada, no checan y no aparecen en reportes de asistencia.
SYSTEM_ROLES = (Role.ADMIN, Role.SYSTEMS)


class PunchKind(enum.StrEnum):
    IN = "IN"
    OUT = "OUT"
    BREAK_START = "BREAK_START"
    BREAK_END = "BREAK_END"


class Status(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class PeriodType(enum.StrEnum):
    WEEK = "week"
    FORTNIGHT = "fortnight"


class StatementStatus(enum.StrEnum):
    PENDING_EMPLOYEE = "pending_employee"
    PENDING_EMPLOYER = "pending_employer"
    SIGNED = "signed"
    DISPUTED = "disputed"
    SUPERSEDED = "superseded"


class SignerRole(enum.StrEnum):
    EMPLOYEE = "employee"
    EMPLOYER = "employer"


class WorkSchedule(Base):
    """Jornada pactada (p. ej. L-V 09:00-18:00 con comida 14:00-15:00)."""

    __tablename__ = "work_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    weekdays: Mapped[str] = mapped_column(String(20), default="0,1,2,3,4")  # 0=lunes
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    meal_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    meal_minutes: Mapped[int] = mapped_column(Integer, default=60)
    # Art. 64 LFT: si la persona no puede salir en su comida, ese tiempo cuenta como trabajado.
    meal_counts_as_work: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def weekday_set(self) -> set[int]:
        return {int(d) for d in self.weekdays.split(",") if d.strip()}


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)  # número de empleado / ID en reloj
    full_name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    entra_object_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    role: Mapped[Role] = mapped_column(Enum(Role, native_enum=False), default=Role.EMPLOYEE)
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("work_schedules.id"))
    supervisor_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    password_hash: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # True cuando otra persona (RH o Sistemas) asignó la contraseña: debe cambiarla al entrar.
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Ausencia temporal (vacaciones, incapacidad, viaje): mientras dure, RH aprueba por esta persona.
    away_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    schedule: Mapped[WorkSchedule | None] = relationship()
    supervisor: Mapped[Employee | None] = relationship(remote_side=[id])


class EmployeeSchedule(Base):
    """Historial de jornadas por persona: cada asignación rige desde `valid_from`.

    Así un cambio de horario no altera el cálculo de periodos anteriores (evidencia legal).
    """

    __tablename__ = "employee_schedules"
    __table_args__ = (UniqueConstraint("employee_id", "valid_from"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    schedule_id: Mapped[int | None] = mapped_column(ForeignKey("work_schedules.id"))  # None = sin jornada
    valid_from: Mapped[date] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(200), default="sistema")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    schedule: Mapped[WorkSchedule | None] = relationship()


class ImportBatch(Base):
    """Cada archivo o sincronización recibida. El SHA-256 evita importar dos veces lo mismo."""

    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(50))
    file_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    content_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    records: Mapped[int] = mapped_column(Integer, default=0)
    imported: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)


class Punch(Base):
    __tablename__ = "punches"
    __table_args__ = (UniqueConstraint("employee_id", "ts", "kind", name="uq_punch"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    kind: Mapped[PunchKind] = mapped_column(Enum(PunchKind, native_enum=False))
    source: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id"))
    amendment_id: Mapped[int | None] = mapped_column(ForeignKey("amendments.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Amendment(Base):
    """Enmienda: checada extemporánea o corrección, con aprobación electrónica del patrón."""

    __tablename__ = "amendments"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    punch_kind: Mapped[PunchKind] = mapped_column(Enum(PunchKind, native_enum=False))
    requested_ts: Mapped[datetime] = mapped_column(UTCDateTime)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(
        Enum(Status, native_enum=False), default=Status.PENDING
    )
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class OvertimeAuthorization(Base):
    """Autorización previa (o inmediata) del patrón para laborar tiempo extraordinario."""

    __tablename__ = "overtime_authorizations"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date, index=True)
    minutes: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    # Las horas extra son voluntarias: se registra la aceptación de la persona trabajadora.
    employee_accepted: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[Status] = mapped_column(
        Enum(Status, native_enum=False), default=Status.PENDING
    )
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("employees.id"))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Statement(Base):
    """Resumen semanal o quincenal que firman persona trabajadora y patrón."""

    __tablename__ = "statements"
    __table_args__ = (
        UniqueConstraint("employee_id", "period_type", "period_start", "version"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    period_type: Mapped[PeriodType] = mapped_column(Enum(PeriodType, native_enum=False))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    version: Mapped[int] = mapped_column(Integer, default=1)
    data: Mapped[dict] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[StatementStatus] = mapped_column(
        Enum(StatementStatus, native_enum=False), default=StatementStatus.PENDING_EMPLOYEE
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    superseded_by: Mapped[int | None] = mapped_column(ForeignKey("statements.id"))


class Signature(Base):
    __tablename__ = "signatures"
    __table_args__ = (UniqueConstraint("statement_id", "role"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    statement_id: Mapped[int] = mapped_column(ForeignKey("statements.id"), index=True)
    signer_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    role: Mapped[SignerRole] = mapped_column(Enum(SignerRole, native_enum=False))
    accepted: Mapped[bool] = mapped_column(Boolean)  # False = inconformidad
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    statement_sha256: Mapped[str] = mapped_column(String(64))
    signed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(300), nullable=True)


class NotificationLog(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("employee_id", "kind", "ref_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    kind: Mapped[str] = mapped_column(String(50))
    ref_date: Mapped[date] = mapped_column(Date)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    channel: Mapped[str] = mapped_column(String(50))
    ok: Mapped[bool] = mapped_column(Boolean, default=True)


class AuditLog(Base):
    """Bitácora inmutable con hash encadenado (cada registro incluye el hash del anterior)."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(100))
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
