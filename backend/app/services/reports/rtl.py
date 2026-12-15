"""مساعدات RTL وOOXML الأصلية لمستندات Word العربية (دون عكس النص يدوياً).

المرجع التصميمي:
  - ضبط ``w:bidi`` على مستوى الفقرة (Paragraph Properties).
  - ضبط ``w:rtl`` و``w:cs`` على مستوى المقطع (Run Properties) للنصوص العربية،
    مع ضبط ``w:rtl="0"`` للمعرفات اللاتينية والأرقام العشرية والتواريخ ISO وUUID
    حتى لا تنعكس الإشارات أو ترتيب الرموز داخل النص المختلط.
  - ضبط ``w:bidiVisual`` للجداول، و``w:tblHeader`` لتكرار صف العناوين عبر الصفحات،
    و``w:cantSplit`` لمنع انشطار الصفوف القصيرة، وحقول ``PAGE`` و``NUMPAGES`` الديناميكية.
"""

from __future__ import annotations

import re

from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from docx.text.run import Run

DEFAULT_ARABIC_FONT = "Tahoma"

# مقاطع LTR صريحة داخل النص العربي المختلط:
# UUID، تواريخ ISO، سلاسل/معرفات لاتينية متصلة (مع مسافاتها)، أرقام موقعة أو عشرية أو نسب مئوية
_LTR_SEGMENT_RE = re.compile(
    r"("
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)?"
    r"|[A-Za-z][A-Za-z0-9_./:-]*(?:[ ]+[A-Za-z0-9_./:-]+)*"
    r"|[-+]?\d+(?:\.\d+)?%?"
    r")"
)
_HAS_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")


def _set_or_update_xml_flag(parent, tag_name: str, val: str = "1") -> None:
    el = parent.find(qn(tag_name))
    if el is None:
        el = OxmlElement(tag_name)
        parent.append(el)
    el.set(qn("w:val"), val)


def set_paragraph_rtl(
    paragraph: Paragraph,
    *,
    align: WD_ALIGN_PARAGRAPH = WD_ALIGN_PARAGRAPH.RIGHT,
    space_before_pt: float = 0.0,
    space_after_pt: float = 4.0,
    line_spacing: float = 1.3,
    keep_with_next: bool = False,
    keep_together: bool = False,
) -> Paragraph:
    """ضبط اتجاه الفقرة RTL أصلياً عبر ``w:bidi`` ومحاذاة ومسافات متسقة."""
    paragraph.alignment = align
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(space_before_pt)
    fmt.space_after = Pt(space_after_pt)
    fmt.line_spacing = line_spacing
    fmt.keep_with_next = keep_with_next
    fmt.keep_together = keep_together

    ppr = paragraph._p.get_or_add_pPr()
    _set_or_update_xml_flag(ppr, "w:bidi", "1")
    return paragraph


def set_run_style(
    run: Run,
    *,
    font_name: str = DEFAULT_ARABIC_FONT,
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color_hex: str | None = None,
    rtl: bool = True,
) -> Run:
    """ضبط خط Complex Script واتجاه المقطع (`w:rtl`) دون المساس بنص المقطع."""
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    if color_hex:
        run.font.color.rgb = RGBColor.from_string(color_hex)

    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)
    rfonts.set(qn("w:cs"), font_name)

    _set_or_update_xml_flag(rpr, "w:rtl", "1" if rtl else "0")
    return run


def add_mixed_rtl_runs(
    paragraph: Paragraph,
    text: str,
    *,
    font_name: str = DEFAULT_ARABIC_FONT,
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color_hex: str | None = None,
) -> list[Run]:
    """إضافة نص عربي/لاتيني مختلط مع ضبط اتجاه كل مقطع بدقة ودون عكس الحروف."""
    if text == "":
        run = paragraph.add_run("")
        set_run_style(
            run,
            font_name=font_name,
            size_pt=size_pt,
            bold=bold,
            italic=italic,
            color_hex=color_hex,
            rtl=True,
        )
        return [run]

    parts = _LTR_SEGMENT_RE.split(text)
    runs: list[Run] = []
    for part in parts:
        if not part:
            continue
        is_ltr = bool(_LTR_SEGMENT_RE.fullmatch(part)) and not _HAS_ARABIC_RE.search(part)
        run = paragraph.add_run(part)
        set_run_style(
            run,
            font_name=font_name,
            size_pt=size_pt,
            bold=bold,
            italic=italic,
            color_hex=color_hex,
            rtl=not is_ltr,
        )
        runs.append(run)
    return runs


def set_cell_shading(cell: _Cell, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:shd"))
    if existing is not None:
        tc_pr.remove(existing)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def set_cell_margins(
    cell: _Cell,
    *,
    top_dxa: int = 90,
    bottom_dxa: int = 90,
    left_dxa: int = 120,
    right_dxa: int = 120,
) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    existing = tc_pr.find(qn("w:tcMar"))
    if existing is not None:
        tc_pr.remove(existing)
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (
        ("top", top_dxa),
        ("bottom", bottom_dxa),
        ("left", left_dxa),
        ("right", right_dxa),
    ):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        tc_mar.append(el)
    tc_pr.append(tc_mar)


def set_table_borders(
    table: Table,
    *,
    border_hex: str = "CBD5E1",
    size_eighths: int = 4,
    inside_only: bool = False,
) -> None:
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    borders = OxmlElement("w:tblBorders")
    sides = ("top", "left", "bottom", "right", "insideH", "insideV")
    for side in sides:
        el = OxmlElement(f"w:{side}")
        if inside_only and side in ("top", "left", "bottom", "right"):
            el.set(qn("w:val"), "none")
        else:
            el.set(qn("w:val"), "single")
            el.set(qn("w:sz"), str(size_eighths))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), border_hex)
        borders.append(el)
    tbl_pr.append(borders)


def clear_table_borders(table: Table) -> None:
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    borders = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "none")
        borders.append(el)
    tbl_pr.append(borders)


def set_table_full_width(table: Table) -> None:
    tbl_pr = table._tbl.tblPr
    existing = tbl_pr.find(qn("w:tblW"))
    if existing is not None:
        tbl_pr.remove(existing)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), "5000")
    tbl_w.set(qn("w:type"), "pct")
    tbl_pr.append(tbl_w)


def set_paragraph_border_bottom(
    paragraph: Paragraph,
    *,
    color_hex: str = "007681",
    size_eighths: int = 12,
) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    existing = ppr.find(qn("w:pBdr"))
    if existing is not None:
        ppr.remove(existing)
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size_eighths))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color_hex)
    pbdr.append(bottom)
    ppr.append(pbdr)


def set_table_rtl(
    table: Table,
    *,
    header_rows: int = 1,
    border_hex: str = "CBD5E1",
    header_bg_hex: str = "0A2342",
    header_text_hex: str = "FFFFFF",
    stripe_bg_hex: str = "F8FAFC",
    cell_text_hex: str = "0F172A",
    font_name: str = DEFAULT_ARABIC_FONT,
    header_size_pt: float = 9.5,
    body_size_pt: float = 9.0,
) -> None:
    """تهيئة جدول رسمي عربي RTL: ترتيب أعمدة يميني، رأس متكرر، ومنع انشطار الصفوف."""
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_full_width(table)
    _set_or_update_xml_flag(table._tbl.tblPr, "w:bidiVisual", "1")
    set_table_borders(table, border_hex=border_hex, size_eighths=4)

    for row_idx, row in enumerate(table.rows):
        is_header = row_idx < header_rows
        tr_pr = row._tr.get_or_add_trPr()
        if is_header and tr_pr.find(qn("w:tblHeader")) is None:
            tr_pr.append(OxmlElement("w:tblHeader"))

        # نمنع انشطار الصف عبر الصفحات ما عدا الصفوف الطويلة جداً لتفادي الصفحات الفارغة
        total_row_chars = sum(len(c.text) for c in row.cells)
        if (is_header or total_row_chars <= 500) and tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(OxmlElement("w:cantSplit"))

        for cell in row.cells:
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top_dxa=85, bottom_dxa=85, left_dxa=110, right_dxa=110)
            if is_header:
                set_cell_shading(cell, header_bg_hex)
            elif (row_idx - header_rows) % 2 == 1:
                set_cell_shading(cell, stripe_bg_hex)

            for paragraph in cell.paragraphs:
                text = paragraph.text
                paragraph.clear()
                set_paragraph_rtl(
                    paragraph,
                    align=WD_ALIGN_PARAGRAPH.RIGHT,
                    space_before_pt=0.0,
                    space_after_pt=0.0,
                    line_spacing=1.18,
                )
                add_mixed_rtl_runs(
                    paragraph,
                    text,
                    font_name=font_name,
                    size_pt=header_size_pt if is_header else body_size_pt,
                    bold=is_header,
                    color_hex=header_text_hex if is_header else cell_text_hex,
                )


def _append_field(
    paragraph: Paragraph,
    field_name: str,
    *,
    font_name: str,
    size_pt: float,
    color_hex: str,
) -> None:
    """إضافة حقل Word ديناميكي قياسي (PAGE / NUMPAGES) متوافق مع Word وLibreOffice."""
    begin_run = paragraph.add_run()
    set_run_style(begin_run, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=False)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    begin_run._r.append(fld_begin)

    instr_run = paragraph.add_run()
    set_run_style(instr_run, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=False)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    instr_run._r.append(instr)

    sep_run = paragraph.add_run()
    set_run_style(sep_run, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=False)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    sep_run._r.append(fld_sep)

    val_run = paragraph.add_run("1")
    set_run_style(val_run, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=False)

    end_run = paragraph.add_run()
    set_run_style(end_run, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=False)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    end_run._r.append(fld_end)


def add_page_number_fields(
    paragraph: Paragraph,
    *,
    font_name: str = DEFAULT_ARABIC_FONT,
    size_pt: float = 8.5,
    color_hex: str = "475569",
) -> None:
    """إدراج ترقيم صفحات ديناميكي بصيغة «صفحة [PAGE] من [NUMPAGES]»."""
    r1 = paragraph.add_run("صفحة ")
    set_run_style(r1, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=True)
    _append_field(paragraph, "PAGE", font_name=font_name, size_pt=size_pt, color_hex=color_hex)

    r2 = paragraph.add_run(" من ")
    set_run_style(r2, font_name=font_name, size_pt=size_pt, color_hex=color_hex, rtl=True)
    _append_field(paragraph, "NUMPAGES", font_name=font_name, size_pt=size_pt, color_hex=color_hex)
