"""Report creation respects RBAC and keeps the remaining formats available."""

from types import SimpleNamespace

from app.agents.reporter_agent import reporter_agent_node
from app.services.auth import AuthService, InMemoryAuthRepository, hash_password
from app.services.auth.security.agent_access import AgentAccess
from app.services.onboarding.governance.identity import AuthorizationError
from app.services.reporting import service as reporting_service


def _access(role: str) -> AgentAccess:
    repo = InMemoryAuthRepository()
    user = repo.create_user(
        email=f"{role}@example.test",
        password_hash=hash_password("Test1234", iterations=1000),
        display_name=role,
        tenant_id="tenant-a",
    )
    repo._memberships[user["user_id"]].update(
        roles=[role], allowed_views=["v_program_stats"],
    )
    auth = AuthService(repository=repo)
    login = auth.login(email=user["email"], password="Test1234")
    return AgentAccess(login["principal"], auth.restricted_grants())


def test_viewer_can_create_report_artifact(monkeypatch):
    access = _access("viewer")
    artifact = {
        "report_id": "r-1", "title": "تقرير النتائج — بيان",
        "filename": "bayan-report.pdf", "format": "pdf",
        "download_url": "/api/v1/reports/r-1/download",
    }
    monkeypatch.setattr(
        "app.agents.reporter_agent.create_reports", lambda _state: [artifact],
    )
    graph = SimpleNamespace(invoke=reporter_agent_node)
    result = access.invoke(graph, {
        "question": "أنشئ تقرير للطلاب",
        "answer": "نتائج الاستعلام",
        "query_results": [{"program_name": "المحاسبة", "student_count": 62}],
        "report_scope": "scope",
        "agent_trace": [],
    })

    assert result["report"] == artifact
    assert result["reports"] == [artifact]
    assert "report_error" not in result


def test_report_permission_error_is_explained(monkeypatch):
    def denied(_state):
        raise AuthorizationError("permission_denied", "x")

    monkeypatch.setattr("app.agents.reporter_agent.create_reports", denied)
    access = _access("viewer")
    graph = SimpleNamespace(invoke=reporter_agent_node)
    result = access.invoke(graph, {
        "question": "أنشئ تقرير للطلاب",
        "answer": "نتائج الاستعلام",
        "query_results": [{"program_name": "المحاسبة", "student_count": 62}],
        "report_scope": "scope",
        "agent_trace": [],
    })

    assert "يتطلب صلاحية إنشاء التقارير" in result["report_error"]
    assert "تصدير CSV" in result["report_error"]
    assert result["agent_trace"][0]["status"] == "failed"
    assert "reports" not in result


def test_one_failing_renderer_does_not_hide_other_formats(monkeypatch):
    def fake_create_report(state, format_name=None):
        if format_name == "pdf":
            raise ValueError("تعذر توليد PDF")
        return {"format": format_name}

    monkeypatch.setattr(reporting_service, "create_report", fake_create_report)
    reports = reporting_service.create_reports({"query_results": [{"a": 1}]})
    assert [item["format"] for item in reports] == ["docx", "xlsx"]
