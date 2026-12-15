"""مدقق جودة وسلامة مستندات Word الرسمية (.docx) قبل الحفظ أو التسليم.

يتحقق المدقق بصورة مستقلة تماماً عن دوال البناء من:
  1. سلامة ملف ZIP وحدود الذاكرة (مكافحة Zip Bomb) وإمكانية فتحه عبر ``python-docx``.
  2. سلامة بنية OOXML بمحلل XML آمن (``resolve_entities=False, no_network=True``)
     ووجود الترويسة والتذييل والشعار (إن مُرّر) وحقول ``PAGE``/``NUMPAGES``.
  3. خلو الحزمة من الارتباطات الخارجية غير المعتمدة ومن وحدات الماكرو/المحتوى التنفيذي
     ومن بقايا وسوم القوالب ``{{ }}`` / ``{% %}``.
  4. التحقق من قيم خصائص RTL الفعلية (``w:bidi``, ``w:rtl``, ``w:bidiVisual``, ``w:tblHeader``)
     وليس مجرد وجود الوسوم.
  5. المطابقة الحرفية للجدول (الأعمدة، عدد الصفوف، وترتيب وقيم كل خلية)، والمؤشرات،
     والقيم الشاذة، والاتجاه، والمراجع، وإفصاحات الاقتصاص أو النتائج الصفرية.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

from app.services.reports.branding import ReportBranding
from app.services.reports.context_builder import ReportContext

_OOXML_NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "ct": "http://schemas.openxmlformats.org/package/2006/content-types",
}
_TEMPLATE_LEFTOVER_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}")
_HAS_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_SAFE_XML_PARSER = etree.XMLParser(
    resolve_entities=False,
    no_network=True,
    dtd_validation=False,
    load_dtd=False,
    huge_tree=False,
)

# حدود أمان قراءة أرشيف DOCX لمنع استهلاك الذاكرة (Zip Bomb)
MAX_ZIP_ENTRIES = 256
MAX_ZIP_ENTRY_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100
_ZIP_READ_CHUNK_BYTES = 64 * 1024

_FORBIDDEN_ARCHIVE_PREFIXES = ("word/activex/", "word/embeddings/")
_FORBIDDEN_ARCHIVE_SUBSTRINGS = ("vbaproject", "vbadata", "oleobject")
_FORBIDDEN_ARCHIVE_EXTENSIONS = (".bin", ".exe", ".dll", ".bat", ".ps1", ".vbs", ".js", ".ole")
_EXTERNAL_URL_RE = re.compile(r"^(?:https?|ftp|file|javascript|data):", re.IGNORECASE)
_TRUTHY_OOXML_VALS = {None, "1", "true", "on"}


class ReportValidationError(RuntimeError):
    """خطأ منضبط عند فشل التحقق البنيوي أو التحقق من مطابقة البيانات في DOCX."""

    def __init__(self, code: str, message: str, issues: list[str] | tuple[str, ...] = ()):
        super().__init__(message)
        self.code = code
        self.message = message
        self.issues = tuple(issues)


@dataclass(frozen=True)
class ValidationReport:
    """ملخص نتائج الفحص المستقل لمستند DOCX."""

    valid: bool
    row_count: int
    table_count: int
    citation_count: int
    has_header: bool
    has_footer: bool
    has_page_fields: bool
    has_logo: bool
    rtl_paragraphs: int
    rtl_tables: int


def _build_xml_parser() -> etree.XMLParser:
    """بناء محلل XML آمن يعطّل الكيانات الخارجية والشبكة لكل استدعاء."""
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        huge_tree=False,
    )


def _parse_xml_bytes(raw: bytes, part_name: str, issues: list[str]) -> etree._Element | None:
    try:
        return etree.fromstring(raw, parser=_build_xml_parser())
    except etree.XMLSyntaxError as exc:
        issues.append(f"خطأ في بنية XML داخل الجزء {part_name}: {exc}")
        return None


def _extract_xml_text(root: etree._Element) -> str:
    return "".join(root.xpath(".//w:t/text()", namespaces=_OOXML_NS))


def _table_rows_matrix(table) -> list[tuple[str, ...]]:
    return [tuple(cell.text for cell in row.cells) for row in table.rows]


def _collect_all_body_text(doc: Document) -> str:
    parts: list[str] = [p.text for p in doc.paragraphs if p.text]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text:
                    parts.append(cell.text)
    return "\n".join(parts)


def _read_bounded_zip_contents(
    content: bytes,
    *,
    max_compressed_bytes: int = 10 * 1024 * 1024,
    max_uncompressed_bytes: int = MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES,
) -> tuple[set[str], dict[str, bytes]]:
    """قراءة أرشيف DOCX ضمن حدود صارمة للذاكرة وفحص الماكرو والمحتوى التنفيذي."""
    if len(content) > max_compressed_bytes:
        raise ReportValidationError(
            "docx_too_large",
            "حجم ملف Word المضغوط يتجاوز الحد المسموح.",
            ("compressed_size_exceeded",),
        )

    try:
        with ZipFile(BytesIO(content)) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ReportValidationError(
                    "zip_limits_exceeded",
                    "أرشيف DOCX يحتوي على عدد مفرط من الملفات.",
                    ("too_many_zip_entries",),
                )

            names: set[str] = set()
            xml_cache: dict[str, bytes] = {}
            total_uncompressed = 0

            for info in infos:
                lower_name = info.filename.lower()
                if any(lower_name.startswith(p) for p in _FORBIDDEN_ARCHIVE_PREFIXES) or any(
                    sub in lower_name for sub in _FORBIDDEN_ARCHIVE_SUBSTRINGS
                ) or lower_name.endswith(_FORBIDDEN_ARCHIVE_EXTENSIONS):
                    raise ReportValidationError(
                        "forbidden_active_content",
                        f"المستند يحتوي على مكون تنفيذي أو نشط غير مصرح به: {info.filename}",
                        ("forbidden_active_content",),
                    )

                if info.file_size > MAX_ZIP_ENTRY_UNCOMPRESSED_BYTES:
                    raise ReportValidationError(
                        "zip_limits_exceeded",
                        f"أحد أجزاء الأرشيف يتجاوز الحد المسموح: {info.filename}",
                        ("zip_entry_too_large",),
                    )
                if (
                    info.compress_size > 0
                    and info.file_size > 1_000_000
                    and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO
                ):
                    raise ReportValidationError(
                        "zip_limits_exceeded",
                        "نسبة ضغط مريبة داخل أرشيف DOCX.",
                        ("suspicious_zip_ratio",),
                    )

                # قراءة مجزأة تتحقق من الحجم الفعلي ومن CRC دون الوثوق برأس ZIP وحده
                chunks: list[bytes] = []
                entry_actual = 0
                with archive.open(info, "r") as stream:
                    while True:
                        chunk = stream.read(_ZIP_READ_CHUNK_BYTES)
                        if not chunk:
                            break
                        entry_actual += len(chunk)
                        total_uncompressed += len(chunk)
                        if entry_actual > MAX_ZIP_ENTRY_UNCOMPRESSED_BYTES:
                            raise ReportValidationError(
                                "zip_limits_exceeded",
                                "تجاوز الحجم الفعلي المفكوك لأحد أجزاء DOCX الحد المسموح.",
                                ("zip_entry_actual_exceeded",),
                            )
                        if total_uncompressed > max_uncompressed_bytes:
                            raise ReportValidationError(
                                "zip_limits_exceeded",
                                "تجاوز إجمالي الحجم المفكوك لأرشيف DOCX الحد المسموح.",
                                ("zip_total_exceeded",),
                            )
                        if lower_name.endswith(".xml") or lower_name.endswith(".rels"):
                            chunks.append(chunk)

                names.add(info.filename)
                if chunks:
                    xml_cache[info.filename] = b"".join(chunks)

            return names, xml_cache
    except ReportValidationError:
        raise
    except (BadZipFile, zlib.error, RuntimeError) as exc:
        raise ReportValidationError(
            "invalid_zip", "المستند الناتج ليس ملف DOCX/ZIP صالحاً أو تالف داخلياً.", (str(exc),)
        ) from exc


def _validate_actual_rtl_values(doc_xml: etree._Element, issues: list[str]) -> tuple[int, int]:
    """التحقق من القيم الفعلية لخصائص RTL وليس مجرد وجود الوسوم."""
    paragraphs = doc_xml.xpath("//w:body//w:p", namespaces=_OOXML_NS)
    rtl_paragraphs = 0
    for p in paragraphs:
        p_text = "".join(p.xpath(".//w:t/text()", namespaces=_OOXML_NS)).strip()
        bidi_nodes = p.xpath("./w:pPr/w:bidi", namespaces=_OOXML_NS)
        for b in bidi_nodes:
            val = b.get(qn("w:val"))
            if val is not None and val.lower() not in {"1", "true", "on"}:
                issues.append(f"تم تعطيل اتجاه الفقرة w:bidi بقيمة غير صالحة: {val}")
        if bidi_nodes and all(
            (b.get(qn("w:val")) is None or b.get(qn("w:val")).lower() in {"1", "true", "on"})
            for b in bidi_nodes
        ):
            rtl_paragraphs += 1
        elif p_text:
            issues.append("توجد فقرة نصية في المتن بدون تفعيل w:bidi فعلي.")

    runs = doc_xml.xpath("//w:body//w:r", namespaces=_OOXML_NS)
    arabic_rtl_ok = 0
    for r in runs:
        run_text = "".join(r.xpath("./w:t/text()", namespaces=_OOXML_NS))
        if not run_text or not _HAS_ARABIC_RE.search(run_text):
            continue
        rtl_nodes = r.xpath("./w:rPr/w:rtl", namespaces=_OOXML_NS)
        if not rtl_nodes:
            issues.append("يوجد مقطع عربي يفتقر إلى خاصية w:rtl الفعلية.")
            continue
        for rtl_node in rtl_nodes:
            val = rtl_node.get(qn("w:val"))
            if val is not None and val.lower() not in {"1", "true", "on"}:
                issues.append(f"تم تعطيل w:rtl لمقطع عربي بقيمة: {val}")
            else:
                arabic_rtl_ok += 1

    if rtl_paragraphs == 0:
        issues.append("الفقرات تفتقر إلى تفعيل RTL الفعلي (w:bidi='1').")
    if arabic_rtl_ok == 0 and _HAS_ARABIC_RE.search(_extract_xml_text(doc_xml)):
        issues.append("المقاطع العربية تفتقر إلى تفعيل w:rtl='1' الفعلي.")

    tbl_prs = doc_xml.xpath("//w:body//w:tbl/w:tblPr", namespaces=_OOXML_NS)
    rtl_tables = 0
    for tbl_pr in tbl_prs:
        bidi_tbl = tbl_pr.xpath("./w:bidiVisual", namespaces=_OOXML_NS)
        if not bidi_tbl:
            issues.append("أحد الجداول في المتن يفتقر إلى w:bidiVisual.")
            continue
        for bt in bidi_tbl:
            val = bt.get(qn("w:val"))
            if val is not None and val.lower() not in {"1", "true", "on"}:
                issues.append(f"تم تعطيل w:bidiVisual للجدول بقيمة: {val}")
            else:
                rtl_tables += 1

    return rtl_paragraphs, rtl_tables


def validate_official_docx(
    content: bytes,
    context: ReportContext,
    *,
    branding: ReportBranding,
    report_id: str,
    max_compressed_bytes: int = 10 * 1024 * 1024,
    max_uncompressed_bytes: int = MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES,
) -> ValidationReport:
    """فحص شامل لبنية OOXML وأمانها ومطابقة محتواها مع ``ReportContext``."""
    if not isinstance(content, (bytes, bytearray)) or len(content) == 0:
        raise ReportValidationError(
            "empty_docx", "محتوى ملف Word فارغ أو غير صالح.", ("empty_content",)
        )

    names, xml_cache = _read_bounded_zip_contents(
        bytes(content),
        max_compressed_bytes=max_compressed_bytes,
        max_uncompressed_bytes=max_uncompressed_bytes,
    )
    issues: list[str] = []

    if "[Content_Types].xml" not in names:
        issues.append("الجزء الإلزامي [Content_Types].xml مفقود.")
    if "word/document.xml" not in names:
        issues.append("الجزء الإلزامي word/document.xml مفقود.")

    header_parts = sorted(n for n in names if n.startswith("word/header") and n.endswith(".xml"))
    footer_parts = sorted(n for n in names if n.startswith("word/footer") and n.endswith(".xml"))
    media_parts = sorted(n for n in names if n.startswith("word/media/"))

    has_header = len(header_parts) > 0
    has_footer = len(footer_parts) > 0
    has_logo = len(media_parts) > 0

    if not has_header:
        issues.append("الترويسة الأصلية (word/header*.xml) مفقودة.")
    if not has_footer:
        issues.append("التذييل الأصلي (word/footer*.xml) مفقود.")
    if branding.logo_bytes is not None and not has_logo:
        issues.append("تم تمرير شعار معتمد لكنه غير مضمن في word/media/.")

    parsed_parts: dict[str, etree._Element] = {}
    for part_name, raw_bytes in xml_cache.items():
        parsed = _parse_xml_bytes(raw_bytes, part_name, issues)
        if parsed is None:
            continue
        parsed_parts[part_name] = parsed
        if part_name == "[Content_Types].xml":
            for override in parsed.xpath("//ct:Override", namespaces=_OOXML_NS):
                ctype = (override.get("ContentType") or "").lower()
                if "vbaproject" in ctype or "macro" in ctype or "oleobject" in ctype:
                    issues.append(f"نوع محتوى نشط غير مصرح به في [Content_Types].xml: {ctype}")
        if part_name.endswith(".rels"):
            for rel in parsed.xpath("//rel:Relationship", namespaces=_OOXML_NS):
                mode = (rel.get("TargetMode") or "").strip().lower()
                target = (rel.get("Target") or "").strip()
                if mode == "external" or _EXTERNAL_URL_RE.match(target):
                    issues.append(f"عُثر على ارتباط خارجي غير معتمد في {part_name}.")

    doc_xml = parsed_parts.get("word/document.xml")
    if doc_xml is None:
        raise ReportValidationError(
            "invalid_xml", "تعذر تحليل word/document.xml.", issues or ["missing_document_xml"]
        )

    for text_part in ["word/document.xml", *header_parts, *footer_parts]:
        root = parsed_parts.get(text_part)
        if root is not None:
            extracted = _extract_xml_text(root)
            if _TEMPLATE_LEFTOVER_RE.search(extracted):
                issues.append(f"بقايا وسوم قالب غير مستبدلة في {text_part}.")

    rtl_paragraphs, rtl_tables = _validate_actual_rtl_values(doc_xml, issues)

    footer_instr_tokens: list[str] = []
    footer_text_all: list[str] = []
    for f_part in footer_parts:
        f_root = parsed_parts.get(f_part)
        if f_root is None:
            continue
        footer_text_all.append(_extract_xml_text(f_root))
        footer_instr_tokens.extend(f_root.xpath("//w:instrText/text()", namespaces=_OOXML_NS))
        footer_instr_tokens.extend(f_root.xpath("//w:fldSimple/@w:instr", namespaces=_OOXML_NS))

    joined_instr = " ".join(footer_instr_tokens).upper()
    has_page_fields = bool(
        re.search(r"\bPAGE\b", joined_instr) and re.search(r"\bNUMPAGES\b", joined_instr)
    )
    if not has_page_fields:
        issues.append("حقول ترقيم الصفحات الديناميكية (PAGE / NUMPAGES) مفقودة من التذييل.")

    header_text_all = "\n".join(
        _extract_xml_text(parsed_parts[h]) for h in header_parts if h in parsed_parts
    )
    footer_text_joined = "\n".join(footer_text_all)

    if branding.institution_name not in header_text_all:
        issues.append("اسم الجهة غير موجود في ترويسة المستند.")
    if report_id not in header_text_all:
        issues.append("الرقم المرجعي غير موجود في ترويسة المستند.")
    if branding.approval_footer not in footer_text_joined:
        issues.append("عبارة الاعتماد/التذييل غير موجودة في تذييل المستند.")

    try:
        doc = Document(BytesIO(content))
    except Exception as exc:  # noqa: BLE001
        raise ReportValidationError(
            "docx_open_failed", "تعذر فتح المستند عبر python-docx.", [*issues, str(exc)]
        ) from exc

    body_text = _collect_all_body_text(doc)

    if branding.is_placeholder and branding.placeholder_notice:
        if branding.placeholder_notice not in body_text:
            issues.append("إشعار النموذج التجريبي مفقود من المستند.")

    if context.title not in body_text:
        issues.append("عنوان التقرير غير موجود في متن المستند.")
    if context.executive_summary_seed not in body_text:
        issues.append("الملخص التنفيذي غير مطابق للسياق في متن المستند.")
    if context.truncation_notice and context.truncation_notice not in body_text:
        issues.append("تنبيه اقتصاص النتائج (rows_truncated) مفقود من المستند.")
    if context.partial_error_notice and context.partial_error_notice not in body_text:
        issues.append("تنبيه الخطأ الجزئي مفقود من المستند.")
    if context.sanitization_notice and context.sanitization_notice not in body_text:
        issues.append("تنبيه معالجة محارف XML مفقود من المستند.")

    if context.analysis:
        if context.analysis.metrics:
            expected_kpi = [("المؤشر", "القيمة المعتمدة"), *context.analysis.metrics]
            if not any(_table_rows_matrix(t) == expected_kpi for t in doc.tables):
                issues.append("جدول المؤشرات الإحصائية لا يطابق قيم السياق المعتمدة.")
        if context.analysis.trend and context.analysis.trend not in body_text:
            issues.append("نص الاتجاه المرصود غير موجود في المستند.")
        if context.analysis.outliers:
            expected_outliers = [
                ("السجل / الكيان", "العمود", "القيمة", "درجة الانحراف", "التفسير"),
                *[
                    (
                        o.row_label,
                        o.column,
                        o.value,
                        o.score if o.score is not None else "—",
                        o.reason or "—",
                    )
                    for o in context.analysis.outliers
                ],
            ]
            if not any(_table_rows_matrix(t) == expected_outliers for t in doc.tables):
                issues.append("جدول القيم الشاذة لا يطابق البيانات المعتمدة.")

    verified_row_count = 0
    if context.table is not None:
        if context.table.row_count > 0:
            expected_matrix = [context.table.columns, *context.table.rows]
            matched_data_table = None
            for tbl in doc.tables:
                if _table_rows_matrix(tbl) == expected_matrix:
                    matched_data_table = tbl
                    break
            if matched_data_table is None:
                issues.append(
                    "جدول البيانات التفصيلية في المستند لا يطابق عدد الصفوف أو ترتيب/قيم الخلايا."
                )
            else:
                tbl_xml = matched_data_table._tbl
                bidi_tbl = tbl_xml.tblPr.find(qn("w:bidiVisual"))
                if bidi_tbl is None or (
                    bidi_tbl.get(qn("w:val")) is not None
                    and bidi_tbl.get(qn("w:val")).lower() not in {"1", "true", "on"}
                ):
                    issues.append("جدول البيانات التفصيلية يفتقر إلى تفعيل w:bidiVisual الفعلي.")
                first_tr_pr = matched_data_table.rows[0]._tr.trPr
                if first_tr_pr is None or first_tr_pr.find(qn("w:tblHeader")) is None:
                    issues.append("جدول البيانات التفصيلية يفتقر إلى تكرار الرأس w:tblHeader.")
                verified_row_count = len(matched_data_table.rows) - 1
        elif context.has_zero_row_query_result:
            if "0 صفوف" not in body_text:
                issues.append("إفصاح نتيجة الاستعلام الفارغة (0 صفوف) غير موجود في المستند.")

    for cit in context.citations:
        if cit.doc_title not in body_text:
            issues.append(f"عنوان المرجع مفقود من المستند: {cit.doc_title}")
        if cit.section and cit.section not in body_text:
            issues.append(f"مادة/قسم المرجع مفقود من المستند: {cit.section}")
        if cit.page is not None and f"الصفحة {cit.page}" not in body_text:
            issues.append(f"رقم صفحة المرجع مفقود من المستند: {cit.page}")
        if cit.excerpt not in body_text:
            issues.append(f"مقتطف المرجع مفقود من المستند: {cit.doc_id}")

    if issues:
        raise ReportValidationError(
            "validation_failed",
            "فشل التحقق البنيوي أو التحقق من مطابقة البيانات في مستند Word.",
            issues,
        )

    return ValidationReport(
        valid=True,
        row_count=verified_row_count,
        table_count=len(doc.tables),
        citation_count=len(context.citations),
        has_header=has_header,
        has_footer=has_footer,
        has_page_fields=has_page_fields,
        has_logo=has_logo,
        rtl_paragraphs=rtl_paragraphs,
        rtl_tables=rtl_tables,
    )
