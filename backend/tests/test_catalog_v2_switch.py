"""اختبارات تبديل مصدر الكتالوج — وصلة إغلاق Issue #7 (ADR-006).

تثبّت أن العقد المجمد ``get_catalog(allowed_views=None)`` يظل سليمًا في كل
حالات المصدر: الافتراضي v1 الثابت، والتبديل الإعدادي إلى semantic_v2،
والارتداد الآمن إلى v1 عند أي فشل في فهرس pgvector.
"""

from app.agents.sql_catalog import CatalogColumn, CatalogEntry, get_catalog
from app.core.config import Settings
from app.services.onboarding import catalog as catalog_pkg

_V2_ENTRIES = [
    CatalogEntry(
        view="v_student_profile",
        description="v2: الملف الشخصي للطالب",
        columns=(CatalogColumn("student_id", "رقم", "المعرّف الداخلي"),),
        concepts=("طالب",),
        source="semantic_v2",
    ),
    CatalogEntry(
        view="v_semantic_alpha",
        description="v2: مشهد دلالي تجريبي",
        columns=(CatalogColumn("id", "رقم", "المعرّف"),),
        concepts=("تجريبي",),
        source="semantic_v2",
    ),
]


class _FakeProvider:
    """مزوّد v2 بديل — نفس توقيع العقد، بلا أي قاعدة بيانات."""

    def __init__(self, *, repository, options):
        self.repository = repository
        self.options = options

    def get_catalog(self, allowed_views=None):
        if allowed_views is None:
            return list(_V2_ENTRIES)
        allowed = set(allowed_views)
        return [entry for entry in _V2_ENTRIES if entry.view in allowed]


class _ExplodingProvider:
    """مزوّد يفشل في البناء — يحاكي غياب pgvector/انقطاع قاعدة المنصة."""

    def __init__(self, *, repository, options):
        raise RuntimeError("pgvector غير متاح في بيئة الاختبار")


def _settings_with(source: str) -> Settings:
    return Settings(catalog_source=source, catalog_tenant_id="test-tenant")


def test_default_catalog_source_is_static_v1():
    """الافتراضي (بلا أي إعداد): المشاهد الثابتة v1 — سلوك ما قبل الإغلاق."""
    entries = get_catalog()
    assert entries, "الكتالوج الافتراضي لا يجوز أن يكون فارغًا"
    assert all(entry.source == "static_v1" for entry in entries)


def test_semantic_v2_switch_returns_provider_entries(monkeypatch):
    """CATALOG_SOURCE=semantic_v2: المشاهد تأتي من مزوّد v2 حصرًا."""
    monkeypatch.setattr(
        "app.agents.sql_catalog.get_settings",
        lambda: _settings_with("semantic_v2"),
    )
    monkeypatch.setattr(catalog_pkg, "SemanticCatalogV2Provider", _FakeProvider)

    entries = get_catalog()
    assert [entry.view for entry in entries] == [e.view for e in _V2_ENTRIES]
    assert all(entry.source == "semantic_v2" for entry in entries)


def test_semantic_v2_failure_falls_back_to_static_v1(monkeypatch):
    """فشل مزوّد v2 (pgvector غائب) = ارتداد آمن إلى v1 — لا كسر للوكيل."""
    monkeypatch.setattr(
        "app.agents.sql_catalog.get_settings",
        lambda: _settings_with("semantic_v2"),
    )
    monkeypatch.setattr(catalog_pkg, "SemanticCatalogV2Provider", _ExplodingProvider)

    entries = get_catalog()
    assert [entry.view for entry in entries] == [
        "v_student_profile",
        "v_fees_summary",
        "v_program_stats",
    ]
    assert all(entry.source == "static_v1" for entry in entries)


def test_semantic_v2_switch_preserves_contract_guarantees(monkeypatch):
    """ضمانات العقد المجمد تبقى كما هي في مسار v2 (ADR-004)."""
    monkeypatch.setattr(
        "app.agents.sql_catalog.get_settings",
        lambda: _settings_with("semantic_v2"),
    )
    monkeypatch.setattr(catalog_pkg, "SemanticCatalogV2Provider", _FakeProvider)

    # قائمة فارغة تعيد قائمة فارغة
    assert get_catalog([]) == []
    # الأسماء غير المعروفة تُتجاهل بصمت (فلترة لا خطأ)
    entries = get_catalog(["v_semantic_alpha", "v_does_not_exist"])
    assert [entry.view for entry in entries] == ["v_semantic_alpha"]
    # الترتيب ثابت دائمًا
    assert get_catalog() == get_catalog()


def test_semantic_v2_switch_ignores_unknown_source_values(monkeypatch):
    """قيمة مصدر غير معروفة تعامل كأنها v1 — لا تكشف وكيلًا لقيمة غريبة."""
    monkeypatch.setattr(
        "app.agents.sql_catalog.get_settings",
        lambda: _settings_with("semantic_v9"),
    )
    monkeypatch.setattr(catalog_pkg, "SemanticCatalogV2Provider", _FakeProvider)

    entries = get_catalog()
    assert all(entry.source == "static_v1" for entry in entries)
