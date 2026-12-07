"""El generador de datos de prueba deja el escenario esperado."""

from datetime import date

import pytest

from presente.demo_data import DemoError, generate
from presente.models import Employee
from presente.services import hr
from presente.services.authority import supervisor_available
from tests.conftest import TZ

TODAY = date(2026, 12, 7)


def test_escenario_de_prueba(session):
    s = generate(session, today=TODAY, tz=TZ)
    session.commit()
    assert (s.start, s.end, s.people) == (date(2026, 10, 5), date(2026, 12, 6), 12)
    assert s.punches > 1800
    team_b = [k for k in s.pending_hr if k.split()[0] in {"E106", "E107", "E108", "E109", "E110"}]
    assert len(team_b) == 5                                  # la mitad de los empleados
    assert all(len(s.pending_hr[k]) >= 2 for k in team_b)    # al menos 2 pendientes cada uno
    rob = session.query(Employee).filter_by(code="S102").one()
    assert supervisor_available(session.query(Employee).filter_by(code="E106").one(), TODAY) is None
    assert rob.away_until > TODAY
    carla = session.query(Employee).filter_by(code="E103").one()
    assert hr.schedule_on(session, carla, date(2026, 10, 6)).name == "Oficina demo"
    assert hr.schedule_on(session, carla, date(2026, 12, 1)).name == "Matutina demo"
    pend = hr.pending_signatures(session, TODAY)
    assert any(p.waiting_for == "employee" and p.employee.code == "E102" for p in pend)
    assert any(p.waiting_for == "disputed" and p.employee.code == "E107" for p in pend)
    assert all(p.who != "Recursos Humanos (Recursos Humanos)" for p in pend)
    with pytest.raises(DemoError):
        generate(session, today=TODAY, tz=TZ)            # no se duplica
