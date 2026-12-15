# AK-03.01–06 — security policy and authorized catalogs (FR-29)

Use an authenticated Principal and a source selected by the server for that
tenant. Rebuild the scope on every request. Never deserialize approvals,
policies, or identities from a client or a model.

```python
from app.services.auth.resource_scope import resolve_query_scope
from app.services.auth.security import RestrictedGrantStore

grants = RestrictedGrantStore(auth_repository)
scope = resolve_query_scope(
    principal, source_id=source_id, repository=semantic_repository, grant_store=grants,
)
# Stop on an empty catalog. Use scope.catalog directly for authorized metadata.
# After resolving every relation in the SQL AST against the same source:
scope.require_views(resolved_schema_qualified_names)
```

| Tier | Eligibility for the raw query scope |
| --- | --- |
| Public | Requires chat permission, role/view entitlement and valid lineage. |
| Masked | Withheld pending server-side masking. |
| Restricted | Additionally requires an exact, current approval, including for owners. |
| Blacklist | Always excluded, including through dependencies and aliases. |

The in-memory and pgvector readers inspect active views and tables from one
tenant/source snapshot. Scope resolution rejects providers that only expose
`list_active_views`. A filtered listing can hide a blocked view with the
same name in another schema. A missing dependency, ambiguous view name, cycle,
invalid identity or unknown classification excludes the affected paths.
Public tables can establish lineage but never become query targets. Views
must declare dependencies explicitly. Only an empty array establishes that
a view has no dependencies. Reindex legacy entries missing this metadata
before granting Restricted access or authorizing a query. Only catalog
resolution can authorize a view with dependencies.

The catalog contains technical identifiers and normalized types. Free text,
samples and synonyms are excluded. Field discovery checks names, labels,
types, key flags and categorical patterns. Secrets block the relation.
Views with recognized sensitive fields are withheld until masking is wired.
A REVIEW finding relies on the declared resource tier and warrants human
review. The classifier cannot prove the absence of personal data.

## Restricted approvals

Use `grants.grant(manager, user_id=..., entry=...)` with the authoritative
active Restricted entry. Use `grants.revoke(manager, user_id=..., policy=...)`
with its exact ResourcePolicy, even after retirement. These are server-side
methods. They share the live member management checks, self-edit protection,
and tenant write lock. Repeated writes are idempotent.

The auth schema creates `bay_restricted_view_grants` with a composite membership
foreign key. An approval matches tenant, user, membership, source, schema,
view and structural fingerprint. Changed roles, allowed views or member
activation clear the membership's approvals along with session invalidation.
Omitting the store excludes Restricted. Storage errors abort scope resolution.
`scope.restricted_views` also flags authorized descendants of Restricted views.

## Integration boundary

The SQL executor must bind its read-only connection and search path to the
same source, reject unresolved relations and check the complete AST. Never
rebuild a catalog from short names or fall back to the demo catalog.
AK-03.07–12 cover masking, index and prompt handling, and enforcement across
SQL, REST/SSE and downstream consumers. This guard relies on current discovery
metadata and cannot detect unreported changes in a live source.
