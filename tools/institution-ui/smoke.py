"""Run against a fresh disposable Compose stack. Requires Python Playwright and Chrome."""

import csv
import os
import re
import secrets
import subprocess
from pathlib import Path
from urllib.parse import urlencode

try:
    from playwright.sync_api import expect, sync_playwright
except ModuleNotFoundError:
    expect = None
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://localhost:3100"
API = "http://localhost:8100/api/v1"


def capture(page, filename):
    folder = os.getenv("BAYAN_UI_SCREENSHOTS")
    if folder:
        destination = Path(folder)
        destination.mkdir(parents=True, exist_ok=True)
        page.evaluate("document.fonts.ready.then(() => true)")
        page.screenshot(path=destination / filename, full_page=True, animations="disabled")


def run():
    password = secrets.token_urlsafe(18) + "A7"
    if os.getenv("BAYAN_UI_HOST_SERVERS") == "1":
        from app.services.auth import PostgresAuthRepository, hash_password
        from app.services.auth.bootstrap_owner import provision_first_owner

        database_url = os.environ["DATABASE_URL"]
        if "bayan_ui_test" not in database_url:
            raise RuntimeError("Host smoke mode requires the isolated bayan_ui_test database.")
        import psycopg

        with psycopg.connect(database_url) as connection:
            database_name = connection.execute("SELECT current_database()").fetchone()[0]
        if database_name != "bayan_ui_test":
            raise RuntimeError(f"Refusing to create a test owner in {database_name!r}.")
        print("Verified API database:", database_name)
        repository = PostgresAuthRepository(database_url=database_url)
        existing = repository.find_user_by_email("owner@bayan.test")
        if existing:
            if existing["tenant_id"] != "university-demo" or existing["roles"] != ["owner"]:
                raise RuntimeError("Existing test-owner record requires manual review.")
            repository.update_password(existing["user_id"], hash_password(password))
        else:
            owner = repository.create_user(
                email="owner@bayan.test", display_name="مالك مؤسسة التجربة",
                tenant_id="university-demo", password_hash=hash_password(password),
            )
            provision_first_owner(repository, tenant_id="university-demo", user_id=owner["user_id"])
    else:
        subprocess.run(
            ["docker", "compose", "-f", "compose.institution-test.yml", "exec", "-T", "api",
             "python", "/app/test_ui_owner.py"],
            cwd=ROOT, input=password + "\n", text=True, check=True,
        )
    if sync_playwright is None:
        from smoke_chrome_cdp import run_chrome_cdp

        run_chrome_cdp(password)
        return
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(ORIGIN + "/settings/members")
        page.wait_for_url("**/login?**")
        login(page, "owner@bayan.test", password)
        expect(page.get_by_role("heading", name="إدارة الموظفين")).to_be_visible()
        expect(page.get_by_text("owner@bayan.test", exact=True)).to_be_visible()
        page.get_by_role("button", name="إضافة موظف").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("اسم الموظف").fill("موظف اختبار")
        dialog.get_by_label("البريد الإلكتروني").fill("viewer@bayan.test")
        dialog.get_by_label("كلمة المرور").fill(password)
        # Only scenes from the tenant's grant authority are offered; the API
        # still rejects an invalid grant even if a client bypasses the checkboxes.
        scene = dialog.get_by_role("checkbox", name=re.compile("v_student_profile"))
        expect(scene).to_have_count(1)
        expect(dialog.get_by_role(
            "checkbox", name=re.compile("v_unavailable_for_ui_test")
        )).to_have_count(0)
        scene.check()
        dialog.get_by_role("button", name="حفظ العضوية").click()
        member = page.get_by_role("row").filter(has_text="viewer@bayan.test")
        expect(member).to_contain_text("مشاهد")
        expect(member).to_contain_text("v_student_profile")
        owner_token = token_from(page)
        rejected = page.request.post(
            API + "/users", headers=bearer(owner_token),
            data={
                "display_name": "موظف مرفوض", "email": "invalid@bayan.test",
                "password": password, "role": "viewer",
                "allowed_views": ["v_unavailable_for_ui_test"],
            },
        )
        assert rejected.status == 422
        assert rejected.json()["detail"]["code"] == "invalid_scene_grant"
        viewer = browser.new_page(viewport={"width": 390, "height": 844})
        viewer.goto(ORIGIN + "/settings/members")
        viewer.wait_for_url("**/login?**")
        login(viewer, "viewer@bayan.test", password)
        viewer_token = check_limited_role(viewer, "viewer")
        member.get_by_role("button", name="تعديل موظف اختبار").click()
        dialog.get_by_label("دور الموظف").select_option("analyst")
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(member).to_contain_text("محلل")
        assert viewer.request.get(API + "/auth/me", headers=bearer(viewer_token)).status == 401
        viewer.close()
        capture(page, "members-desktop.png")
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.get_by_role("heading", name="إدارة الموظفين")).to_be_visible()
        page.wait_for_function("document.documentElement.scrollWidth <= window.innerWidth")
        # Check the actual member content, not just the document width.
        mobile_member = page.locator(".in-table tbody tr").filter(has_text="viewer@bayan.test")
        expect(mobile_member).to_be_visible()
        mobile_edit = mobile_member.get_by_role("button", name="تعديل موظف اختبار")
        mobile_edit.scroll_into_view_if_needed()
        expect(mobile_edit).to_be_in_viewport()
        capture(page, "members-mobile.png")
        page.get_by_role("button", name="إضافة موظف").click()
        expect(dialog.get_by_label("اسم الموظف")).to_be_visible()
        capture(page, "member-editor-mobile.png")
        dialog.get_by_role("button", name="إلغاء").click()
        page.set_viewport_size({"width": 1280, "height": 900})

        # Generate enough read events to exercise a second audit page. The
        # audit reads made while paging must not move the fixed snapshot.
        for _ in range(24):
            response = page.request.get(API + "/users", headers=bearer(owner_token))
            assert response.status == 200

        audit_responses = []

        def collect_audit_page(response):
            if "/audit?" in response.url and "/export.csv" not in response.url:
                audit_responses.append({
                    "url": response.url,
                    "boundary": response.headers.get("x-audit-as-of"),
                    "status": response.status,
                    "rows": response.json(),
                })

        page.on("response", collect_audit_page)
        page.get_by_role("navigation", name="إدارة المؤسسة").get_by_role(
            "link", name="سجل التدقيق", exact=True
        ).click()
        expect(page.get_by_role("heading", name="سجل التدقيق")).to_be_visible()
        next_page = page.get_by_role("button", name="التالي")
        expect(next_page).to_be_enabled()
        first_page = next(
            item for item in audit_responses if "offset=0" in item["url"]
        )
        assert first_page["status"] == 200
        boundary = first_page["boundary"]
        assert boundary

        # This read is after the first page was captured. It must not enter the
        # captured snapshot or shift the offset used by the browser's next page.
        snapshot_response = page.request.get(
            API + "/audit?" + urlencode({"limit": 1000, "as_of": boundary}),
            headers=bearer(owner_token),
        )
        assert snapshot_response.status == 200
        snapshot = snapshot_response.json()
        expected_ids = [row["event_id"] for row in snapshot]
        assert len(expected_ids) > 20 and len(expected_ids) == len(set(expected_ids))
        assert [row["event_id"] for row in first_page["rows"][:20]] == expected_ids[:20]

        with page.expect_response(
            lambda response: "/audit?" in response.url and "offset=20" in response.url
        ):
            next_page.click()
        expect(page.get_by_text("الصفحة 2", exact=True)).to_be_visible()
        expect(page.locator(".in-audit details")).to_have_count(min(20, len(expected_ids) - 20))
        second_page = next(
            item for item in reversed(audit_responses) if "offset=20" in item["url"]
        )
        assert second_page["status"] == 200 and second_page["boundary"] == boundary
        assert "offset=20" in second_page["url"]
        second_ids = [row["event_id"] for row in second_page["rows"][:20]]
        assert second_ids == expected_ids[20:40]
        assert len(expected_ids[:20] + second_ids) == len(set(expected_ids[:20] + second_ids))

        with page.expect_download() as saved_page_two:
            page.get_by_role("button", name="تصدير الصفحة CSV").click()
        with saved_page_two.value.path().open(encoding="utf-8-sig", newline="") as f:
            page_two_records = list(csv.DictReader(f))
        assert [record["event_id"] for record in page_two_records] == second_ids

        page.get_by_role("button", name="السابق").click()
        expect(page.get_by_text("الصفحة 1", exact=True)).to_be_visible()
        page.get_by_label("نوع العملية").select_option("member.create")
        page.get_by_role("button", name="تطبيق", exact=True).click()
        detail = page.locator("details").filter(has_text="إضافة مستخدم")
        expect(detail).to_have_count(1)
        detail.locator("summary").click()
        expect(detail.get_by_text("الموظف المعني", exact=True)).to_be_visible()
        with page.expect_download() as saved:
            page.get_by_role("button", name="تصدير الصفحة CSV").click()
        with saved.value.path().open(encoding="utf-8-sig", newline="") as f:
            records = list(csv.DictReader(f))
        assert len(records) == 1 and records[0]["event_type"] == "member.create"
        assert records[0]["decision"] == "allowed"
        capture(page, "audit-desktop.png")
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.get_by_role("heading", name="سجل التدقيق")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        capture(page, "audit-mobile.png")
        limited = browser.new_page(viewport={"width": 390, "height": 844})
        limited.goto(ORIGIN + "/settings/members")
        limited.wait_for_url("**/login?**")
        login(limited, "viewer@bayan.test", password)
        token = check_limited_role(limited, "analyst")
        page.set_viewport_size({"width": 1280, "height": 900})
        page.goto(ORIGIN + "/settings/members")
        member.get_by_role("button", name="تعديل موظف اختبار").click()
        dialog.get_by_label("تفعيل العضوية").uncheck()
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(member).to_contain_text("معطّل")
        assert limited.request.get(API + "/auth/me", headers=bearer(token)).status == 401
        limited.close()

        # Reactivate the same member with a deliberately empty grant.
        member.get_by_role("button", name="تعديل موظف اختبار").click()
        dialog.get_by_label("دور الموظف").select_option("viewer")
        dialog.get_by_role("checkbox", name=re.compile("v_student_profile")).uncheck()
        dialog.get_by_label("تفعيل العضوية").check()
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(member).to_contain_text("نشط")
        expect(member).to_contain_text("دون مشاهد")
        assert page.request.get(API + "/auth/me", headers=bearer(token)).status == 401
        fresh = browser.new_page()
        fresh.goto(ORIGIN + "/settings/members")
        fresh.wait_for_url("**/login?**")
        login(fresh, "viewer@bayan.test", password)
        check_limited_role(fresh, "viewer")
        fresh.close()

        # An admin can use both panels, but cannot assign or edit the owner.
        page.get_by_role("button", name="إضافة موظف").click()
        dialog.get_by_label("اسم الموظف").fill("مسؤول اختبار")
        dialog.get_by_label("البريد الإلكتروني").fill("admin@bayan.test")
        dialog.get_by_label("كلمة المرور").fill(password)
        dialog.get_by_label("دور الموظف").select_option("admin")
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(page.get_by_role("row").filter(has_text="admin@bayan.test")).to_contain_text("مسؤول تقنية المعلومات")
        admin = browser.new_page()
        admin.goto(ORIGIN + "/settings/members")
        admin.wait_for_url("**/login?**")
        login(admin, "admin@bayan.test", password)
        expect(admin.get_by_role("row").filter(has_text="owner@bayan.test")).to_be_visible()
        expect(admin.get_by_role("row").filter(has_text="owner@bayan.test").get_by_role("button")).to_have_count(0)
        expect(admin.get_by_role("row").filter(has_text="admin@bayan.test").get_by_role("button")).to_have_count(0)
        admin.get_by_role("button", name="إضافة موظف").click()
        admin_dialog = admin.get_by_role("dialog")
        expect(admin_dialog.locator("option[value=owner]")).to_have_count(0)
        admin_dialog.get_by_role("button", name="إلغاء").click()
        owner_id = page.request.get(API + "/auth/me", headers=bearer(owner_token)).json()["principal"]["user_id"]
        admin_headers = bearer(token_from(admin))
        res = admin.request.patch(API + "/users/" + owner_id, headers=admin_headers, data={"role": "viewer"})
        assert res.status == 403
        res = admin.request.get(API + "/users", headers={**admin_headers, "X-Bayan-Tenant-Id": "foreign-tenant"})
        assert res.status == 403
        admin.get_by_role("navigation", name="إدارة المؤسسة").get_by_role(
            "link", name="سجل التدقيق", exact=True
        ).click()
        admin.get_by_label("القرار").select_option("denied")
        admin.get_by_role("button", name="تطبيق", exact=True).click()
        expect(admin.locator("details").filter(has_text="تعديل صلاحيات مستخدم").first).to_be_visible()
        expect(admin.locator("details").filter(has_text="تعديل صلاحيات مستخدم").first).to_contain_text("ممنوع")
        capture(admin, "audit-denied.png")
        browser.close()
    print("Passed browser checks for login, validation, role changes, revocation, reactivation, role boundaries, denied audit events, filtered CSV and mobile.")


def bearer(token):
    return {"Authorization": "Bearer " + token}


def token_from(page):
    token = page.evaluate("localStorage.getItem('bayan.auth.token')")
    assert token
    return token


def check_limited_role(page, role):
    # Limited roles land on their own workspace after login and cannot enter
    # institution administration; the shell shows a denial alert instead.
    page.wait_for_url("**/chat")
    token = token_from(page)
    headers = bearer(token)
    identity = page.request.get(API + "/auth/me", headers=headers)
    assert identity.status == 200 and identity.json()["principal"]["roles"] == [role]
    for route, admin_button in (
        ("/settings/members", "إضافة موظف"),
        ("/settings/audit", "تصدير الصفحة CSV"),
    ):
        page.goto(ORIGIN + route)
        expect(page.get_by_role("main").get_by_role("alert")).to_contain_text(
            "هذه المساحة غير متاحة"
        )
        expect(page.get_by_role("button", name=admin_button)).to_have_count(0)
    for endpoint in ("users", "audit", "audit/export.csv"):
        assert page.request.get(API + "/" + endpoint, headers=headers).status == 403
    return token


def login(page, email, password):
    page.locator('input[type="email"]').fill(email)
    page.locator('input[type="password"]').fill(password)
    page.locator('form button[type="submit"]').click()


if __name__ == "__main__":
    run()
