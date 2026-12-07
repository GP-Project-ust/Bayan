"""تركيبات اختبارات الفهرسة المعزولة عن الشبكة."""

from collections.abc import Callable
from inspect import signature
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from qdrant_client import QdrantClient

from app.core.qdrant import _mock_vector
from app.services.ingestion.chunker import ArabicDocumentChunker, ChunkingConfig
from app.services.ingestion.embedder import EmbeddingConfig, OfficialEmbeddingService
from app.services.ingestion.indexer import QdrantDocumentIndex
from app.services.ingestion.loader import TxtDocumentLoader
from app.services.ingestion.pipeline import DocumentIngestionPipeline
from app.services.ingestion.repository import InMemoryIngestionRepository

TEST_DIMENSIONS = 16
WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
ARABIC_DOCX_XML = f"""
<w:document xmlns:w="{WORD_NAMESPACE}"><w:body>
  <w:p><w:r><w:t>المادة 1: وثيقة عربية.</w:t></w:r></w:p>
  <w:tbl><w:tr>
    <w:tc><w:p><w:r><w:t>الرسم</w:t><w:tab/><w:t>القيمة</w:t></w:r></w:p></w:tc>
    <w:tc><w:p><w:r><w:t>١٠٠</w:t></w:r></w:p></w:tc>
  </w:tr></w:tbl>
</w:body></w:document>
"""


def make_docx(xml: bytes | None = None, *, extra: tuple[tuple[str, bytes], ...] = ()) -> bytes:
    result = BytesIO()
    with ZipFile(result, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", ARABIC_DOCX_XML.encode() if xml is None else xml)
        for path, data in extra:
            archive.writestr(path, data)
    return result.getvalue()


def make_pdf(*, image_only: bool = False) -> bytes:
    """PDF حتمي بلا قارئ خارجي: سطر عربي بـToUnicode، أو صورة مصفوفة فقط."""

    def stream(data: bytes, attrs: bytes = b"") -> bytes:
        return b"<< /Length %d %s >>\nstream\n" % (len(data), attrs) + data + b"\nendstream"

    cmap = b"""/CIDInit /ProcSet findresource begin
12 dict begin begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /TestUCS def /CMapType 2 def
1 begincodespacerange
<00> <FF>
endcodespacerange
5 beginbfchar
<41> <0629>
<42> <062D>
<43> <0626>
<44> <0627>
<45> <0644>
endbfchar
endcmap CMapName currentdict /CMap defineresource pop end end"""
    content = b"q 10 0 0 10 10 10 cm /Im0 Do Q" if image_only else b"BT /F1 14 Tf (ABCDE) Tj ET"
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 5 0 R "
        b"/Resources << /Font << /F1 4 0 R >> /XObject << /Im0 7 0 R >> >> >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        stream(content),
        stream(cmap),
        stream(b"\x80", b"/Type /XObject /Subtype /Image /Width 1 /Height 1 "
                        b"/ColorSpace /DeviceGray /BitsPerComponent 8"),
    )
    result = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(result))
        result.extend(b"%d 0 obj\n" % number + obj + b"\nendobj\n")
    xref = len(result)
    result.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        result.extend(b"%010d 00000 n \n" % offset)
    result.extend(b"trailer\n<< /Root 1 0 R /Size %d >>\nstartxref\n%d\n%%%%EOF\n"
                  % (len(objects) + 1, xref))
    return bytes(result)


@pytest.fixture()
def pdf_reader():
    pdf = pytest.importorskip("pypdf")
    if not (
        hasattr(pdf, "apply_configuration")
        and "xref_stream_maximum_entries" in signature(pdf.PdfReader).parameters
    ):
        pytest.skip("يتطلب هذا الاختبار قارئ PDF يدعم حدود الاستخراج")
    return pdf


def write_policy(
    root: Path,
    *,
    name: str = "policy.txt",
    tenant: str = "Tenant A",
    title: str = "لائحة الاختبار",
    version: str = "1.0",
    classification: str = "عام",
    body: str = "المادة 1: نص عربي للاختبار.",
) -> Path:
    """كتابة fixture TXT بالعقد الرسمي دون BOM."""

    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(
        "\n".join(
            [
                f"المستند: {title}",
                f"الإصدار: {version}",
                f"التصنيف: {classification}",
                f"المستأجر: {tenant}",
                "",
                body,
            ]
        ),
        encoding="utf-8",
    )
    return path


class CountingEmbeddings:
    """مضمن mock حتمي يسجل الدفعات والنصوص لأدلة التزايدية."""

    def __init__(self, dimensions: int = TEST_DIMENSIONS) -> None:
        self.dimensions = dimensions
        self.calls: list[list[str]] = []

    @property
    def text_count(self) -> int:
        return sum(len(batch) for batch in self.calls)

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [_mock_vector(text, self.dimensions) for text in texts]


def make_pipeline(
    client: QdrantClient,
    repository: object,
    *,
    embedding_function: Callable[[list[str]], list[list[float]]] | None = None,
    model: str = "bge-m3",
    chunk_size: int = 256,
    overlap: int = 32,
) -> DocumentIngestionPipeline:
    """بناء خط صغير الأبعاد يحافظ على نفس العقود الرسمية."""

    function = embedding_function or CountingEmbeddings()
    embedder = OfficialEmbeddingService(
        config=EmbeddingConfig(
            provider="mock",
            model=model,
            dimensions=TEST_DIMENSIONS,
            batch_size=2,
            max_retries=0,
        ),
        embedding_function=function,
    )
    return DocumentIngestionPipeline(
        loader=TxtDocumentLoader(max_file_size_bytes=64 * 1024),
        chunker=ArabicDocumentChunker(ChunkingConfig(chunk_size=chunk_size, overlap=overlap)),
        embedder=embedder,
        index=QdrantDocumentIndex(
            client,
            dimensions=TEST_DIMENSIONS,
            upsert_batch_size=3,
            max_retries=0,
        ),
        repository=repository,
    )


@pytest.fixture()
def memory_client() -> QdrantClient:
    return QdrantClient(":memory:")


@pytest.fixture()
def memory_repository() -> InMemoryIngestionRepository:
    return InMemoryIngestionRepository()
