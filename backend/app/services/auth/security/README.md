# AK-03 phase one — security foundations (FR-29)

Implemented in auth/security without modifying shared agent contracts.

- SecurityTier parses the four explicit catalog declarations. Missing,
  unknown and malformed classifications are rejected.
- ResourcePolicy identifies an active view/table by tenant, source, schema
  and name. SecurityDecision has explicit ALLOW, DENY and MASK_REQUIRED
  outcomes. It cannot be used as a boolean.
- SecurityPolicyEngine uses the AK-02 AuthorizationEngine/TenantContext.
  It requires an institutional role, chat permission, matching tenant and
  source, and a matching view entitlement. Physical tables are denied.
  Blacklist always denies. Restricted denies until the explicit grant
  mechanism (AK-03.05). Masked produces an obligation, not raw-data access.
- The existing internal resolve_query_scope helper uses this engine and
  still exposes only declared Public views. The frozen SQL catalog and
  existing REST/SSE execution path are not replaced by this phase.
- classify_field/classify_entry_fields inspect existing semantic metadata:
  technical names, Arabic labels/descriptions, semantic type, key flags,
  data type and bounded, high-confidence patterns in categorical samples.
  Findings contain only column identity, kind and evidence code, never
  sample values. Secret -> BLOCK; recognized sensitive field -> PROTECT;
  unclassified -> REVIEW. Unknown is not certified safe.
- Classification is intentionally conservative, not proof of anonymity.
  A Public declaration may still contain sensitive fields. Phase one does
  not sanitize metadata, query output, aliases, expressions or LLM inputs.
  AK-03.06–11 must enforce field handling and provenance before release.

Trust boundary: use only a server-authenticated Principal and resource/source
identifiers from trusted storage. The decision does not authenticate tokens,
certify source connection binding, or itself execute/mask SQL. The complete
Blacklist pipeline, explicit Restricted grants, masking, categorical sample
remediation and runtime enforcement remain separate acceptance gates.
