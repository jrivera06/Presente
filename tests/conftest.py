"""Pruebas con SQLite en memoria y datos 100 % ficticios."""

from __future__ import annotations

from datetime import time
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from presente import db as dbmod
from presente.db import Base
from presente.models import Employee, Role, WorkSchedule

TZ = ZoneInfo("America/Mexico_City")


@pytest.fixture
def engine():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    dbmod._engine = eng
    dbmod._SessionLocal = sessionmaker(bind=eng, expire_on_commit=False)
    yield eng
    dbmod._engine = None
    dbmod._SessionLocal = None


@pytest.fixture
def session(engine):
    s = dbmod._SessionLocal()
    yield s
    s.close()


@pytest.fixture
def people(session):
    sch = WorkSchedule(name="Oficina", weekdays="0,1,2,3,4", start_time=time(9),
                       end_time=time(18), meal_start=time(14), meal_minutes=60)
    session.add(sch)
    session.flush()
    boss = Employee(code="S001", full_name="Supervisora Demo", email="sup@ejemplo.test",
                    role=Role.SUPERVISOR, schedule_id=sch.id)
    session.add(boss)
    session.flush()
    worker = Employee(code="E001", full_name="Persona Demo", email="e001@ejemplo.test",
                      schedule_id=sch.id, supervisor_id=boss.id,
                      entra_object_id="00000000-0000-0000-0000-000000000001")
    other = Employee(code="E002", full_name="Otra Persona", email="e002@ejemplo.test",
                     schedule_id=sch.id)
    session.add_all([worker, other])
    session.commit()
    return {"boss": boss, "worker": worker, "other": other, "schedule": sch}
