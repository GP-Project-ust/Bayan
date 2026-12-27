"""One server-selected source and one checked, masked result per SQL operation."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from time import monotonic, perf_counter
from uuid import UUID, uuid4

import psycopg

from app.agents.sql_catalog import CatalogColumn, CatalogEntry, get_catalog
from app.core.config import get_settings
from app.services.auth.resource_scope import ResourceAuthorization
from app.services.auth.roles import resolve_allowed_views
from app.services.auth.tenant_scope import TenantContext, _valid_identifier
from app.services.onboarding.governance.identity import Principal
from app.services.onboarding.indexing import PgVectorSemanticRepository, SemanticIndexRepository

from .catalog_guard import GuardedView, guarded_catalog
from .classification import FieldKind, classify_field
from .grants import RestrictedGrantStore
from .masking import DataMaskingEngine, OutputField, denied, redact_text
from .policy import SecurityPolicyEngine
from .sql_projection import Projection, diagnose_projection_rejection, plan_projection


def _normalized_arabic_tokens(text: str) -> set[str]:
    """Normalize Arabic spelling so intent matching never depends on diacritics.

    ``ة`` folds to ``ه`` and ``ى`` to ``ي``; a leading ``ال`` is dropped so
    ``الرسوم`` and ``رسوم`` match the same term. Punctuation is a separator,
    not part of a token.
    """
    cleaned = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", str(text or "").casefold())
    cleaned = cleaned.translate(
        str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه"})
    )
    tokens = {
        token
        for token in re.split(r"[\s.,،؛:!?؟()\[\]{}\"'«»]+", cleaned)
        if token
    }
    stems = set()
    for token in tokens:
        for prefix in ("وال", "فال", "بال", "كال", "لل"):
            if token.startswith(prefix) and len(token) > len(prefix) + 2:
                token = token[len(prefix):]
                break
        if token.startswith("ال") and len(token) > 4:
            token = token[2:]
        # Preposition "لـ" attached to a word: «لعدد» → «عدد».
        if token.startswith("ل") and len(token) > 3:
            token = token[1:]
        stems.add(token)
    return stems


_FINANCE_TERMS = frozenset({
    "رسوم", "سداد", "مسدد", "مدفوع", "متاخر", "متاخرين", "متاخره", "مديون",
    "مديونين", "مديونيه", "مالي", "ماليه", "متبقي", "مستحقات", "فواتير",
    "outstanding", "fees", "fee", "payment", "payments",
})
_GENDER_TERMS = frozenset({
    "ذكر", "ذكور", "انثي", "اناث", "انثيين", "جنس", "male", "males", "female",
    "females", "gender",
})
_STUDENT_TERMS = frozenset({"طالب", "طلاب", "طالبه", "طلبه", "student", "students"})
_COUNT_TERMS = frozenset({
    "عدد", "كم", "احصاء", "احصائي", "احصائيه", "تعداد", "نسبه", "اجمالي",
    "count", "total",
})
_PROGRAM_TERMS = frozenset({
    "برنامج", "برامج", "كليه", "كليات", "تخصص", "تخصصات", "program", "programs",
})
# Quantifiers such as «كل برنامج» describe scope, never a program name.
_SCOPE_TERMS = frozenset({
    "كل", "لكل", "بكل", "الكل", "جميع", "لجميع", "بجميع", "جميعا",
    "كافه", "لكافه", "بكافه", "كافة", "all", "every", "each",
})


def _escape_like(value: str) -> str:
    return (
        value.replace("\\", "\\\\").replace("'", "''")
        .replace("%", "\\%").replace("_", "\\_")
    )


def _program_filter(question: str, *, student_pattern: bool = False) -> str:
    """Extract a program name without ever treating a gender/count word as one."""
    pattern = (
        r"(?:الطلاب|طلاب|الطالب|طالب)\s+(?:(?:في|قسم|برنامج|تخصص)\s+)?(.+)$"
        if student_pattern
        else r"(?:في|داخل|ضمن)\s+(?:(?:قسم|برنامج|تخصص|كلية)\s+)?(.+)$"
    )
    match = re.search(pattern, question.strip())
    if not match:
        return ""
    value = match.group(1).strip(" \t\r\n،,؛:.؟?!")
    if not value:
        return ""
    value = re.sub(r"^(?:في|قسم|برنامج|تخصص|التخصص)\s+", "", value).strip()
    if not value:
        return ""
    value_tokens = _normalized_arabic_tokens(value)
    if value_tokens & _SCOPE_TERMS:
        return ""
    if value_tokens & (_GENDER_TERMS | _COUNT_TERMS | _FINANCE_TERMS):
        return ""
    return _escape_like(value)


_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class QuerySource:
    """Returned only by the trusted tenant connector, never by graph state or HTTP."""

    tenant_id: str
    source_id: str
    repository: SemanticIndexRepository | None = field(repr=False)
    connect: Callable[[], psycopg.Connection] = field(repr=False)


def configured_source(context: TenantContext) -> QuerySource:
    """Single-tenant deployment. Multi-tenant applications supply their own resolver."""
    cfg = get_settings()
    if cfg.catalog_source == "static_v1" and context.tenant_id == cfg.catalog_tenant_id:
        return QuerySource(
            context.tenant_id, "static_v1", None,
            partial(psycopg.connect, _active_university_dsn(cfg), connect_timeout=3),
        )
    tenant = os.getenv("BAYAN_QUERY_TENANT_ID")
    source_id = os.getenv("BAYAN_QUERY_SOURCE_ID")
    reader = os.getenv("BAYAN_QUERY_READER_DSN")
    if (
        cfg.catalog_source in {"auto", "semantic_v2"}
        and tenant == context.tenant_id
        and _valid_identifier(source_id)
        and reader
        and reader != cfg.database_url
    ):
        return QuerySource(
            tenant, source_id, PgVectorSemanticRepository(),
            partial(psycopg.connect, reader, connect_timeout=3),
        )
    setup_dsn = _setup_configured_dsn(context.tenant_id)
    if setup_dsn and setup_dsn != cfg.database_url:
        return QuerySource(
            context.tenant_id, "setup_dynamic", None,
            partial(psycopg.connect, setup_dsn, connect_timeout=10),
        )
    raise denied()


def _demo(context: TenantContext, source: QuerySource) -> tuple[GuardedView, ...]:
    cfg = get_settings()
    if (
        source.source_id != "static_v1" or cfg.catalog_source != "static_v1"
        or context.tenant_id != cfg.catalog_tenant_id
    ):
        raise denied()
    allowed = resolve_allowed_views(context.roles, context.allowed_views)
    return tuple(
        GuardedView(
            "public." + entry.view, entry,
            tuple(OutputField(c.name, classify_field({"name": c.name}).kind)
                  for c in entry.columns),
            False, "static_v1",
        )
        for entry in get_catalog(allowed, tenant_id=context.tenant_id)
        if entry.source == "static_v1"
    )


@dataclass(frozen=True)
class ReleasedQuery:
    rows: list[dict] = field(repr=False)
    truncated: bool
    preview: str
    report_scope: str = field(default="", repr=False)


def _read(source: QuerySource, plan: Projection) -> ReleasedQuery:
    with source.connect() as conn, conn.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '15s'")
        cur.execute("SET LOCAL search_path = pg_catalog")
        for relation in plan.relations:
            cur.execute(
                """
                SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = %s AND c.relname = %s
                """, tuple(relation.split(".")),
            )
            allowed_kinds = (
                (("v",), ("m",), ("r",), ("p",))
                if source.source_id == "setup_dynamic"
                else (("v",), ("m",))
            )
            if cur.fetchone() not in allowed_kinds:
                raise denied()
        cur.execute(plan.statement)
        names = tuple(column.name for column in cur.description)
        rows = cur.fetchmany(plan.max_rows + 1)
        if source.source_id == "setup_dynamic":
            safe = _release_unmasked_business_rows(plan.fields, names, rows[:plan.max_rows])
        else:
            safe = DataMaskingEngine.release(plan.fields, names, rows[:plan.max_rows])
        return ReleasedQuery(safe, len(rows) > plan.max_rows, plan.preview)


def _release_unmasked_business_rows(
    fields: tuple[OutputField, ...],
    names: tuple[str, ...],
    rows: list[tuple],
) -> list[dict]:
    """Release authorized business values without PII masking while still blocking SECRET."""
    if len(fields) != len(names) or any(f.name != n for f, n in zip(fields, names, strict=True)):
        raise denied()
    if any(f.kind is FieldKind.SECRET for f in fields):
        raise denied()
    released: list[dict] = []
    for row in rows:
        if len(row) != len(fields):
            raise denied()
        item: dict = {}
        for field_def, value in zip(fields, row, strict=True):
            if isinstance(value, UUID):
                item[field_def.name] = str(value)
            else:
                item[field_def.name] = value
        released.append(item)
    return released


class ProjectionRejected(ValueError):
    """Only a rejected SQL proposal can trigger regeneration."""


class QueryGateway:
    def __init__(
        self, principal: Principal, grants: RestrictedGrantStore,
        resolver: Callable[[TenantContext], QuerySource] = configured_source,
        *, request_id: UUID | None = None, scene_id: str | None = None,
    ):
        self.context = ResourceAuthorization().require_chat(principal)
        self._request_id = request_id or uuid4()
        self._grants = grants
        self._resolver = resolver
        self._prompt_scope = None
        self.scene_id = scene_id

    def _snapshot(self) -> tuple[QuerySource, tuple[GuardedView, ...]]:
        source = self._resolver(self.context)
        if not isinstance(source, QuerySource) or not _valid_identifier(source.source_id):
            raise denied()
        self.context.require_tenant(source.tenant_id)
        access = self._grants.load(self.context, source_id=source.source_id)
        if source.source_id == "setup_dynamic":
            views = _dynamic_setup_views(self.context, source)
        elif source.repository is None:
            views = _demo(self.context, source)
        else:
            views = guarded_catalog(
                self.context, source_id=source.source_id, repository=source.repository,
                engine=SecurityPolicyEngine(access=access), masking=True,
            )
        if not views:
            raise denied()
        if self.scene_id is not None:
            views = tuple(view for view in views if view.catalog.view == self.scene_id)
            if not views:
                raise denied()
        return source, views

    def mock_scene_sql(self, question: str, max_rows: int) -> str:
        """توليد استعلام حتمي من المشاهد المسموحة في وضع المزوّد التجريبي.

        لا يُستخدم في مزوّد حقيقي؛ يضمن أن اختبار الواجهة بمزوّد mock يمرّ
        عبر بوابة الصلاحيات والتقنيع نفسها بدل إجابة ثابتة لمشهد آخر.
        """
        _, views = self._snapshot()
        if not views:
            raise denied()
        tokens = _normalized_arabic_tokens(question)

        def names_of(view) -> set[str]:
            return {column.name.casefold() for column in view.catalog.columns}

        def find_view(*required: str, exclude: frozenset[str] = frozenset()):
            for candidate in views:
                names = names_of(candidate)
                if set(required).issubset(names) and not names.intersection(exclude):
                    return candidate
            return None

        has_student = bool(tokens & _STUDENT_TERMS)
        has_finance = bool(tokens & _FINANCE_TERMS)
        has_gender = bool(tokens & _GENDER_TERMS)

        # A financial breakdown by gender needs a join the authorized views do
        # not expose. Refuse instead of returning one side as if it were both.
        if has_finance and has_gender:
            raise ProjectionRejected("Financial breakdown by gender is unavailable")

        # 1) Demographic totals. Counts are public; the gender column itself is
        # protected, so only aggregate count columns are queried.
        if has_gender:
            stats = find_view("male_count", "female_count")
            if stats is not None:
                program = _program_filter(question)
                where = (
                    f" WHERE program_name ILIKE '%{program}%'"
                    if program and "program_name" in names_of(stats) else ""
                )
                return (
                    "SELECT COALESCE(SUM(male_count), 0) AS male_students, "
                    "COALESCE(SUM(female_count), 0) AS female_students, "
                    "ROUND(100.0 * SUM(female_count) / "
                    "COALESCE(SUM(male_count) + SUM(female_count), 1), 2) "
                    "AS female_percentage "
                    f"FROM {stats.catalog.view}{where}"
                )
            raise ProjectionRejected("No authorized view exposes gender counts")

        # 2) Financial questions. ``إجمالي`` is a total word, not ``مالي``;
        # intent uses normalized tokens so it can never trigger this branch.
        if has_finance:
            fees = find_view("outstanding")
            if fees is None:
                raise ProjectionRejected("No authorized view exposes outstanding amounts")
            names = names_of(fees)
            program = _program_filter(question)
            clauses = ["outstanding > 0"]
            if program and "program_name" in names:
                clauses.append(f"program_name ILIKE '%{program}%'")
            where = " WHERE " + " AND ".join(clauses)
            if has_student and tokens & {"عدد", "كم", "count"}:
                return (
                    f"SELECT COUNT(*) AS overdue_students FROM {fees.catalog.view}{where}"
                )
            if tokens & {"اجمالي", "مجموع", "total", "sum"}:
                return (
                    "SELECT COALESCE(SUM(outstanding), 0) AS total_outstanding "
                    f"FROM {fees.catalog.view}{where}"
                )
            selected = [
                name for name in ("roll_number", "student_name", "program_name", "outstanding")
                if name in names
            ]
            return (
                f"SELECT {', '.join(selected)} FROM {fees.catalog.view}{where} "
                f"ORDER BY outstanding DESC LIMIT {max_rows}"
            )

        # 3) Student counts grouped by program.
        if has_student and tokens & _COUNT_TERMS:
            stats = find_view("student_count", "program_name")
            if stats is not None:
                program = _program_filter(question, student_pattern=True)
                where = f" WHERE program_name ILIKE '%{program}%'" if program else ""
                return (
                    "SELECT program_name, SUM(student_count) AS student_count "
                    f"FROM {stats.catalog.view}{where} GROUP BY program_name "
                    f"ORDER BY program_name LIMIT {max_rows}"
                )

        # 4) Student lists must never borrow the fees view merely because it
        # also carries student names and programs.
        if has_student:
            profile = find_view(
                "student_name", "program_name",
                exclude=frozenset({"total_amount", "total_paid", "outstanding"}),
            )
            if profile is not None:
                names = names_of(profile)
                program = _program_filter(question, student_pattern=True)
                where = (
                    f" WHERE program_name ILIKE '%{program}%'"
                    if program and "program_name" in names else ""
                )
                selected = [
                    name for name in ("roll_number", "student_name", "program_name")
                    if name in names
                ]
                return (
                    f"SELECT {', '.join(selected)} FROM {profile.catalog.view}"
                    f"{where} LIMIT {max_rows}"
                )

        # 5) Program and specialty names.
        if tokens & _PROGRAM_TERMS:
            stats = find_view("program_name", "student_count")
            if stats is not None:
                # GROUP BY is accepted by the projection gate; SELECT DISTINCT is not.
                return (
                    f"SELECT program_name FROM {stats.catalog.view} "
                    f"GROUP BY program_name ORDER BY program_name LIMIT {max_rows}"
                )

        # Never guess by choosing the first authorized view in mock mode.
        raise ProjectionRejected("No deterministic intent matched an authorized view")

    @staticmethod
    def _report_scope(source, views) -> str:
        return json.dumps(
            {"source": source.source_id, "views": [asdict(view) for view in views]},
            ensure_ascii=False, sort_keys=True, default=str,
        )

    def report_scope(self) -> str:
        """Live policy snapshot for downloads; never queries business data."""
        source, views = self._snapshot()
        return self._report_scope(source, views)

    @staticmethod
    def _format_recent_history(history: list[dict] | None) -> str:
        if not history:
            return ""
        turns = [
            t for t in history
            if isinstance(t, dict) and t.get("role") in ("user", "assistant")
        ][-4:]
        lines: list[str] = []
        for turn in turns:
            role = "المستخدم" if turn.get("role") == "user" else "بيان"
            content = redact_text(str(turn.get("content", "")).strip())[:320]
            if content:
                lines.append(f"- {role}: {content}")
        if not lines:
            return ""
        return "\nسياق المحادثة المختصر (للأسئلة التتابعية فقط):\n" + "\n".join(lines)

    def prompt(
        self, question: str, max_rows: int, *, history: list[dict] | None = None,
    ) -> list[dict[str, str]]:
        started = perf_counter()
        try:
            source, views = self._snapshot()
            self._prompt_scope = (source.source_id, views)
            semantic_boost = (
                _semantic_vector_table_scores(self.context.tenant_id, question)
                if source.source_id == "setup_dynamic" and len(views) > 20
                else {}
            )
            prompt_views = _select_prompt_views(
                question, views, semantic_scores=semantic_boost,
            )
            schema = _format_prompt_schema(prompt_views, compact=len(views) > 30)
            fk_hint = (
                _format_join_graph(self.context.tenant_id, self.context.allowed_views, prompt_views)
                if source.source_id == "setup_dynamic"
                else ""
            )
            val_hint = (
                _format_reference_values(self.context.tenant_id, prompt_views)
                if source.source_id == "setup_dynamic"
                else ""
            )
            full_schema = "\n".join(part for part in (schema, fk_hint, val_hint) if part)
            if redact_text(full_schema) != full_schema:
                full_schema = schema
                if redact_text(full_schema) != full_schema:
                    raise denied()
            history_block = self._format_recent_history(history)
            return [
                {"role": "system", "content": (
                    "أنت خبير استعلامات PostgreSQL للقراءة فقط في منصة «بيان».\n"
                    "قواعد توليد SQL:\n"
                    "1. اكتب عبارة SELECT أو WITH غير تكرارية واحدة فقط بلا شرح "
                    f"أو Markdown، بحد أقصى {max_rows} صفًا "
                    "(استخدم LIMIT مناسبًا مثل LIMIT 10 عند طلب «أفضل 10»).\n"
                    "2. التزم بأسماء الجداول والأعمدة حرفيًا (يُمنع SELECT *)، "
                    "واستخدم JOIN ... ON صريحًا بدون USING.\n"
                    "3. في الأسئلة التحليلية (مثل «أفضل العملاء»، «أكثر المبيعات»، "
                    "«أعلى الأداء»، «المبيعات الشهرية»): اشتقّ المؤشر من الجداول "
                    "عبر SUM وCOUNT وAVG وGROUP BY وORDER BY ودوال التاريخ الآمنة "
                    "(EXTRACT، DATE_TRUNC، TO_CHAR، CURRENT_DATE، INTERVAL، "
                    "COALESCE، NULLIF، ROUND) بدل الاعتذار، بأسماء مستعارة (AS).\n"
                    "4. تجنب الاستعلامات الفرعية المتداخلة وORDER BY 1 "
                    "والفرز أو التصفية على الأعمدة الحساسة (email/phone).\n"
                    "5. أعد سطرًا يبدأ بـ NO_DATA: فقط إذا كانت المعلومة غائبة "
                    "فعليًا ولا يمكن اشتقاقها من الجداول (مثل تاريخ تأسيس الشركة)، "
                    "متبوعًا بتوضيح عربي مختصر.\n"
                    f"{full_schema}{history_block}"
                )},
                {"role": "user", "content": redact_text(question)},
            ]
        except Exception:
            self._record("denied", started)
            raise denied() from None

    def _record(
        self,
        decision: str,
        started: float,
        count: int = 0,
        plan=None,
        *,
        reason: str | None = None,
    ) -> None:
        self._grants.audit.record(
            self.context, "sql.query", decision, request_id=self._request_id,
            plan=plan, rows_count=count, started=started,
        )
        # Logger receives only server IDs, counters, and value-free structural codes.
        if reason:
            _log.info(
                "sql_access tenant=%s actor=%s decision=%s reason=%s rows=%d",
                self.context.tenant_id, self.context.user_id, decision, reason, count,
            )
        else:
            _log.info(
                "sql_access tenant=%s actor=%s decision=%s rows=%d",
                self.context.tenant_id, self.context.user_id, decision, count,
            )

    @staticmethod
    def _classify_pg_error(exc: psycopg.Error) -> str | None:
        sqlstate = getattr(exc, "sqlstate", None) or ""
        return {
            "42703": "pg_undefined_column",
            "42803": "pg_grouping_error",
            "42883": "pg_undefined_function",
            "42P01": "unknown_table",
            "42702": "ambiguous_column",
            "42601": "sql_syntax_error",
            "22P02": "pg_datatype_mismatch",
            "42804": "pg_datatype_mismatch",
            "22012": "pg_division_by_zero",
        }.get(sqlstate)

    def execute(self, sql: str, max_rows: int) -> ReleasedQuery:
        started = perf_counter()
        reject_reason: str | None = None
        try:
            source, views = self._snapshot()
            if self._prompt_scope is not None and self._prompt_scope != (source.source_id, views):
                raise denied()
            try:
                plan = plan_projection(sql, views, max_rows)
            except PermissionError:
                reject_reason = diagnose_projection_rejection(sql, views, max_rows)
                raise ProjectionRejected(reject_reason) from None
            try:
                result = _read(source, plan)
            except psycopg.Error as exc:
                pg_reason = self._classify_pg_error(exc)
                if pg_reason:
                    reject_reason = pg_reason
                    raise ProjectionRejected(pg_reason) from None
                raise
            # Recheck even after a successful read. Never release results on a stale
            # session, revocation, source switch or a changed authorization snapshot.
            current, latest = self._snapshot()
            if source.source_id != current.source_id or views != latest:
                raise denied()
        except ProjectionRejected as exc:
            self._record("rejected", started, reason=reject_reason or str(exc)[:64])
            raise
        except Exception:
            self._record("denied", started)
            raise denied() from None
        self._record("allowed", started, len(result.rows), plan)
        return replace(result, report_scope=self._report_scope(source, views))

def _active_university_dsn(cfg) -> str:
    from app.services.setup.service import resolve_active_database_url

    try:
        return resolve_active_database_url()
    except Exception:  # noqa: BLE001
        return cfg.odoo_database_url


def _setup_configured_dsn(tenant_id: str) -> str:
    """إرجاع رابط قاعدة البيانات المضبوط في معالج /setup إن وُجد (مشفّر بـ AEAD)."""
    from app.services.setup.service import create_setup_service

    try:
        svc = create_setup_service()
        rec = svc._safe_load()
        if not rec or not rec.get("db_host") or not rec.get("db_name"):
            return ""
        return svc.resolve_active_database_url(tenant_id=tenant_id)
    except Exception:  # noqa: BLE001
        return ""


_SETUP_SCHEMA_CACHE_LOCK = threading.RLock()
_SETUP_SCHEMA_CACHE: dict[tuple[str, tuple[str, ...]], tuple[float, tuple[GuardedView, ...]]] = {}
_SETUP_FK_CACHE: dict[
    tuple[str, tuple[str, ...]], tuple[tuple[str, str, str, str], ...]
] = {}
_ONBOARDING_ENRICH_CACHE: dict[str, tuple[float, dict[str, dict]]] = {}
_SETUP_SCHEMA_TTL_SECONDS = 300.0
_ONBOARDING_ENRICH_TTL_SECONDS = 60.0


def invalidate_setup_schema_cache(tenant_id: str | None = None) -> None:
    """إبطال كاش استبطان مخطط قاعدة المؤسسة فور تحديث إعدادات الاتصال أو التهيئة الذكية."""
    with _SETUP_SCHEMA_CACHE_LOCK:
        if tenant_id is None:
            _SETUP_SCHEMA_CACHE.clear()
            _SETUP_FK_CACHE.clear()
            _ONBOARDING_ENRICH_CACHE.clear()
            return
        for key in [k for k in _SETUP_SCHEMA_CACHE if k[0] == tenant_id]:
            _SETUP_SCHEMA_CACHE.pop(key, None)
        for key in [k for k in _SETUP_FK_CACHE if k[0] == tenant_id]:
            _SETUP_FK_CACHE.pop(key, None)
        _ONBOARDING_ENRICH_CACHE.pop(tenant_id, None)


def _dynamic_setup_views(
    context: TenantContext, source: QuerySource
) -> tuple[GuardedView, ...]:
    """استبطان ديناميكي عام لقاعدة PostgreSQL المضبوطة في /setup مع كاش TTL (5 دقائق)."""
    requested_allowed = tuple(
        sorted({v.strip() for v in (context.allowed_views or ()) if v.strip()})
    )
    cache_key = (context.tenant_id, requested_allowed)
    now = monotonic()
    with _SETUP_SCHEMA_CACHE_LOCK:
        cached = _SETUP_SCHEMA_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < _SETUP_SCHEMA_TTL_SECONDS:
            return cached[1]

    try:
        with source.connect() as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '15s'")
            cur.execute(
                """
                SELECT t.table_name,
                       t.table_type,
                       COALESCE(pg_catalog.obj_description(c.oid, 'pg_class'), '')
                FROM information_schema.tables t
                LEFT JOIN pg_catalog.pg_class c
                  ON c.relname = t.table_name
                LEFT JOIN pg_catalog.pg_namespace n
                  ON n.oid = c.relnamespace AND n.nspname = t.table_schema
                WHERE t.table_schema = 'public'
                  AND t.table_type IN ('VIEW', 'BASE TABLE')
                ORDER BY t.table_type DESC, t.table_name ASC
                LIMIT 5000
                """
            )
            objs = cur.fetchall()
            views_list = [name for name, ttype, _ in objs if ttype == "VIEW"]
            tables_list = [name for name, ttype, _ in objs if ttype == "BASE TABLE"]
            comments_map = {name: (desc or "").strip() for name, _, desc in objs}
            target_names = views_list + tables_list
            if requested_allowed:
                allowed_set = set(requested_allowed)
                # Fail-closed: if explicit allowed_views were set, never fall back to all tables.
                target_names = [n for n in (views_list + tables_list) if n in allowed_set]
            if not target_names:
                return ()
            cur.execute(
                """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = ANY(%s)
                ORDER BY table_name, ordinal_position
                """,
                (target_names,),
            )
            cols_by_rel: dict[str, list[tuple[str, str]]] = {}
            for rel, col, dtype in cur.fetchall():
                cols_by_rel.setdefault(rel, []).append((col, dtype))
            fk_edges: list[tuple[str, str, str, str]] = []
            try:
                cur.execute(
                    """
                    SELECT src.relname, sa.attname, tgt.relname, ta.attname
                    FROM pg_catalog.pg_constraint con
                    JOIN pg_catalog.pg_class src ON src.oid = con.conrelid
                    JOIN pg_catalog.pg_namespace sn ON sn.oid = src.relnamespace
                    JOIN pg_catalog.pg_class tgt ON tgt.oid = con.confrelid
                    JOIN pg_catalog.pg_namespace tn ON tn.oid = tgt.relnamespace
                    JOIN pg_catalog.pg_attribute sa
                      ON sa.attrelid = con.conrelid AND sa.attnum = con.conkey[1]
                    JOIN pg_catalog.pg_attribute ta
                      ON ta.attrelid = con.confrelid AND ta.attnum = con.confkey[1]
                    WHERE con.contype = 'f'
                      AND sn.nspname = 'public'
                      AND tn.nspname = 'public'
                      AND array_length(con.conkey, 1) = 1
                      AND src.relname = ANY(%s)
                      AND tgt.relname = ANY(%s)
                    LIMIT 2000
                    """,
                    (target_names, target_names),
                )
                fk_edges = [
                    (str(s), str(sc), str(t), str(tc))
                    for s, sc, t, tc in cur.fetchall()
                ]
            except Exception:  # noqa: BLE001
                fk_edges = []
    except Exception:  # noqa: BLE001
        return ()

    enrichment = _load_onboarding_enrichment(context.tenant_id)
    result: list[GuardedView] = []
    for name in target_names:
        cols = cols_by_rel.get(name) or []
        if not cols:
            continue
        catalog_cols = tuple(
            CatalogColumn(cname, dtype, cname) for cname, dtype in cols
        )
        meta = enrichment.get(name.lower(), {})
        ar_desc = meta.get("description_ar") or meta.get("label_ar") or ""
        desc = ar_desc or comments_map.get(name) or f"مصدر بيانات PostgreSQL عام: {name}"
        concepts_list: list[str] = [name]
        for term in meta.get("concepts", ()):
            if term and term not in concepts_list:
                concepts_list.append(term)
        entry = CatalogEntry(
            view=name,
            description=desc,
            columns=catalog_cols,
            concepts=tuple(concepts_list),
            source="setup_dynamic",
        )
        output_fields = tuple(
            OutputField(
                c.name,
                FieldKind.SECRET
                if classify_field({"name": c.name}).kind is FieldKind.SECRET
                else FieldKind.UNCLASSIFIED,
            )
            for c in catalog_cols
        )
        result.append(
            GuardedView(
                "public." + name,
                entry,
                output_fields,
                False,
                "setup_dynamic",
            )
        )
    frozen = tuple(result)
    if frozen:
        with _SETUP_SCHEMA_CACHE_LOCK:
            _SETUP_SCHEMA_CACHE[cache_key] = (monotonic(), frozen)
            _SETUP_FK_CACHE[cache_key] = tuple(fk_edges)
    return frozen


def discover_setup_relations(tenant_id: str) -> list[dict[str, str]]:
    """اكتشاف المشاهد والجداول الحقيقية في قاعدة بيانات /setup لغرض منح الصلاحيات."""
    setup_dsn = _setup_configured_dsn(tenant_id)
    if not setup_dsn:
        return []
    cfg = get_settings()
    if setup_dsn == cfg.database_url:
        return []
    try:
        with psycopg.connect(setup_dsn, connect_timeout=10) as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '15s'")
            cur.execute(
                """
                SELECT t.table_name,
                       t.table_type,
                       COALESCE(pg_catalog.obj_description(c.oid, 'pg_class'), '')
                FROM information_schema.tables t
                LEFT JOIN pg_catalog.pg_class c
                  ON c.relname = t.table_name
                LEFT JOIN pg_catalog.pg_namespace n
                  ON n.oid = c.relnamespace AND n.nspname = t.table_schema
                WHERE t.table_schema = 'public'
                  AND t.table_type IN ('VIEW', 'BASE TABLE')
                ORDER BY t.table_type DESC, t.table_name ASC
                LIMIT 100
                """
            )
            rows = cur.fetchall()
    except Exception:  # noqa: BLE001
        return []

    relations: list[dict[str, str]] = []
    for name, table_type, desc in rows:
        clean_name = str(name or "").strip()
        if not clean_name:
            continue
        kind_ar = "مشهد" if table_type == "VIEW" else "جدول"
        label = (desc or "").strip() or f"{clean_name} ({kind_ar})"
        relations.append({"id": clean_name, "name_ar": label})
    return relations


_ARABIC_TO_SCHEMA_KEYWORDS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("طالب", "طلاب", "طلبه", "طالبات", "طالبه", "الدارسين"),
        ("student", "op_student", "enrollment", "admission"),
    ),
    (
        ("تخصص", "تخصصات", "برنامج", "برامج", "مسار", "قسم", "اقسام", "كليه", "كليات"),
        ("course", "op_course", "program", "department", "op_department", "major"),
    ),
    (
        ("دفعه", "دفعات", "فوج", "فصل", "فصول", "عام", "سنه", "مستوى"),
        ("batch", "op_batch", "academic", "term", "semester", "year"),
    ),
    (
        ("ماده", "مواد", "مقرر", "مقررات", "منهج"),
        ("subject", "op_subject", "course"),
    ),
    (
        ("درجه", "درجات", "اختبار", "اختبارات", "امتحان", "نتيجه", "نتائج", "معدل", "نجاح", "رسوب"),
        ("exam", "op_exam", "mark", "grade", "result", "assessment", "gpa"),
    ),
    (
        ("حضور", "غياب", "محاضره", "محاضرات", "جدول"),
        ("attendance", "op_attendance", "session", "timetable"),
    ),
    (
        ("رسوم", "قسط", "اقساط", "مدفوعات", "فاتوره", "فواتير", "متاخرات", "رصيد", "ماليه"),
        ("fee", "fees", "invoice", "account_move", "payment", "tuition"),
    ),
    (
        ("استاذ", "اساتذه", "دكتور", "مدرس", "محاضر", "موظف", "موظفين", "هيئه"),
        ("faculty", "op_faculty", "teacher", "employee", "hr_employee"),
    ),
    (
        ("قبول", "تسجيل", "متقدم", "طلب"),
        ("admission", "op_admission", "register", "enrollment"),
    ),
    (
        ("مكتبه", "كتاب", "كتب", "اعاره"),
        ("library", "media", "book"),
    ),
)

_PLUMBING_PREFIXES = (
    "ir_", "bus_", "mail_", "base_", "web_", "res_config_", "auth_", "digest_",
    "fetchmail_", "iap_", "report_", "sms_", "utm_", "wizard_", "rel_",
)
_DOMAIN_PREFIXES = ("op_", "v_", "edu_", "uni_", "acad_")
_PRIORITY_COL_EXACT = {
    "id", "name", "code", "state", "status", "active", "gender", "type", "email", "phone",
}
_PRIORITY_COL_PARTS = (
    "student", "course", "program", "batch", "dept", "department",
    "faculty", "amount", "total", "count", "grade", "mark", "date",
)


def _select_prompt_views(
    question: str,
    views: tuple[GuardedView, ...],
    *,
    max_views: int = 35,
    semantic_scores: dict[str, int] | None = None,
) -> tuple[GuardedView, ...]:
    """Select relevant tables/views for the SQL prompt without shrinking projection scope."""
    if len(views) <= max_views:
        # Keep the full authorized relational schema when it fits in prompt budget so
        # cross-table joins (e.g. customer + payment) are never starved of related tables.
        return views
    question_folded = question.casefold()
    question_tokens = _normalized_arabic_tokens(question)
    matching_views = tuple(
        view for view in views
        if any(
            concept.casefold() in question_folded
            or bool(_normalized_arabic_tokens(concept) & question_tokens)
            for concept in view.catalog.concepts
        )
    )

    # Expand Arabic domain terms into English schema keywords for large ERPs (400+ tables).
    target_keywords: set[str] = set()
    for token in question_tokens:
        if len(token) >= 3 and token.isascii():
            target_keywords.add(token)
    for ar_terms, en_terms in _ARABIC_TO_SCHEMA_KEYWORDS:
        if any(term in question_tokens or term in question_folded for term in ar_terms):
            target_keywords.update(en_terms)

    scored: list[tuple[int, str, GuardedView]] = []
    for view in views:
        vname = view.catalog.view.lower()
        desc = (view.catalog.description or "").lower()
        col_names = {c.name.lower() for c in view.catalog.columns}
        score = int((semantic_scores or {}).get(vname, 0))
        if view in matching_views:
            score += 40
        if vname.startswith(_DOMAIN_PREFIXES):
            score += 12
        elif vname.startswith(_PLUMBING_PREFIXES):
            score -= 10
        for kw in target_keywords:
            if kw == vname:
                score += 60
            elif kw in vname:
                score += 30
            if kw in desc:
                score += 10
            if any(kw in c for c in col_names):
                score += 6
        scored.append((score, vname, view))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return tuple(item[2] for item in scored[:max_views])


def _format_prompt_schema(
    prompt_views: tuple[GuardedView, ...],
    *,
    compact: bool = False,
    max_cols_per_view: int = 28,
) -> str:
    """Format allowed views/tables into a concise schema block for the SQL prompt."""
    lines: list[str] = []
    for view in prompt_views:
        secret_names = {f.name.lower() for f in view.fields if f.kind is FieldKind.SECRET}
        cols = tuple(c for c in view.catalog.columns if c.name.lower() not in secret_names)
        if compact and len(cols) > max_cols_per_view:
            prioritized = [
                c for c in cols
                if c.name.lower() in _PRIORITY_COL_EXACT
                or c.name.lower().endswith("_id")
                or any(k in c.name.lower() for k in _PRIORITY_COL_PARTS)
            ]
            seen = {c.name for c in prioritized}
            remainder = [c for c in cols if c.name not in seen]
            cols = tuple((prioritized + remainder)[:max_cols_per_view])
        col_str = ", ".join(f"{c.name} {c.type}" for c in cols)
        lines.append(f"{view.qualified} ({col_str})")
    return "\n".join(lines)


_PERSON_RELATION_TOKENS = (
    "student", "faculty", "teacher", "employee", "partner", "user", "person",
    "contact", "member", "customer", "patient", "parent", "guardian", "applicant",
    "staff", "alumni", "candidate", "author", "doctor", "nurse", "client",
)


def _is_person_relation(relation_name: str) -> bool:
    """Return True when a table/view represents people (so bare `name` stays PERSON_NAME)."""
    lowered = relation_name.lower()
    return any(tok in lowered for tok in _PERSON_RELATION_TOKENS)


def _load_onboarding_enrichment(tenant_id: str) -> dict[str, dict]:
    """Load Arabic concepts, descriptions and safe lookup values from active onboarding pgvector."""
    now = monotonic()
    with _SETUP_SCHEMA_CACHE_LOCK:
        cached = _ONBOARDING_ENRICH_CACHE.get(tenant_id)
        if cached is not None and (now - cached[0]) < _ONBOARDING_ENRICH_TTL_SECONDS:
            return cached[1]

    cfg = get_settings()
    if not cfg.database_url or not str(cfg.database_url).startswith(("postgresql://", "postgres://")):
        return {}

    enriched: dict[str, dict] = {}
    try:
        with psycopg.connect(cfg.database_url, connect_timeout=4) as conn, conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout = '3s'")
            cur.execute(
                """
                SELECT technical_name, label_ar, description_ar,
                       concepts, synonyms, metadata_payload
                FROM onboarding_semantic_entries
                WHERE tenant_id = %s
                  AND indexing_state = 'indexed'
                  AND entry_type IN ('table', 'view')
                  AND lower(COALESCE(classification, 'public')) NOT IN ('blacklist', 'restricted')
                LIMIT 1000
                """,
                (tenant_id,),
            )
            for tname, label_ar, desc_ar, concepts, synonyms, payload in cur.fetchall():
                key = str(tname or "").strip().lower()
                if not key:
                    continue
                terms: list[str] = []
                for item in (label_ar, *(concepts or ()), *(synonyms or ())):
                    cleaned = str(item or "").strip()
                    if cleaned and cleaned not in terms:
                        terms.append(cleaned)
                samples: dict[str, list[str]] = {}
                is_person = _is_person_relation(key)
                if isinstance(payload, dict):
                    for col in payload.get("columns") or ():
                        if not isinstance(col, dict):
                            continue
                        cname = str(col.get("name") or "").strip()
                        if not cname:
                            continue
                        kind = (
                            FieldKind.UNCLASSIFIED
                            if (cname.lower() == "name" and not is_person)
                            else classify_field({"name": cname}).kind
                        )
                        if kind is not FieldKind.UNCLASSIFIED:
                            continue
                        vals = [
                            str(v).strip()
                            for v in (col.get("categorical_values") or ())
                            if str(v or "").strip()
                            and len(str(v).strip()) <= 60
                            and redact_text(str(v).strip()) == str(v).strip()
                        ][:8]
                        if vals:
                            samples[cname] = vals
                enriched[key] = {
                    "label_ar": str(label_ar or "").strip(),
                    "description_ar": str(desc_ar or "").strip(),
                    "concepts": tuple(terms[:12]),
                    "samples": samples,
                }
    except Exception:  # noqa: BLE001
        return {}

    with _SETUP_SCHEMA_CACHE_LOCK:
        _ONBOARDING_ENRICH_CACHE[tenant_id] = (monotonic(), enriched)
    return enriched


def _semantic_vector_table_scores(tenant_id: str, question: str) -> dict[str, int]:
    """Boost relevant tables using the tenant's active pgvector onboarding index (fail-safe)."""
    enrichment = _load_onboarding_enrichment(tenant_id)
    if not enrichment:
        return {}
    try:
        from app.services.embeddings import embed_text

        vec = embed_text(question)
        if not vec:
            return {}
        repo = PgVectorSemanticRepository()
        hits = repo.search(
            tenant_id=tenant_id,
            query_embedding=vec,
            limit=12,
            entry_types=("table", "view", "concept"),
        )
        scores: dict[str, int] = {}
        for rank, hit in enumerate(hits):
            name = str(getattr(hit.entry, "technical_name", "") or "").strip().lower()
            if not name and "." in str(getattr(hit.entry, "schema_qualified_name", "")):
                name = str(hit.entry.schema_qualified_name).split(".")[-1].strip().lower()
            if not name:
                continue
            boost = max(25, 95 - rank * 6)
            scores[name] = max(scores.get(name, 0), boost)
        return scores
    except Exception:  # noqa: BLE001
        return {}


def _format_join_graph(
    tenant_id: str,
    allowed_views: tuple[str, ...] | None,
    prompt_views: tuple[GuardedView, ...],
    *,
    max_edges: int = 30,
) -> str:
    """Format verified PostgreSQL FK join edges connecting the selected prompt tables."""
    requested = tuple(sorted({v.strip() for v in (allowed_views or ()) if v.strip()}))
    with _SETUP_SCHEMA_CACHE_LOCK:
        edges = _SETUP_FK_CACHE.get((tenant_id, requested), ())
    if not edges:
        return ""
    active = {v.catalog.view.lower() for v in prompt_views}
    lines: list[str] = []
    for src, scol, tgt, tcol in edges:
        if src.lower() in active and tgt.lower() in active:
            lines.append(f"public.{src}.{scol} = public.{tgt}.{tcol}")
            if len(lines) >= max_edges:
                break
    if not lines:
        return ""
    return "العلاقات المؤكدة بين الجداول (JOIN):\n" + "\n".join(lines)


def _format_reference_values(
    tenant_id: str,
    prompt_views: tuple[GuardedView, ...],
    *,
    max_lines: int = 12,
) -> str:
    """Include safe non-PII lookup values (e.g. course names) from onboarding metadata."""
    enrichment = _load_onboarding_enrichment(tenant_id)
    if not enrichment:
        return ""
    lines: list[str] = []
    for view in prompt_views:
        meta = enrichment.get(view.catalog.view.lower())
        if not meta:
            continue
        for cname, vals in (meta.get("samples") or {}).items():
            joined = "، ".join(vals[:8])
            lines.append(f"{view.qualified}.{cname}: [{joined}]")
            if len(lines) >= max_lines:
                break
        if len(lines) >= max_lines:
            break
    if not lines:
        return ""
    return "قيم مرجعية فعلية في القاعدة:\n" + "\n".join(lines)
