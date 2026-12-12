"""Export engine: DOCX, PDF, XLSX, JSON.

Exports three artefacts from the pipeline state:
  * policy_pack    - the unified ISO policy pack
  * risk_register  - risks with scores, financials and chosen controls
  * final_report   - an end-to-end summary of all five stages

``export(kind, fmt, state)`` returns ``(bytes, media_type, extension)``.
"""
from __future__ import annotations

import io
import json

from .. import config

_MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
}


def _fmt(value) -> str:
    if value is None or value == "":
        return "N/A"
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


# --------------------------------------------------------------------------
# JSON
# --------------------------------------------------------------------------
def _json_bytes(obj) -> bytes:
    return json.dumps(obj, indent=2, default=str).encode("utf-8")


# --------------------------------------------------------------------------
# DOCX
# --------------------------------------------------------------------------
def _docx_policy_pack(state: dict) -> bytes:
    from docx import Document
    doc = Document()
    pack = state["policy"]
    org = pack["organization"]
    doc.add_heading(pack.get("title", "Policy Pack"), 0)
    doc.add_paragraph(f"Organization: {org}")
    doc.add_paragraph(f"Generated: {pack.get('generated_at', '')}")
    doc.add_paragraph(f"Documents: {pack.get('document_count', 0)} | "
                      f"Compliance mappings: {pack.get('compliance_mappings', 0)}")
    for d in pack["documents"]:
        doc.add_page_break()
        doc.add_heading(f"{d['id']} - {d['title']}", level=1)
        meta = doc.add_table(rows=0, cols=2)
        meta.style = "Light Grid Accent 1"
        for label, key in (("Type", "type"), ("Owner", "owner"), ("Scope", "scope"),
                           ("Version", "version"), ("Review Status", "review_status")):
            row = meta.add_row().cells
            row[0].text = label
            row[1].text = _fmt(d.get(key))
        doc.add_heading("Policy Statements", level=2)
        for s in d.get("policy_statements", []):
            doc.add_paragraph(s, style="List Bullet")
        doc.add_heading("Related Risks", level=2)
        doc.add_paragraph(", ".join(d.get("related_risks", [])) or "None")
        doc.add_heading("Related Controls", level=2)
        doc.add_paragraph(", ".join(d.get("related_controls", [])) or "None")
        doc.add_heading("ISO / PDPL References", level=2)
        for r in d.get("references", []):
            doc.add_paragraph(r, style="List Bullet")
        doc.add_heading("KPIs", level=2)
        kpi = doc.add_table(rows=1, cols=2)
        kpi.style = "Light Grid Accent 1"
        kpi.rows[0].cells[0].text = "KPI"
        kpi.rows[0].cells[1].text = "Target"
        for k in d.get("kpis", []):
            cells = kpi.add_row().cells
            cells[0].text = _fmt(k.get("name"))
            cells[1].text = _fmt(k.get("target"))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _docx_final_report(state: dict) -> bytes:
    from docx import Document
    doc = Document()
    org = state["schema"].get("organization", {})
    risk = state["risk"]
    summary = risk.get("summary", {})
    doc.add_heading("AI Security Policy Generator - Final Report", 0)
    doc.add_paragraph(f"Organization: {org.get('name', 'N/A')}")
    doc.add_paragraph(f"Sector: {org.get('sector', 'N/A')} | Country: {org.get('country', 'N/A')}")
    doc.add_paragraph(f"Control budget: EGP {risk.get('budget_egp', 0):,.0f}")

    doc.add_heading("1. Executive Summary", level=1)
    doc.add_paragraph(
        f"{summary.get('risk_count', 0)} risks assessed. Average inherent score "
        f"{summary.get('average_inherent_score', 0)} reduced to residual "
        f"{summary.get('average_residual_score', 0)} "
        f"({summary.get('risk_reduction_percent', 0)}% reduction). "
        f"Total annual loss expectancy: EGP {summary.get('total_annual_loss_expectancy', 0):,.2f}."
    )

    doc.add_heading("2. Top Risks", level=1)
    t = doc.add_table(rows=1, cols=4)
    t.style = "Light Grid Accent 1"
    for i, h in enumerate(["Risk", "Inherent", "Residual", "ALE (EGP)"]):
        t.rows[0].cells[i].text = h
    for pr in sorted(risk.get("risks", []),
                     key=lambda r: r["inherent"]["score"], reverse=True)[:10]:
        cells = t.add_row().cells
        cells[0].text = _fmt(pr.get("title"))
        cells[1].text = f"{pr['inherent']['score']} ({pr['inherent']['band']})"
        cells[2].text = f"{pr['residual_with_chosen']['score']}"
        ale = pr.get("financial", {}).get("annual_loss_expectancy")
        cells[3].text = _fmt(ale)

    doc.add_heading("3. Selected Controls (within budget)", level=1)
    sel = risk.get("control_selection", {})
    doc.add_paragraph(
        f"Selected {sel.get('chosen_count', 0)} controls for EGP "
        f"{sel.get('total_cost', 0):,.0f} of EGP {sel.get('budget', 0):,.0f} "
        f"({sel.get('utilization_percent', 0)}% utilisation)."
    )
    ct = doc.add_table(rows=1, cols=4)
    ct.style = "Light Grid Accent 1"
    for i, h in enumerate(["Control", "Category", "Cost (EGP)", "Risks Addressed"]):
        ct.rows[0].cells[i].text = h
    for c in sel.get("chosen", []):
        cells = ct.add_row().cells
        cells[0].text = _fmt(c.get("name"))
        cells[1].text = _fmt(c.get("category"))
        cells[2].text = _fmt(c.get("cost"))
        cells[3].text = ", ".join(c.get("risk_ids", [])) or "None"

    doc.add_heading("4. Compliance Mapping", level=1)
    comp = state.get("compliance", {})
    doc.add_paragraph(f"{comp.get('total_mappings', 0)} traceable mappings across "
                      f"{len(config.FRAMEWORKS)} frameworks.")
    for fw_id, fw in comp.get("grouped", {}).items():
        doc.add_paragraph(f"{fw['framework']}: {fw['mapping_count']} mappings", style="List Bullet")

    doc.add_heading("5. Access Control Tests", level=1)
    acc = state.get("access", {})
    doc.add_paragraph(f"{acc.get('tests_passed', 0)}/{acc.get('tests_total', 0)} access tests passed.")
    at = doc.add_table(rows=1, cols=3)
    at.style = "Light Grid Accent 1"
    for i, h in enumerate(["Test", "Result", "Detail"]):
        at.rows[0].cells[i].text = h
    for tt in acc.get("tests", []):
        cells = at.add_row().cells
        cells[0].text = _fmt(tt.get("name"))
        cells[1].text = "PASS" if tt.get("passed") else "FAIL"
        cells[2].text = _fmt(tt.get("detail"))

    doc.add_heading("6. Policy Pack", level=1)
    for d in state.get("policy", {}).get("documents", []):
        doc.add_paragraph(f"{d['id']} - {d['title']} [{d['review_status']}]", style="List Bullet")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------
# PDF (ReportLab)
# --------------------------------------------------------------------------
def _pdf(state: dict, kind: str) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                    TableStyle, PageBreak)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=15 * mm, bottomMargin=15 * mm)
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=8, leading=11)
    story = []

    def P(text, style=styles["Normal"]):
        story.append(Paragraph(str(text), style))

    if kind == "policy_pack":
        pack = state["policy"]
        P(f"<b>{pack['organization']} - Policy Pack</b>", styles["Title"])
        P(f"Generated: {pack.get('generated_at', '')}")
        P(f"Documents: {pack.get('document_count', 0)} | Compliance mappings: "
          f"{pack.get('compliance_mappings', 0)}")
        for d in pack["documents"]:
            story.append(PageBreak())
            P(f"<b>{d['id']} - {d['title']}</b>", styles["Heading1"])
            P(f"Type: {d['type']} | Owner: {d['owner']} | Status: {d['review_status']}")
            P(f"<b>Scope:</b> {d['scope']}")
            P("<b>Policy Statements</b>", styles["Heading2"])
            for s in d.get("policy_statements", []):
                P(f"&bull; {s}")
            P("<b>ISO / PDPL References</b>", styles["Heading2"])
            for r in d.get("references", []):
                P(f"&bull; {r}")
            P("<b>KPIs</b>", styles["Heading2"])
            data = [["KPI", "Target"]] + [[k.get("name", ""), k.get("target", "")]
                                          for k in d.get("kpis", [])]
            t = Table(data, colWidths=[90 * mm, 90 * mm])
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]))
            story.append(t)
    else:  # final_report
        org = state["schema"].get("organization", {})
        risk = state["risk"]
        summary = risk.get("summary", {})
        P("<b>AI Security Policy Generator - Final Report</b>", styles["Title"])
        P(f"Organization: {org.get('name', 'N/A')} | Sector: {org.get('sector', 'N/A')}")
        P(f"Control budget: EGP {risk.get('budget_egp', 0):,.0f}")
        P("<b>1. Executive Summary</b>", styles["Heading1"])
        P(f"{summary.get('risk_count', 0)} risks. Average inherent "
          f"{summary.get('average_inherent_score', 0)} -> residual "
          f"{summary.get('average_residual_score', 0)} "
          f"({summary.get('risk_reduction_percent', 0)}% reduction).")
        P("<b>2. Top Risks</b>", styles["Heading1"])
        data = [["Risk", "Inherent", "Residual", "ALE (EGP)"]]
        for pr in sorted(risk.get("risks", []),
                         key=lambda r: r["inherent"]["score"], reverse=True)[:10]:
            ale = pr.get("financial", {}).get("annual_loss_expectancy")
            data.append([pr.get("title", ""), f"{pr['inherent']['score']} ({pr['inherent']['band']})",
                         str(pr["residual_with_chosen"]["score"]), _fmt(ale)])
        t = Table(data, colWidths=[70 * mm, 35 * mm, 30 * mm, 35 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ]))
        story.append(t)
        P("<b>3. Selected Controls</b>", styles["Heading1"])
        sel = risk.get("control_selection", {})
        P(f"{sel.get('chosen_count', 0)} controls for EGP {sel.get('total_cost', 0):,.0f} "
          f"of EGP {sel.get('budget', 0):,.0f} ({sel.get('utilization_percent', 0)}%).")
        data = [["Control", "Category", "Cost", "Risks"]]
        for c in sel.get("chosen", []):
            data.append([c.get("name", ""), c.get("category", ""),
                         _fmt(c.get("cost")), ", ".join(c.get("risk_ids", []))])
        t = Table(data, colWidths=[65 * mm, 30 * mm, 25 * mm, 50 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ]))
        story.append(t)
        P("<b>4. Compliance Mapping</b>", styles["Heading1"])
        comp = state.get("compliance", {})
        P(f"{comp.get('total_mappings', 0)} traceable mappings.")
        for fw_id, fw in comp.get("grouped", {}).items():
            P(f"&bull; {fw['framework']}: {fw['mapping_count']} mappings")
        P("<b>5. Access Control Tests</b>", styles["Heading1"])
        acc = state.get("access", {})
        P(f"{acc.get('tests_passed', 0)}/{acc.get('tests_total', 0)} access tests passed.")
        for tt in acc.get("tests", []):
            P(f"&bull; {tt['name']}: {'PASS' if tt['passed'] else 'FAIL'}")
        P("<b>6. Policy Pack</b>", styles["Heading1"])
        for d in state.get("policy", {}).get("documents", []):
            P(f"&bull; {d['id']} - {d['title']} [{d['review_status']}]")

    doc.build(story)
    return buf.getvalue()


# --------------------------------------------------------------------------
# XLSX (OpenPyXL)
# --------------------------------------------------------------------------
def _xlsx_risk_register(state: dict) -> bytes:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    wb = openpyxl.Workbook()

    # Sheet 1: Risk Register.
    ws = wb.active
    ws.title = "Risk Register"
    headers = ["Risk ID", "Title", "Asset", "Threat", "Likelihood", "Impact",
               "Inherent Score", "Band", "Residual Score", "SLE (EGP)", "ALE (EGP)",
               "Selected Controls"]
    ws.append(headers)
    head_fill = PatternFill("solid", fgColor="1F4E79")
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
        c.alignment = Alignment(horizontal="center")
    chosen_by_risk = {}
    for c in state["risk"].get("control_selection", {}).get("chosen", []):
        for rid in c.get("risk_ids", []):
            chosen_by_risk.setdefault(rid, []).append(c["name"])
    for pr in sorted(state["risk"].get("risks", []),
                    key=lambda r: r["inherent"]["score"], reverse=True):
        fin = pr.get("financial", {})
        ws.append([
            pr.get("id"), pr.get("title"), pr.get("asset_id"), pr.get("threat"),
            pr["inherent"]["likelihood"], pr["inherent"]["impact"],
            pr["inherent"]["score"], pr["inherent"]["band"],
            pr["residual_with_chosen"]["score"],
            fin.get("sle", {}).get("sle") if isinstance(fin.get("sle"), dict) else fin.get("asset_value"),
            fin.get("annual_loss_expectancy"),
            ", ".join(chosen_by_risk.get(pr.get("id"), [])),
        ])

    # Sheet 2: Selected Controls.
    ws2 = wb.create_sheet("Selected Controls")
    ws2.append(["Control ID", "Name", "Category", "Cost (EGP)", "Effectiveness", "Risks Addressed",
                "ISO", "NIST", "PDPL"])
    for c in ws2[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for c in state["risk"].get("control_selection", {}).get("chosen", []):
        ws2.append([c.get("id"), c.get("name"), c.get("category"), c.get("cost"),
                    c.get("effectiveness"), ", ".join(c.get("risk_ids", [])),
                    ", ".join(c.get("iso", [])), ", ".join(c.get("nist", [])),
                    ", ".join(c.get("pdpl", []))])

    # Sheet 3: Assets.
    ws3 = wb.create_sheet("Assets")
    ws3.append(["ID", "Name", "Type", "Owner", "Department", "Classification",
                "Value (EGP)", "Criticality", "CIA-C", "CIA-I", "CIA-A"])
    for c in ws3[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for a in state["schema"].get("assets", []):
        ws3.append([a.get("id"), a.get("name"), a.get("type"), a.get("owner"),
                    a.get("department"), a.get("classification"), a.get("value_egp"),
                    a.get("criticality"), a.get("cia_c"), a.get("cia_i"), a.get("cia_a")])

    # Sheet 4: Compliance Mappings.
    ws4 = wb.create_sheet("Compliance Mappings")
    ws4.append(["ID", "Framework", "Requirement", "Title", "Control", "Risks", "Evidence"])
    for c in ws4[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
    for m in state.get("compliance", {}).get("all_mappings", []):
        ws4.append([m.get("id"), m.get("framework"), m.get("requirement"),
                    m.get("requirement_title"), m.get("control_name"),
                    ", ".join(m.get("risk_ids", [])), m.get("evidence")])

    # Column widths.
    for sheet in wb.worksheets:
        for col in sheet.columns:
            width = max((len(str(c.value)) if c.value else 0) for c in col)
            sheet.column_dimensions[col[0].column_letter].width = min(50, max(10, width + 2))

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------
# Dispatcher
# --------------------------------------------------------------------------
def export(kind: str, fmt: str, state: dict):
    """Export a pipeline artefact. Returns (bytes, media_type, extension)."""
    fmt = fmt.lower()
    if fmt not in _MEDIA:
        raise ValueError(f"Unsupported format: {fmt}")

    if kind == "policy_pack":
        if fmt == "json":
            return _json_bytes(state["policy"]), _MEDIA["json"], "json"
        if fmt == "docx":
            return _docx_policy_pack(state), _MEDIA["docx"], "docx"
        if fmt == "pdf":
            return _pdf(state, "policy_pack"), _MEDIA["pdf"], "pdf"
        raise ValueError("policy_pack supports json/docx/pdf")
    elif kind == "risk_register":
        if fmt == "json":
            return _json_bytes({"risks": state["risk"]["risks"],
                                "control_selection": state["risk"]["control_selection"],
                                "summary": state["risk"]["summary"]}), _MEDIA["json"], "json"
        if fmt == "xlsx":
            return _xlsx_risk_register(state), _MEDIA["xlsx"], "xlsx"
        raise ValueError("risk_register supports json/xlsx")
    elif kind == "final_report":
        if fmt == "json":
            return _json_bytes(state), _MEDIA["json"], "json"
        if fmt == "docx":
            return _docx_final_report(state), _MEDIA["docx"], "docx"
        if fmt == "pdf":
            return _pdf(state, "final_report"), _MEDIA["pdf"], "pdf"
        raise ValueError("final_report supports json/docx/pdf")
    else:
        raise ValueError(f"Unknown export kind: {kind}")


def export_all(state: dict, fmt: str) -> dict:
    """Export every artefact in one format. Returns {kind: (bytes, media, ext)}."""
    out = {}
    for kind, fmts in (("policy_pack", ("json", "docx", "pdf")),
                       ("risk_register", ("json", "xlsx")),
                       ("final_report", ("json", "docx", "pdf"))):
        if fmt in fmts or fmt == "json":
            out[kind] = export(kind, fmt, state)
    return out