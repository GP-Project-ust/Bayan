"""Tests for unified semantic catalog enrichment, SQL projection upgrades,
error-aware repair, zero-row value grounding, and group-share analytics."""

from __future__ import annotations

from time import monotonic

from app.agents.analyst_agent import _analysis
from app.agents.sql_agent import (
    _extract_text_filter_target,
    _is_empty_or_zero_result,
)
from app.services.auth.security.catalog_guard import GuardedView
from app.services.auth.security.classification import FieldKind, classify_field
from app.services.auth.security.gateway import (
    _ONBOARDING_ENRICH_CACHE,
    _SETUP_FK_CACHE,
    CatalogColumn,
    CatalogEntry,
    _format_join_graph,
    _format_reference_values,
    _is_person_relation,
    _select_prompt_views,
    invalidate_setup_schema_cache,
)
from app.services.auth.security.masking import DataMaskingEngine, OutputField
from app.services.auth.security.sql_projection import (
    diagnose_projection_rejection,
    plan_projection,
)


def _make_view(name: str, cols: list[str], concepts: tuple[str, ...] = ()) -> GuardedView:
    cat_cols = tuple(CatalogColumn(c, "text", c) for c in cols)
    entry = CatalogEntry(
        view=name,
        description=name,
        columns=cat_cols,
        concepts=concepts or (name,),
        source="setup_dynamic",
    )
    is_person = _is_person_relation(name)
    fields = tuple(
        OutputField(
            c,
            FieldKind.UNCLASSIFIED
            if (c == "name" and not is_person)
            else classify_field({"name": c}).kind,
        )
        for c in cols
    )
    return GuardedView(f"public.{name}", entry, fields, False, "setup_dynamic")


def test_odoo_large_schema_selection_with_pgvector_boost():
    views = [_make_view(f"account_dummy_{i}", ["id", "name", "amount"]) for i in range(120)]
    views.extend([
        _make_view("op_student", ["id", "name", "gender", "active"]),
        _make_view("op_course", ["id", "name", "code", "department_id"]),
        _make_view("op_student_course", ["id", "student_id", "course_id", "batch_id"]),
        _make_view("custom_erp_enroll", ["id", "title", "qty"]),
    ])
    views_t = tuple(views)

    selected = _select_prompt_views(
        "كم عدد الطلاب في تخصص تقنية المعلومات",
        views_t,
        semantic_scores={"custom_erp_enroll": 95},
    )
    names = [v.catalog.view for v in selected]
    assert "custom_erp_enroll" in names[:5]
    assert "op_student" in names[:10]
    assert "op_course" in names[:10]
    assert "op_student_course" in names[:10]


def test_sql_projection_allows_fk_joins_count_distinct_and_case_when():
    views = (
        _make_view("op_student", ["id", "name", "active"]),
        _make_view("op_course", ["id", "name", "code"]),
        _make_view("op_student_course", ["id", "student_id", "course_id", "state"]),
    )
    sql = """
    SELECT
        c.name AS course_name,
        COUNT(DISTINCT s.id) AS total_students,
        SUM(CASE WHEN sc.state = 'done' THEN 1 ELSE 0 END) AS active_count
    FROM op_student s
    JOIN op_student_course sc ON sc.student_id = s.id
    JOIN op_course c ON c.id = sc.course_id
    WHERE c.name ILIKE '%Information Technology%'
    GROUP BY c.name
    ORDER BY total_students DESC
    """
    plan = plan_projection(sql, views, 50)
    released = DataMaskingEngine.release(
        plan.fields,
        ("course_name", "total_students", "active_count"),
        [("Information Technology", 93, 88)],
    )
    assert released == [
        {"course_name": "Information Technology", "total_students": 93, "active_count": 88}
    ]


def test_diagnose_projection_rejection_returns_safe_codes():
    views = (_make_view("op_course", ["id", "name"]),)
    assert diagnose_projection_rejection(
        "SELECT name::regclass FROM op_course", views
    ) == "cast_type_not_allowed"
    assert diagnose_projection_rejection(
        "SELECT DISTINCT ON (name) name FROM op_course", views
    ) == "distinct_on_not_allowed"
    assert diagnose_projection_rejection(
        "SELECT name FROM nonexistent_tbl", views
    ) == "unknown_table"
    assert diagnose_projection_rejection(
        "SELECT name FROM (SELECT name FROM op_course) t", views
    ) == "subquery_not_allowed"


def test_zero_row_detection_and_filter_extraction():
    assert _is_empty_or_zero_result([]) is True
    assert _is_empty_or_zero_result([{"student_count": 0}]) is True
    assert _is_empty_or_zero_result([{"student_count": 42}]) is False

    sql = (
        "SELECT COUNT(*) FROM op_student s "
        "JOIN op_student_course sc ON sc.student_id = s.id "
        "JOIN op_course c ON c.id = sc.course_id "
        "WHERE c.name ILIKE '%تقنية المعلومات%'"
    )
    assert _extract_text_filter_target(sql) == ("op_course", "name")


def test_join_graph_and_reference_values_formatting():
    tenant = "test-unified-tenant"
    invalidate_setup_schema_cache(tenant)
    views = (
        _make_view("op_student", ["id", "name"]),
        _make_view("op_course", ["id", "name"]),
        _make_view("op_student_course", ["id", "student_id", "course_id"]),
    )
    _SETUP_FK_CACHE[(tenant, ())] = (
        ("op_student_course", "student_id", "op_student", "id"),
        ("op_student_course", "course_id", "op_course", "id"),
    )
    _ONBOARDING_ENRICH_CACHE[tenant] = (
        monotonic(),
        {
            "op_course": {
                "label_ar": "التخصصات",
                "description_ar": "جدول البرامج والتخصصات",
                "concepts": ("تخصص", "برنامج"),
                "samples": {"name": ["Information Technology", "Computer Science"]},
            }
        },
    )
    try:
        fk_text = _format_join_graph(tenant, None, views)
        assert "public.op_student_course.student_id = public.op_student.id" in fk_text
        assert "public.op_student_course.course_id = public.op_course.id" in fk_text

        val_text = _format_reference_values(tenant, views)
        assert "public.op_course.name" in val_text
        assert "Information Technology" in val_text
    finally:
        invalidate_setup_schema_cache(tenant)


def test_analyst_agent_computes_category_shares():
    rows = [
        {"program_name": "علوم الحاسوب", "student_count": 100},
        {"program_name": "تقنية المعلومات", "student_count": 60},
        {"program_name": "القانون", "student_count": 40},
    ]
    analysis, _ = _analysis(rows, question="توزيع الطلاب حسب التخصص")
    metrics = analysis["metrics"]
    assert metrics["student_count.top_category"] == "علوم الحاسوب"
    assert metrics["student_count.top_share_pct"] == 50.0
    assert metrics["student_count.top3_concentration_pct"] == 100.0
    assert "50.0%" in str(analysis["summary"])


def test_sql_projection_allows_safe_date_and_nullif_analytics():
    from app.agents.sql_catalog import CatalogColumn, CatalogEntry
    from app.services.auth.security.catalog_guard import GuardedView
    from app.services.auth.security.classification import FieldKind
    from app.services.auth.security.masking import OutputField
    from app.services.auth.security.sql_projection import plan_projection

    view = GuardedView(
        qualified="public.payment",
        catalog=CatalogEntry(
            view="payment",
            description="المدفوعات",
            columns=(
                CatalogColumn("payment_date", "timestamp", "التاريخ"),
                CatalogColumn("amount", "numeric", "المبلغ"),
            ),
            concepts=("payment",),
            source="setup_dynamic",
        ),
        fields=(
            OutputField("payment_date", FieldKind.UNCLASSIFIED),
            OutputField("amount", FieldKind.UNCLASSIFIED),
        ),
        restricted=False,
        fingerprint="fp-test",
    )
    plan = plan_projection(
        "SELECT DATE_TRUNC('month', payment_date) AS month_bucket, "
        "EXTRACT(YEAR FROM MIN(payment_date)) AS first_year, "
        "SUM(amount) / NULLIF(COUNT(*), 0) AS avg_amt "
        "FROM public.payment "
        "WHERE payment_date <= CURRENT_DATE "
        "GROUP BY DATE_TRUNC('month', payment_date) LIMIT 12",
        (view,),
        50,
    )
    assert "DATE_TRUNC" in plan.statement.upper()
    assert "NULLIF" in plan.statement.upper()


def test_sql_agent_returns_out_of_schema_on_no_data_response(monkeypatch):
    from types import SimpleNamespace

    from app.agents import sql_agent

    class _FakeGateway:
        def prompt(self, question, max_rows):
            return [{"role": "system", "content": "schema"}, {"role": "user", "content": question}]

        def execute(self, sql, max_rows):
            raise AssertionError("execute should not be called on NO_DATA response")

    class _FakeLLM:
        def invoke(self, messages):
            return SimpleNamespace(
                content="NO_DATA: لا يوجد في قاعدة البيانات حقل لتاريخ تأسيس الشركة."
            )

    monkeypatch.setattr(sql_agent, "query_gateway", lambda tenant_id: _FakeGateway())
    monkeypatch.setattr(sql_agent, "get_llm", lambda role="sql": _FakeLLM())
    monkeypatch.setattr(sql_agent, "active_provider", lambda cfg: "gemini")

    res = sql_agent.sql_agent_node({"question": "كم عمر الشركة", "tenant_id": "t1"})
    assert res["error"] == "out_of_schema"
    assert "تاريخ تأسيس" in res["answer"]
    assert "الصلاحيات" not in res["answer"]


def test_sql_agent_distinguishes_projection_failure_from_permission_denied(monkeypatch):
    from types import SimpleNamespace

    from app.agents import sql_agent
    from app.services.auth.security.gateway import ProjectionRejected

    class _FakeGateway:
        def prompt(self, question, max_rows):
            return [{"role": "system", "content": "schema"}, {"role": "user", "content": question}]

        def execute(self, sql, max_rows):
            raise ProjectionRejected("subquery_not_allowed")

    class _FakeLLM:
        def invoke(self, messages):
            return SimpleNamespace(content="SELECT (SELECT COUNT(*) FROM public.customer) AS c")

    monkeypatch.setattr(sql_agent, "query_gateway", lambda tenant_id: _FakeGateway())
    monkeypatch.setattr(sql_agent, "get_llm", lambda role="sql": _FakeLLM())
    monkeypatch.setattr(sql_agent, "active_provider", lambda cfg: "gemini")

    res = sql_agent.sql_agent_node({"question": "سؤال مركب", "tenant_id": "t1"})
    assert res["error"] == "query_generation_failed"
    assert "الصلاحيات" not in res["answer"]


def test_sql_projection_allows_top_customers_grouping_cast_offset_and_distinct():
    from app.agents.sql_catalog import CatalogColumn, CatalogEntry
    from app.services.auth.security.catalog_guard import GuardedView
    from app.services.auth.security.classification import FieldKind
    from app.services.auth.security.masking import OutputField
    from app.services.auth.security.sql_projection import (
        diagnose_projection_rejection,
        plan_projection,
    )

    customer_view = GuardedView(
        qualified="public.customer",
        catalog=CatalogEntry(
            view="customer",
            description="العملاء",
            columns=(
                CatalogColumn("customer_id", "integer", "معرف العميل"),
                CatalogColumn("first_name", "text", "الاسم الأول"),
                CatalogColumn("last_name", "text", "الاسم الأخير"),
                CatalogColumn("email", "text", "البريد الإلكتروني"),
                CatalogColumn("city", "text", "المدينة"),
            ),
            concepts=("customer",),
            source="setup_dynamic",
        ),
        fields=(
            OutputField("customer_id", FieldKind.PERSONAL_IDENTIFIER),
            OutputField("first_name", FieldKind.PERSON_NAME),
            OutputField("last_name", FieldKind.PERSON_NAME),
            OutputField("email", FieldKind.EMAIL),
            OutputField("city", FieldKind.UNCLASSIFIED),
        ),
        restricted=False,
        fingerprint="fp-customer",
    )
    payment_view = GuardedView(
        qualified="public.payment",
        catalog=CatalogEntry(
            view="payment",
            description="المدفوعات",
            columns=(
                CatalogColumn("payment_id", "integer", "معرف الدفع"),
                CatalogColumn("customer_id", "integer", "معرف العميل"),
                CatalogColumn("amount", "numeric", "المبلغ"),
                CatalogColumn("payment_date", "timestamp", "التاريخ"),
            ),
            concepts=("payment",),
            source="setup_dynamic",
        ),
        fields=(
            OutputField("payment_id", FieldKind.PERSONAL_IDENTIFIER),
            OutputField("customer_id", FieldKind.PERSONAL_IDENTIFIER),
            OutputField("amount", FieldKind.UNCLASSIFIED),
            OutputField("payment_date", FieldKind.UNCLASSIFIED),
        ),
        restricted=False,
        fingerprint="fp-payment",
    )
    views = (customer_view, payment_view)

    # 1. Top 10 customers with JOIN + GROUP BY customer_id/first_name/last_name + ORDER BY SUM()
    top_sql = (
        "SELECT c.customer_id, c.first_name, c.last_name, "
        "ROUND(CAST(SUM(p.amount) AS numeric), 2) AS total_spent "
        "FROM customer c JOIN payment p ON c.customer_id = p.customer_id "
        "GROUP BY c.customer_id, c.first_name, c.last_name "
        "ORDER BY SUM(p.amount) DESC LIMIT 10 OFFSET 0"
    )
    plan = plan_projection(top_sql, views, 50)
    field_kinds = {f.name: f.kind for f in plan.fields}
    assert field_kinds["customer_id"] is FieldKind.PERSONAL_IDENTIFIER
    assert field_kinds["first_name"] is FieldKind.PERSON_NAME
    assert field_kinds["total_spent"] is FieldKind.UNCLASSIFIED

    # 2. Safe SELECT DISTINCT on non-protected column
    distinct_plan = plan_projection("SELECT DISTINCT city FROM customer LIMIT 20", views, 50)
    assert distinct_plan.fields[0].name == "city"

    # 3. Protected PII & invalid constructs still rejected with exact structural reason codes
    assert (
        diagnose_projection_rejection("SELECT COUNT(*) FROM customer GROUP BY email", views)
        == "protected_column_in_group"
    )
    assert (
        diagnose_projection_rejection("SELECT DISTINCT email FROM customer", views)
        == "select_distinct_on_protected"
    )
    assert (
        diagnose_projection_rejection(
            "SELECT customer_id, amount FROM payment ORDER BY 1", views
        )
        == "order_by_positional_not_allowed"
    )
    assert (
        diagnose_projection_rejection(
            "SELECT CAST(amount AS regclass) FROM payment", views
        )
        == "cast_type_not_allowed"
    )
    assert (
        diagnose_projection_rejection("SELECT nonexistent_col FROM customer", views)
        == "unknown_column:nonexistent_col"
    )


def test_gateway_pg_error_classification_and_history_formatting():
    from types import SimpleNamespace

    from app.services.auth.security.gateway import QueryGateway

    assert QueryGateway._classify_pg_error(SimpleNamespace(sqlstate="42803")) == "pg_grouping_error"
    assert (
        QueryGateway._classify_pg_error(SimpleNamespace(sqlstate="42703"))
        == "pg_undefined_column"
    )
    assert (
        QueryGateway._classify_pg_error(SimpleNamespace(sqlstate="22012"))
        == "pg_division_by_zero"
    )
    assert QueryGateway._classify_pg_error(SimpleNamespace(sqlstate="99999")) is None

    history_block = QueryGateway._format_recent_history([
        {"role": "user", "content": "من هم أفضل 10 عملاء؟"},
        {"role": "assistant", "content": "إليك قائمة أفضل 10 عملاء بناءً على إجمالي المدفوعات."},
    ])
    assert "سياق المحادثة المختصر" in history_block
    assert "أفضل 10 عملاء" in history_block


def test_supervisor_routes_top_customers_to_analyst_pipeline():
    from app.agents.supervisor import _deterministic_route_plan, decide_route

    # القوائم والترتيب البسيط تجيبها sql_agent مباشرة دون إحصاءات غير مطلوبة
    assert decide_route("من هم أفضل 10 عملاء؟") == "sql_agent"
    route, plan = _deterministic_route_plan("من هم أفضل 10 عملاء؟")
    assert route == "sql_agent"
    assert plan == ["sql_agent", "reporter_agent"]
    # التحليل الصريح فقط يمر عبر analyst_agent
    assert decide_route("حلّل وقارن أفضل 10 عملاء") == "analyst_agent"


def test_group_by_select_alias_and_decimal_amounts_not_masked_as_phone():
    from app.services.auth.security.masking import redact_text
    from app.services.auth.security.sql_projection import plan_projection

    views = (_make_view("payment", ["customer_id", "amount", "payment_date"]),)
    plan = plan_projection(
        "SELECT TO_CHAR(payment_date, 'YYYY-MM') AS month_key, "
        "SUM(amount) AS total_amount FROM payment GROUP BY month_key ORDER BY month_key",
        views,
        50,
    )
    assert [f.name for f in plan.fields] == ["month_key", "total_amount"]

    # Financial decimals must not be masked as phone numbers, while real phones stay masked.
    assert redact_text("22827.72") == "22827.72"
    assert redact_text("19425.30") == "19425.30"
    assert redact_text("555.123.4567") == "***"
    assert redact_text("+967 777 123 456") == "***"
    assert redact_text("050-123-4567") == "***"


def test_release_unmasked_business_rows_keeps_names_and_blocks_secrets():
    import pytest

    from app.services.auth.security.classification import FieldKind
    from app.services.auth.security.gateway import _release_unmasked_business_rows
    from app.services.auth.security.masking import OutputField
    from app.services.onboarding.governance.identity import AuthorizationError

    fields = (
        OutputField("first_name", FieldKind.UNCLASSIFIED),
        OutputField("last_name", FieldKind.UNCLASSIFIED),
        OutputField("email", FieldKind.UNCLASSIFIED),
        OutputField("total_spent", FieldKind.UNCLASSIFIED),
    )
    released = _release_unmasked_business_rows(
        fields,
        ("first_name", "last_name", "email", "total_spent"),
        [("KARL", "SEAL", "karl.seal@sakilacustomer.org", 221.55)],
    )
    assert released == [{
        "first_name": "KARL",
        "last_name": "SEAL",
        "email": "karl.seal@sakilacustomer.org",
        "total_spent": 221.55,
    }]

    with pytest.raises(AuthorizationError):
        _release_unmasked_business_rows(
            (OutputField("password", FieldKind.SECRET),),
            ("password",),
            [("secret_hash",)],
        )


def test_sql_projection_allows_schema_qualified_columns():
    from app.services.auth.security.sql_projection import plan_projection

    views = (
        _make_view("customer", ["customer_id", "first_name", "last_name"]),
        _make_view("payment", ["payment_id", "customer_id", "amount"]),
    )
    sql = (
        "SELECT public.customer.customer_id, public.customer.first_name, "
        "SUM(public.payment.amount) AS total_spent "
        "FROM public.customer JOIN public.payment "
        "ON public.customer.customer_id = public.payment.customer_id "
        "GROUP BY public.customer.customer_id, public.customer.first_name "
        "ORDER BY total_spent DESC LIMIT 10"
    )
    plan = plan_projection(sql, views, 50)
    assert [f.name for f in plan.fields] == ["customer_id", "first_name", "total_spent"]
