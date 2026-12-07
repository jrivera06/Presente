"""Historial de jornadas por persona (employee_schedules) con fecha de vigencia.

Carga inicial: la jornada actual de cada persona queda vigente desde 2000-01-01, así los
cálculos de periodos anteriores no cambian.

Revision ID: 0003
Revises: 0002
"""
from collections.abc import Sequence
from datetime import UTC, date, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    table = op.create_table(
        "employee_schedules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("schedule_id", sa.Integer(), nullable=True),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"]),
        sa.ForeignKeyConstraint(["schedule_id"], ["work_schedules.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_id", "valid_from"),
    )
    op.create_index(op.f("ix_employee_schedules_employee_id"), "employee_schedules",
                    ["employee_id"], unique=False)
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT id, schedule_id FROM employees WHERE schedule_id IS NOT NULL")).fetchall()
    now = datetime.now(UTC).replace(tzinfo=None)
    if rows:
        op.bulk_insert(table, [
            {"employee_id": r[0], "schedule_id": r[1], "valid_from": date(2000, 1, 1),
             "created_by": "migracion-0003", "created_at": now} for r in rows])


def downgrade() -> None:
    op.drop_index(op.f("ix_employee_schedules_employee_id"), table_name="employee_schedules")
    op.drop_table("employee_schedules")
