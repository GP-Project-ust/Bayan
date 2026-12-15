# AK-02 integration handoff — Issue #64

## Implemented within the auth/users ownership boundary

- Sessions bind to an active user and exact tenant membership. Revoked,
  expired, ambiguous and legacy unbound sessions fail authentication.
- Member storage is scoped to the authenticated tenant; writes serialize
  on a tenant-specific transaction lock and revoke only the affected
  membership's sessions. Owner/admin manage institutional roles.
- GET / POST / PATCH under `/api/v1/users` are wired by the pre-existing router.
- Empty or malformed restricted-role view grants now resolve to an empty
  list, not a wildcard. Only owner/admin can receive the `None` entitlement.
  Technical bootstrap roles do not receive institutional SQL grants.
- An empty grant is a valid configuration (no SQL views). This supersedes
  the temporary nonempty-grant requirement used during AK-02.05–12.
- `ResourceAuthorization` provides explicit chat/document/report/conversation
  permission and tenant checks. For private conversations/reports it also
  requires matching ownership.
- `resolve_query_scope(principal, source_id=..., repository=..., grant_store=...)`
  checks the live tenant/source catalog and its dependencies. Pass a
  `RestrictedGrantStore` backed by the current auth repository to enable
  explicit Restricted approvals. See [the policy contract](security/README.md).
  Stop on an empty scope or an authorization error. Use `scope.catalog`
  directly and call `scope.require_views` with every resolved relation.

## Integration obligations (not implemented by this branch)

The frozen ADR-004/011 files are unchanged. New resource helpers are internal,
not automatically enforced by every endpoint or agent.

| Consumer | Integration requirement | Owner |
|---|---|---|
| chat.py / stream.py | Authenticate and call require_chat; derive tenant exclusively from Principal; pass exact grant scope; reject unauthorized use before graph and before streaming | Integration lead |
| sql_agent.py / execution | Resolve the active source from verified tenant, construct authorized scope, stop on empty, use its catalog (never static fallback), validate all resolved AST relation names, bind the read-only connection/search path to the same source | Integration lead + AK-03 |
| rag_agent / documents | Scope retrieval by authenticated tenant, check documents.read/upload, keep classification filters; no cross-tenant fallback | Integration lead |
| conversations | Keep storage predicates tenant + user; apply current resource permissions | Integration lead |
| reports | Before export/download verify conversations.export and authoritative artifact tenant + owner; scope storage lookup as well | Reports owner |
| audit | Record refusals and administrative actions without secrets, scoped by verified tenant | AK-04 |

The existing REST/SSE endpoints already call resolve_allowed_views and forward
the resulting scope. That is not a substitute for the integration obligations
above: the existing SQL executor still uses a configured demo DSN, and the
frozen catalog can fall back to static views. No claim of complete tenant SQL
isolation is made until the lead's per-tenant connector and policy integration
are tested together. AK-03 must add server-side masking before model access.

Resource helpers must receive an authenticated server Principal and resource
identifiers from trusted storage, never a body/header/LLM-generated identity.
An AuthorizedQueryScope is request-local, not a reusable capability or a
connection credential. Session/role changes must be rechecked on later requests.
Do not bypass or monkeypatch the protected routing/state contracts in production.

## Deployment notes

Review existing membership/email duplicates before migration; the additive
schema change refuses duplicates instead of deleting them. Existing sessions
without membership_id require sign-in again. The first institutional owner
must be explicitly provisioned by a deployment operator using bootstrap_owner;
there is no automatic promotion. Keep any separate technical platform admin
needed for global provider settings. Do not execute provisioning against a
production database without the lead's approval.

Regression adjustments: old chat protection tests asserted an unsafe wildcard
for empty viewer grants and technical admins. Those assertions were updated.
The positive live SQL stream test now supplies an explicit institutional viewer
grant, preserving the actual SQL table test. No protected runtime file changed.

Verification: use the final commit's GitHub Actions run (pytest including real
PostgreSQL, Ruff, frontend build, secret/encoding checks). Live institutional
Odoo integration, full data-tier enforcement, and skipped tests remain
separate acceptance gates.
