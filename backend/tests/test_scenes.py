"""اختبارات قائمة المشاهد الدلالية والتحقق منها قبل المحادثة."""

from __future__ import annotations

import pytest

from app.api.v1.endpoints.chat import _resolve_request_scene
from app.services.onboarding.governance.identity import AuthorizationError, Principal
from app.services.onboarding.indexing.models import SemanticEntry
from app.services.scenes import list_available_scenes, resolve_scene_for_principal


@pytest.mark.parametrize("streaming", [False, True])
def test_resolved_scene_reaches_sql_node_through_compiled_graph(monkeypatch, streaming):
    from app.agents import graph as graph_module

    observed = {}
    scene = {
        "scene_id": "v_students",
        "scene_name": "Students demo",
        "scene_tables": ["students"],
    }

    def supervisor(_state):
        return {"route": "sql_agent", "route_plan": ["sql_agent"]}

    def sql_node(state):
        observed.update({key: state.get(key) for key in scene})
        return {"answer": "done"}

    monkeypatch.setattr(graph_module, "supervisor_node", supervisor)
    monkeypatch.setattr(graph_module, "sql_agent_node", sql_node)
    graph = graph_module.build_graph()
    initial = {"question": "List students", **scene}
    if streaming:
        list(graph.stream(initial, stream_mode="updates"))
    else:
        graph.invoke(initial)

    assert observed == scene


def _principal(
    *,
    tenant_id: str = "tenant-a",
    allowed_views: tuple[str, ...] = ("v_students",),
    role: str = "viewer",
) -> Principal:
    return Principal(
        user_id="user-a",
        tenant_id=tenant_id,
        roles=frozenset({role}),
        permissions=frozenset(),
        membership_id="membership-a",
        session_id="session-a",
        allowed_views=allowed_views,
    )


def _entry(
    *, tenant_id: str = "tenant-a", name: str = "v_students", state: str = "indexed"
) -> SemanticEntry:
    return SemanticEntry(
        entry_id=f"{tenant_id}:{name}",
        tenant_id=tenant_id,
        source_id="source-a",
        schema_name="public",
        schema_qualified_name=f"public.{name}",
        object_ref=f"source-a::public::{name}",
        entry_type="view",
        technical_name=name,
        label_ar="ملف الطلاب",
        description_ar="المشهد المعتمد للطلاب",
        description_source="database_comment",
        classification="public",
        concepts=(),
        synonyms=(),
        searchable_text="مشهد الطلاب",
        metadata_payload={"dependencies": ["public.students"]},
        metadata_fingerprint="fp",
        content_hash="hash",
        embedding_config_id="mock",
        catalog_version="v1",
        rules_version="r1",
        indexing_state=state,
    )


class _Repository:
    def __init__(self, entries: list[SemanticEntry]):
        self.entries = entries

    def list_active_views(self, *, tenant_id, allowed_views, allowed_classifications):
        return [
            entry
            for entry in self.entries
            if entry.tenant_id == tenant_id
            and (allowed_views is None or entry.technical_name in allowed_views)
            and entry.classification in allowed_classifications
            and entry.indexing_state == "indexed"
        ]


def test_scene_listing_is_tenant_scoped_and_returns_approved_scene(monkeypatch):
    repository = _Repository([_entry(), _entry(tenant_id="tenant-b")])
    monkeypatch.setattr("app.services.scenes._load_table_names", lambda *_args, **_kwargs: {})

    scenes = list_available_scenes(_principal(), repository=repository)

    assert [scene["id"] for scene in scenes] == ["v_students"]
    assert scenes[0]["approved"] is True
    assert scenes[0]["table_names"] == ["students"]


def test_scene_listing_honors_member_view_grants(monkeypatch):
    repository = _Repository([_entry()])
    monkeypatch.setattr("app.services.scenes._load_table_names", lambda *_args, **_kwargs: {})

    scenes = list_available_scenes(
        _principal(allowed_views=("v_other",), role="viewer"), repository=repository
    )

    assert scenes == []


def test_scene_resolution_rejects_cross_tenant_scene():
    repository = _Repository([_entry(tenant_id="tenant-b")])

    with pytest.raises(AuthorizationError) as error:
        resolve_scene_for_principal(_principal(), "v_students", repository=repository)

    assert error.value.code == "scene_access_denied"


def test_scene_resolution_rejects_scene_outside_member_grant():
    repository = _Repository([_entry()])

    with pytest.raises(AuthorizationError) as error:
        resolve_scene_for_principal(
            _principal(allowed_views=("v_other",), role="viewer"),
            "v_students",
            repository=repository,
        )

    assert error.value.code == "scene_access_denied"


def test_chat_scene_validation_is_optional_and_checks_explicit_scene(monkeypatch):
    expected = {"id": "v_students", "name_ar": "ملف الطلاب", "table_names": ["students"]}
    monkeypatch.setattr(
        "app.api.v1.endpoints.chat.resolve_scene_for_principal",
        lambda principal, scene_id: expected,
    )

    assert _resolve_request_scene(_principal(), "v_students") is expected
    assert _resolve_request_scene(_principal(), None) is None


def test_chat_scene_validation_maps_revoked_scene_to_forbidden(monkeypatch):
    def reject_scene(_principal, _scene_id):
        raise AuthorizationError("scene_access_denied", "المشهد غير متاح.")

    monkeypatch.setattr(
        "app.api.v1.endpoints.chat.resolve_scene_for_principal", reject_scene
    )

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        _resolve_request_scene(_principal(), "v_students")

    assert error.value.status_code == 403
    assert error.value.detail["code"] == "scene_access_denied"


def test_scene_list_requires_authenticated_membership(bare_client):
    response = bare_client.get("/api/v1/scenes")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "identity_required"


def test_scene_list_returns_only_service_approved_entries(client, monkeypatch):
    expected = [{"id": "v_students", "name_ar": "ملف الطلاب", "approved": True}]
    observed = {}

    def list_scenes(principal, **kwargs):
        observed["tenant_id"] = principal.tenant_id
        observed["kwargs"] = kwargs
        return expected

    monkeypatch.setattr("app.api.v1.endpoints.scenes.list_available_scenes", list_scenes)

    response = client.get("/api/v1/scenes")

    assert response.status_code == 200
    assert response.json() == expected
    assert observed["tenant_id"] == "test-tenant"
    assert observed["kwargs"]["context"].tenant_id == "test-tenant"
