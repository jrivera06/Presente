from datetime import date, datetime, time

import pytest
from sqlalchemy import select, update

from presente import audit
from presente.models import AuditLog, PeriodType, Punch, PunchKind, StatementStatus
from presente.services import statements
from presente.services import workflow as wf
from tests.conftest import TZ

MON = date(2027, 1, 4)


def add_day(session, emp, d, out=time(18)):
    for t, k in [(time(9), PunchKind.IN), (time(14), PunchKind.BREAK_START),
                 (time(15), PunchKind.BREAK_END), (out, PunchKind.OUT)]:
        session.add(Punch(employee_id=emp.id, ts=datetime.combine(d, t, tzinfo=TZ), kind=k,
                          source="test"))
    session.flush()


def test_enmienda_requiere_supervisor_y_crea_checada(session, people):
    w, boss, other = people["worker"], people["boss"], people["other"]
    past = date(2026, 11, 30)  # las enmiendas no admiten fechas futuras
    am = wf.request_amendment(session, employee=w, requested_by=w, kind=PunchKind.OUT,
                              ts=datetime.combine(past, time(18), tzinfo=TZ),
                              reason="Olvidé checar salida")
    with pytest.raises(wf.WorkflowError):
        wf.decide_amendment(session, amendment=am, approver=w, approve=True)
    with pytest.raises(wf.WorkflowError):
        wf.decide_amendment(session, amendment=am, approver=other, approve=True)
    wf.decide_amendment(session, amendment=am, approver=boss, approve=True)
    p = session.scalars(select(Punch).where(Punch.amendment_id == am.id)).one()
    assert p.source == "amendment"
    assert audit.verify_chain(session) == (True, None)


def test_bitacora_detecta_alteracion(session, people):
    audit.record(session, actor="a", action="x", entity="e", payload={"v": 1})
    audit.record(session, actor="a", action="y", entity="e", payload={"v": 2})
    session.commit()
    first = session.scalars(select(AuditLog).order_by(AuditLog.id)).first()
    session.execute(update(AuditLog).where(AuditLog.id == first.id).values(actor="otro"))
    session.commit()
    session.expire_all()
    ok, bad = audit.verify_chain(session)
    assert not ok and bad == first.id


def test_tiempo_extra_voluntario_y_con_tope(session, people):
    w, boss = people["worker"], people["boss"]
    ot = wf.request_overtime(session, employee=w, requested_by=boss, day=MON, minutes=60,
                             reason="Cierre", employee_accepted=False)
    with pytest.raises(wf.WorkflowError, match="voluntario"):
        wf.decide_overtime(session, ot=ot, approver=boss, approve=True, tz=TZ)
    big = wf.request_overtime(session, employee=w, requested_by=boss, day=MON, minutes=300,
                              reason="Cierre", employee_accepted=True)
    with pytest.raises(wf.WorkflowError, match="máximo 240"):
        wf.decide_overtime(session, ot=big, approver=boss, approve=True, tz=TZ)
    ok = wf.request_overtime(session, employee=w, requested_by=boss, day=MON, minutes=120,
                             reason="Cierre", employee_accepted=True)
    wf.decide_overtime(session, ot=ok, approver=boss, approve=True, tz=TZ)


def test_resumen_semanal_firmas_y_versiones(session, people):
    w, boss = people["worker"], people["boss"]
    for i in range(5):
        add_day(session, w, date(2027, 1, 4 + i))
    st = statements.generate(session, w, PeriodType.WEEK, MON, TZ)
    assert st.data["totals"]["worked_min"] == 5 * 480
    with pytest.raises(wf.WorkflowError, match="Primero"):
        statements.sign(session, statement=st, signer=boss, accepted=True)
    with pytest.raises(wf.WorkflowError, match="motivo"):
        statements.sign(session, statement=st, signer=w, accepted=False)
    statements.sign(session, statement=st, signer=w, accepted=True, ip="127.0.0.1")
    assert st.status == StatementStatus.PENDING_EMPLOYER
    statements.sign(session, statement=st, signer=boss, accepted=True)
    assert st.status == StatementStatus.SIGNED
    # Mismos datos: no crea versión nueva
    assert statements.generate(session, w, PeriodType.WEEK, MON, TZ).id == st.id
    # Cambian los datos (checada extra el sábado): versión 2, la 1 queda reemplazada
    add_day(session, w, date(2027, 1, 9))
    st2 = statements.generate(session, w, PeriodType.WEEK, MON, TZ)
    assert st2.version == 2 and st.status == StatementStatus.SUPERSEDED


def test_resumen_quincenal(session, people):
    st = statements.generate(session, people["worker"], PeriodType.FORTNIGHT,
                             date(2027, 2, 20), TZ)
    assert (st.period_start, st.period_end) == (date(2027, 2, 16), date(2027, 2, 28))
