"""Run against a fresh disposable Compose stack. Requires Python Playwright and Chrome."""

import csv
import os
import secrets
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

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
    subprocess.run(
        ["docker", "compose", "-f", "compose.institution-test.yml", "exec", "-T", "api",
         "python", "/app/test_ui_owner.py"],
        cwd=ROOT, input=password + "\n", text=True, check=True,
    )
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
        dialog.get_by_label("المشاهد المسموحة").fill("v_student_profile")
        dialog.get_by_role("button", name="حفظ العضوية").click()
        member = page.get_by_role("row").filter(has_text="viewer@bayan.test")
        expect(member).to_contain_text("مشاهد")
        member.get_by_role("button", name="تعديل موظف اختبار").click()
        dialog.get_by_label("دور الموظف").select_option("analyst")
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(member).to_contain_text("محلل")
        capture(page, "members-desktop.png")
        page.get_by_role("link", name="سجل التدقيق", exact=True).click()
        page.get_by_label("نوع العملية").select_option("member.create")
        page.get_by_role("button", name="تطبيق", exact=True).click()
        detail = page.locator("details").filter(has_text="إضافة موظف")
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
        limited.goto(ORIGIN + "/settings/audit")
        login(limited, "viewer@bayan.test", password)
        expect(limited.get_by_role("main").get_by_role("alert")).to_contain_text("هذه المساحة متاحة")
        expect(limited.get_by_role("button", name="تصدير الصفحة CSV")).to_have_count(0)
        token = limited.evaluate("localStorage.getItem('bayan.auth.token')")
        for endpoint in ("users", "audit", "audit/export.csv"):
            res = limited.request.get(API + "/" + endpoint, headers={"Authorization": "Bearer " + token})
            assert res.status == 403
        page.goto(ORIGIN + "/settings/members")
        member.get_by_role("button", name="تعديل موظف اختبار").click()
        dialog.get_by_label("تفعيل العضوية").uncheck()
        dialog.get_by_role("button", name="حفظ العضوية").click()
        expect(member).to_contain_text("معطّل")
        res = limited.request.get(API + "/auth/me", headers={"Authorization": "Bearer " + token})
        assert res.status == 401
        browser.close()
    print("Passed browser checks for login, member creation and editing, filtered CSV, mobile, permissions and revocation.")


def login(page, email, password):
    page.locator('input[type="email"]').fill(email)
    page.locator('input[type="password"]').fill(password)
    page.locator('form button[type="submit"]').click()


if __name__ == "__main__":
    run()
