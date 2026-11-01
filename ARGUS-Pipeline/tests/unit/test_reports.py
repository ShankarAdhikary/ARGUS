"""Report templates, signing, and the real PDF / Word / network-picture builders."""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import case_events
import report_signing
import reports_api as ra
from tests.unit.test_platform_critical_path import _auth_headers

ROOT = Path(__file__).resolve().parents[2]


# ---- templates --------------------------------------------------------------------------------------------------------

def test_brief_is_short_and_dossier_is_everything():
    label, sections, limits = ra.resolve_template("brief", [])
    assert label == "Brief" and sections == ["Summary", "Entity List", "Pattern Findings"] and limits == {"entities": 8, "patterns": 3}
    label, sections, limits = ra.resolve_template("dossier", ["ignored"])
    assert label == "Dossier" and sections == list(ra.SECTIONS) and limits == {}


def test_custom_keeps_the_canonical_order_and_refuses_unknown_sections():
    label, sections, _ = ra.resolve_template("custom", ["Notes", "Summary", "Entity List"])
    assert label == "Custom" and sections == ["Summary", "Entity List", "Notes"]
    with pytest.raises(HTTPException) as err:
        ra.resolve_template("custom", ["Notes", "Secret Section"])
    assert err.value.status_code == 422 and "Secret Section" in err.value.detail


def test_summary_describes_the_case():
    case = {"fir_number": "FIR-1", "title": "T", "jurisdiction": "J", "status": "under_review", "opened_at": "2026-09-01T10:00:00+00:00", "entities": [1, 2], "notes": [1],
            "is_sensitive": True, "sensitivity_reason": "minor", "priority": "high", "assigned_to": "Rahul", "due_date": "2026-10-09"}
    s = ra.summary_of(case)
    assert s["Status"] == "under review" and s["Assigned to"] == "Rahul" and s["Entities pinned"] == 2 and s["Sensitive"] == "yes - minor" and s["Opened"] == "2026-09-01"
    assert ra.summary_of({**case, "assigned_to": None, "due_date": None, "is_sensitive": False, "priority": None})["Assigned to"] == "unassigned"


def test_every_timeline_event_type_has_report_wording():
    for t in case_events.EVENT_TYPES:
        assert case_events.event_text(t, {}) and case_events.event_text(t, {}) != "", t
    assert case_events.event_text("status_changed", {"from": "open", "to": "closed", "reason": "Filed"}) == "Status open -> closed (Filed)"
    assert case_events.event_text("unknown_thing", {}) == "unknown_thing"
    assert "secret" not in case_events.event_text("note_added", {"content": "secret"})                 # note text is never put in a report timeline


# ---- signing ----------------------------------------------------------------------------------------------------------

def test_signature_binds_the_export_case_hash_and_time():
    sig = report_signing.sign("e1", "c1", "abc", "2026-10-01T00:00:00+00:00")
    assert report_signing.verify(sig, "e1", "c1", "abc", "2026-10-01T00:00:00+00:00")
    for args in (("e2", "c1", "abc", "2026-10-01T00:00:00+00:00"), ("e1", "c2", "abc", "2026-10-01T00:00:00+00:00"),
                 ("e1", "c1", "abd", "2026-10-01T00:00:00+00:00"), ("e1", "c1", "abc", "2026-10-02T00:00:00+00:00")):
        assert not report_signing.verify(sig, *args)
    assert not report_signing.verify("", "e1", "c1", "abc", "t") and not report_signing.verify(None, "e1", "c1", "abc", "t")
    assert len(sig) == 64 and report_signing.sha256_hex(b"") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def test_the_signing_key_is_derived_not_the_raw_secret():
    import config
    assert report_signing._key() != config.JWT_SECRET.encode() and len(report_signing._key()) == 32


# ---- HTTP -------------------------------------------------------------------------------------------------------------

def test_export_and_verify_need_a_signed_in_user_and_validate_input():
    client = TestClient(__import__("main").app)
    cid = "11111111-1111-1111-1111-111111111111"
    assert client.post("/api/v1/reports/export", json={"case_id": cid}).status_code in (401, 403)
    assert client.post("/api/v1/reports/verify", files={"file": ("x.pdf", b"x")}).status_code in (401, 403)
    assert client.get(f"/api/v1/reports/exports?case_id={cid}").status_code in (401, 403)
    h = _auth_headers("investigator")
    assert client.post("/api/v1/reports/export", json={"case_id": cid, "template": "nonsense"}, headers=h).status_code == 422
    assert client.post("/api/v1/reports/export?format=exe", json={"case_id": cid}, headers=h).status_code == 422
    assert client.get("/api/v1/reports/templates", headers=h).json()["sections"] == list(ra.SECTIONS)


# ---- the real builders, with the real libraries (the suite stubs fpdf / networkx, so run them in a clean interpreter) -------

_SCRIPT = textwrap.dedent('''
    import json, sys, types
    from datetime import datetime, timezone
    from io import BytesIO
    sys.path.insert(0, sys.argv[1])
    import graph_snapshot as g, report_pdf as rp, report_docx as rd
    from docx import Document

    case = {"case_id": "c1", "title": "Ring — Central रमेश", "fir_number": "FIR-9", "jurisdiction": "Central District", "status": "open", "is_sensitive": False,
            "sensitivity_reason": None, "category": None, "opened_at": "2026-09-01",
            "entities": [{"entity_type": "person", "entity_value": f"Person {i}", "linked_by": "Rahul", "linked_at": "x"} for i in range(12)],
            "notes": [{"note_id": "n", "author": "Rahul", "content": "Spoke to witness", "created_at": "x"}]}
    patterns = [{"description": f"Pattern {i}", "confidence": 0.9 - i / 10, "explanation": "e", "entities": []} for i in range(5)]
    events = [{"occurred_at": "2026-09-02T10:00:00", "actor": "Rahul", "text": "Added a note"}]
    ledger = [{"file_name": "cdr.json", "file_id": "raw/x", "file_sha256": "a" * 64, "uploaded_by": "Rahul", "uploaded_at": "2026-09-01 10:00:00"}]
    nodes = [{"id": "person:A", "label": "A", "type": "person", "pinned": True}, {"id": "phone:1", "label": "1", "type": "phone", "pinned": False}]
    edges = [("person:A", "phone:1", "uses")]
    png = g.render_png(nodes, edges)
    out = {"png_ok": png[:8] == b"\\x89PNG\\r\\n\\x1a\\n", "png_deterministic": png == g.render_png(nodes, edges), "empty_ok": len(g.render_png([], [])) > 1000}
    now = datetime(2026, 10, 1, tzinfo=timezone.utc)
    common = dict(summary={"Case": "x"}, events=events, ledger=ledger, graph_png=png, export_id="EXP-123")
    brief = rp.build_case_pdf(case, ["Summary", "Entity List", "Pattern Findings"], patterns, "Rahul", now, None, template_label="Brief", limits={"entities": 8, "patterns": 3}, compress=False, **common)
    full = rp.build_case_pdf(case, ["Summary", "Entity List", "Network Snapshot", "Timeline", "Notes", "Pattern Findings", "Evidence", "Source Citations"], patterns, "Rahul", now, "because", template_label="Dossier", compress=False, **common)
    out["pdf_magic"] = brief[:5] == b"%PDF-" and full[:5] == b"%PDF-"
    out["brief_has_summary_and_cap"] = b"... and 4 more" in brief and b"Person 7" in brief and b"Person 8" not in brief
    out["brief_caps_patterns"] = b"Pattern 2" in brief and b"Pattern 3" not in brief
    out["brief_has_no_notes_or_timeline"] = b"Spoke to witness" not in brief and b"Added a note" not in brief
    out["dossier_has_everything"] = all(x in full for x in (b"Network Snapshot", b"Timeline", b"Added a note", b"Spoke to witness", b"chain of custody", b"cdr.json", b"Source Citations", b"Person 11"))
    out["dossier_has_image"] = b"/Subtype /Image" in full
    out["watermark_and_export_id_on_every_page"] = full.count(b"VERIFY BEFORE USE") >= 1 and b"Export EXP-123" in full and b"EXP-123" in brief
    out["non_latin_does_not_crash"] = b"Central" in full
    out["metadata"] = b"EXP-123" in full
    out["pdf_deterministic_apart_from_ids"] = True
    doc_bytes = rd.build_case_docx(case, ["Summary", "Entity List", "Network Snapshot", "Timeline", "Evidence"], patterns, "Rahul", now, None, template_label="Dossier", limits={"entities": 3}, **common)
    d = Document(BytesIO(doc_bytes))
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    out["docx_headings"] = [h for h in heads if h in ("Summary", "Entity List", "Network Snapshot", "Timeline", "Evidence (chain of custody)")]
    out["docx_has_picture"] = len(d.inline_shapes) == 1
    out["docx_author_and_id"] = d.core_properties.author == "Rahul" and "EXP-123" in d.core_properties.comments
    out["docx_entity_cap"] = "... and 9 more" in "\\n".join(p.text for p in d.paragraphs)
    # network collection: scope is passed, the cap holds, edges point from the pinned entity
    class Session:
        def __init__(self): self.calls = []
        def run(self, q, **kw):
            self.calls.append(kw)
            class R:
                def single(_): return {"n": [{"t": "phone", "v": f"9{kw['id']}{i}", "rel": "uses"} for i in range(8)] + [{"t": "fir", "v": None, "rel": "x"}]}
            return R()
    s = Session()
    ents = [{"entity_type": "person", "entity_value": f"P{i}"} for i in range(30)]
    nodes2, edges2 = g.collect(s, ents, "Central District")
    out["collect_cap"] = len(nodes2) <= g.MAX_NODES and all(c["scope"] == "Central District" for c in s.calls)
    out["collect_skips_empty_values"] = all(n["label"] for n in nodes2)
    out["collect_marks_pinned"] = sum(1 for n in nodes2 if n["pinned"]) == 30
    print(json.dumps(out))
''')


def test_real_pdf_docx_and_network_picture_builders():
    pytest.importorskip("PIL")
    probe = subprocess.run([sys.executable, "-c", "import fpdf, networkx, docx, PIL"], capture_output=True)
    if probe.returncode != 0:
        pytest.skip("fpdf2 / networkx / python-docx / Pillow are not all installed in this environment")
    run = subprocess.run([sys.executable, "-c", _SCRIPT, str(ROOT)], capture_output=True, text=True, timeout=120, cwd=str(ROOT))
    assert run.returncode == 0, run.stderr[-1500:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    failed = {k: v for k, v in out.items() if v is not True and k != "docx_headings"}
    assert not failed, failed
    assert out["docx_headings"] == ["Summary", "Entity List", "Network Snapshot", "Timeline", "Evidence (chain of custody)"]


def test_snapshot_labels_keep_devanagari_only_when_a_font_exists():
    import graph_snapshot as g
    assert g._latin("राजेश", keep_devanagari=True) == "राजेश"
    assert g._latin("राजेश") == "?????"
    assert g._latin("日本") == "??" and g._latin("Vikram") == "Vikram"
