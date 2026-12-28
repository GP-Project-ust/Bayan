"""وكيل SQL مع نطاق مؤسسة موثق وتقنيع النتائج قبل خروجها من الخادم.

دوال التحقق التجريبية القديمة متاحة لاختبارات التوافق. تمر العقدة حصراً
عبر بوابة تقرأ فهرس المؤسسة وتربط خطة الأعمدة بالنتيجة الفعلية.
"""

import re
import time
from typing import Any

import psycopg
import sqlglot
import sqlglot.expressions as exp

from app.agents.sql_catalog import CatalogEntry
from app.agents.state import AgentState
from app.core.config import get_settings
from app.llm.prompts.sql_generation import PROMPT_VERSION, build_repair_message
from app.llm.provider import active_provider, get_llm
from app.services.agent_instructions.service import effective_instructions
from app.services.auth.security.agent_access import query_gateway
from app.services.auth.security.gateway import ProjectionRejected
from app.services.auth.security.masking import redact_text

SQL_AGENT_NAME = "sql_agent"

# مهلات الاتصال والتنفيذ (ثوانٍ)
CONNECT_TIMEOUT = 3
QUERY_TIMEOUT = 5  # ثوانٍ — يُحوَّل إلى ميلي ثانية عند الإرسال لـ PostgreSQL
MAX_ATTEMPTS = 3   # الحد الأقصى الكلي للمحاولات (ليس إعادات بعد الأولى)

_ACADEMIC_OUTCOME_REQUEST = re.compile(
    r"ناجح|راسب|النجاح|الرسوب|الدرجات|درجات|علامات|نتائج\s+الاختبارات",
    re.IGNORECASE,
)
_ACADEMIC_OUTCOME_SCHEMA = re.compile(
    r"grade|score|mark|pass(?:ed)?|fail(?:ed)?|gpa|cgpa|درجة|علامة|نتيجة|نتائج|معدل",
    re.IGNORECASE,
)


def _academic_outcomes_unavailable(question: str, schema: str) -> bool:
    """Do not substitute unrelated student or fee data for grade outcomes."""
    return bool(
        _ACADEMIC_OUTCOME_REQUEST.search(question or "")
        and not _ACADEMIC_OUTCOME_SCHEMA.search(schema or "")
    )


# ---------------------------------------------------------------------------
# مطابقة المفاهيم الأولية — تحديد المشاهد المرشحة قبل استدعاء النموذج
# ---------------------------------------------------------------------------

def _select_candidate_views(question: str, catalog: list[CatalogEntry]) -> list[CatalogEntry]:
    """اختيار المشاهد المرشحة بمطابقة مفاهيم الكتالوج مع كلمات السؤال.

    خوارزمية بسيطة وفعّالة:
      - إذا طابق السؤال مفاهيم مشهد → أضفه للمرشحين.
      - إذا لم يطابق شيئاً → أرجع كل الكتالوج (النموذج يختار).
    """
    question_lower = question.lower()
    candidates: list[CatalogEntry] = []

    for entry in catalog:
        for concept in entry.concepts:
            if concept in question_lower or concept in question:
                candidates.append(entry)
                break

    # إذا لم تُطابق أي مفاهيم → أرجع الكتالوج كاملاً
    return candidates if candidates else catalog


# ---------------------------------------------------------------------------
# تحقق AST عبر sqlglot — الحاجز الأمني الحقيقي (يستبدل guard_sql النصي)
# ---------------------------------------------------------------------------

# أنواع العبارات المحظورة بشكل قاطع
_FORBIDDEN_STATEMENT_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Grant,
    exp.Revoke,
    exp.Command,  # COPY, TRUNCATE, ...
)

# دوال SQL الخطرة (تنفيذ أوامر نظام، كتابة ملفات، ...)
_FORBIDDEN_FUNCTIONS = {
    "pg_read_file", "pg_write_file", "pg_read_binary_file",
    "pg_ls_dir", "pg_stat_file", "lo_import", "lo_export",
    "copy",
    # اتصال خارجي/تنفيذ عن بُعد أو شلل الخدمة (فحص اختراق ما بعد PR #17)
    "dblink", "dblink_exec", "pg_sleep", "pg_terminate_backend",
    "pg_cancel_backend",
}


def validate_sql_ast(sql: str, allowed_views: list[str], max_rows: int) -> str:
    """تحقق AST كامل من استعلام SQL وإرجاع نسخة آمنة مضمونة.

    المدخل : sql (نص خام من النموذج)
    المخرج : استعلام آمن مع LIMIT مضمون (مُضاف عبر AST دائماً)
    الاستثناء: ValueError برسالة عربية واضحة عند أي انتهاك

    الضمانات (PR2):
      ✅ عبارة واحدة فقط — مكتشفة عبر AST (لا تُرفض ; داخل نصوص)
      ✅ الجذر SELECT أو WITH (CTE) أو UNION بين مشاهد مسموحة
      ✅ لا DML/DDL/MERGE/COPY/GRANT في أي مكان بما في ذلك داخل CTE
      ✅ لا SELECT INTO
      ✅ كل مصادر البيانات من allowed_views فقط (يتعامل مع CTE aliases)
      ✅ LIMIT مضمون عبر AST — يصمد مع تعليقات -- في نهاية رد النموذج
    """
    # 1. تنظيف أولي — إزالة تنسيق markdown والفواصل الزائدة
    sql = sql.strip()
    sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
    sql = re.sub(r"\s*```$", "", sql)
    sql = sql.strip().rstrip(";")

    # 2. تحليل AST — نقطة الحقيقة الوحيدة (قبل أي فحص نصي)
    try:
        statements = sqlglot.parse(sql, dialect="postgres")
    except sqlglot.errors.ParseError as exc:
        raise ValueError(f"الحارس يرفض: خطأ في صياغة SQL — {exc}") from exc

    if not statements or statements[0] is None:
        raise ValueError("الحارس يرفض: لم يتمكن المحلل من فهم الاستعلام")

    # 3. رفض متعدد العبارات — عبر AST (لا يُخطئ ; داخل نصوص مثل 'أحمد;DROP')
    if len(statements) > 1:
        raise ValueError("الحارس يرفض: تم اكتشاف أكثر من عبارة SQL")

    stmt = statements[0]

    # 4. تحقق من نوع العبارة الجذر
    # UNION مقبول الآن بين المشاهد المسموحة (يحتاجه فريق القياس)
    if not isinstance(stmt, (exp.Select, exp.With, exp.Union)):
        raise ValueError(
            f"الحارس يرفض: نوع العبارة غير مسموح ({type(stmt).__name__}) — SELECT فقط"
        )

    # 5. رفض أي DML/DDL في أي مكان (بما في ذلك داخل CTE)
    for forbidden_type in _FORBIDDEN_STATEMENT_TYPES:
        node = stmt.find(forbidden_type)
        if node is not None:
            raise ValueError(
                f"الحارس يرفض: تم اكتشاف عبارة محظورة ({forbidden_type.__name__}) — "
                "النظام للقراءة فقط"
            )

    # 6. رفض SELECT INTO (كتابة إلى جدول)
    for select_node in stmt.find_all(exp.Select):
        if select_node.args.get("into"):
            raise ValueError("الحارس يرفض: SELECT INTO محظور — النظام للقراءة فقط")

    # 7. رفض الدوال الخطرة
    for func_node in stmt.find_all(exp.Anonymous):
        if func_node.name.lower() in _FORBIDDEN_FUNCTIONS:
            raise ValueError(
                f"الحارس يرفض: الدالة '{func_node.name}' محظورة"
            )

    # 8. جمع أسماء CTEs (aliases مقبولة كمصادر)
    cte_names: set[str] = set()
    for cte in stmt.find_all(exp.CTE):
        name = cte.alias_or_name
        if name:
            cte_names.add(name.lower())

    # 9. التحقق من مصادر البيانات (جداول/مشاهد)
    allowed_set = {v.lower() for v in allowed_views}
    for table_node in stmt.find_all(exp.Table):
        table_name = table_node.name.lower() if table_node.name else ""
        if not table_name:
            continue
        # CTE aliases مقبولة
        if table_name in cte_names:
            continue
        # تحقق من القائمة المسموحة
        if table_name not in allowed_set:
            raise ValueError(
                f"الحارس يرفض: المصدر '{table_name}' غير موجود في الكتالوج المسموح. "
                f"المسموح: {sorted(allowed_views)}"
            )

    # 10. ضمان LIMIT عبر AST — يصمد حتى لو انتهى رد النموذج بتعليق (--)
    limit_node = stmt.args.get("limit")
    if limit_node is None:
        # نضيف LIMIT عبر شجرة AST ثم نُعيد توليد النص — لا لصق نصي
        stmt = stmt.limit(max_rows)

    return stmt.sql(dialect="postgres")


# ---------------------------------------------------------------------------
# تنفيذ SQL — عبر دور بيان القارئ فقط
# ---------------------------------------------------------------------------

def execute_readonly(sql: str) -> tuple[list[dict[str, Any]], float]:
    """تنفيذ الاستعلام عبر دور القراءة فقط — يعيد (الصفوف، المدة بالثواني)."""
    started = time.perf_counter()
    from app.services.setup.service import resolve_active_database_url

    db_url = resolve_active_database_url()
    with psycopg.connect(db_url, connect_timeout=CONNECT_TIMEOUT) as conn:
        with conn.cursor() as cur:
            cur.execute(f"SET LOCAL statement_timeout = '{QUERY_TIMEOUT * 1000}'")
            cur.execute(sql)
            columns = [col.name for col in cur.description]
            rows = [dict(zip(columns, row, strict=False)) for row in cur.fetchall()]
    return rows, round(time.perf_counter() - started, 3)


# ---------------------------------------------------------------------------
# استخراج SQL من رد النموذج
# ---------------------------------------------------------------------------

def _extract_sql_from_response(content: str | list) -> str:
    """استخراج نص SQL من رد النموذج اللغوي بشكل دفاعي.

    المحتوى قد يكون نصاً (النماذج الكلاسيكية وmock) أو قائمة كتل
    (Gemini 3+ يعيد كتل محتوى قائمة) — تُجمَّع القطع النصية أولاً.
    """
    if not content:
        return ""
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, dict):
                # كتل النص فقط (type=text أو بلا نوع) — كتل التفكير تُتجاهل
                part_type = part.get("type")
                text = part.get("text")
                if text and (part_type == "text" or part_type is None):
                    pieces.append(str(text))
        content = "\n".join(pieces)
    # إزالة تنسيق markdown إن وجد
    content = re.sub(r"```(?:sql)?\s*", "", content, flags=re.IGNORECASE)
    content = re.sub(r"```", "", content)
    # البحث عن أول SELECT أو WITH
    match = re.search(r"(WITH\s+|SELECT\s+)", content, re.IGNORECASE)
    if match:
        return content[match.start():].strip()
    return content.strip()


# ---------------------------------------------------------------------------
# عقدة وكيل SQL — نقطة الدخول الرئيسية في مخطط LangGraph
# ---------------------------------------------------------------------------


_REJECTION_HINTS: dict[str, str] = {
    "cast_not_supported": (
        "رُفض الاستعلام لأن نوع التحويل (CAST أو ::) غير مدعوم. "
        "استخدم الأنواع القياسية فقط (numeric/integer/text/date/timestamp) أو أزل التحويل."
    ),
    "cast_type_not_allowed": (
        "رُفض الاستعلام لأن نوع التحويل (CAST) غير مسموح. "
        "استخدم الأنواع القياسية فقط (numeric/integer/text/date/timestamp)."
    ),
    "subquery_not_allowed": (
        "رُفض الاستعلام لوجود استعلام فرعي متداخل. "
        "استبدله بـ JOIN مباشر أو WITH غير تكرارية."
    ),
    "select_distinct_not_allowed": (
        "رُفض الاستعلام لأن صيغة DISTINCT غير مدعومة هنا. "
        "استخدم GROUP BY على الأعمدة المطلوبة أو COUNT(DISTINCT id) للعد."
    ),
    "distinct_on_not_allowed": (
        "رُفض الاستعلام لأن DISTINCT ON غير مدعوم. استخدم GROUP BY أو WITH غير تكرارية."
    ),
    "select_distinct_on_protected": (
        "رُفض الاستعلام لأن SELECT DISTINCT غير مسموح على الأعمدة الحساسة (مثل email/phone). "
        "استبعد الأعمدة الحساسة أو استخدم COUNT(*)."
    ),
    "join_requires_on": (
        "رُفض الاستعلام لأن JOIN يجب أن يحتوي على شرط ON صريح (بدون USING)."
    ),
    "unknown_table": (
        "رُفض الاستعلام لوجود جدول أو مشهد غير موجود في القائمة المسموحة. "
        "التزم بالأسماء الموجودة حرفياً في المخطط."
    ),
    "unknown_column": (
        "رُفض الاستعلام لوجود عمود غير موجود في الجدول المحدد. "
        "راجع أسماء الأعمدة حرفياً في المخطط وتأكد من اسم الجدول/الاسم المستعار."
    ),
    "ambiguous_column": (
        "رُفض الاستعلام لوجود عمود مشترك بين أكثر من جدول دون تحديد اسم الجدول. "
        "أضف بادئة الجدول أو الاسم المستعار قبل كل عمود (مثل c.customer_id)."
    ),
    "duplicate_alias": (
        "رُفض الاستعلام لوجود اسم عمود مستعار مكرر في SELECT. امنح كل عمود اسماً مستعاراً فريداً."
    ),
    "secret_column_blocked": (
        "رُفض الاستعلام لمحاولة الوصول إلى عمود سري محظور. أزل أي أعمدة كلمات مرور أو مفاتيح سرية."
    ),
    "protected_column_in_where": (
        "رُفض الاستعلام لاستخدام عمود حساس (مثل email/phone) في شرط WHERE. "
        "استخدم المعرّف أو الاسم أو الأعمدة التشغيلية للتصفية."
    ),
    "protected_column_in_group_by": (
        "رُفض الاستعلام لاستخدام عمود حساس (مثل email/phone) في GROUP BY. "
        "اجمع حسب المعرّف أو الاسم أو الفئة فقط."
    ),
    "protected_column_in_order_by": (
        "رُفض الاستعلام لاستخدام عمود حساس (مثل email/phone) في ORDER BY. "
        "رتّب حسب المجموع أو العدد أو المعرّف أو الاسم."
    ),
    "protected_column_in_joins": (
        "رُفض الاستعلام لاستخدام عمود حساس في شرط JOIN. اربط الجداول عبر المفاتيح (IDs) فقط."
    ),
    "protected_column_in_having": (
        "رُفض الاستعلام لاستخدام عمود حساس في HAVING. استخدم دوال التجميع مثل SUM أو COUNT فقط."
    ),
    "order_by_positional_not_allowed": (
        "رُفض الاستعلام لأن الترتيب الرقمي (ORDER BY 1) غير مسموح. "
        "رتّب باسم العمود المستعار صراحةً (مثل ORDER BY total_spent DESC)."
    ),
    "group_by_positional_not_allowed": (
        "رُفض الاستعلام لأن التجميع الرقمي (GROUP BY 1) غير مسموح. "
        "اذكر أسماء الأعمدة صراحةً في GROUP BY."
    ),
    "order_by_invalid": (
        "رُفض الاستعلام لصيغة غير مدعومة في ORDER BY. "
        "استخدم اسم العمود المستعار أو دالة تجميع مباشرة مثل ORDER BY total_amount DESC."
    ),
    "group_by_invalid": (
        "رُفض الاستعلام لصيغة غير مدعومة في GROUP BY. "
        "استخدم أسماء الأعمدة الصريحة أو دوال التاريخ (DATE_TRUNC / EXTRACT / TO_CHAR)."
    ),
    "sql_syntax_error": (
        "رُفض الاستعلام لخطأ في صياغة PostgreSQL. اكتب SELECT واحداً سليماً بلا شرح."
    ),
    "only_single_select_allowed": (
        "رُفض الاستعلام لأنه يجب كتابة عبارة SELECT واحدة فقط."
    ),
    "pg_grouping_error": (
        "فشل تنفيذ الاستعلام في PostgreSQL بسبب نقص أعمدة في GROUP BY. "
        "أدرج كل عمود غير مجمّع في SELECT داخل GROUP BY."
    ),
    "pg_undefined_column": (
        "فشل تنفيذ الاستعلام لأن أحد الأعمدة غير موجود فعلياً في PostgreSQL. "
        "راجع أسماء الأعمدة الحرفية في المخطط."
    ),
    "pg_undefined_function": (
        "فشل تنفيذ الاستعلام لعدم توافق دالة مع نوع العمود في PostgreSQL. "
        "استخدم دوال قياسية متوافقة مع نوع العمود أو CAST إلى numeric/text."
    ),
    "pg_datatype_mismatch": (
        "فشل تنفيذ الاستعلام بسبب عدم توافق أنواع البيانات في المقارنة أو الحساب. "
        "تأكد من مطابقة نوع القيمة مع نوع العمود في المخطط."
    ),
    "pg_division_by_zero": (
        "فشل تنفيذ الاستعلام بسبب القسمة على صفر. استخدم NULLIF(denominator, 0) في المقام."
    ),
}


def _is_empty_or_zero_result(rows: list[dict[str, Any]]) -> bool:
    """Return True if SQL succeeded with 0 rows or a single 0 aggregate count."""
    if not rows:
        return True
    if len(rows) == 1 and len(rows[0]) == 1:
        val = next(iter(rows[0].values()))
        if isinstance(val, (int, float)) and not isinstance(val, bool) and val == 0:
            return True
    return False


def _extract_text_filter_target(sql: str) -> tuple[str, str] | None:
    """Extract (table_name, column_name) from the first string WHERE filter (ILIKE/LIKE/=)."""
    try:
        stmt = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return None
    where = stmt.args.get("where")
    if where is None:
        return None
    aliases: dict[str, str] = {}
    tables_order: list[str] = []
    for tbl in stmt.find_all(exp.Table):
        tname = (tbl.name or "").strip()
        if not tname:
            continue
        alias = (tbl.alias or tname).strip().lower()
        aliases[alias] = tname
        tables_order.append(tname)
    if not tables_order:
        return None
    for node in where.walk():
        if isinstance(node, (exp.ILike, exp.Like, exp.EQ)):
            left, right = node.this, node.expression
            if isinstance(left, exp.Column) and isinstance(right, exp.Literal) and right.is_string:
                col_name = (left.name or "").strip()
                tbl_alias = (left.table or "").strip().lower()
                target_tbl = aliases.get(tbl_alias) if tbl_alias else (
                    tables_order[0] if len(tables_order) == 1 else None
                )
                if (
                    target_tbl and col_name
                    and col_name.isidentifier() and target_tbl.isidentifier()
                ):
                    return target_tbl, col_name
    return None



def _resolve_effective_sql_question(question: str, history: list[dict] | None) -> str:
    """Resolve prior data question when the user sends a format-conversion follow-up."""
    from app.services.reports.intent import detect_official_report_intent

    clean = (question or "").strip()
    if not clean or not history:
        return clean
    intent = detect_official_report_intent(clean)
    if not intent.is_follow_up:
        return clean
    for turn in reversed(history):
        if not isinstance(turn, dict) or turn.get("role") != "user":
            continue
        prev_q = str(turn.get("content") or "").strip()
        if prev_q and not detect_official_report_intent(prev_q).is_follow_up:
            return prev_q
    return clean


def sql_agent_node(state: AgentState) -> dict:
    """Release only checked rows, sanitized summaries and a literal-free SQL preview."""
    started = time.perf_counter()
    attempt = 0

    def trace(status, note, sql="", count=0):
        return [{
            "agent": SQL_AGENT_NAME, "status": status, "note": note, "sql": sql,
            "rows_count": count, "attempts": attempt, "prompt_version": PROMPT_VERSION,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }]

    try:
        gateway = query_gateway(state.get("tenant_id", ""))
        maximum = get_settings().sql_max_rows
        question = _resolve_effective_sql_question(
            str(state.get("question") or ""), state.get("history")
        )
        if state.get("policy_context"):
            question += "\nمعيار اللائحة: " + state["policy_context"]
        try:
            messages = gateway.prompt(question, maximum, history=state.get("history"))
        except TypeError:
            messages = gateway.prompt(question, maximum)
        if _academic_outcomes_unavailable(question, messages[0]["content"]):
            return {
                "sql_query": "", "query_results": [], "rows_truncated": False,
                "answer": (
                    "لا أستطيع إعداد تقرير للطلاب الناجحين والراسبين؛ "
                    "المشاهد المصرح بها لا تتضمن درجات أو نتائج اختبارات. "
                    "لم أستخدم بيانات الرسوم بديلًا عنها."
                ),
                "agent_trace": trace(
                    "skipped", "لا توجد أعمدة درجات أو نتائج ضمن المشاهد المصرح بها."
                ),
            }
        try:
            instructions = effective_instructions(SQL_AGENT_NAME)
            if instructions:
                messages[0]["content"] += "\n" + redact_text(instructions)
        except Exception:
            pass
        llm = get_llm("sql")
        scene_name = state.get("scene_name") or ""
        last_reject_hint = "راجع المشاهد والأعمدة المسموحة واستخدم SELECT بسيط بلا استعلامات فرعية."
        value_probed = False
        is_mock = active_provider(get_settings()) == "mock"
        had_projection_rejection = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if is_mock:
                query = gateway.mock_scene_sql(question, maximum)
            else:
                if attempt > 1:
                    messages.append(build_repair_message(last_reject_hint, attempt))
                response = llm.invoke(messages)
                raw_text = str(getattr(response, "content", response) or "").strip()
                if raw_text.upper().startswith("NO_DATA:"):
                    explanation = redact_text(raw_text[len("NO_DATA:"):].strip())
                    answer_msg = (
                        explanation
                        if explanation
                        else "لا تتوفر في قاعدة البيانات الحالية حقول أو جداول تجيب عن هذا السؤال."
                    )
                    return {
                        "sql_query": "",
                        "query_results": [],
                        "rows_truncated": False,
                        "answer": answer_msg,
                        "error": "out_of_schema",
                        "agent_trace": trace(
                            "skipped",
                            "المعلومة المطلوبة غير متوفرة ضمن جداول قاعدة البيانات المتاحة.",
                        ),
                    }
                query = _extract_sql_from_response(raw_text)
            try:
                result = gateway.execute(query, maximum)
            except ProjectionRejected as exc:
                had_projection_rejection = True
                reason = str(exc).strip()
                if reason in _REJECTION_HINTS:
                    last_reject_hint = _REJECTION_HINTS[reason]
                elif reason.startswith("unknown_column:"):
                    bad_col = reason.split(":", 1)[1]
                    last_reject_hint = (
                        f"رُفض الاستعلام لأن العمود '{bad_col}' غير موجود في الجدول المحدد. "
                        "راجع أسماء الأعمدة الحرفية للجدول في المخطط أعلاه "
                        f"واستبدل '{bad_col}' بالعمود الصحيح أو الجدول المناسب."
                    )
                elif reason.startswith("ambiguous_column:"):
                    bad_col = reason.split(":", 1)[1]
                    last_reject_hint = (
                        f"رُفض الاستعلام لأن العمود '{bad_col}' مشترك بين أكثر من جدول. "
                        f"أضف بادئة الجدول/الاسم المستعار قبل '{bad_col}'."
                    )
                elif reason and len(reason) <= 120:
                    last_reject_hint = (
                        f"رُفض الاستعلام السابق ({reason}). اكتب SELECT واحدًا بسيطًا "
                        "بأسماء الأعمدة الصريحة دون SELECT * أو استعلامات فرعية."
                    )
                continue
            rows = result.rows
            # Inspect -> Refine: if a text filter returned 0 rows/count=0, probe real lookup values
            if (
                not is_mock
                and not value_probed
                and attempt < MAX_ATTEMPTS
                and _is_empty_or_zero_result(rows)
            ):
                target = _extract_text_filter_target(query)
                if target is not None:
                    value_probed = True
                    probe_tbl, probe_col = target
                    try:
                        probe_sql = (
                            f"SELECT {probe_col} FROM {probe_tbl} "
                            f"GROUP BY {probe_col} ORDER BY {probe_col} LIMIT 40"
                        )
                        probe_res = gateway.execute(probe_sql, 40)
                        found_vals = [
                            str(r.get(probe_col)).strip()
                            for r in probe_res.rows
                            if r.get(probe_col) is not None
                            and str(r.get(probe_col)).strip() not in ("", "***")
                        ][:30]
                        if found_vals:
                            vals_text = "، ".join(found_vals)
                            last_reject_hint = (
                                f"الاستعلام السابق أعاد 0 نتيجة لأن نص التصفية في "
                                f"{probe_tbl}.{probe_col} لا يطابق القيم المخزنة فعلياً. "
                                f"القيم الحقيقية الموجودة في القاعدة هي: [{vals_text}]. "
                                "أعد كتابة الاستعلام باستخدام القيمة المطابقة فعلياً."
                            )
                            continue
                    except Exception:
                        pass
            lines = [f"عدد النتائج: {len(rows)}" if rows else "لم يتم العثور على صفوف مطابقة."]
            for row in rows[:10]:
                lines.append(" | ".join(f"{k}: {v}" for k, v in row.items()))
            if any(term in question for term in ("الحرمان", "إجراء الحرمان", "سياسة الحرمان")):
                lines.append(
                    "لا تتضمن المشاهد المعتمدة المتاحة تفاصيل إجراء الحرمان من الاختبارات؛ "
                    "لذلك لم أستنتج إجراءً غير موثق."
                )
            return {
                "sql_query": result.preview, "query_results": rows,
                "report_scope": result.report_scope,
                "rows_truncated": result.truncated, "answer": "\n".join(lines),
                "agent_trace": trace(
                    "done",
                    f"قراءة محكومة ضمن مشهد {scene_name}" if scene_name else "قراءة محكومة",
                    result.preview, len(rows),
                ),
            }
    except Exception:
        # Driver and model errors may contain raw values. Never echo them to a
        # later attempt, the graph, logs, stream or conversation history.
        had_projection_rejection = False
    if had_projection_rejection:
        return {
            "sql_query": "", "query_results": [], "rows_truncated": False,
            "answer": (
                "تعذر بناء استعلام مطابق لبنية قاعدة البيانات الحالية لهذا السؤال؛ "
                "جرّب إعادة صياغته أو تقسيمه إلى سؤال واحد محدد."
            ),
            "error": "query_generation_failed",
            "agent_trace": trace("failed", "تعذر توليد استعلام SQL صالح بعد المحاولات المسموحة."),
        }
    return {
        "sql_query": "", "query_results": [], "rows_truncated": False,
        "answer": "اعتذر، تعذر تنفيذ الاستعلام ضمن الصلاحيات المتاحة.",
        "error": "query_unavailable",
        "agent_trace": trace("failed", "توقف الاستعلام دون عرض بيانات."),
    }
