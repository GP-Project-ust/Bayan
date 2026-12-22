from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook
from pypdf import PdfReader

from app.services.reporting.composer import compose_report_document
from app.services.reporting.documents import render_docx, render_pdf, render_xlsx
from app.services.reporting.planner import build_report_plan


STATE = {
    "question": "تقرير عدد الطلاب",
    "answer": "عدد الطلاب 12",
    "query_results": [{"البرنامج": "علوم", "عدد الطلاب": 12}],
}

RICH_STATE = {
    "question": "أنشئ تقريرًا عن عدد الطلاب حسب البرنامج خلال الفصل الأول 2026",
    "answer": "بلغ عدد الطلاب 120 طالبًا.",
    "query_results": [
        {"program_name": "الهندسة", "student_count": 70},
        {"program_name": "الطب", "student_count": 50},
    ],
    "analysis": {
        "summary": "بلغ عدد الطلاب 120 طالبًا موزعين على برنامجين.",
        "metric_labels": {"student_count": "عدد الطلاب"},
        "metrics": {"row_count": 2, "student_count.sum": 120},
        "outliers": [],
    },
    "chart": {
        "chart_type": "bar", "title": "عدد الطلاب حسب البرنامج",
        "x_label": "البرنامج", "y_label": "عدد الطلاب",
        "labels": ["الهندسة", "الطب"], "values": [70, 50],
    },
    "rows_truncated": True,
    "citations": [],
    "scene_name": "البرامج والطلاب",
}


def test_xlsx_is_a_real_rtl_workbook_with_literal_values():
    content = render_xlsx(STATE["query_results"])
    workbook = load_workbook(BytesIO(content), data_only=False)
    sheet = workbook["التقرير"]

    assert sheet.sheet_view.rightToLeft is True
    assert [cell.value for cell in sheet[1]] == ["البرنامج", "عدد الطلاب"]
    assert sheet["B2"].value == 12


def test_pdf_embeds_arabic_text_and_is_readable():
    content = render_pdf(STATE, "تقرير النتائج")
    page_text = PdfReader(BytesIO(content)).pages[0].extract_text()

    assert "تقرير النتائج" in page_text
    assert "عدد الطلاب" in page_text


def test_docx_is_a_valid_ooxml_document():
    content = render_docx(STATE, "تقرير النتائج")

    with ZipFile(BytesIO(content)) as archive:
        document = archive.read("word/document.xml").decode()
    assert "تقرير النتائج" in document
    assert "عدد الطلاب" in document


def test_pdf_renders_shared_report_sections_and_page_numbers():
    document = compose_report_document(RICH_STATE, build_report_plan(RICH_STATE))
    content = render_pdf(RICH_STATE, document.title, document=document)
    reader = PdfReader(BytesIO(content))
    assert len(reader.pages) >= 1
    page_text = " ".join("".join(page.extract_text() or "" for page in reader.pages).split())

    # Shaped Arabic text extracts reliably through pypdf; digits/guillemets are
    # encoded as glyph IDs, so structural assertions focus on readable sections.
    assert "تقرير عن عدد الطلاب حسب البرنامج" in page_text
    assert "الملخص التنفيذي" in page_text
    assert "المؤشرات الرئيسية" in page_text
    assert "التصورات البيانية" in page_text
    assert "الهندسة" in page_text
    assert "الطب" in page_text
    assert "النتائج التحليلية" in page_text
    assert "النتائج مقتطعة" in page_text
    assert "مصادر البيانات" in page_text
    assert "صفحة" in page_text


def test_xlsx_adds_metrics_and_summary_sheets_only_when_document_has_them():
    document = compose_report_document(RICH_STATE, build_report_plan(RICH_STATE))
    content = render_xlsx(RICH_STATE["query_results"], document=document)
    workbook = load_workbook(BytesIO(content), data_only=False)

    assert workbook["التقرير"].sheet_view.rightToLeft is True
    assert "المؤشرات" in workbook.sheetnames
    assert "الملخص" in workbook.sheetnames
    metrics_sheet = workbook["المؤشرات"]
    assert metrics_sheet.sheet_view.rightToLeft is True
    assert metrics_sheet["A1"].value == "المؤشر"
    values = {row[0].value: row[1].value for row in metrics_sheet.iter_rows(min_row=2)}
    assert values["المجموع · عدد الطلاب"] == 120
    summary_values = [row[1].value for row in workbook["الملخص"].iter_rows(min_row=2)]
    assert any("120" in str(value) for value in summary_values)

    simple = load_workbook(BytesIO(render_xlsx(STATE["query_results"])), data_only=False)
    assert simple.sheetnames == ["التقرير"]


def test_xlsx_keeps_untrusted_strings_as_literal_cells():
    content = render_xlsx([{"name": "=1+1", "note": "@cmd"}])
    workbook = load_workbook(BytesIO(content), data_only=False)
    sheet = workbook["التقرير"]
    assert sheet["A2"].value == "'=1+1"
    assert sheet["B2"].value == "'@cmd"


def test_docx_uses_shared_report_sections_and_limitations():
    document = compose_report_document(RICH_STATE, build_report_plan(RICH_STATE))
    content = render_docx(RICH_STATE, document.title, document=document)

    with ZipFile(BytesIO(content)) as archive:
        xml = archive.read("word/document.xml").decode()
    assert "الملخص التنفيذي" in xml
    assert "المؤشرات الرئيسية" in xml
    assert "النتائج التحليلية" in xml
    assert "الملاحظات والقيود" in xml
    assert "مصادر البيانات" in xml
    assert "الهندسة" in xml
