"""محوّلات التصدير المؤسسي للتقارير المصادقة (PDF وExcel وHTML للطباعة).

تعتمد هذه المحوّلات حصراً على مستند Word الموثوق والمُتحقَّق منه (stored.content)
لضمان تطابق كل رقم وخلية ومرجع بنسبة 100% دون إعادة استعلام أو استدعاء LLM.
"""

from __future__ import annotations

import html
import os
import re
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph
from fpdf import FPDF
from fpdf.fonts import FontFace
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

PDF_MIME_TYPE = "application/pdf"
XLSX_MIME_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
HTML_PRINT_MIME_TYPE = "text/html; charset=utf-8"

_NUMERIC_RE = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")

# ألوان هوية بيان المؤسسية
_TEAL_FILL = PatternFill(start_color="007681", end_color="007681", fill_type="solid")
_NAVY_FILL = PatternFill(start_color="0A2342", end_color="0A2342", fill_type="solid")
_SUBHEADER_FILL = PatternFill(start_color="EFFBFC", end_color="EFFBFC", fill_type="solid")
_META_KEY_FILL = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
_TOTAL_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_NOTICE_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
_ZEBRA_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
_WHITE_FILL = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

_THIN_SIDE = Side(style="thin", color="CBD5E1")
_TEAL_SIDE = Side(style="medium", color="007681")
_GOLD_SIDE = Side(style="thin", color="B5811A")
_CELL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_THIN_SIDE, bottom=_THIN_SIDE)
_TOTAL_BORDER = Border(left=_THIN_SIDE, right=_THIN_SIDE, top=_TEAL_SIDE, bottom=_TEAL_SIDE)
_NOTICE_BORDER = Border(left=_GOLD_SIDE, right=_GOLD_SIDE, top=_GOLD_SIDE, bottom=_GOLD_SIDE)

_HEADER_FONT = Font(name="Arial", size=11, bold=True, color="FFFFFF")
_TITLE_FONT = Font(name="Arial", size=13, bold=True, color="FFFFFF")
_SUBTITLE_FONT = Font(name="Arial", size=10, bold=True, color="007681")
_BODY_FONT = Font(name="Arial", size=11, color="0F172A")
_BOLD_BODY_FONT = Font(name="Arial", size=11, bold=True, color="0A2342")
_NOTICE_FONT = Font(name="Arial", size=10, bold=True, color="92400E")


def _parse_excel_value(raw_text: str) -> str | int | float:
    """تحويل النصوص الرقمية الصرفة إلى أرقام Excel مع حفظ النصوص والمعرّفات كما هي."""
    cleaned = raw_text.strip()
    if not cleaned:
        return ""
    normalized = cleaned.replace(",", "")
    if _NUMERIC_RE.match(normalized):
        if "." in normalized:
            try:
                return float(normalized)
            except ValueError:
                return cleaned
        try:
            return int(normalized)
        except ValueError:
            return cleaned
    return cleaned


def _configure_a4_print(ws, *, landscape: bool = False, title_rows: str | None = None) -> None:
    """إعداد ورقة Excel للطباعة المؤسسية بمقاس A4 واحتواء الأعمدة في صفحة واحدة."""
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if landscape else ws.ORIENTATION_PORTRAIT
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    if title_rows:
        ws.print_title_rows = title_rows


def _autofit_sheet(ws) -> None:
    """ضبط عرض الأعمدة بصورة مريحة للقراءة العربية."""
    for col_idx in range(1, ws.max_column + 1):
        max_len = 14
        for row_idx in range(1, ws.max_row + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            # تجاهل الصفوف المدمجة في الترويسة عند قياس عرض العمود الفردي
            if any(
                rng.min_row <= row_idx <= rng.max_row
                and rng.min_col <= col_idx <= rng.max_col
                and rng.max_col > rng.min_col
                for rng in ws.merged_cells.ranges
            ):
                continue
            val = cell.value
            if val is None or (isinstance(val, str) and val.startswith("=")):
                continue
            text = str(val)
            longest_line = max((len(line) for line in text.splitlines()), default=0)
            if longest_line > max_len:
                max_len = longest_line
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = min(max_len + 6, 50)


def _is_notice_table(table: Table) -> bool:
    """التعرف على صندوق تنبيه النموذج التجريبي (خلية واحدة في الجدول الأول)."""
    if len(table.rows) != 1 or len(table.rows[0].cells) != 1:
        return False
    text = table.rows[0].cells[0].text.strip()
    return "نموذج تجريبي" in text or "تنبيه" in text


def _is_metadata_table(table: Table) -> bool:
    """التعرف على جدول البيانات الوصفية (الرقم المرجعي / التاريخ / الموضوع)."""
    if not table.rows or len(table.rows[0].cells) not in (2, 4):
        return False
    joined = " ".join(c.text.strip() for r in table.rows for c in r.cells)
    return "الرقم المرجعي" in joined or "تاريخ ووقت الإصدار" in joined


def export_docx_to_xlsx(
    docx_bytes: bytes, *, title: str, report_id: str = ""
) -> bytes:
    """تحويل مستند Word الموثوق إلى مصنف Excel (.xlsx) بقالب مؤسسي متكامل وRTL."""
    doc = Document(BytesIO(docx_bytes))
    wb = Workbook()
    ref_code = report_id[:8].upper() if report_id else "OFFICIAL"

    summary_ws = wb.active
    summary_ws.title = "ملخص التقرير"
    summary_ws.views.sheetView[0].rightToLeft = True
    _configure_a4_print(summary_ws, landscape=False)

    summary_ws.merge_cells("A1:D1")
    banner = summary_ws["A1"]
    banner.value = title or "تقرير بيان الرسمي"
    banner.font = _TITLE_FONT
    banner.fill = _NAVY_FILL
    banner.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    summary_ws.row_dimensions[1].height = 30

    summary_ws.merge_cells("A2:D2")
    sub = summary_ws["A2"]
    sub.value = f"منصة بيان — التقرير التحليلي الرسمي | المرجع: {ref_code}"
    sub.font = _SUBTITLE_FONT
    sub.fill = _SUBHEADER_FILL
    sub.alignment = Alignment(horizontal="right", vertical="center")
    summary_ws.row_dimensions[2].height = 22

    row_cursor = 4
    data_table_idx = 0

    for block in _iter_body_blocks(doc):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style_name = (block.style.name if block.style else "") or ""
            is_heading = "Heading" in style_name or "Title" in style_name
            summary_ws.merge_cells(
                start_row=row_cursor, start_column=1, end_row=row_cursor, end_column=4
            )
            cell = summary_ws.cell(row=row_cursor, column=1, value=text)
            if is_heading:
                cell.font = _BOLD_BODY_FONT
                cell.fill = _SUBHEADER_FILL
                for c in range(1, 5):
                    summary_ws.cell(row=row_cursor, column=c).border = _CELL_BORDER
                summary_ws.row_dimensions[row_cursor].height = 24
            else:
                cell.font = _BODY_FONT
                summary_ws.row_dimensions[row_cursor].height = 22 if len(text) < 90 else 36
            cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
            row_cursor += 1
        elif isinstance(block, Table):
            if _is_notice_table(block):
                notice_text = block.rows[0].cells[0].text.strip()
                summary_ws.merge_cells(
                    start_row=row_cursor, start_column=1, end_row=row_cursor, end_column=4
                )
                ncell = summary_ws.cell(row=row_cursor, column=1, value=notice_text)
                ncell.font = _NOTICE_FONT
                ncell.fill = _NOTICE_FILL
                ncell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
                for c in range(1, 5):
                    summary_ws.cell(row=row_cursor, column=c).border = _NOTICE_BORDER
                summary_ws.row_dimensions[row_cursor].height = 26
                row_cursor += 2
                continue

            if _is_metadata_table(block):
                for mrow in block.rows:
                    for c_idx, mcell in enumerate(mrow.cells[:4], start=1):
                        xc = summary_ws.cell(
                            row=row_cursor, column=c_idx, value=mcell.text.strip()
                        )
                        xc.border = _CELL_BORDER
                        xc.alignment = Alignment(
                            horizontal="right", vertical="center", wrap_text=True
                        )
                        if ":" in mcell.text:
                            xc.font = _BOLD_BODY_FONT
                            xc.fill = _META_KEY_FILL
                        else:
                            xc.font = _BODY_FONT
                            xc.fill = _WHITE_FILL
                    summary_ws.row_dimensions[row_cursor].height = 22
                    row_cursor += 1
                row_cursor += 1
                continue

            data_table_idx += 1
            sheet_title = f"الجدول {data_table_idx}"[:31]
            ws = wb.create_sheet(title=sheet_title)
            ws.views.sheetView[0].rightToLeft = True
            col_count = max((len(r.cells) for r in block.rows), default=1)
            span = max(col_count, 2)
            _configure_a4_print(ws, landscape=col_count >= 5, title_rows="4:4")

            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
            tcell = ws.cell(row=1, column=1, value=title or "تقرير بيان الرسمي")
            tcell.font = _TITLE_FONT
            tcell.fill = _NAVY_FILL
            tcell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
            ws.row_dimensions[1].height = 28

            ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span)
            scell = ws.cell(
                row=2,
                column=1,
                value=f"{sheet_title} | المرجع: {ref_code}",
            )
            scell.font = _SUBTITLE_FONT
            scell.fill = _SUBHEADER_FILL
            scell.alignment = Alignment(horizontal="right", vertical="center")
            ws.row_dimensions[2].height = 20

            ws.freeze_panes = "A5"
            numeric_cols: dict[int, bool] = {}

            for r_offset, row in enumerate(block.rows):
                excel_row = 4 + r_offset
                is_header = r_offset == 0
                for c_idx, cell in enumerate(row.cells, start=1):
                    raw_val = cell.text.strip()
                    value = raw_val if is_header else _parse_excel_value(raw_val)
                    xl_cell = ws.cell(row=excel_row, column=c_idx, value=value)
                    xl_cell.border = _CELL_BORDER
                    if is_header:
                        xl_cell.font = _HEADER_FONT
                        xl_cell.fill = _TEAL_FILL
                        xl_cell.alignment = Alignment(
                            horizontal="center", vertical="center", wrap_text=True
                        )
                    else:
                        xl_cell.font = _BODY_FONT
                        xl_cell.fill = _ZEBRA_FILL if r_offset % 2 == 0 else _WHITE_FILL
                        if isinstance(value, int):
                            xl_cell.number_format = "#,##0"
                            xl_cell.alignment = Alignment(horizontal="center", vertical="center")
                            numeric_cols.setdefault(c_idx, True)
                        elif isinstance(value, float):
                            xl_cell.number_format = "#,##0.00"
                            xl_cell.alignment = Alignment(horizontal="center", vertical="center")
                            numeric_cols.setdefault(c_idx, True)
                        else:
                            xl_cell.alignment = Alignment(
                                horizontal="right", vertical="center", wrap_text=True
                            )
                            numeric_cols[c_idx] = False
                ws.row_dimensions[excel_row].height = 26 if is_header else 21

            data_row_count = len(block.rows) - 1
            if data_row_count >= 2 and any(numeric_cols.values()):
                total_row = 4 + len(block.rows)
                first_data = 5
                last_data = total_row - 1
                for c_idx in range(1, col_count + 1):
                    t_cell = ws.cell(row=total_row, column=c_idx)
                    t_cell.border = _TOTAL_BORDER
                    t_cell.fill = _TOTAL_FILL
                    t_cell.font = _BOLD_BODY_FONT
                    if c_idx == 1 and not numeric_cols.get(1, False):
                        t_cell.value = "الإجمالي"
                        t_cell.alignment = Alignment(horizontal="right", vertical="center")
                    elif numeric_cols.get(c_idx, False):
                        col_ltr = get_column_letter(c_idx)
                        t_cell.value = f"=SUM({col_ltr}{first_data}:{col_ltr}{last_data})"
                        t_cell.number_format = "#,##0.##"
                        t_cell.alignment = Alignment(horizontal="center", vertical="center")
                ws.row_dimensions[total_row].height = 24

            _autofit_sheet(ws)

    _autofit_sheet(summary_ws)
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _iter_body_blocks(doc: Document):
    """استخراج الفقرات والجداول بترتيبها الحقيقي داخل جسم المستند."""
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, doc)
        elif child.tag == qn("w:tbl"):
            yield Table(child, doc)


def export_docx_to_printable_html(
    docx_bytes: bytes, *, title: str, report_id: str
) -> bytes:
    """توليد صفحة HTML عربية رسمية بمقاس A4 وRTL جاهزة للطباعة."""
    doc = Document(BytesIO(docx_bytes))

    header_lines: list[str] = []
    if doc.sections:
        for hp in doc.sections[0].header.paragraphs:
            t = hp.text.strip()
            if t:
                header_lines.append(t)

    footer_lines: list[str] = []
    if doc.sections:
        for fp in doc.sections[0].footer.paragraphs:
            t = fp.text.strip()
            if t:
                footer_lines.append(t)

    blocks_html: list[str] = []
    for block in _iter_body_blocks(doc):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style_name = (block.style.name if block.style else "") or ""
            escaped = html.escape(text, quote=True)
            if "Title" in style_name or "Heading 1" in style_name:
                blocks_html.append(f"<h1>{escaped}</h1>")
            elif "Heading 2" in style_name:
                blocks_html.append(f"<h2>{escaped}</h2>")
            elif "Heading 3" in style_name:
                blocks_html.append(f"<h3>{escaped}</h3>")
            else:
                blocks_html.append(f"<p>{escaped}</p>")
        elif isinstance(block, Table):
            rows = block.rows
            if not rows:
                continue
            parts = ["<table>"]
            header_cells = [
                f"<th>{html.escape(c.text.strip(), quote=True)}</th>" for c in rows[0].cells
            ]
            parts.append(f"<thead><tr>{''.join(header_cells)}</tr></thead>")
            if len(rows) > 1:
                parts.append("<tbody>")
                for row in rows[1:]:
                    cells = [
                        f"<td>{html.escape(c.text.strip(), quote=True)}</td>" for c in row.cells
                    ]
                    parts.append(f"<tr>{''.join(cells)}</tr>")
                parts.append("</tbody>")
            parts.append("</table>")
            blocks_html.append("".join(parts))

    safe_title = html.escape(title or "تقرير بيان الرسمي", quote=True)
    safe_ref = html.escape(report_id[:8].upper(), quote=True)
    header_html = (
        " | ".join(html.escape(line, quote=True) for line in header_lines)
        or "بيان — تقرير رسمي"
    )
    footer_html = (
        " | ".join(html.escape(line, quote=True) for line in footer_lines)
        or f"المرجع: {safe_ref}"
    )

    document_html = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
  @page {{ size: A4; margin: 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Cairo", "Segoe UI", "Tahoma", "Arial", sans-serif;
    color: #0f172a; background: #ffffff; margin: 0; padding: 0;
    line-height: 1.75; font-size: 13px; direction: rtl;
  }}
  .doc-shell {{ max-width: 794px; margin: 0 auto; padding: 18px 22px; }}
  .doc-banner {{
    border-bottom: 3px solid #007681; padding-bottom: 10px; margin-bottom: 18px;
    display: flex; justify-content: space-between; align-items: center; gap: 12px;
  }}
  .doc-banner-brand {{ color: #0a2342; font-weight: 700; font-size: 14px; }}
  .doc-banner-ref {{ color: #b5811a; font-weight: 700; font-size: 12px; direction: ltr; }}
  h1 {{ color: #0a2342; font-size: 20px; margin: 12px 0 8px; }}
  h2 {{
    color: #007681; font-size: 15px; border-right: 3px solid #007681;
    padding-right: 8px; margin: 18px 0 8px;
  }}
  h3 {{ color: #123255; font-size: 13.5px; margin: 12px 0 6px; }}
  p {{ margin: 6px 0; }}
  table {{ width: 100%; border-collapse: collapse; margin: 12px 0 18px; font-size: 12px; }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; }}
  th {{
    background: #007681; color: #ffffff; font-weight: 700;
    padding: 8px 10px; border: 1px solid #005f68; text-align: right;
  }}
  td {{ padding: 7px 10px; border: 1px solid #cbd5e1; text-align: right; vertical-align: top; }}
  tbody tr:nth-child(even) td {{ background: #f8fafc; }}
  .doc-footer {{
    margin-top: 24px; padding-top: 10px; border-top: 1px solid #cbd5e1;
    font-size: 11px; color: #475569; text-align: center;
  }}
</style>
</head>
<body>
  <div class="doc-shell">
    <header class="doc-banner">
      <div class="doc-banner-brand">{header_html}</div>
      <div class="doc-banner-ref">REF: {safe_ref}</div>
    </header>
    <main>{''.join(blocks_html)}</main>
    <footer class="doc-footer">{footer_html}</footer>
  </div>
</body>
</html>
"""
    return document_html.encode("utf-8")


_FONT_CANDIDATES: tuple[tuple[str, str], ...] = (
    (
        # خط عربي مؤسسي مرفق داخل الحزمة (IBM Plex Sans Arabic — OFL) — أولوية أولى
        str(Path(__file__).resolve().parent / "fonts" / "IBMPlexSansArabic-Regular.ttf"),
        str(Path(__file__).resolve().parent / "fonts" / "IBMPlexSansArabic-Regular.ttf"),
    ),
    ("C:/Windows/Fonts/tahoma.ttf", "C:/Windows/Fonts/tahomabd.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    (
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Bold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
)


def _resolve_arabic_fonts() -> tuple[str, str]:
    """تحديد مسار خط عربي متاح في النظام لـ fpdf2/uharfbuzz."""
    env_regular = os.getenv("BAYAN_PDF_FONT_REGULAR", "").strip()
    env_bold = os.getenv("BAYAN_PDF_FONT_BOLD", "").strip()
    if env_regular and Path(env_regular).is_file():
        return env_regular, env_bold if (env_bold and Path(env_bold).is_file()) else env_regular

    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).is_file():
            return regular, bold if Path(bold).is_file() else regular
    raise RuntimeError("لا يتوفر خط عربي TTF مدعوم على الخادم لتوليد ملف PDF.")


def _extract_section_texts(container) -> list[str]:
    lines: list[str] = []
    for para in container.paragraphs:
        txt = para.text.strip()
        if txt and txt not in lines:
            lines.append(txt)
    for tbl in container.tables:
        for row in tbl.rows:
            for cell in row.cells:
                txt = " ".join(p.text.strip() for p in cell.paragraphs if p.text.strip()).strip()
                if txt and txt not in lines:
                    lines.append(txt)
    return lines


def _extract_header_logo(doc: Document) -> bytes | None:
    if not doc.sections:
        return None
    try:
        header_part = doc.sections[0].header.part
        for rel in header_part.rels.values():
            if "image" in str(rel.reltype):
                return bytes(rel.target_part.blob)
    except Exception:  # noqa: BLE001
        return None
    return None


class _OfficialBayanPDF(FPDF):
    """مستند PDF رسمي بمقاس A4 وترويسة وتذييل بيان العربي."""

    def __init__(
        self,
        *,
        header_label: str,
        ref_code: str,
        footer_label: str,
        logo_bytes: bytes | None = None,
    ) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self._header_label = header_label
        self._ref_code = ref_code
        self._footer_label = footer_label
        self._logo_bytes = logo_bytes

    def header(self) -> None:
        self.set_y(9)
        self.set_font("BayanAr", "B", 9.5)
        self.set_text_color(181, 129, 26)
        self.cell(50, 7, f"REF: {self._ref_code}", align="L")
        self.set_text_color(10, 35, 66)
        if self._logo_bytes:
            self.cell(117, 7, self._header_label, align="R", new_x="LMARGIN", new_y="NEXT")
            try:
                self.image(BytesIO(self._logo_bytes), x=184, y=7, h=9)
            except Exception:  # noqa: BLE001
                pass
        else:
            self.cell(0, 7, self._header_label, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(0, 118, 129)
        self.set_line_width(0.8)
        self.line(15, self.get_y() + 1.5, 195, self.get_y() + 1.5)
        self.set_draw_color(181, 129, 26)
        self.set_line_width(0.3)
        self.line(15, self.get_y() + 2.7, 195, self.get_y() + 2.7)
        self.ln(6)

    def footer(self) -> None:
        self.set_y(-15)
        self.set_draw_color(203, 213, 225)
        self.set_line_width(0.3)
        self.line(15, self.get_y(), 195, self.get_y())
        self.set_font("BayanAr", "", 8.5)
        self.set_text_color(71, 85, 105)
        self.cell(55, 8, f"صفحة {self.page_no()} من {{nb}}", align="L")
        self.cell(0, 8, self._footer_label, align="R")


def export_docx_to_pdf(docx_bytes: bytes, *, title: str, report_id: str) -> bytes:
    """تحويل مستند Word الموثوق إلى ملف PDF عربي رسمي بمستوى قالب Word المؤسسي."""
    doc = Document(BytesIO(docx_bytes))
    regular_font, bold_font = _resolve_arabic_fonts()

    header_lines = _extract_section_texts(doc.sections[0].header) if doc.sections else []
    footer_lines = _extract_section_texts(doc.sections[0].footer) if doc.sections else []
    logo_bytes = _extract_header_logo(doc)

    ref_code = report_id[:8].upper()
    header_label = " | ".join(header_lines) or "بيان — التقرير المؤسسي الرسمي"
    footer_label = " | ".join(footer_lines) or f"المرجع: {ref_code}"

    pdf = _OfficialBayanPDF(
        header_label=header_label[:80],
        ref_code=ref_code,
        footer_label=footer_label[:85],
        logo_bytes=logo_bytes,
    )
    pdf.add_font("BayanAr", "", regular_font)
    pdf.add_font("BayanAr", "B", bold_font)
    pdf.set_text_shaping(True, direction="rtl")
    pdf.alias_nb_pages()
    pdf.set_margins(15, 25, 15)
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    head_style = FontFace(
        family="BayanAr",
        emphasis="BOLD",
        size_pt=9.5,
        color=(255, 255, 255),
        fill_color=(0, 118, 129),
    )

    for block in _iter_body_blocks(doc):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style_name = (block.style.name if block.style else "") or ""
            if "Title" in style_name or "Heading 1" in style_name:
                pdf.ln(2)
                pdf.set_fill_color(10, 35, 66)
                pdf.set_text_color(255, 255, 255)
                pdf.set_font("BayanAr", "B", 14)
                pdf.multi_cell(
                    0, 10, f"  {text}  ", align="R", fill=True, new_x="LMARGIN", new_y="NEXT"
                )
                pdf.ln(3)
            elif "Heading 2" in style_name:
                pdf.ln(3.5)
                y_start = pdf.get_y()
                pdf.set_fill_color(239, 251, 252)
                pdf.set_text_color(10, 35, 66)
                pdf.set_font("BayanAr", "B", 11.5)
                pdf.multi_cell(
                    0, 8, f"  {text}  ", align="R", fill=True, new_x="LMARGIN", new_y="NEXT"
                )
                y_end = pdf.get_y()
                pdf.set_fill_color(0, 118, 129)
                pdf.rect(193.5, y_start, 1.5, max(y_end - y_start, 8), style="F")
                pdf.ln(2)
            elif "Heading 3" in style_name:
                pdf.ln(2)
                pdf.set_font("BayanAr", "B", 10.5)
                pdf.set_text_color(0, 118, 129)
                pdf.multi_cell(0, 6.5, text, align="R", new_x="LMARGIN", new_y="NEXT")
            else:
                pdf.set_font("BayanAr", "", 10)
                pdf.set_text_color(15, 23, 42)
                pdf.multi_cell(0, 6.5, text, align="R", new_x="LMARGIN", new_y="NEXT")
                pdf.ln(0.8)
        elif isinstance(block, Table):
            rows = block.rows
            if not rows:
                continue

            if _is_notice_table(block):
                notice_text = rows[0].cells[0].text.strip()
                pdf.ln(1)
                pdf.set_fill_color(254, 243, 199)
                pdf.set_draw_color(181, 129, 26)
                pdf.set_line_width(0.4)
                pdf.set_text_color(146, 64, 14)
                pdf.set_font("BayanAr", "B", 9)
                pdf.multi_cell(
                    0,
                    6.5,
                    notice_text,
                    border=1,
                    align="R",
                    fill=True,
                    new_x="LMARGIN",
                    new_y="NEXT",
                )
                pdf.ln(3)
                continue

            if _is_metadata_table(block):
                pdf.ln(1)
                pdf.set_draw_color(203, 213, 225)
                pdf.set_line_width(0.25)
                pdf.set_font("BayanAr", "", 9.2)
                pdf.set_text_color(15, 23, 42)
                with pdf.table(
                    borders_layout="ALL",
                    cell_fill_color=(248, 250, 252),
                    cell_fill_mode="ROWS",
                    line_height=6.2,
                    padding=2.5,
                    text_align="RIGHT",
                ) as tbl:
                    for row in rows:
                        tbl_row = tbl.row()
                        for cell in reversed(row.cells):
                            tbl_row.cell(cell.text.strip() or "—")
                pdf.ln(3)
                continue

            pdf.ln(2)
            pdf.set_draw_color(203, 213, 225)
            pdf.set_line_width(0.25)
            pdf.set_font("BayanAr", "", 9.2)
            pdf.set_text_color(15, 23, 42)
            with pdf.table(
                borders_layout="ALL",
                cell_fill_color=(248, 250, 252),
                cell_fill_mode="ROWS",
                headings_style=head_style,
                line_height=6.5,
                padding=2.6,
                text_align="RIGHT",
                repeat_headings=1,
            ) as tbl:
                for row in rows:
                    tbl_row = tbl.row()
                    for cell in reversed(row.cells):
                        tbl_row.cell(cell.text.strip() or "—")
            pdf.ln(3.5)

    return bytes(pdf.output())
