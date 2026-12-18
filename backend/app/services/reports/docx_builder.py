"""محرك بناء مستندات Word العربية الرسمية (.docx) من سياق التقارير المصادق.

المبادئ الحاكمة:
  - دالة نقية حتمية ``build_official_docx(context, branding, report_id, issued_at) -> bytes``:
    لا تستدعي نموذجاً لغوياً ولا قاعدة بيانات ولا تحسب مؤشرات جديدة ولا تعدل ``ReportContext``.
  - إخراج OOXML أصلي صالح للتحرير والطباعة (مقاس A4، ترويسة وتذييل، RTL أصلي).
  - الحفاظ الكامل على دقة القيم، الأصفار، النصوص الفارغة، القيم الشاذة، والمراجع.
  - عدم تسريب الحقول الداخلية (مثل ``tenant_id`` أو ``allowed_views``) إلى نص المستند.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm

from app.services.reports.branding import ReportBranding
from app.services.reports.context_builder import ReportContext
from app.services.reports.formatting import format_server_timestamp, sanitize_text
from app.services.reports.rtl import (
    DEFAULT_ARABIC_FONT,
    add_mixed_rtl_runs,
    add_page_number_fields,
    clear_table_borders,
    set_cell_margins,
    set_cell_shading,
    set_paragraph_border_bottom,
    set_paragraph_rtl,
    set_run_style,
    set_table_borders,
    set_table_full_width,
    set_table_rtl,
)


def _add_callout(
    doc: Document,
    *,
    title: str,
    body: str,
    fill_hex: str,
    accent_hex: str,
    text_hex: str,
) -> None:
    """إضافة صندوق تنبيه أو إفصاح إداري أنيق بحد جانبي ملون."""
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_full_width(table)
    tbl_pr = table._tbl.tblPr
    bidi = OxmlElement("w:bidiVisual")
    bidi.set(qn("w:val"), "1")
    tbl_pr.append(bidi)
    clear_table_borders(table)

    cell = table.cell(0, 0)
    set_cell_shading(cell, fill_hex)
    set_cell_margins(cell, top_dxa=100, bottom_dxa=100, left_dxa=140, right_dxa=140)

    # حد يميني بارز في المستند العربي + إطار خفيف لبقية الجهات
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = OxmlElement("w:tcBorders")
    for side, sz, color in (
        ("right", "18", accent_hex),
        ("top", "4", "E2E8F0"),
        ("left", "4", "E2E8F0"),
        ("bottom", "4", "E2E8F0"),
    ):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), sz)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        tc_borders.append(el)
    tc_pr.append(tc_borders)

    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))

    p = cell.paragraphs[0]
    set_paragraph_rtl(p, space_before_pt=0, space_after_pt=2, line_spacing=1.28)
    if title:
        add_mixed_rtl_runs(p, f"{title}: ", size_pt=9.5, bold=True, color_hex=accent_hex)
    add_mixed_rtl_runs(p, body, size_pt=9.5, color_hex=text_hex)

    spacer = doc.add_paragraph()
    set_paragraph_rtl(spacer, space_before_pt=0, space_after_pt=4, line_spacing=1.0)


def _add_section_heading(doc: Document, number: str, title: str, branding: ReportBranding) -> None:
    p = doc.add_paragraph()
    set_paragraph_rtl(
        p,
        space_before_pt=10,
        space_after_pt=6,
        line_spacing=1.25,
        keep_with_next=True,
    )
    set_paragraph_border_bottom(p, color_hex=branding.accent_teal_hex, size_eighths=8)
    r_num = p.add_run(f"{number}  ")
    set_run_style(
        r_num,
        font_name=DEFAULT_ARABIC_FONT,
        size_pt=11.5,
        bold=True,
        color_hex=branding.accent_teal_hex,
        rtl=False,
    )
    add_mixed_rtl_runs(
        p,
        title,
        size_pt=12.0,
        bold=True,
        color_hex=branding.primary_navy_hex,
    )


def _configure_header(
    doc: Document,
    context: ReportContext,
    branding: ReportBranding,
    report_id: str,
    issued_str: str,
) -> None:
    section = doc.sections[0]
    section.different_first_page_header_footer = False
    header = section.header
    header.is_linked_to_previous = False

    # إزالة الفقرة الافتراضية الفارغة إن لزم والاكتفاء بجدول الترويسة المنظم
    tbl = header.add_table(rows=1, cols=2, width=Mm(174))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_full_width(tbl)
    bidi = OxmlElement("w:bidiVisual")
    bidi.set(qn("w:val"), "1")
    tbl._tbl.tblPr.append(bidi)
    clear_table_borders(tbl)

    # حد سفلي أنيق للترويسة
    tbl_borders = tbl._tbl.tblPr.find(qn("w:tblBorders"))
    bottom = tbl_borders.find(qn("w:bottom"))
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "12")
    bottom.set(qn("w:color"), branding.accent_teal_hex)

    # الخلية اليمنى (العمود 0 في bidiVisual): اسم الجهة + الوصف + الرقم المرجعي
    info_cell = tbl.cell(0, 0)
    info_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(info_cell, top_dxa=40, bottom_dxa=80, left_dxa=60, right_dxa=0)

    p1 = info_cell.paragraphs[0]
    set_paragraph_rtl(p1, space_before_pt=0, space_after_pt=1, line_spacing=1.15)
    add_mixed_rtl_runs(
        p1,
        branding.institution_name,
        size_pt=11.0,
        bold=True,
        color_hex=branding.primary_navy_hex,
    )

    p2 = info_cell.add_paragraph()
    set_paragraph_rtl(p2, space_before_pt=0, space_after_pt=1, line_spacing=1.15)
    add_mixed_rtl_runs(
        p2,
        branding.report_subtitle,
        size_pt=8.5,
        color_hex=branding.accent_teal_hex,
    )

    p3 = info_cell.add_paragraph()
    set_paragraph_rtl(p3, space_before_pt=0, space_after_pt=0, line_spacing=1.15)
    add_mixed_rtl_runs(
        p3,
        f"المرجع: {report_id}  |  الإصدار: {issued_str}",
        size_pt=8.0,
        color_hex=branding.text_muted_hex,
    )

    # الخلية اليسرى (العمود 1 في bidiVisual): الشعار الرسمي أو وسم النموذج التجريبي
    logo_cell = tbl.cell(0, 1)
    logo_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(logo_cell, top_dxa=40, bottom_dxa=80, left_dxa=0, right_dxa=60)
    lp = logo_cell.paragraphs[0]
    set_paragraph_rtl(
        lp,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before_pt=0,
        space_after_pt=0,
        line_spacing=1.15,
    )
    if branding.logo_bytes:
        run = lp.add_run()
        run.add_picture(BytesIO(branding.logo_bytes), width=Mm(branding.logo_width_mm))
    else:
        badge_text = "نموذج تجريبي" if branding.is_placeholder else context.title[:24]
        add_mixed_rtl_runs(
            lp,
            f"[ {badge_text} ]",
            size_pt=8.5,
            bold=True,
            color_hex=branding.accent_gold_hex
            if branding.is_placeholder
            else branding.primary_navy_hex,
        )

    # إزالة الفقرة الفارغة الأولية قبل الجدول إن وُجدت لتفادي فراغ زائد في الترويسة
    if len(header.paragraphs) > 0 and header.paragraphs[0].text == "":
        p_el = header.paragraphs[0]._p
        p_el.getparent().remove(p_el)


def _configure_footer(
    doc: Document,
    branding: ReportBranding,
    issued_str: str,
) -> None:
    section = doc.sections[0]
    footer = section.footer
    footer.is_linked_to_previous = False

    tbl = footer.add_table(rows=1, cols=2, width=Mm(174))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_full_width(tbl)
    bidi = OxmlElement("w:bidiVisual")
    bidi.set(qn("w:val"), "1")
    tbl._tbl.tblPr.append(bidi)
    clear_table_borders(tbl)

    tbl_borders = tbl._tbl.tblPr.find(qn("w:tblBorders"))
    top = tbl_borders.find(qn("w:top"))
    top.set(qn("w:val"), "single")
    top.set(qn("w:sz"), "8")
    top.set(qn("w:color"), branding.accent_teal_hex)

    right_cell = tbl.cell(0, 0)
    right_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(right_cell, top_dxa=70, bottom_dxa=20, left_dxa=60, right_dxa=0)
    fp_right = right_cell.paragraphs[0]
    set_paragraph_rtl(fp_right, space_before_pt=0, space_after_pt=0, line_spacing=1.15)
    add_mixed_rtl_runs(
        fp_right,
        f"{branding.approval_footer}  |  وقت الإصدار: {issued_str}",
        size_pt=8.0,
        color_hex=branding.text_muted_hex,
    )

    left_cell = tbl.cell(0, 1)
    left_cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
    set_cell_margins(left_cell, top_dxa=70, bottom_dxa=20, left_dxa=0, right_dxa=60)
    fp_left = left_cell.paragraphs[0]
    set_paragraph_rtl(
        fp_left,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before_pt=0,
        space_after_pt=0,
        line_spacing=1.15,
    )
    add_page_number_fields(fp_left, size_pt=8.5, color_hex=branding.text_muted_hex)

    if len(footer.paragraphs) > 0 and footer.paragraphs[0].text == "":
        p_el = footer.paragraphs[0]._p
        p_el.getparent().remove(p_el)


def _add_metadata_block(
    doc: Document,
    context: ReportContext,
    branding: ReportBranding,
    report_id: str,
    issued_str: str,
) -> None:
    title_p = doc.add_paragraph()
    set_paragraph_rtl(
        title_p,
        align=WD_ALIGN_PARAGRAPH.CENTER,
        space_before_pt=4,
        space_after_pt=8,
        line_spacing=1.25,
    )
    add_mixed_rtl_runs(
        title_p,
        context.title,
        size_pt=16.0,
        bold=True,
        color_hex=branding.primary_navy_hex,
    )

    meta_tbl = doc.add_table(rows=2 if context.question else 1, cols=2)
    meta_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_full_width(meta_tbl)
    bidi = OxmlElement("w:bidiVisual")
    bidi.set(qn("w:val"), "1")
    meta_tbl._tbl.tblPr.append(bidi)
    set_table_borders(meta_tbl, border_hex=branding.border_hex, size_eighths=4)

    pairs: list[tuple[str, str]] = [
        ("الرقم المرجعي", report_id),
        ("تاريخ ووقت الإصدار", issued_str),
    ]
    row0 = meta_tbl.rows[0]
    for idx, (label, val) in enumerate(pairs):
        cell = row0.cells[idx]
        set_cell_shading(cell, branding.soft_callout_bg_hex)
        set_cell_margins(cell, top_dxa=75, bottom_dxa=75, left_dxa=100, right_dxa=100)
        p = cell.paragraphs[0]
        set_paragraph_rtl(p, space_before_pt=0, space_after_pt=0, line_spacing=1.2)
        add_mixed_rtl_runs(
            p, f"{label}: ", size_pt=9.0, bold=True, color_hex=branding.primary_navy_hex
        )
        add_mixed_rtl_runs(p, val, size_pt=9.0, color_hex=branding.text_primary_hex)

    if context.question:
        merged = meta_tbl.cell(1, 0).merge(meta_tbl.cell(1, 1))
        set_cell_shading(merged, branding.table_stripe_bg_hex)
        set_cell_margins(merged, top_dxa=75, bottom_dxa=75, left_dxa=100, right_dxa=100)
        pq = merged.paragraphs[0]
        set_paragraph_rtl(pq, space_before_pt=0, space_after_pt=0, line_spacing=1.2)
        add_mixed_rtl_runs(
            pq, "موضوع الطلب: ", size_pt=9.0, bold=True, color_hex=branding.primary_navy_hex
        )
        add_mixed_rtl_runs(
            pq, context.question, size_pt=9.0, color_hex=branding.text_primary_hex
        )

    spacer = doc.add_paragraph()
    set_paragraph_rtl(spacer, space_before_pt=0, space_after_pt=4, line_spacing=1.0)


def build_official_docx(
    context: ReportContext,
    branding: ReportBranding,
    report_id: str,
    issued_at: datetime,
) -> bytes:
    """بناء مستند Word عربي رسمي (.docx) من سياق مصادق دون تعديل أو اختلاق."""
    if not isinstance(context, ReportContext):
        raise TypeError("context يجب أن يكون من نوع ReportContext المصادق.")
    if not isinstance(branding, ReportBranding):
        raise TypeError("branding يجب أن يكون من نوع ReportBranding.")
    clean_report_id = sanitize_text(report_id).strip()
    if not clean_report_id:
        raise ValueError("report_id مطلوب لبناء مستند التقرير الرسمي.")
    if not isinstance(issued_at, datetime):
        raise TypeError("issued_at يجب أن يكون من نوع datetime.")

    issued_str = format_server_timestamp(issued_at)

    doc = Document()
    section = doc.sections[0]
    # مقاس A4 مع هوامش متوازنة مناسبة للطباعة الإدارية والأكاديمية
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Mm(22)
    section.bottom_margin = Mm(20)
    section.left_margin = Mm(18)
    section.right_margin = Mm(18)
    section.header_distance = Mm(10)
    section.footer_distance = Mm(10)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = DEFAULT_ARABIC_FONT
    normal_style._element.rPr.rFonts.set(qn("w:cs"), DEFAULT_ARABIC_FONT)

    _configure_header(doc, context, branding, clean_report_id, issued_str)
    _configure_footer(doc, branding, issued_str)

    if branding.is_placeholder and branding.placeholder_notice:
        _add_callout(
            doc,
            title="وضع النموذج التجريبي",
            body=branding.placeholder_notice,
            fill_hex=branding.warn_callout_bg_hex,
            accent_hex=branding.accent_gold_hex,
            text_hex=branding.text_primary_hex,
        )

    _add_metadata_block(doc, context, branding, clean_report_id, issued_str)

    if context.truncation_notice:
        _add_callout(
            doc,
            title="إفصاح اقتصاص النتائج",
            body=context.truncation_notice,
            fill_hex=branding.warn_callout_bg_hex,
            accent_hex=branding.accent_gold_hex,
            text_hex=branding.text_primary_hex,
        )
    if context.partial_error_notice:
        _add_callout(
            doc,
            title="تنبيه اكتمال البيانات",
            body=context.partial_error_notice,
            fill_hex=branding.warn_callout_bg_hex,
            accent_hex=branding.accent_gold_hex,
            text_hex=branding.text_primary_hex,
        )
    if context.sanitization_notice:
        _add_callout(
            doc,
            title="تنبيه معالجة المحارف",
            body=context.sanitization_notice,
            fill_hex=branding.soft_callout_bg_hex,
            accent_hex=branding.accent_teal_hex,
            text_hex=branding.text_primary_hex,
        )

    # 01: الملخص التنفيذي
    _add_section_heading(doc, "01", "الملخص التنفيذي", branding)
    summary_p = doc.add_paragraph()
    set_paragraph_rtl(summary_p, space_before_pt=2, space_after_pt=6, line_spacing=1.35)
    add_mixed_rtl_runs(
        summary_p,
        context.executive_summary_seed,
        size_pt=10.5,
        color_hex=branding.text_primary_hex,
    )

    if context.policy_context:
        _add_callout(
            doc,
            title="المعيار اللائحي المستند إليه",
            body=context.policy_context,
            fill_hex=branding.soft_callout_bg_hex,
            accent_hex=branding.accent_teal_hex,
            text_hex=branding.text_primary_hex,
        )

    # 02: المؤشرات الإحصائية (عند وجودها فقط)
    if context.analysis and context.analysis.metrics:
        _add_section_heading(doc, "02", "المؤشرات الإحصائية", branding)
        kpi_table = doc.add_table(rows=1 + len(context.analysis.metrics), cols=2)
        kpi_table.cell(0, 0).text = "المؤشر"
        kpi_table.cell(0, 1).text = "القيمة المعتمدة"
        for idx, (metric_key, metric_val) in enumerate(context.analysis.metrics, start=1):
            kpi_table.cell(idx, 0).text = metric_key
            kpi_table.cell(idx, 1).text = metric_val
        set_table_rtl(
            kpi_table,
            header_rows=1,
            border_hex=branding.border_hex,
            header_bg_hex=branding.primary_navy_hex,
            header_text_hex=branding.header_text_hex,
            stripe_bg_hex=branding.table_stripe_bg_hex,
            cell_text_hex=branding.text_primary_hex,
        )
        spacer_kpi = doc.add_paragraph()
        set_paragraph_rtl(spacer_kpi, space_before_pt=0, space_after_pt=4, line_spacing=1.0)

    # 03: الاتجاهات والقيم الشاذة (عند وجودها فقط)
    if context.analysis and (context.analysis.trend or context.analysis.outliers):
        _add_section_heading(doc, "03", "الاتجاهات والقيم الشاذة", branding)
        if context.analysis.trend:
            trend_p = doc.add_paragraph()
            set_paragraph_rtl(trend_p, space_before_pt=2, space_after_pt=6, line_spacing=1.3)
            add_mixed_rtl_runs(
                trend_p,
                "الاتجاه المرصود: ",
                size_pt=10.0,
                bold=True,
                color_hex=branding.primary_navy_hex,
            )
            add_mixed_rtl_runs(
                trend_p,
                context.analysis.trend,
                size_pt=10.0,
                color_hex=branding.text_primary_hex,
            )

        if context.analysis.outliers:
            outlier_table = doc.add_table(rows=1 + len(context.analysis.outliers), cols=5)
            headers = ("السجل / الكيان", "العمود", "القيمة", "درجة الانحراف", "التفسير")
            for c_idx, h_text in enumerate(headers):
                outlier_table.cell(0, c_idx).text = h_text
            for r_idx, item in enumerate(context.analysis.outliers, start=1):
                outlier_table.cell(r_idx, 0).text = item.row_label
                outlier_table.cell(r_idx, 1).text = item.column
                outlier_table.cell(r_idx, 2).text = item.value
                outlier_table.cell(r_idx, 3).text = item.score if item.score is not None else "—"
                outlier_table.cell(r_idx, 4).text = item.reason or "—"
            set_table_rtl(
                outlier_table,
                header_rows=1,
                border_hex=branding.border_hex,
                header_bg_hex=branding.accent_teal_hex,
                header_text_hex=branding.header_text_hex,
                stripe_bg_hex=branding.warn_callout_bg_hex,
                cell_text_hex=branding.text_primary_hex,
            )
            spacer_out = doc.add_paragraph()
            set_paragraph_rtl(spacer_out, space_before_pt=0, space_after_pt=4, line_spacing=1.0)

    # 04: جداول البيانات التفصيلية
    if context.table is not None:
        _add_section_heading(doc, "04", "جداول البيانات التفصيلية", branding)
        if context.table.row_count > 0 and context.table.columns:
            count_p = doc.add_paragraph()
            set_paragraph_rtl(
                count_p,
                space_before_pt=1,
                space_after_pt=4,
                line_spacing=1.2,
                keep_with_next=True,
            )
            count_note = f"عدد الصفوف المعروضة: {context.table.row_count}"
            if context.rows_truncated:
                count_note += " (النتائج مقتصة عند سقف الاستعلام)"
            add_mixed_rtl_runs(
                count_p, count_note, size_pt=9.5, color_hex=branding.text_muted_hex
            )

            col_count = len(context.table.columns)
            data_table = doc.add_table(rows=1 + context.table.row_count, cols=col_count)
            for c_idx, col_name in enumerate(context.table.columns):
                data_table.cell(0, c_idx).text = col_name
            for r_idx, row_values in enumerate(context.table.rows, start=1):
                for c_idx, cell_val in enumerate(row_values):
                    data_table.cell(r_idx, c_idx).text = cell_val

            body_pt = 8.0 if col_count >= 7 else 9.0
            header_pt = 8.5 if col_count >= 7 else 9.5
            set_table_rtl(
                data_table,
                header_rows=1,
                border_hex=branding.border_hex,
                header_bg_hex=branding.primary_navy_hex,
                header_text_hex=branding.header_text_hex,
                stripe_bg_hex=branding.table_stripe_bg_hex,
                cell_text_hex=branding.text_primary_hex,
                header_size_pt=header_pt,
                body_size_pt=body_pt,
            )
            spacer_tbl = doc.add_paragraph()
            set_paragraph_rtl(spacer_tbl, space_before_pt=0, space_after_pt=4, line_spacing=1.0)
        elif context.has_zero_row_query_result:
            _add_callout(
                doc,
                title="نتيجة الاستعلام",
                body="نُفّذ الاستعلام بنجاح ولم تُرجع قاعدة البيانات أي صفوف مطابقة (0 صفوف).",
                fill_hex=branding.soft_callout_bg_hex,
                accent_hex=branding.accent_teal_hex,
                text_hex=branding.text_primary_hex,
            )

    # 05: المراجع والمصادر (عند وجودها فقط)
    if context.citations:
        _add_section_heading(doc, "05", "المراجع والمصادر", branding)
        for idx, cit in enumerate(context.citations, start=1):
            head_p = doc.add_paragraph()
            set_paragraph_rtl(
                head_p,
                space_before_pt=4,
                space_after_pt=2,
                line_spacing=1.25,
                keep_with_next=True,
            )
            meta_parts: list[str] = [cit.doc_title]
            if cit.section:
                meta_parts.append(cit.section)
            if cit.page is not None:
                meta_parts.append(f"الصفحة {cit.page}")
            if cit.score is not None:
                meta_parts.append(f"درجة التطابق: {cit.score}")
            add_mixed_rtl_runs(
                head_p,
                f"[{idx}] " + " · ".join(meta_parts),
                size_pt=10.0,
                bold=True,
                color_hex=branding.primary_navy_hex,
            )

            excerpt_p = doc.add_paragraph()
            set_paragraph_rtl(
                excerpt_p,
                space_before_pt=0,
                space_after_pt=5,
                line_spacing=1.3,
            )
            excerpt_p.paragraph_format.right_indent = Mm(6)
            add_mixed_rtl_runs(
                excerpt_p,
                cit.excerpt,
                size_pt=9.5,
                color_hex=branding.text_muted_hex,
            )

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
