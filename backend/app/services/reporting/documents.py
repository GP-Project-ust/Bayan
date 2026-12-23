"""Arabic-first exports rendered from the shared ``ReportDocument`` model.

The on-screen report and every exported file are produced from the same
``ReportDocument`` (planner + composer), so numbers, tables, conclusions and
limitations cannot drift between what the user sees and what they download.
No external rendering services or network calls are used.
"""

import csv
import io
import math
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Mapping
from xml.sax.saxutils import escape

from app.schemas.chat import ReportDocument
from app.services.analytics.semantics import label as column_label
from app.services.auth.security.masking import redact_text
from app.services.reporting.composer import compose_report_document
from app.services.reporting.planner import build_report_plan

_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_SECTION_FALLBACK_TITLES = {
    "summary": "الملخص التنفيذي",
    "metrics": "المؤشرات الرئيسية",
    "charts": "التصورات البيانية",
    "table": "الجدول التفصيلي",
    "insights": "النتائج والاستنتاجات",
    "notes": "الملاحظات والقيود",
    "sources": "مصادر البيانات",
}
_METRIC_NAMES = {
    "count": "عدد القيم", "sum": "المجموع", "mean": "المتوسط",
    "median": "الوسيط", "min": "الحد الأدنى", "max": "الحد الأعلى",
    "stdev": "الانحراف المعياري", "period_count": "عدد الفترات",
}


def _metric_label(key: str, labels: dict) -> str:
    if key == "row_count":
        return str(labels.get(key) or "عدد الصفوف")
    if "." not in key:
        return str(labels.get(key) or key)
    column, metric = key.rsplit(".", 1)
    base = labels.get(key) or labels.get(column) or column_label(column)
    return f"{_METRIC_NAMES.get(metric, metric)} · {base}"


def text(value) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return ""
    return _INVALID_XML.sub("", redact_text(str(value)))


def _plain(value) -> str:
    """Strip characters invalid in XML while preserving released structured values.

    Values in a ``ReportDocument`` already passed the release gateway; a second
    prose-redaction pass would corrupt legitimate dates and identifiers.
    """
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return ""
    return _INVALID_XML.sub("", str(value))


def _resolve_document(
    state: Mapping[str, Any],
    title: str | None = None,
    document: ReportDocument | None = None,
) -> ReportDocument:
    """Return the shared report model, composing it from released evidence if absent."""
    if document is not None:
        if title and document.title != title:
            return document.model_copy(update={"title": _plain(title)})
        return document
    plan = build_report_plan(state)
    resolved = compose_report_document(state, plan)
    if title:
        resolved = resolved.model_copy(update={"title": _plain(title)})
    return resolved


def _ordered_sections(document: ReportDocument) -> list[tuple[str, str]]:
    """(kind, title) pairs in display order, falling back to populated content."""
    if document.sections:
        return [(section.kind or section.id, section.title) for section in document.sections]
    available = {
        "summary": bool(document.summary),
        "metrics": bool(document.metrics),
        "charts": bool(document.charts),
        "table": bool(document.tables),
        "insights": bool(document.conclusions),
        "notes": bool(document.limitations),
        "sources": bool(document.sources),
    }
    return [
        (kind, _SECTION_FALLBACK_TITLES[kind])
        for kind in ("summary", "metrics", "charts", "table", "insights", "notes", "sources")
        if available[kind]
    ]


def _format_number(value) -> str:
    if isinstance(value, bool):
        return "نعم" if value else "لا"
    if isinstance(value, int):
        return f"{value:,}"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        return f"{value:,.2f}".rstrip("0").rstrip(".") or "0"
    return _plain(value)


def _generated_label(value: str) -> str:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError):
        return str(value)


def _status_label(status: str) -> str:
    return {
        "ready": "مكتمل",
        "partial": "جزئي — النتائج مقتطعة أو محسوبة على مجموعة جزئية",
        "failed": "تعذر إنشاء التقرير",
    }.get(status, status)


# ---------------------------------------------------------------------------
# Word (.docx)
# ---------------------------------------------------------------------------


def _paragraph(value, *, bold=False, size: int | None = None, redact: bool = True) -> str:
    weight = "<w:b/>" if bold else ""
    size_xml = f'<w:sz w:val="{size}"/>' if size else ""
    content = text(value) if redact else _plain(value)
    return (
        '<w:p><w:pPr><w:bidi/><w:jc w:val="right"/></w:pPr><w:r><w:rPr>'
        f'{weight}{size_xml}<w:rtl/><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/>'
        f'</w:rPr><w:t xml:space="preserve">{escape(content)}</w:t></w:r></w:p>'
    )


def _docx_table(header: list[str], rows: list[list[Any]]) -> str:
    table = ['<w:tbl><w:tblPr><w:bidiVisual/><w:tblBorders>']
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        table.append(f'<w:{side} w:val="single" w:sz="4" w:color="CBD5E1"/>')
    table.append("</w:tblBorders></w:tblPr>")
    for index, values in enumerate([header] + rows):
        table.append("<w:tr>")
        for value in values:
            table.append(f"<w:tc>{_paragraph(value, bold=index == 0, redact=False)}</w:tc>")
        table.append("</w:tr>")
    table.append("</w:tbl>")
    return "".join(table)


def render_docx(state: dict, title: str, document: ReportDocument | None = None) -> bytes:
    report = _resolve_document(state, title, document)
    parts = [
        _paragraph(report.title, bold=True, size=36, redact=False),
        _paragraph("بيان — تقرير آلي من البيانات المصرح بها، وليس اعتمادًا إداريًا"),
        _paragraph(f"تاريخ الإنشاء: {_generated_label(report.generated_at)}", redact=False),
    ]
    if report.period:
        parts.append(_paragraph(f"الفترة الزمنية: {report.period}", redact=False))
    if report.description:
        parts.append(_paragraph(report.description, redact=False))

    for kind, section_title in _ordered_sections(report):
        if kind == "summary":
            parts.append(_paragraph(section_title, bold=True))
            parts.append(_paragraph(report.summary, redact=False))
        elif kind == "metrics" and report.metrics:
            parts.append(_paragraph(section_title, bold=True))
            parts.append(_docx_table(
                ["المؤشر", "القيمة"],
                [
                    [metric.label, metric.formatted or _format_number(metric.value)]
                    for metric in report.metrics
                ],
            ))
        elif kind == "charts" and report.charts:
            parts.append(_paragraph(section_title, bold=True))
            for chart in report.charts:
                parts.append(_paragraph(chart.title, bold=True, redact=False))
                for label, value in zip(chart.labels, chart.values, strict=False):
                    parts.append(_paragraph(f"{label}: {_format_number(value)}", redact=False))
        elif kind == "table" and report.tables:
            for table in report.tables:
                heading = table.title or section_title
                parts.append(_paragraph(f"{heading} — {len(table.rows)} صفًا", bold=True))
                labels = table.column_labels or [column_label(column) for column in table.columns]
                rows = [[cell for cell in row] for row in table.rows]
                parts.append(_docx_table(labels, rows))
                if table.truncated:
                    parts.append(_paragraph(
                        "تنبيه: النتائج مقتطعة؛ الجدول يغطي الصفوف المستلمة فقط."
                    ))
        elif kind == "insights" and report.conclusions:
            parts.append(_paragraph(section_title, bold=True))
            for item in report.conclusions:
                parts.append(_paragraph(f"• {item}", redact=False))
        elif kind == "notes" and report.limitations:
            parts.append(_paragraph(section_title, bold=True))
            for item in report.limitations:
                parts.append(_paragraph(f"• {item}", redact=False))
        elif kind == "sources" and report.sources:
            parts.append(_paragraph(section_title, bold=True))
            for source in report.sources:
                detail = f" — {source.detail}" if source.detail else ""
                parts.append(_paragraph(f"{source.name}{detail}"))

    citations = state.get("citations") or []
    if citations:
        parts.append(_paragraph("المراجع المسترجعة", bold=True))
        for citation in citations:
            label = citation.get("doc_title", "")
            section = citation.get("section") or ""
            parts.append(_paragraph(f"{label} — {section}"))
            parts.append(_paragraph(citation.get("excerpt", "")))
    parts.append(_paragraph("حدود التقرير: لا يثبت السببية ولا يضيف بيانات خارج المخرجات المتاحة."))
    body = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>' + "".join(parts) + '<w:sectPr><w:pgSz w:w="16838" w:h="11906"/>'
        '<w:pgMar w:top="720" w:right="720" w:bottom="720" w:left="720"/>'
        '</w:sectPr></w:body></w:document>'
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/>'
            '</Types>'
        ))
        archive.writestr("_rels/.rels", (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
            'relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="word/document.xml"/>'
            '</Relationships>'
        ))
        archive.writestr("word/document.xml", body)
    return output.getvalue()


# ---------------------------------------------------------------------------
# CSV / Excel (.xlsx)
# ---------------------------------------------------------------------------


def _safe_cell(value) -> Any:
    """Prevent spreadsheet formula injection for untrusted string cells."""
    if isinstance(value, str):
        result = _plain(value)
        if result.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + result
        return result
    return value


def render_csv(rows: list[dict]) -> bytes:
    def cell(value):
        result = _plain(value)
        # Spreadsheet formula injection can start after whitespace/control characters.
        if isinstance(value, str) and result.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + result
        return result

    columns = list(dict.fromkeys(key for row in rows for key in row))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([cell(column_label(column)) for column in columns])
    writer.writerows([[cell(row.get(column)) for column in columns] for row in rows])
    return output.getvalue().encode("utf-8-sig")


def _style_sheet(sheet, widths: list[int]) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill

    sheet.sheet_view.rightToLeft = True
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="176B67")
        cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", vertical="top", wrap_text=True)
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = width


def render_xlsx(rows: list[dict], document: ReportDocument | None = None) -> bytes:
    """Render released rows as a real RTL workbook; strings remain literal cells."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    columns = list(dict.fromkeys(key for row in rows for key in row))
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "التقرير"
    sheet.sheet_view.rightToLeft = True
    sheet.append([_plain(column_label(column)) for column in columns])
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="176B67")
    for row in rows:
        values = []
        for column in columns:
            value = row.get(column)
            # Avoid formula injection: force all user/database strings to text.
            if isinstance(value, str):
                values.append(_safe_cell(value))
            else:
                values.append(value)
        sheet.append(values)
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                cell.number_format = "#,##0.##"
    sheet.freeze_panes = "A2"
    for index, column in enumerate(columns, start=1):
        letter = sheet.cell(row=1, column=index).column_letter
        width = max(14, min(42, len(_plain(column_label(column))) + 6))
        sheet.column_dimensions[letter].width = width

    if document is not None and document.metrics:
        metrics_sheet = workbook.create_sheet("المؤشرات")
        metrics_sheet.sheet_view.rightToLeft = True
        metrics_sheet.append(["المؤشر", "القيمة"])
        for metric in document.metrics:
            numeric_value = isinstance(metric.value, (int, float)) and not isinstance(
                metric.value, bool,
            )
            value = metric.value if numeric_value else _plain(metric.value)
            metrics_sheet.append([_plain(metric.label), value])
        _style_sheet(metrics_sheet, [38, 20])

    if document is not None and (document.summary or document.conclusions or document.limitations):
        summary_sheet = workbook.create_sheet("الملخص")
        summary_sheet.sheet_view.rightToLeft = True
        summary_sheet.append(["البند", "المحتوى"])
        summary_sheet.append(["عنوان التقرير", _plain(document.title)])
        if document.period:
            summary_sheet.append(["الفترة الزمنية", _plain(document.period)])
        summary_sheet.append(["تاريخ الإنشاء", _generated_label(document.generated_at)])
        if document.summary:
            summary_sheet.append(["الملخص التنفيذي", _plain(document.summary)])
        for item in document.conclusions:
            summary_sheet.append(["نتيجة تحليلية", _plain(item)])
        for item in document.limitations:
            summary_sheet.append(["قيد أو ملاحظة", _plain(item)])
        _style_sheet(summary_sheet, [24, 80])

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _render_pdf_document(state: dict, title: str, document: ReportDocument | None) -> bytes:
    from fontTools.ttLib import TTFont
    from fpdf import FPDF

    report = _resolve_document(state, title, document)
    font_source = (
        Path(__file__).resolve().parents[4]
        / "frontend" / "src" / "app" / "fonts" / "IBMPlexSansArabic-Regular.woff2"
    )
    if not font_source.is_file():
        # Backend-only Docker image: font is copied into its own service package.
        font_source = Path(__file__).with_name("fonts") / "IBMPlexSansArabic-Regular.woff2"
    font = TTFont(font_source)
    font.flavor = None

    class _ReportPDF(FPDF):
        def footer(self) -> None:
            self.set_y(-14)
            self.set_font("bayan-arabic", size=8)
            self.set_text_color(100, 116, 139)
            self.cell(0, 8, f"صفحة {self.page_no()} من {{nb}}", align="C")

    with TemporaryDirectory(prefix="bayan-report-font-") as temp_dir:
        font_path = Path(temp_dir) / "arabic.ttf"
        font.save(font_path)
        pdf = _ReportPDF(format="A4")
        pdf.set_auto_page_break(auto=True, margin=18)
        pdf.add_font("bayan-arabic", fname=str(font_path))
        pdf.set_text_shaping(
            use_shaping_engine=True, direction="rtl", script="arab", language="ara",
        )
        pdf.alias_nb_pages()

        def write_line(height: float, value: str, *, size: float | None = None,
                       color: tuple[int, int, int] | None = None) -> None:
            if size is not None:
                pdf.set_font("bayan-arabic", size=size)
            if color is not None:
                pdf.set_text_color(*color)
            # RTL multi_cell leaves the cursor at the right edge in fpdf2 2.9;
            # reset to the left margin after each line or the next call gets width 0.
            pdf.multi_cell(0, height, value, align="R", new_x="LMARGIN", new_y="NEXT")

        def heading(value: str) -> None:
            pdf.ln(2)
            write_line(9, _plain(value), size=13, color=(10, 35, 66))
            pdf.set_draw_color(0, 118, 129)
            pdf.set_line_width(0.5)
            y = pdf.get_y()
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(1.5)

        def write_chart(chart) -> None:
            if not chart.labels or len(chart.labels) != len(chart.values):
                return
            points = [
                (str(label), float(value))
                for label, value in zip(chart.labels, chart.values, strict=False)
                if isinstance(value, (int, float)) and math.isfinite(value)
            ][:12]
            if not points:
                return
            write_line(7, _plain(chart.title), size=10.5, color=(10, 35, 66))
            peak = max(abs(value) for _, value in points) or 1.0
            max_bar = max(30.0, pdf.w - pdf.l_margin - pdf.r_margin - 42)
            for label, value in points:
                if pdf.get_y() > pdf.h - pdf.b_margin - 14:
                    pdf.add_page()
                write_line(
                    5.4, _plain(f"{label}: {_format_number(value)}"),
                    size=9, color=(51, 65, 85),
                )
                bar = max(1.5, abs(value) / peak * max_bar)
                y = pdf.get_y() + 0.2
                pdf.set_fill_color(0, 118, 129) if value >= 0 else pdf.set_fill_color(180, 75, 56)
                pdf.rect(pdf.w - pdf.r_margin - bar, y, bar, 3.4, style="F")
                pdf.ln(5.0)

        pdf.add_page()
        pdf.set_fill_color(0, 118, 129)
        pdf.rect(0, 0, pdf.w, 3, style="F")
        pdf.set_y(14)
        write_line(11, _plain(report.title), size=18, color=(10, 35, 66))
        write_line(6.5, _plain(report.description), size=9.5, color=(71, 85, 105))
        write_line(
            6, _plain(f"تاريخ الإنشاء: {_generated_label(report.generated_at)}"),
            size=9, color=(100, 116, 139),
        )
        if report.period:
            write_line(6, _plain(f"الفترة الزمنية: {report.period}"), size=9, color=(100, 116, 139))
        if report.status != "ready":
            write_line(
                6, _plain(f"حالة التقرير: {_status_label(report.status)}"),
                size=9, color=(180, 83, 9),
            )

        for kind, section_title in _ordered_sections(report):
            if kind == "summary" and report.summary:
                heading(section_title)
                write_line(6.5, _plain(report.summary), size=10.5, color=(51, 65, 85))
            elif kind == "metrics" and report.metrics:
                heading(section_title)
                for metric in report.metrics:
                    value = metric.formatted or _format_number(metric.value)
                    write_line(6.2, _plain(f"{metric.label}: {value}"), size=10, color=(51, 65, 85))
            elif kind == "charts" and report.charts:
                heading(section_title)
                for chart in report.charts:
                    write_chart(chart)
            elif kind == "table" and report.tables:
                for table in report.tables:
                    heading(table.title or section_title)
                    labels = table.column_labels or [
                        column_label(column) for column in table.columns
                    ]
                    for row in table.rows:
                        cells = []
                        for index, value in enumerate(row):
                            label_text = (
                                labels[index] if index < len(labels)
                                else table.columns[index] if index < len(table.columns)
                                else ""
                            )
                            cells.append(f"{_plain(label_text)}: {_format_number(value)}")
                        write_line(6, " | ".join(cells), size=9, color=(51, 65, 85))
                    if table.truncated:
                        write_line(
                            6,
                            "تنبيه: النتائج مقتطعة؛ الجدول يغطي الصفوف المستلمة فقط.",
                            size=9,
                            color=(180, 83, 9),
                        )
            elif kind == "insights" and report.conclusions:
                heading(section_title)
                for item in report.conclusions:
                    write_line(6.2, _plain(f"• {item}"), size=10, color=(51, 65, 85))
            elif kind == "notes" and report.limitations:
                heading(section_title)
                for item in report.limitations:
                    write_line(6.2, _plain(f"• {item}"), size=10, color=(51, 65, 85))
            elif kind == "sources" and report.sources:
                heading(section_title)
                for source in report.sources:
                    detail = f" — {source.detail}" if source.detail else ""
                    write_line(6.2, _plain(f"{source.name}{detail}"), size=9.5, color=(51, 65, 85))

        pdf.ln(2)
        write_line(
            5.5,
            "حدود التقرير: تقرير آلي من البيانات المصرح بها، لا يثبت السببية "
            "ولا يضيف بيانات خارج المخرجات المتاحة.",
            size=8.5,
            color=(100, 116, 139),
        )
        return bytes(pdf.output())


def render_pdf(state: dict, title: str, document: ReportDocument | None = None) -> bytes:
    """Create a Unicode Arabic PDF from the shared report document."""
    return _render_pdf_document(state, title, document)
