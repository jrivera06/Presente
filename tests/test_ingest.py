from datetime import date

import pytest
from sqlalchemy import select

from presente.ingest.base import IngestError
from presente.ingest.csv_batch import CsvSource, ZktecoAttlogSource
from presente.ingest.service import import_from_source
from presente.ingest.teams_shifts import timecard_to_punches
from presente.models import Punch, PunchKind
from tests.conftest import TZ

CSV = b"""empleado,fecha_hora,tipo
E001,2027-01-04 09:01,E
E001,2027-01-04 14:00,C
E001,2027-01-04 15:00,R
E001,2027-01-04 18:02,S
E999,2027-01-04 09:00,E
E002,fecha-mala,E
"""


def test_importa_csv_y_es_idempotente(session, people):
    r = import_from_source(session, CsvSource(CSV, TZ), tz=TZ, actor="test", raw=CSV)
    assert r.imported == 4
    assert any("E999" in x for x in r.rejected)
    assert any("Línea 7" in x for x in r.rejected)
    again = import_from_source(session, CsvSource(CSV, TZ), tz=TZ, actor="test", raw=CSV)
    assert again.already_imported
    assert len(session.scalars(select(Punch)).all()) == 4


def test_duplicados_entre_archivos(session, people):
    import_from_source(session, CsvSource(CSV, TZ), tz=TZ, actor="t", raw=CSV)
    extra = CSV + b"E001,2027-01-05 09:00,E\n"
    r = import_from_source(session, CsvSource(extra, TZ), tz=TZ, actor="t", raw=extra)
    assert (r.imported, r.duplicates) == (1, 4)


def test_infiere_tipo_si_no_viene(session, people):
    data = b"empleado,fecha_hora\nE001,2027-01-04 18:00\nE001,2027-01-04 09:00\n"
    import_from_source(session, CsvSource(data, TZ), tz=TZ, actor="t", raw=data)
    kinds = [p.kind for p in session.scalars(select(Punch).order_by(Punch.ts))]
    assert kinds == [PunchKind.IN, PunchKind.OUT]


def test_csv_sin_columnas():
    with pytest.raises(IngestError):
        list(CsvSource(b"a,b\n1,2\n", TZ).read())


def test_zkteco():
    data = b"E001\t2027-01-04 09:00:00\t1\t0\t0\nE001\t2027-01-04 18:00:00\t1\t1\t0\n"
    punches = list(ZktecoAttlogSource(data, TZ).read())
    assert [p.kind for p in punches] == [PunchKind.IN, PunchKind.OUT]
    assert punches[0].ts.date() == date(2027, 1, 4)


def test_tarjeta_de_turnos_a_checadas(session, people):
    card = {
        "id": "TC1", "userId": "00000000-0000-0000-0000-000000000001",
        "clockInEvent": {"dateTime": "2027-01-04T15:00:00Z"},
        "clockOutEvent": {"dateTime": "2027-01-05T00:00:00Z"},
        "breaks": [{"start": {"dateTime": "2027-01-04T20:00:00Z"},
                    "end": {"dateTime": "2027-01-04T21:00:00Z"}}],
    }
    punches = timecard_to_punches(card)
    assert [p.kind for p in punches] == [PunchKind.IN, PunchKind.OUT, PunchKind.BREAK_START,
                                          PunchKind.BREAK_END]

    class FakeSource:
        name, ref_type, rejected = "teams_shifts", "entra", []

        def read(self):
            return punches

    r = import_from_source(session, FakeSource(), tz=TZ, actor="t")
    assert r.imported == 4
