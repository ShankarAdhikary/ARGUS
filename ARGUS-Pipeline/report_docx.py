"""Word (.docx) version of the case report.

Mirrors the PDF export: title, case metadata, then the sections the officer selected. Every AI-derived
pattern carries a visible "AI-derived lead — verify before use" line, and the document ends with an
audit footer saying who exported it, when, and why.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

AI_LEAD_NOTICE = "AI-derived lead — verify before use"
_RED = RGBColor(0xB4, 0x23, 0x18)
_GREY = RGBColor(0x55, 0x55, 0x55)


def _notice(container, text: str = AI_LEAD_NOTICE) -> None:
    run = container.add_paragraph().add_run(text)
    run.italic = True
    run.font.size = Pt(9)
    run.font.color.rgb = _RED


def build_case_docx(
    case: dict,
    sections: list[str],
    patterns: list[dict],
    exported_by: str,
    exported_at: datetime,
    justification: Optional[str],
    *,
    template_label: str = "Custom",
    summary: Optional[dict] = None,
    events: Optional[list[dict]] = None,
    ledger: Optional[list[dict]] = None,
    graph_png: Optional[bytes] = None,
    export_id: str = "",
    limits: Optional[dict] = None,
) -> bytes:
    limits = limits or {}
    doc = Document()
    doc.core_properties.author = exported_by
    doc.core_properties.title = f"{case['fir_number']} - {template_label} report"
    doc.core_properties.comments = f"ARGUS export {export_id}" if export_id else "ARGUS export"

    # Running header so the caveat survives on every page.
    header = doc.sections[0].header.paragraphs[0]
    header.text = f"ARGUS — {AI_LEAD_NOTICE}"
    header.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in header.runs:
        run.font.size = Pt(8)
        run.font.color.rgb = _RED

    doc.add_heading(case["title"], level=0)

    meta = doc.add_table(rows=0, cols=2)
    meta.style = "Light Grid Accent 1"
    for label, value in [
        ("Case ID", case["case_id"]),
        ("FIR number", case["fir_number"]),
        ("Jurisdiction", case["jurisdiction"]),
        ("Status", case["status"]),
        ("Category", case.get("category") or "—"),
        ("Sensitive", f"Yes — {case.get('sensitivity_reason') or 'reason not recorded'}" if case["is_sensitive"] else "No"),
        ("Opened", case["opened_at"]),
    ]:
        row = meta.add_row().cells
        row[0].text, row[1].text = label, str(value)

    if "Summary" in sections and summary:
        doc.add_heading("Summary", level=1)
        table = doc.add_table(rows=0, cols=2)
        table.style = "Light Grid Accent 1"
        for label, value in summary.items():
            cells = table.add_row().cells
            cells[0].text, cells[1].text = label, str(value)

    if "Entity List" in sections:
        doc.add_heading("Entity List", level=1)
        entities = case["entities"][: limits["entities"]] if limits.get("entities") else case["entities"]
        if entities:
            table = doc.add_table(rows=1, cols=3)
            table.style = "Light Grid Accent 1"
            for cell, text in zip(table.rows[0].cells, ("Entity", "Type", "Pinned by")):
                cell.text = text
            for e in entities:
                cells = table.add_row().cells
                cells[0].text, cells[1].text, cells[2].text = e["entity_value"], e["entity_type"], e["linked_by"]
            if len(entities) < len(case["entities"]):
                doc.add_paragraph(f"... and {len(case['entities']) - len(entities)} more (see the dossier).")
        else:
            doc.add_paragraph("No entities pinned.")

    if "Network Snapshot" in sections:
        doc.add_heading("Network Snapshot", level=1)
        if graph_png:
            doc.add_picture(BytesIO(graph_png), width=Inches(6.3))
        else:
            doc.add_paragraph("The network picture could not be produced for this export.")

    if "Timeline" in sections:
        doc.add_heading("Timeline", level=1)
        if events:
            for ev in events:
                doc.add_paragraph(f"{ev['occurred_at'][:19].replace('T', ' ')}  {ev['actor']}: {ev['text']}", style="List Bullet")
        else:
            doc.add_paragraph("Nothing recorded yet.")

    if "Evidence" in sections:
        doc.add_heading("Evidence (chain of custody)", level=1)
        if ledger:
            table = doc.add_table(rows=1, cols=4)
            table.style = "Light Grid Accent 1"
            for cell, text in zip(table.rows[0].cells, ("File", "SHA-256 (start)", "Uploaded by", "Uploaded at")):
                cell.text = text
            for r in ledger:
                cells = table.add_row().cells
                cells[0].text, cells[1].text, cells[2].text, cells[3].text = str(r.get("file_name") or r["file_id"]), r["file_sha256"][:16] + "...", r["uploaded_by"], str(r["uploaded_at"])[:19]
        else:
            doc.add_paragraph("No evidence files are recorded for this case.")

    if "Notes" in sections:
        doc.add_heading("Notes", level=1)
        if case["notes"]:
            for n in case["notes"]:
                doc.add_paragraph(f"{n['content']} — {n['author']}", style="List Bullet")
        else:
            doc.add_paragraph("No notes.")

    if "Pattern Findings" in sections:
        doc.add_heading("Pattern Findings", level=1)
        shown = patterns[: limits["patterns"]] if limits.get("patterns") else patterns
        if shown:
            for p in shown:
                para = doc.add_paragraph(style="List Bullet")
                para.add_run(p["description"]).bold = True
                para.add_run(f"  ({round(p['confidence'] * 100)}% confidence)")
                if p.get("women_safety_flag"):
                    flag = para.add_run("  [Women Safety]")
                    flag.bold = True
                    flag.font.color.rgb = _RED
                if p.get("explanation"):
                    detail = doc.add_paragraph(p["explanation"])
                    detail.paragraph_format.left_indent = Pt(18)
                    for run in detail.runs:
                        run.font.size = Pt(9)
                        run.font.color.rgb = _GREY
                _notice(doc)
        else:
            doc.add_paragraph("No detected patterns involve this case's pinned entities.")

    if "Source Citations" in sections:
        doc.add_heading("Source Citations", level=1)
        if case["entities"]:
            for e in case["entities"]:
                doc.add_paragraph(f"{case['fir_number']}: {e['entity_value']}", style="List Bullet")
        else:
            doc.add_paragraph("No citations.")

    doc.add_paragraph()
    footer = doc.add_paragraph()
    run = footer.add_run(
        f"Exported by {exported_by} at {exported_at.strftime('%Y-%m-%d %H:%M:%S %Z').strip()}, "
        f"justification: {justification or 'none given'}"
    )
    run.italic = True
    run.font.size = Pt(9)
    disclaimer = doc.add_paragraph(
        "Generated by ARGUS. AI-derived content is an investigative lead and must be corroborated "
        "before evidentiary use. This export is recorded in the audit trail"
        + (f" as export {export_id}; to check that a copy is unaltered, upload it to ARGUS (Report Builder > Verify a file)." if export_id else ".")
    )
    for r in disclaimer.runs:
        r.font.size = Pt(8)
        r.font.color.rgb = _GREY

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
