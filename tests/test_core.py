import json
import os

import pytest

os.environ.setdefault("JARVIS_APPROVERS", "diego.morales@aiep.cl,jean.soto@aiep.cl")

from app import approvals, db, executors  # noqa: E402
from app.config import settings  # noqa: E402
from app.matching import build_propuesta  # noqa: E402
from app.ocr.patterns import find_ids  # noqa: E402
from app.ocr.pipeline import extract  # noqa: E402
from app.schemas import Extraccion, IdLeido  # noqa: E402
from app.security import contains_forbidden_pii, sanitize  # noqa: E402


# ---------- patrones ----------
@pytest.mark.parametrize("txt,val,kind", [
    ("Etiqueta COM089181010074", "COM089181010074", "af"),
    ("NTC150894010002", "NTC150894010002", "af"),
    ("af: OC74485-007NC", "OC74485-007NC", "af"),
    ("3200013775", "3200013775", "af"),
    ("S/N: 5CG013FYFS", "5CG013FYFS", "serial"),
    ("Serial PF2ASV4M", "PF2ASV4M", "serial"),
    ("MP22GB0P", "MP22GB0P", "serial"),
    ("2MQ53804C2", "2MQ53804C2", "serial"),
    ("SPF2ASV4M", "PF2ASV4M", "serial"),          # barcode Lenovo con prefijo S
    ("SN 2CE1234ABC", "2CE1234ABC", "serial"),
])
def test_patterns(txt, val, kind):
    assert any(m.value == val and m.kind == kind for m in find_ids(txt))


def test_ocr_confusion_corrected():
    ms = find_ids("COMO89181O10074")      # O leídas en vez de 0
    m = next(m for m in ms if m.kind == "af")
    assert m.value == "COM089181010074" and m.corrected


def test_hostname_not_serial():
    ms = find_ids("NCRN26DIEGMORA0")
    assert all(m.kind != "serial" for m in ms)
    assert extract(text="NCRN26DIEGMORA0").warnings


# ---------- seguridad ----------
def test_sanitize():
    s = sanitize("RUT 15.820.480-0 mail juan.perez@aiep.cl password: hunter2 +56 9 1234 5678")
    assert "15.820" not in s and "juan.perez" not in s and "hunter2" not in s and "1234 5678" not in s
    assert contains_forbidden_pii("rut 15820480-0")


# ---------- flujo completo ----------
@pytest.fixture
def con(tmp_path):
    object.__setattr__(settings, "excel_queue", tmp_path / "excel.jsonl")
    object.__setattr__(settings, "tickets_outbox", tmp_path / "tickets.jsonl")
    object.__setattr__(settings, "data_dir", tmp_path)
    c = db.connect(tmp_path / "t.db")
    c.execute("INSERT INTO equipos(af,serie,marca,modelo,estado,colaborador,correo,fuente,fila) VALUES "
              "('COM133582010003','5CG013FYFS','HP','EliteBook 830 G6','DISPONIBLE',NULL,NULL,'INV.xlsx|NOTEBOOK NC',10),"
              "('COM089181010074','PF2ASV4M','Lenovo','T14s','EN USO','CLAUDIA ORTIZ','claudia.ortiz@aiep.cl','INV.xlsx|NOTEBOOK NC',11)")
    c.execute("INSERT INTO colaboradores(correo,nombre,cargo,sede) VALUES "
              "('raul.lagos@aiep.cl','Raul Andres Lagos Guzman','Asesor generalista','CDN Ñuñoa'),"
              "('raul.lagos.b@aiep.cl','Raul Lagos Bravo','Analista','NC')")
    return c


def ext(*ids, nombres=()):
    return Extraccion(ids=[IdLeido(value=v, kind=k, pattern="t", confidence=c) for v, k, c in ids], nombres=list(nombres))


def test_happy_path_requires_approval(con):
    p = build_propuesta(con, ext(("COM133582010003", "af", 0.99), ("5CG013FYFS", "serial", 0.97)),
                        "asignacion", "raul.lagos@aiep.cl")
    assert not p.problemas, p.problemas
    s = approvals.create(con, p, "teams", "jean.soto@aiep.cl")
    assert s.estado == "pending_approval" and len(s.payload_hash) == 64
    # no se ejecuta sin aprobación
    with pytest.raises(approvals.GateError):
        executors.execute(con, s.id, "jean.soto@aiep.cl")
    # prefijo incorrecto / usuario sin permiso
    with pytest.raises(approvals.GateError):
        approvals.decide(con, s.id, "jean.soto@aiep.cl", True, "00000000")
    with pytest.raises(approvals.GateError):
        approvals.decide(con, s.id, "otro@aiep.cl", True, s.payload_hash[:8])
    approvals.decide(con, s.id, "diego.morales@aiep.cl", True, s.payload_hash[:8])
    r = executors.execute(con, s.id, "diego.morales@aiep.cl")
    assert r["encoladas"][:2] == ["excel_update", "ticket_handoff"]
    assert r["encoladas"][2].startswith("borrador_correo:") and r["encoladas"][2] != "borrador_correo:error"
    b = con.execute("SELECT * FROM borradores").fetchone()
    assert b["usuario"] == "jean.soto@aiep.cl" and b["solicitud_id"] == s.id and b["plantilla"] == "datos_gd"
    op = json.loads(settings.excel_queue.read_text().splitlines()[0])
    assert op["payload_hash"] == s.payload_hash and op["verificar"]["COM"] == "COM133582010003"


def test_tampered_payload_blocked(con):
    p = build_propuesta(con, ext(("COM133582010003", "af", 0.99)), "asignacion", "raul.lagos@aiep.cl")
    s = approvals.create(con, p, "api", "jean.soto@aiep.cl")
    con.execute("UPDATE solicitudes SET payload_json=replace(payload_json,'raul.lagos@aiep.cl','x@aiep.cl') WHERE id=?",
                (s.id,))
    with pytest.raises(approvals.GateError, match="hash"):
        approvals.decide(con, s.id, "diego.morales@aiep.cl", True, s.payload_hash[:8])


def test_af_serial_mismatch_needs_clarification(con):
    p = build_propuesta(con, ext(("COM133582010003", "af", 0.99), ("PF2ASV4M", "serial", 0.99)),
                        "asignacion", "raul.lagos@aiep.cl")
    s = approvals.create(con, p, "teams", "jean.soto@aiep.cl")
    assert s.estado == "needs_clarification" and not p.operaciones


def test_low_confidence_and_ambiguous_name(con):
    p = build_propuesta(con, ext(("COM133582010003", "af", 0.70)), "asignacion", "Raul Lagos")
    assert any("dudosa" in x for x in p.problemas)
    assert any("ambiguo" in x.lower() for x in p.problemas)


def test_reassign_warns_previous_holder(con):
    p = build_propuesta(con, ext(("COM089181010074", "af", 0.99)), "asignacion", "raul.lagos@aiep.cl")
    assert any("CLAUDIA ORTIZ" in x for x in p.problemas)


def test_no_ids_asks_for_photo(con):
    p = build_propuesta(con, ext(), "asignacion", "raul.lagos@aiep.cl")
    assert p.preguntas and approvals.create(con, p, "movil", "diego.morales@aiep.cl").estado == "needs_clarification"
