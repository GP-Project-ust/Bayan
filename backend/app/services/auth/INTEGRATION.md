# AK-02 and AK-03 integration handoff — Issue #64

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

## Agent integration and remaining deployment work

The branch connects REST and SSE to the guarded SQL agent and checks public
RAG access using the server identity. The agent receives a restricted
catalog before generation and publishes masked results ahead of analysis,
report synthesis, history or streaming. Protected ADR-004/011 files remain
unchanged. See [source configuration and limitations](security/README.md).

| Consumer | Remaining integration work |
|---|---|
| Tenant connector | Configure an institutional reader or bind the verified per-tenant registry. Validate actual Odoo views and discovery metadata. |
| Semantic catalog | Reindex existing sources and review any historical samples. |
| Conversations and documents | Keep tenant, owner and upload checks on the separate management and download endpoints. |
| Reports | Enforce export permission and tenant/owner checks when the export service is implemented. |
| Audit | AK-04 will persist sanitized decisions and administrative events. Never store raw queries, rows, exception text or model prompts. |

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
Odoo deployment checks and skipped tests remain
separate acceptance gates.
