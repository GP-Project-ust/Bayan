"""Compile a small, auditable subset of PostgreSQL SELECT into an exact release plan."""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from .catalog_guard import GuardedView
from .classification import FieldKind, classify_field
from .masking import OutputField, denied, redact_text

# Unsupported constructs are denied, including nested scopes, set operations,
# arbitrary functions, casts, table-producing expressions, locks and SELECT INTO.
_NODES = {
    exp.Select, exp.From, exp.Table, exp.TableAlias, exp.Join, exp.Column, exp.Identifier,
    exp.Alias, exp.Star, exp.Literal, exp.Null, exp.Boolean, exp.Paren, exp.Neg,
    exp.Where, exp.Having, exp.Group, exp.Order, exp.Ordered, exp.Limit,
    exp.And, exp.Or, exp.Not, exp.Is, exp.In, exp.Between, exp.Like, exp.ILike,
    exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.DPipe,
    exp.Count, exp.Sum, exp.Min, exp.Max, exp.Avg, exp.Round, exp.Abs,
    exp.Lower, exp.Upper, exp.Length, exp.Concat, exp.Coalesce,
}
_PUBLIC = FieldKind.UNCLASSIFIED


@dataclass(frozen=True)
class Projection:
    statement: str = field(repr=False)
    preview: str
    fields: tuple[OutputField, ...]
    relations: tuple[str, ...]
    max_rows: int


def _identifier(node: exp.Expression) -> str:
    if not isinstance(node, exp.Identifier):
        raise denied()
    name = node.name if node.args.get("quoted") else node.name.lower()
    if not name.isidentifier() or len(name.encode()) > 63 or redact_text(name) != name:
        raise denied()
    return name


def _compile(query: str, views: tuple[GuardedView, ...], cap: int) -> Projection:
    if (
        not views or type(cap) is not int or not 1 <= cap <= 10000
        or not isinstance(query, str) or not 1 <= len(query) <= 16384
    ):
        raise denied()
    statements = sqlglot.parse(query, read="postgres")
    if len(statements) != 1 or type(statements[0]) is not exp.Select:
        raise denied()
    stmt = statements[0]
    for node in stmt.walk():
        if type(node) not in _NODES or (isinstance(node, exp.Select) and node is not stmt):
            raise denied()
        if isinstance(node, exp.Identifier):
            _identifier(node)
        if isinstance(node, exp.TableAlias) and node.args.get("columns"):
            raise denied()
        if isinstance(node, exp.Star) and (
            any(node.args.values()) or not isinstance(node.parent, (exp.Select, exp.Count))
        ):
            raise denied()
        if isinstance(node, exp.Join) and (
            node.args.get("method") or not node.args.get("on") or node.args.get("using")
        ):
            raise denied()
        if isinstance(node, exp.Literal) and node.is_string and redact_text(node.this) != node.this:
            raise denied()

    catalog = {view.catalog.view: view for view in views}
    bindings: dict[str, GuardedView] = {}
    for table in stmt.find_all(exp.Table):
        if table.catalog or not isinstance(table.parent, (exp.Join, exp.From)):
            raise denied()
        name = _identifier(table.this)
        view = catalog.get(name)
        if view is None:
            raise denied()
        schema, actual = view.qualified.split(".")
        if actual != name or (table.db and _identifier(table.args["db"]) != schema):
            raise denied()
        alias = _identifier(table.args["alias"].this) if table.alias else name
        if alias in bindings:
            raise denied()
        bindings[alias] = view
        # Never let the connection search path select a different object.
        table.set("db", exp.to_identifier(schema, quoted=True))
        table.set("this", exp.to_identifier(name, quoted=True))
    if not 1 <= len(bindings) <= 8:
        raise denied()

    def resolve(column: exp.Column) -> FieldKind:
        if column.db or column.catalog:
            raise denied()
        name = _identifier(column.this)
        prefix = _identifier(column.args["table"]) if column.table else None
        matches = [
            f.kind for alias, view in bindings.items() if not prefix or alias == prefix
            for f in view.fields if f.name == name
        ]
        if len(matches) != 1:
            raise denied()
        return matches[0]

    expressions = []
    for item in stmt.expressions:
        if isinstance(item, exp.Star):
            if len(bindings) != 1:
                raise denied()
            # Expand against the approved snapshot, so new DB columns stay invisible.
            expressions.extend(
                exp.column(f.name, quoted=True) for f in next(iter(bindings.values())).fields
            )
        else:
            expressions.append(item)
    if not 1 <= len(expressions) <= 512:
        raise denied()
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
            raise denied()
        kinds = [resolve(c) for c in expr.find_all(exp.Column)]
        if not kinds and not expr.find(exp.Count):
            raise denied()
        kind = _PUBLIC
        if isinstance(expr, exp.Column):
            kind = resolve(expr)
        elif any(k is not _PUBLIC for k in kinds):
            kind = FieldKind.SENSITIVE
        label = classify_field({"name": name}).kind
        if label is FieldKind.SECRET:
            raise denied()
        if kind is _PUBLIC:
            kind = label
        aliases[name.casefold()] = kind
        fields.append(OutputField(name, kind))
        projections.append(exp.alias_(expr.copy(), name, quoted=True))

    # Prevent inference via row membership, sorting or grouping on protected fields.
    # Only a direct output alias is accepted for ORDER BY. Positional keys are denied.
    for key in ("where", "having", "group", "order", "joins"):
        clauses = stmt.args.get(key) or []
        for clause in clauses if isinstance(clauses, list) else [clauses]:
            if key in ("group", "order"):
                for term in clause.expressions:
                    term = term.this if isinstance(term, exp.Ordered) else term
                    if not isinstance(term, exp.Column):
                        raise denied()
            for col in clause.find_all(exp.Column):
                alias_kind = aliases.get(_identifier(col.this).casefold())
                if key == "order" and not col.table and alias_kind is not None:
                    if alias_kind is not _PUBLIC:
                        raise denied()
                    # A quoted spelling that differs might resolve to an input column.
                    if _identifier(col.this) not in {f.name for f in fields}:
                        raise denied()
                elif resolve(col) is not _PUBLIC:
                    raise denied()

    limit = stmt.args.get("limit")
    size = cap + 1
    if limit is not None:
        if not isinstance(limit.expression, exp.Literal) or not limit.expression.is_int:
            raise denied()
        size = min(size, int(limit.expression.this))
        if size < 0:
            raise denied()
    stmt.set("expressions", projections)
    stmt = stmt.limit(size)
    statement = stmt.sql(dialect="postgres", comments=False)
    preview = stmt.transform(
        lambda n: exp.Placeholder() if isinstance(n, exp.Literal) else n,
    ).sql(dialect="postgres", comments=False)
    return Projection(statement, preview, tuple(fields), tuple(
        dict.fromkeys(view.qualified for view in bindings.values())
    ), cap)


def plan_projection(query: str, views: tuple[GuardedView, ...], cap: int) -> Projection:
    try:
        return _compile(query, views, cap)
    except Exception:
        raise denied() from None
