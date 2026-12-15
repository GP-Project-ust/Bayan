"""Bind trusted identity to a graph call without serializing credentials in AgentState."""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar, copy_context
from dataclasses import dataclass, field

from app.services.auth.resource_scope import ResourceAuthorization
from app.services.auth.tenant_scope import TenantContext
from app.services.onboarding.governance.identity import Principal

from .gateway import QueryGateway, QuerySource, configured_source
from .grants import RestrictedGrantStore
from .masking import denied, redact_text


@dataclass(frozen=True, repr=False)
class AgentAccess:
    principal: Principal
    grants: RestrictedGrantStore
    resolver: Callable[[TenantContext], QuerySource] = field(default=configured_source)

    @classmethod
    def from_request(cls, request, principal: Principal) -> AgentAccess:
        app_state = request.app.state
        return cls(
            principal, app_state.auth_service.restricted_grants(),
            getattr(app_state, "bayan_query_source", configured_source),
        )

    def _context(self):
        ctx = copy_context()
        ctx.run(_current.set, self)
        return ctx

    def invoke(self, graph, state):
        return self._context().run(graph.invoke, state)

    def stream(self, graph, state, config):
        # A synchronous SSE generator can resume on a different worker at each
        # next(). Enter the private request context only during graph work.
        ctx = self._context()
        iterator = ctx.run(graph.stream, state, config=config)
        try:
            while True:
                update = ctx.run(next, iterator, None)
                if update is None:
                    break
                yield update
        finally:
            if hasattr(iterator, "close"):
                ctx.run(iterator.close)


_current: ContextVar[AgentAccess | None] = ContextVar("bayan_access", default=None)


def query_gateway(tenant_id: str) -> QueryGateway:
    access = _current.get()
    if access is None or access.principal.tenant_id != tenant_id:
        raise denied()
    return QueryGateway(access.principal, access.grants, access.resolver)


def check_document_access(tenant_id: str) -> None:
    access = _current.get()
    if access is not None:
        context = ResourceAuthorization().require_document(access.principal, tenant_id=tenant_id)
        access.grants.require_live(context)


def safe_history(turns) -> list[dict]:
    return [{"role": turn.role, "content": redact_text(turn.content)} for turn in turns]
