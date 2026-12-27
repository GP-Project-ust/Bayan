"""Compile a small, auditable subset of PostgreSQL SELECT into an exact release plan."""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from .catalog_guard import GuardedView
from .classification import FieldKind, classify_field
from .masking import OutputField, denied, redact_text

# Unsupported constructs are denied, including correlated subqueries,
# arbitrary functions, table-producing expressions, locks and SELECT INTO.
_OPTIONAL_NODES = {
    node
    for name in (
        "DateTrunc",
        "TimestampTrunc",
        "Trim",
        "Substring",
        "Replace",
        "Initcap",
        "ConcatWs",
        "Floor",
        "Ceil",
        "Pow",
        "TimeToStr",
        "ToChar",
        "Age",
    )
    if (node := getattr(exp, name, None)) is not None
}

_NODES = {
    exp.Select, exp.From, exp.Table, exp.TableAlias, exp.Join, exp.Column, exp.Identifier,
    exp.Alias, exp.Star, exp.Literal, exp.Null, exp.Boolean, exp.Paren, exp.Neg,
    exp.Where, exp.Having, exp.Group, exp.Order, exp.Ordered, exp.Limit, exp.Offset,
    exp.And, exp.Or, exp.Not, exp.Is, exp.In, exp.Between, exp.Like, exp.ILike,
    exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.DPipe,
    exp.Count, exp.Distinct, exp.Sum, exp.Min, exp.Max, exp.Avg, exp.Round, exp.Abs,
    exp.Lower, exp.Upper, exp.Length, exp.Concat, exp.Coalesce, exp.Case, exp.If,
    exp.Nullif, exp.Extract, exp.Var, exp.CurrentDate, exp.CurrentTimestamp, exp.Interval,
    exp.Cast, exp.DataType, exp.DataTypeParam,
} | _OPTIONAL_NODES

_SAFE_CAST_TYPES = {
    exp.DataType.Type.DECIMAL,
    exp.DataType.Type.INT,
    exp.DataType.Type.BIGINT,
    exp.DataType.Type.SMALLINT,
    exp.DataType.Type.FLOAT,
    exp.DataType.Type.DOUBLE,
    exp.DataType.Type.TEXT,
    exp.DataType.Type.VARCHAR,
    exp.DataType.Type.CHAR,
    exp.DataType.Type.DATE,
    exp.DataType.Type.TIMESTAMP,
    exp.DataType.Type.TIMESTAMPTZ,
    exp.DataType.Type.BOOLEAN,
}

_SAFE_GROUP_EXPR_NODES = tuple(
    n
    for n in (
        exp.Extract,
        getattr(exp, "DateTrunc", None),
        getattr(exp, "TimestampTrunc", None),
        getattr(exp, "ToChar", None),
        getattr(exp, "TimeToStr", None),
    )
    if n is not None
)

_SAFE_ORDER_EXPR_NODES = (
    exp.Sum,
    exp.Count,
    exp.Avg,
    exp.Min,
    exp.Max,
    exp.Coalesce,
    exp.Round,
    exp.Abs,
    *_SAFE_GROUP_EXPR_NODES,
)

_PUBLIC = FieldKind.UNCLASSIFIED
# Analytical entity keys & display names are allowed in GROUP BY / ORDER BY / WHERE / JOIN
# while still retaining their FieldKind on OutputField so DataMaskingEngine enforces role masking.
# Sensitive PII (EMAIL, PHONE, SENSITIVE) and SECRET remain strictly blocked from inference clauses.
_CLAUSE_ALLOWED_KINDS = frozenset({
    FieldKind.UNCLASSIFIED,
    FieldKind.PERSONAL_IDENTIFIER,
    FieldKind.PERSON_NAME,
})


class _ProjectionReason(Exception):
    """Internal value-free, PII-free structural rejection code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _reject(code: str) -> _ProjectionReason:
    return _ProjectionReason(code)


@dataclass(frozen=True)
class Projection:
    statement: str = field(repr=False)
    preview: str
    audit_sql: str
    fields: tuple[OutputField, ...]
    relations: tuple[str, ...]
    max_rows: int


def _identifier(node: exp.Expression) -> str:
    if not isinstance(node, exp.Identifier):
        raise _reject("invalid_identifier")
    name = node.name if node.args.get("quoted") else node.name.lower()
    if not name.isidentifier() or len(name.encode()) > 63 or redact_text(name) != name:
        raise _reject("invalid_identifier")
    return name


def _validate_cast(node: exp.Cast) -> None:
    target = node.args.get("to")
    if not isinstance(target, exp.DataType) or target.this not in _SAFE_CAST_TYPES:
        raise _reject("cast_type_not_allowed")


def _compile(query: str, views: tuple[GuardedView, ...], cap: int) -> Projection:
    if (
        not views or type(cap) is not int or not 1 <= cap <= 10000
        or not isinstance(query, str) or not 1 <= len(query) <= 16384
    ):
        raise _reject("invalid_query_envelope")
    try:
        statements = sqlglot.parse(query, read="postgres")
    except Exception as exc:
        raise _reject("sql_syntax_error") from exc
    if len(statements) != 1 or type(statements[0]) not in (exp.Select, exp.Union):
        raise _reject("only_single_select_allowed")
    stmt = statements[0]
    catalog = {v.catalog.view: v for v in views}
    if len(catalog) != len(views) or sum(isinstance(n, exp.Select) for n in stmt.walk()) > 16:
        raise _reject("query_too_complex")
    relations: dict[str, None] = {}
    scopes: dict[str, tuple[OutputField, ...]] = {}
    # Detach WITH so that each SELECT resolves only its own FROM and JOIN sources.
    key = "with_" if "with_" in stmt.args else "with"
    definitions = stmt.args.get(key)
    if definitions is not None:
        stmt.set(key, None)
        _only(definitions, {"expressions"}, "unsupported_with_clause")
        if not 1 <= len(definitions.expressions) <= 8:
            raise _reject("too_many_ctes")
        for cte in definitions.expressions:
            if type(cte) is not exp.CTE:
                raise _reject("unsupported_with_clause")
            _only(cte, {"alias", "this"}, "unsupported_cte")
            alias = cte.args["alias"]
            name = _identifier(alias.this)
            if alias.args.get("columns") or name in catalog or name in scopes:
                raise _reject("invalid_cte_alias")
            scopes[name] = _body(cte.this, catalog, scopes, relations)
    fields = _body(stmt, catalog, scopes, relations)
    if definitions is not None:
        stmt.set(key, definitions)
    # Cap the final result only. Truncating a CTE can change aggregate values.
    limit = stmt.args.get("limit")
    size = cap + 1 if limit is None else min(cap + 1, int(limit.expression.this))
    stmt = stmt.limit(size)
    statement = stmt.sql(dialect="postgres", comments=False)
    preview = stmt.transform(
        lambda n: exp.Placeholder() if isinstance(n, exp.Literal) else n,
    ).sql(dialect="postgres", comments=False)
    # Even an alias can carry arbitrary user/model content. Persist only the
    # query structure with statement-local, opaque identifiers.
    names: dict[str, str] = {}

    def anonymize(node):
        if isinstance(node, (exp.Literal, exp.Boolean, exp.Null)):
            return exp.Placeholder()
        if isinstance(node, exp.Identifier):
            label = names.setdefault(node.name, f"id_{len(names) + 1}")
            return exp.to_identifier(label, quoted=True)
        return node

    audit_sql = stmt.transform(anonymize).sql(dialect="postgres", comments=False)
    return Projection(statement, preview, audit_sql[:4096], fields, tuple(relations), cap)


def _only(node: exp.Expression, allowed: set[str], reason: str = "unsupported_clause") -> None:
    if any(value for key, value in node.args.items() if key not in allowed):
        raise _reject(reason)


def _validate_nonneg_int_clause(clause: exp.Expression, reason: str) -> None:
    _only(clause, {"expression"}, reason)
    if (
        type(clause.expression) is not exp.Literal
        or not clause.expression.is_int
        or int(clause.expression.this) < 0
    ):
        raise _reject(reason)


def _body(stmt, catalog, scopes, relations) -> tuple[OutputField, ...]:
    if type(stmt) not in (exp.Select, exp.Union):
        raise _reject("only_single_select_allowed")
    limit = stmt.args.get("limit")
    if limit is not None:
        _validate_nonneg_int_clause(limit, "invalid_limit")
    offset = stmt.args.get("offset")
    if offset is not None:
        _validate_nonneg_int_clause(offset, "invalid_offset")
    if type(stmt) is exp.Select:
        return _select(stmt, catalog, scopes, relations)

    _only(stmt, {"this", "expression", "distinct", "order", "limit", "offset"}, "unsupported_union")
    left = _body(stmt.this, catalog, scopes, relations)
    right = _body(stmt.expression, catalog, scopes, relations)
    if len(left) != len(right):
        raise _reject("union_column_count_mismatch")
    # PostgreSQL names set columns from the left branch. A mixed column must
    # never inherit the more permissive label, even in a later CTE.
    fields = tuple(
        OutputField(a.name, a.kind if a.kind is b.kind else FieldKind.SENSITIVE)
        for a, b in zip(left, right, strict=True)
    )
    allowed_order = {f.name for f in fields if f.kind in _CLAUSE_ALLOWED_KINDS}
    if stmt.args.get("distinct") is not False and len(allowed_order) != len(fields):
        # Duplicate elimination reveals equality of protected values.
        raise _reject("union_distinct_on_protected")
    order = stmt.args.get("order")
    if order is not None:
        _only(order, {"expressions"}, "order_by_invalid")
        for term in order.expressions:
            _only(term, {"this", "desc", "nulls_first"}, "order_by_invalid")
            col = term.this
            if isinstance(col, exp.Literal):
                raise _reject("order_by_positional_not_allowed")
            if (
                type(term) is not exp.Ordered or type(col) is not exp.Column
                or col.table or col.db or col.catalog or _identifier(col.this) not in allowed_order
            ):
                raise _reject("protected_column_in_order_by")
    return fields


def _select(stmt, catalog, scopes, relations) -> tuple[OutputField, ...]:
    _only(
        stmt,
        {
            "expressions", "from", "from_", "joins", "where", "having",
            "group", "order", "limit", "offset", "distinct",
        },
        "unsupported_select_clause",
    )
    for node in stmt.walk():
        if isinstance(node, exp.Subquery) or (isinstance(node, exp.Select) and node is not stmt):
            raise _reject("subquery_not_allowed")
        if type(node) not in _NODES:
            raise _reject(f"unsupported_expression:{type(node).__name__}")
        if isinstance(node, exp.Cast):
            _validate_cast(node)
        if isinstance(node, exp.Identifier):
            _identifier(node)
        if isinstance(node, exp.TableAlias) and node.args.get("columns"):
            raise _reject("table_alias_columns_not_allowed")
        if isinstance(node, exp.Distinct):
            if not isinstance(node.parent, (exp.Count, exp.Select)):
                raise _reject("select_distinct_not_allowed")
            if isinstance(node.parent, exp.Select) and node.args.get("on"):
                raise _reject("distinct_on_not_allowed")
        if isinstance(node, exp.Star) and (
            any(node.args.values()) or not isinstance(node.parent, (exp.Select, exp.Count))
        ):
            raise _reject("invalid_star_usage")
        if isinstance(node, exp.Join) and (
            node.args.get("method") or not node.args.get("on") or node.args.get("using")
        ):
            raise _reject("join_requires_on")
        if isinstance(node, exp.Literal) and node.is_string and redact_text(node.this) != node.this:
            raise _reject("sensitive_literal_blocked")

    bindings: dict[str, tuple[OutputField, ...]] = {}
    binding_schemas: dict[str, str] = {}
    for table in stmt.find_all(exp.Table):
        if table.catalog or not isinstance(table.parent, (exp.Join, exp.From)):
            raise _reject("unknown_table")
        name = _identifier(table.this)
        alias = _identifier(table.args["alias"].this) if table.alias else name
        if alias in bindings:
            raise _reject("duplicate_table_alias")
        if not table.db and name in scopes:
            bindings[alias] = scopes[name]
            continue
        view = catalog.get(name)
        if view is None:
            raise _reject("unknown_table")
        schema, actual = view.qualified.split(".")
        if actual != name or (table.db and _identifier(table.args["db"]) != schema):
            raise _reject("unknown_table")
        bindings[alias] = view.fields
        binding_schemas[alias] = schema
        relations[view.qualified] = None
        # Never let the connection search path select a different object.
        table.set("db", exp.to_identifier(schema, quoted=True))
        table.set("this", exp.to_identifier(name, quoted=True))
    if not 1 <= len(bindings) <= 8:
        raise _reject("too_many_tables")

    def resolve(column: exp.Column) -> FieldKind:
        if column.catalog:
            raise _reject("unknown_column")
        if column.db:
            col_schema = _identifier(column.args["db"])
            col_tbl = _identifier(column.args["table"]) if column.table else None
            if not col_tbl or binding_schemas.get(col_tbl) != col_schema:
                raise _reject("unknown_column")
            column.set("db", None)
        name = _identifier(column.this)
        prefix = _identifier(column.args["table"]) if column.table else None
        matches = [
            f.kind for alias, columns in bindings.items() if not prefix or alias == prefix
            for f in columns if f.name == name
        ]
        if len(matches) == 0:
            ref = f"{prefix}.{name}" if prefix else name
            raise _reject(f"unknown_column:{ref}")
        if len(matches) > 1:
            raise _reject(f"ambiguous_column:{name}")
        if matches[0] is FieldKind.SECRET:
            raise _reject("secret_column_blocked")
        return matches[0]

    expressions = []
    for item in stmt.expressions:
        if isinstance(item, exp.Star):
            if len(bindings) != 1:
                raise _reject("star_not_allowed_with_join")
            # Expand against the approved snapshot, so new DB columns stay invisible.
            expressions.extend(
                exp.column(f.name, quoted=True)
                for f in next(iter(bindings.values()))
                if f.kind is not FieldKind.SECRET
            )
        else:
            expressions.append(item)
    if not 1 <= len(expressions) <= 512:
        raise _reject("invalid_projection_count")
    fields = []
    projections = []
    aliases: dict[str, FieldKind] = {}
    for index, item in enumerate(expressions):
        expr = item.unalias()
        if isinstance(item, exp.Alias):
            name = _identifier(item.args["alias"])
        elif isinstance(expr, exp.Column):
            name = _identifier(expr.this)
        else:
            name = f"result_{index + 1}"
        if name.casefold() in aliases:
            raise _reject("duplicate_alias")
        kinds = [resolve(c) for c in expr.find_all(exp.Column)]
        if not kinds and not expr.find(exp.Count):
            raise _reject("constant_projection_not_allowed")
        kind = _PUBLIC
        if isinstance(expr, exp.Column):
            kind = resolve(expr)
        elif isinstance(expr, exp.Count) and all(
            k in (_PUBLIC, FieldKind.PERSONAL_IDENTIFIER) for k in kinds
        ):
            kind = _PUBLIC
        elif any(k not in _CLAUSE_ALLOWED_KINDS for k in kinds):
            kind = FieldKind.SENSITIVE
        elif any(k is FieldKind.PERSON_NAME for k in kinds):
            kind = FieldKind.PERSON_NAME
        elif any(k is FieldKind.PERSONAL_IDENTIFIER for k in kinds):
            kind = FieldKind.PERSONAL_IDENTIFIER
        label = classify_field({"name": name}).kind
        if label is FieldKind.SECRET:
            raise _reject("secret_column_blocked")
        if kind is _PUBLIC:
            kind = label
        aliases[name.casefold()] = kind
        fields.append(OutputField(name, kind))
        projections.append(exp.alias_(expr.copy(), name, quoted=True))

    if stmt.args.get("distinct") is not None:
        if any(f.kind not in _CLAUSE_ALLOWED_KINDS for f in fields):
            raise _reject("select_distinct_on_protected")

    # Prevent inference via row membership, sorting or grouping on protected PII fields
    # (EMAIL, PHONE, SENSITIVE, SECRET). Entity identifiers & names remain allowed in
    # analytical clauses while DataMaskingEngine enforces role-based masking on output.
    for key in ("where", "having", "group", "order", "joins"):
        clauses = stmt.args.get(key) or []
        for clause in clauses if isinstance(clauses, list) else [clauses]:
            if key in ("group", "order"):
                for term in clause.expressions:
                    term = term.this if isinstance(term, exp.Ordered) else term
                    if isinstance(term, exp.Literal):
                        raise _reject(
                            "order_by_positional_not_allowed"
                            if key == "order"
                            else "group_by_positional_not_allowed"
                        )
                    if not isinstance(term, exp.Column):
                        if key == "group" and isinstance(term, _SAFE_GROUP_EXPR_NODES):
                            continue
                        if key == "order" and isinstance(term, _SAFE_ORDER_EXPR_NODES):
                            continue
                        raise _reject(
                            "order_by_invalid" if key == "order" else "group_by_invalid"
                        )
            for col in clause.find_all(exp.Column):
                alias_kind = aliases.get(_identifier(col.this).casefold())
                if key in ("order", "group") and not col.table and alias_kind is not None:
                    if alias_kind not in _CLAUSE_ALLOWED_KINDS:
                        raise _reject(
                            "protected_column_in_order_by"
                            if key == "order"
                            else "protected_column_in_group_by"
                        )
                    # A quoted spelling that differs might resolve to an input column.
                    if _identifier(col.this) not in {f.name for f in fields}:
                        raise _reject(
                            "order_by_invalid" if key == "order" else "group_by_invalid"
                        )
                else:
                    col_kind = resolve(col)
                    if col_kind not in _CLAUSE_ALLOWED_KINDS:
                        raise _reject(f"protected_column_in_{key}")

    stmt.set("expressions", projections)
    return tuple(fields)


def plan_projection(query: str, views: tuple[GuardedView, ...], cap: int) -> Projection:
    try:
        return _compile(query, views, cap)
    except Exception:
        raise denied() from None


def diagnose_projection_rejection(
    query: str, views: tuple[GuardedView, ...], cap: int = 100,
) -> str:
    """Return exact value-free structural reason code when plan_projection rejects SQL."""
    try:
        _compile(query, views, cap)
    except _ProjectionReason as exc:
        return exc.code
    except Exception:
        return "unsupported_projection"
    return "unsupported_projection"
