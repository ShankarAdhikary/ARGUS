"""PDF version of the case report. Same content model as report_docx.py (see there for the section list)."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Optional

from fpdf import FPDF
from fpdf.enums import XPos, YPos

NOTICE = "AI-derived leads: verify before use"


def pdf_safe(text) -> str:
    """The core PDF fonts are latin-1 only. Fold common typographic characters and replace anything else outside the range, so a stray
    character in a user-entered title or note cannot fail the whole export."""
    folded = (str(text).replace("—", "-").replace("–", "-").replace("‘", "'").replace("’", "'")
              .replace("“", '"').replace("”", '"').replace("…", "...").replace("→", "->").replace("←", "<-").replace("₹", "Rs ").replace("•", "-"))
    return folded.encode("latin-1", "replace").decode("latin-1")


class ReportPDF(FPDF):
    export_id: str = ""

    def header(self) -> None:
        # Diagonal watermark behind the content, and a running header, on every page.
        with self.local_context(text_color=(228, 228, 232)):
            self.set_font("Helvetica", "B", 46)
            with self.rotation(35, x=105, y=170):
                self.text(18, 190, "VERIFY BEFORE USE")
        self.set_font("Helvetica", "", 8)
        self.set_text_color(170, 40, 30)
        self.cell(0, 5, pdf_safe(f"ARGUS - {NOTICE}"), align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_text_color(0, 0, 0)
        self.ln(2)

    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(110, 110, 120)
        self.cell(0, 6, pdf_safe(f"Export {self.export_id}  |  page {self.page_no()}/{{nb}}"), align="C")
        self.set_text_color(0, 0, 0)


def _h(pdf: FPDF, text: str) -> None:
    pdf.set_font("Helvetica", "B", 13)
    pdf.multi_cell(0, 8, pdf_safe(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)


def _line(pdf: FPDF, text: str) -> None:
    pdf.multi_cell(0, 6, pdf_safe(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def build_case_pdf(case: dict, sections: list[str], patterns: list[dict], exported_by: str, exported_at: datetime, justification: Optional[str], *,
                   template_label: str = "Custom", summary: Optional[dict] = None, events: Optional[list[dict]] = None, ledger: Optional[list[dict]] = None,
                   graph_png: Optional[bytes] = None, export_id: str = "", limits: Optional[dict] = None, compress: bool = True) -> bytes:
    limits = limits or {}
    pdf = ReportPDF()
    pdf.set_compression(compress)
    pdf.export_id = export_id or "-"
    pdf.alias_nb_pages()
    pdf.set_title(pdf_safe(f"{case['fir_number']} - {template_label} report"))
    pdf.set_author(pdf_safe(exported_by))
    pdf.set_subject(pdf_safe(f"ARGUS export {export_id}"))
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(0, 10, pdf_safe(case["title"]), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    pdf.multi_cell(0, 8, pdf_safe(f"{case['fir_number']}  |  {case['jurisdiction']}  |  Status: {case['status']}  |  {template_label} report"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    if "Summary" in sections and summary:
        _h(pdf, "Summary")
        for label, value in summary.items():
            _line(pdf, f"{label}: {value}")
        pdf.ln(2)

    if "Entity List" in sections:
        _h(pdf, "Entity List")
        entities = case["entities"][: limits["entities"]] if limits.get("entities") else case["entities"]
        if entities:
            for e in entities:
                _line(pdf, f"- {e['entity_value']} ({e['entity_type']}) - pinned by {e['linked_by']}")
            if len(entities) < len(case["entities"]):
                _line(pdf, f"... and {len(case['entities']) - len(entities)} more (see the dossier).")
        else:
            _line(pdf, "No entities pinned.")
        pdf.ln(2)

    if "Network Snapshot" in sections:
        _h(pdf, "Network Snapshot")
        if graph_png:
            pdf.image(BytesIO(graph_png), w=pdf.epw)
        else:
            _line(pdf, "The network picture could not be produced for this export.")
        pdf.ln(2)

    if "Timeline" in sections:
        _h(pdf, "Timeline")
        if events:
            for ev in events:
                _line(pdf, f"- {ev['occurred_at'][:19].replace('T', ' ')}  {ev['actor']}: {ev['text']}")
        else:
            _line(pdf, "Nothing recorded yet.")
        pdf.ln(2)

    if "Notes" in sections:
        _h(pdf, "Notes")
        if case["notes"]:
            for n in case["notes"]:
                _line(pdf, f"- {n['content']} (by {n['author']})")
        else:
            _line(pdf, "No notes.")
        pdf.ln(2)

    if "Pattern Findings" in sections:
        _h(pdf, "Pattern Findings")
        shown = patterns[: limits["patterns"]] if limits.get("patterns") else patterns
        if shown:
            for p in shown:
                _line(pdf, f"- {p['description']} ({round(p['confidence'] * 100)}% confidence) - AI-derived lead, verify before use")
        else:
            _line(pdf, "No detected patterns involve this case's pinned entities.")
        pdf.ln(2)

    if "Evidence" in sections:
        _h(pdf, "Evidence (chain of custody)")
        if ledger:
            for r in ledger:
                _line(pdf, f"- {r.get('file_name') or r['file_id']}  sha256 {r['file_sha256'][:16]}...  uploaded by {r['uploaded_by']} at {str(r['uploaded_at'])[:19]}")
        else:
            _line(pdf, "No evidence files are recorded for this case.")
        pdf.ln(2)

    if "Source Citations" in sections:
        _h(pdf, "Source Citations")
        if case["entities"]:
            for e in case["entities"]:
                _line(pdf, f"- {case['fir_number']}: {e['entity_value']}")
        else:
            _line(pdf, "No citations.")

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(0, 5, pdf_safe(f"Exported by {exported_by} at {exported_at.strftime('%Y-%m-%d %H:%M:%S %Z').strip()}. Justification: {justification or 'none given'}."), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.multi_cell(0, 5, pdf_safe("Generated by ARGUS. AI-derived content must be corroborated before evidentiary use. Export logged to audit trail. "
                                  f"To check that a copy is unaltered, upload it to ARGUS (Report Builder > Verify a file) quoting export {export_id or '-'}."), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return bytes(pdf.output())
