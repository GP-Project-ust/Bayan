from types import SimpleNamespace

import pytest

from app.agents.sql_catalog import CatalogColumn, CatalogEntry
from app.services.auth.security.gateway import ProjectionRejected, QueryGateway


def _gateway_with_views(*views: CatalogEntry) -> QueryGateway:
    gateway = object.__new__(QueryGateway)
    gateway._snapshot = lambda: (None, tuple(SimpleNamespace(catalog=view) for view in views))
    return gateway


def _profile() -> CatalogEntry:
    return CatalogEntry(
        view="v_student_profile",
        description="ملف الطالب",
        columns=(
            CatalogColumn("roll_number", "نص", "رقم القيد"),
            CatalogColumn("student_name", "نص", "اسم الطالب"),
            CatalogColumn("program_name", "نص", "اسم البرنامج"),
        ),
        concepts=("طلاب", "الطلاب", "برنامج"),
    )


def _fees() -> CatalogEntry:
    return CatalogEntry(
        view="v_fees_summary",
        description="الرسوم",
        columns=(
            CatalogColumn("roll_number", "نص", "رقم القيد"),
            CatalogColumn("student_name", "نص", "اسم الطالب"),
            CatalogColumn("program_name", "نص", "اسم البرنامج"),
            CatalogColumn("total_amount", "رقم", "إجمالي الرسوم"),
            CatalogColumn("total_paid", "رقم", "المسدد"),
            CatalogColumn("outstanding", "رقم", "المتبقي"),
        ),
        concepts=("رسوم", "متأخرات"),
    )


def _stats() -> CatalogEntry:
    return CatalogEntry(
        view="v_program_stats",
        description="إحصاءات البرامج",
        columns=(
            CatalogColumn("program_name", "نص", "اسم التخصص"),
            CatalogColumn("student_count", "رقم", "عدد الطلاب"),
            CatalogColumn("male_count", "رقم", "عدد الذكور"),
            CatalogColumn("female_count", "رقم", "عدد الإناث"),
        ),
        concepts=("البرنامج", "الطلاب", "نسبة"),
    )


def test_mock_student_list_uses_profile_and_filters_program():
    query = _gateway_with_views(_fees(), _profile()).mock_scene_sql("هات طلاب المحاسبة", 50)
    assert "FROM v_student_profile" in query
    assert "program_name ILIKE '%المحاسبة%'" in query
    assert "outstanding" not in query


def test_mock_unknown_question_never_falls_back_to_first_view():
    profile = CatalogEntry(
        view="v_student_profile",
        description="ملف الطالب",
        columns=(CatalogColumn("student_name", "نص", "اسم الطالب"),),
        concepts=("طلاب",),
    )
    with pytest.raises(ProjectionRejected):
        _gateway_with_views(profile).mock_scene_sql("ما حالة الطقس؟", 50)


def test_mock_specialty_list_uses_program_stats():
    query = _gateway_with_views(_stats()).mock_scene_sql("ما أسماء التخصصات؟", 50)
    assert "SELECT program_name" in query
    assert "GROUP BY program_name" in query
    assert "DISTINCT" not in query
    assert "FROM v_program_stats" in query


def test_mock_student_count_uses_program_stats():
    query = _gateway_with_views(_fees(), _stats()).mock_scene_sql("هات عدد الطلاب", 50)
    assert "FROM v_program_stats" in query
    assert "SUM(student_count)" in query
    assert "outstanding" not in query


def test_mock_report_question_with_preposition_matches_student_count():
    query = _gateway_with_views(_fees(), _stats()).mock_scene_sql(
        "انشاء تقرير لعدد الطلاب", 50,
    )
    assert "FROM v_program_stats" in query
    assert "SUM(student_count)" in query
    assert "GROUP BY program_name" in query


def test_mock_student_count_per_program_does_not_treat_scope_as_program_name():
    for question in (
        "كم عدد الطلاب في كل برنامج؟",
        "كم عدد الطلاب لكل برنامج؟",
        "عدد الطلاب في جميع البرامج",
    ):
        query = _gateway_with_views(_fees(), _stats()).mock_scene_sql(question, 50)
        assert "FROM v_program_stats" in query
        assert "GROUP BY program_name" in query
        assert "ILIKE" not in query


def test_mock_student_count_keeps_explicit_program_filter():
    query = _gateway_with_views(_fees(), _stats()).mock_scene_sql(
        "كم عدد الطلاب في قسم المحاسبة؟", 50,
    )
    assert "FROM v_program_stats" in query
    assert "program_name ILIKE '%المحاسبة%'" in query


def test_mock_gender_total_uses_gender_counts_not_fees():
    for question in (
        "اجمالي نسبة الاناث من الذكور",
        "اجمالي تسبة الاناث من الذكور",
        "ما نسبة الإناث إلى الذكور؟",
    ):
        query = _gateway_with_views(_fees(), _stats()).mock_scene_sql(question, 50)
        assert "FROM v_program_stats" in query
        assert "SUM(male_count)" in query
        assert "SUM(female_count)" in query
        assert "outstanding" not in query


def test_mock_finance_question_uses_fees_not_gender():
    query = _gateway_with_views(_stats(), _fees()).mock_scene_sql("ما إجمالي الرسوم المتأخرة؟", 50)
    assert "FROM v_fees_summary" in query
    assert "SUM(outstanding)" in query


def test_mock_finance_by_gender_is_rejected_instead_of_guessing():
    with pytest.raises(ProjectionRejected):
        _gateway_with_views(_stats(), _fees()).mock_scene_sql(
            "ما إجمالي الرسوم المتأخرة للإناث مقارنة بالذكور؟", 50
        )
