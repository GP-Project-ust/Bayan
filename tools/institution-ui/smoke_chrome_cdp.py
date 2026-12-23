"""Institution UI smoke runner using installed Chrome and the CDP websocket API."""

from __future__ import annotations

import concurrent.futures
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from websockets.sync.client import connect

ORIGIN = "http://localhost:3100"
API = "http://127.0.0.1:8100/api/v1"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
TEMP_ROOT = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "Temp" / "opencode"


class ChromePage:
    def __init__(self, socket_url: str):
        self.ws = connect(socket_url, origin="http://localhost", max_size=32 * 1024 * 1024)
        self.sequence = 0

    def call(self, method: str, params: dict | None = None):
        self.sequence += 1
        call_id = self.sequence
        self.ws.send(json.dumps({"id": call_id, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.ws.recv())
            if message.get("id") != call_id:
                continue
            if "error" in message:
                raise RuntimeError(f"CDP {method}: {message['error']}")
            return message.get("result", {})

    def evaluate(self, expression: str):
        result = self.call("Runtime.evaluate", {
            "expression": expression,
            "awaitPromise": True,
            "returnByValue": True,
            "userGesture": True,
        })
        if "exceptionDetails" in result:
            raise RuntimeError(result["exceptionDetails"].get("text", "JavaScript evaluation failed"))
        return result.get("result", {}).get("value")

    def navigate(self, url: str):
        self.call("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete'", 30)

    def wait(self, expression: str, timeout: float = 15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if self.evaluate(f"Boolean({expression})"):
                    return
            except RuntimeError:
                # Navigation can destroy the current execution context between
                # CDP evaluate calls; retry against the new document.
                pass
            time.sleep(0.12)
        raise AssertionError(f"Timed out waiting for: {expression}")

    def text(self):
        return self.evaluate("document.body.innerText") or ""

    def close(self):
        self.ws.close()


def chrome_target(url: str) -> ChromePage:
    endpoint = "http://127.0.0.1:9222/json/new?" + urllib.parse.quote(url, safe=":/?=&")
    request = urllib.request.Request(endpoint, method="PUT")
    with urllib.request.urlopen(request, timeout=10) as response:
        target = json.load(response)
    page = ChromePage(target["webSocketDebuggerUrl"])
    page.call("Page.enable")
    page.call("Runtime.enable")
    page.navigate(url)
    return page


def api_request(method: str, path: str, token: str, payload: dict | None = None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = response.read()
            return response.status, response.headers, body
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def click_text(page: ChromePage, text: str, tag: str = "button"):
    escaped = json.dumps(text, ensure_ascii=False)
    page.wait(f"""[...document.querySelectorAll({json.dumps(tag)})].some(n =>
      (n.innerText.trim() === {escaped} || n.getAttribute('aria-label') === {escaped})
      && !n.disabled)""")
    ok = page.evaluate(f"""(() => {{
      const e = [...document.querySelectorAll({json.dumps(tag)})]
        .find(n => n.innerText.trim() === {escaped} || n.getAttribute('aria-label') === {escaped});
      if (!e) return false; e.click(); return true;
    }})()""")
    assert ok, f"Could not click {tag} with text {text!r}; page text: {page.text()[:500]}"


def fill_label(page: ChromePage, label_text: str, value: str):
    label = json.dumps(label_text, ensure_ascii=False)
    value_js = json.dumps(value, ensure_ascii=False)
    # AdminFrame renders its panel only after /auth/me resolves.  A visible
    # page heading therefore does not yet guarantee that the filter form is
    # mounted; wait for the labelled control itself before setting it.
    page.wait(f"""[...document.querySelectorAll('label')].some(n =>
      n.textContent.trim().startsWith({label}) && n.querySelector('input,textarea,select'))""")
    ok = page.evaluate(f"""(() => {{
      const label = [...document.querySelectorAll('label')].find(n =>
        n.textContent.trim().startsWith({label}) && n.querySelector('input,textarea,select'));
      const field = label?.querySelector('input,textarea,select');
      if (!field) return false;
      const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')?.set;
      if (setter) setter.call(field, {value_js}); else field.value = {value_js};
      field.dispatchEvent(new Event('input', {{bubbles:true}}));
      field.dispatchEvent(new Event('change', {{bubbles:true}})); return true;
    }})()""")
    assert ok, f"Could not fill field {label_text!r}; page text: {page.text()[:500]}"


def wait_text(page: ChromePage, text: str, timeout: float = 20):
    expression = f"document.body.innerText.includes({json.dumps(text, ensure_ascii=False)})"
    try:
        page.wait(expression, timeout)
    except AssertionError as exc:
        location = page.evaluate("location.href")
        body = (page.text() or "").replace("\n", " ")[:800]
        raise AssertionError(f"{exc}; URL={location}; page={body!r}") from exc


def login(page: ChromePage, email: str, password: str) -> str:
    if not page.evaluate("location.pathname.includes('/login')"):
        page.evaluate("""(() => {
          const next = location.pathname + location.search + location.hash;
          localStorage.removeItem('bayan.auth.token');
          location.href = '/login?next=' + encodeURIComponent(next);
        })()""")
    page.wait("location.pathname.includes('/login')", 15)
    page.wait(
        "document.querySelector('form input[type=email]') "
        "&& document.querySelector('form input[type=password]')",
        15,
    )
    page.evaluate(f"""(() => {{
      const email = document.querySelector('input[type=email]');
      const password = document.querySelector('input[type=password]');
      const form = document.querySelector('form');
      if (!email || !password || !form) throw new Error('login form missing');
      const setValue = (field, value) => {{
        const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')?.set;
        if (setter) setter.call(field, value); else field.value = value;
        field.dispatchEvent(new Event('input', {{bubbles:true}}));
        field.dispatchEvent(new Event('change', {{bubbles:true}}));
      }};
      setValue(email, {json.dumps(email)});
      setValue(password, {json.dumps(password)});
      form.requestSubmit(); return true;
    }})()""")
    page.wait("!location.pathname.includes('/login')", 30)
    page.wait("localStorage.getItem('bayan.auth.token') !== null", 10)
    token = page.evaluate("localStorage.getItem('bayan.auth.token')")
    assert token
    return token


def select_label(page: ChromePage, label_text: str, value: str):
    fill_label(page, label_text, value)


def set_scene_checkbox(page: ChromePage, scene_id: str, checked: bool):
    scene = json.dumps(scene_id)
    wanted = json.dumps(checked)
    page.wait(f"""[...document.querySelectorAll('dialog[open] label')].some(n =>
      n.innerText.includes({scene}) && n.querySelector('input[type=checkbox]'))""")
    ok = page.evaluate(f"""(() => {{
      const label = [...document.querySelectorAll('dialog[open] label')].find(n =>
        n.innerText.includes({scene}) && n.querySelector('input[type=checkbox]'));
      const field = label?.querySelector('input[type=checkbox]');
      if (!field) return false;
      if (field.checked !== {wanted}) field.click();
      return field.checked === {wanted};
    }})()""")
    assert ok, f"Could not set scene {scene_id!r} to {checked}; page text: {page.text()[:500]}"


def check_limited_role_cdp(page: ChromePage, role: str, token: str):
    # Limited roles land on /chat and see a denial alert on admin routes.
    page.wait("location.pathname === '/chat'", 15)
    status, _, body = api_request("GET", "/auth/me", token)
    assert status == 200 and json.loads(body)["principal"]["roles"] == [role]
    for endpoint in ("/users", "/audit", "/audit/export.csv"):
        status, _, _ = api_request("GET", endpoint, token)
        assert status == 403, (endpoint, status)
    for route in ("/settings/members", "/settings/audit"):
        page.navigate(ORIGIN + route)
        wait_text(page, "هذه المساحة غير متاحة")
        text = page.text()
        assert "إضافة موظف" not in text and "تصدير الصفحة CSV" not in text


def run_chrome_cdp(password: str):
    if not CHROME.exists():
        raise RuntimeError(f"Chrome executable not found: {CHROME}")
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.mkdtemp(prefix="bayan-s3-chrome-profile-", dir=TEMP_ROOT))
    downloads = Path(tempfile.mkdtemp(prefix="bayan-s3-chrome-downloads-", dir=TEMP_ROOT))
    screenshots = Path(os.environ.get("BAYAN_UI_SCREENSHOTS", str(TEMP_ROOT / "bayan-s3-chrome-screenshots")))
    screenshots.mkdir(parents=True, exist_ok=True)
    os.environ["BAYAN_UI_SCREENSHOTS"] = str(screenshots)
    if os.getenv("BAYAN_UI_CDP_EXTERNAL") != "1":
        try:
            with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1):
                raise RuntimeError("CDP port 9222 is already in use; refusing to attach to another Chrome profile.")
        except urllib.error.URLError:
            pass
        chrome_args = (
            f'--user-data-dir="{profile}" --remote-debugging-port=9222 '
            "--remote-allow-origins=* --no-first-run --no-default-browser-check about:blank"
        )
        launch_command = (
            f"Start-Process -FilePath '{CHROME}' -ArgumentList '{chrome_args}' | Out-Null"
        )
        launcher = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", launch_command],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=15,
        )
        if launcher.returncode:
            raise RuntimeError(f"PowerShell could not start Chrome: {launcher.stderr.strip()}")
    pages: list[ChromePage] = []
    browser_ws = None
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=1) as response:
                    browser_ws = json.load(response)["webSocketDebuggerUrl"]
                    break
            except Exception:
                time.sleep(0.2)
        else:
            raise RuntimeError("Chrome DevTools endpoint 127.0.0.1:9222 did not start")

        page = chrome_target(ORIGIN + "/settings/members")
        pages.append(page)
        page.wait("location.pathname.includes('/login')", 30)
        owner_token = login(page, "owner@bayan.test", password)
        wait_text(page, "إدارة الموظفين")
        wait_text(page, "owner@bayan.test")

        # Create the viewer through the UI and verify only grantable scenes are offered.
        click_text(page, "إضافة موظف")
        page.wait("document.querySelector('dialog[open]') !== null")
        fill_label(page, "اسم الموظف", "موظف اختبار")
        fill_label(page, "البريد الإلكتروني", "viewer@bayan.test")
        fill_label(page, "كلمة المرور", password)
        set_scene_checkbox(page, "v_student_profile", True)
        assert "v_unavailable_for_ui_test" not in page.text()
        click_text(page, "حفظ العضوية")
        wait_text(page, "viewer@bayan.test")
        wait_text(page, "v_student_profile")
        status, _, body = api_request("POST", "/users", owner_token, {
            "display_name": "موظف مرفوض",
            "email": "invalid@bayan.test",
            "password": password,
            "role": "viewer",
            "allowed_views": ["v_unavailable_for_ui_test"],
        })
        assert status == 422, (status, body)
        assert json.loads(body)["detail"]["code"] == "invalid_scene_grant"

        viewer = chrome_target(ORIGIN + "/settings/members")
        pages.append(viewer)
        viewer_token = login(viewer, "viewer@bayan.test", password)
        check_limited_role_cdp(viewer, "viewer", viewer_token)
        owner_token = login(page, "owner@bayan.test", password)

        # Revoke the viewer's active session by changing its role; verify the old token is dead.
        viewer.close()
        pages.remove(viewer)
        page.evaluate("location.href='/settings/members'")
        wait_text(page, "viewer@bayan.test")
        row_edit = page.evaluate("""(() => {
          const row = [...document.querySelectorAll('tr')].find(r => r.innerText.includes('viewer@bayan.test'));
          const button = [...(row?.querySelectorAll('button') || [])].find(b => b.getAttribute('aria-label') === 'تعديل موظف اختبار');
          if (!button) return false; button.click(); return true;
        })()""")
        assert row_edit
        fill_label(page, "دور الموظف", "analyst")
        click_text(page, "حفظ العضوية")
        page.wait("""!document.querySelector('dialog[open]') &&
          [...document.querySelectorAll('.in-table tbody tr')].some(row =>
            row.innerText.includes('viewer@bayan.test') && row.innerText.includes('محلل'))""")
        revoked_status, _, revoked_body = api_request("GET", "/auth/me", viewer_token)
        assert revoked_status == 401, (revoked_status, revoked_body.decode("utf-8", "replace"))

        # Capture the desktop/member UI and its mobile layout.
        page.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
        write_screenshot(page, screenshots / "members-desktop.png")
        page.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
        page.wait("document.documentElement.scrollWidth <= window.innerWidth")
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        write_screenshot(page, screenshots / "members-mobile.png")
        page.call("Emulation.clearDeviceMetricsOverride")

        # Make a second, independent owner session that will issue concurrent reads.
        second_session = chrome_target(ORIGIN + "/settings/members")
        pages.append(second_session)
        owner_token_2 = login(second_session, "owner@bayan.test", password)
        assert owner_token_2 != owner_token
        owner_token = login(page, "owner@bayan.test", password)

        # Produce a deterministic batch of auditable member-list reads and preserve
        # their exact IDs from the isolated test database/API response ordering.
        owner_identity = json.loads(api_request("GET", "/auth/me", owner_token)[2])
        owner_id = owner_identity["principal"]["user_id"]
        for _ in range(24):
            status, _, _ = api_request("GET", "/users", owner_token)
            assert status == 200
        status, _, body = api_request("GET", "/audit?limit=1000", owner_token)
        assert status == 200
        all_before_boundary = json.loads(body)
        created_batch = [item for item in all_before_boundary if item["actor"] == owner_id and item["event_type"] == "member.list"]
        assert len(created_batch) >= 24
        # Pin this specific batch by IDs in the server's documented ordering.
        expected_batch_ids = [item["event_id"] for item in created_batch[:24]]
        ids_file = screenshots / "expected-audit-event-ids.json"

        # Attach a lightweight fetch observer before loading the audit panel, so the
        # actual UI responses (not just navigation state) can be compared by ID.
        page.evaluate("""(() => {
          window.__auditResponses = [];
          const original = window.fetch.bind(window);
          window.fetch = async (...args) => {
            const response = await original(...args);
            const url = String(args[0]?.url || args[0]);
            if (url.includes('/audit?') && !url.includes('/export.csv')) {
              const clone = response.clone();
              const rows = await clone.json();
              window.__auditResponses.push({url, status: response.status, boundary: response.headers.get('X-Audit-As-Of'), rows});
            }
            return response;
          };
        })()""")
        click_text(page, "سجل التدقيق", tag="a")
        wait_text(page, "سجل التدقيق")
        page.wait("window.__auditResponses?.some(x => x.url.includes('offset=0'))")
        first = page.evaluate("window.__auditResponses.find(x => x.url.includes('offset=0'))")
        assert first and first["status"] == 200 and first["rows"]
        # X-Audit-As-Of is not exposed by the API's current CORS policy; the UI
        # intentionally falls back to the newest row's timestamp in that case.
        boundary = first["boundary"] or first["rows"][0]["occurred_at"]
        # The UI fetches one look-ahead row to determine whether another page
        # exists, but renders and exports only the first pageSize rows.
        first_ids = [row["event_id"] for row in first["rows"][:20]]
        assert len(first_ids) == 20

        # Snapshot all rows at the same fixed boundary and ensure the preserved
        # test batch's IDs are known and present before the concurrent activity.
        query = urllib.parse.urlencode({"limit": 1000, "as_of": boundary})
        status, _, body = api_request("GET", "/audit?" + query, owner_token)
        assert status == 200
        expected_snapshot = json.loads(body)
        snapshot_ids = [row["event_id"] for row in expected_snapshot]
        assert len(snapshot_ids) > 20 and len(snapshot_ids) == len(set(snapshot_ids))
        assert first_ids == snapshot_ids[:20]
        assert all(event_id in snapshot_ids for event_id in expected_batch_ids)
        ids_file.write_text(json.dumps({
            "boundary": boundary,
            "created_batch_ids": expected_batch_ids,
            "snapshot_ids_in_expected_order": snapshot_ids,
            "page_1_ids": snapshot_ids[:20],
            "page_2_ids": snapshot_ids[20:40],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        # Concurrent independent-session reads create new audit.read events while
        # the first page is already visible. They must not change the fixed pages.
        def concurrent_audit_read(_):
            return api_request("GET", "/audit?limit=20&as_of=" + urllib.parse.quote(boundary), owner_token_2)[0]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            concurrent_statuses = list(pool.map(concurrent_audit_read, range(24)))
        assert concurrent_statuses == [200] * 24

        click_text(page, "التالي")
        wait_text(page, "الصفحة 2")
        page.wait("window.__auditResponses?.some(x => x.url.includes('offset=20'))")
        second = page.evaluate("window.__auditResponses.filter(x => x.url.includes('offset=20')).at(-1)")
        assert second and second["status"] == 200
        second_query = urllib.parse.parse_qs(urllib.parse.urlsplit(second["url"]).query)
        assert second_query.get("as_of", [None])[0] == boundary
        second_ids = [row["event_id"] for row in second["rows"][:20]]
        assert second_ids == snapshot_ids[20:40]
        assert first_ids + second_ids == snapshot_ids[:40]
        expected_visible_ids = snapshot_ids[:40]
        assert len(first_ids + second_ids) == len(set(first_ids + second_ids)) == len(expected_visible_ids)
        page.wait(f"document.querySelectorAll('.in-audit details').length === {len(second_ids)}")

        # The export button must export precisely the visible second page.
        page.call("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads)})
        click_text(page, "تصدير الصفحة CSV")
        csv_file = None
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            candidates = list(downloads.glob("*.csv"))
            if candidates and not list(downloads.glob("*.crdownload")):
                csv_file = candidates[-1]
                break
            time.sleep(0.15)
        assert csv_file and csv_file.exists(), "CSV download did not complete"
        import csv
        with csv_file.open(encoding="utf-8-sig", newline="") as handle:
            csv_rows = list(csv.DictReader(handle))
        exported_ids = [row["event_id"] for row in csv_rows]
        assert exported_ids == second_ids

        click_text(page, "السابق")
        wait_text(page, "الصفحة 1")
        select_label(page, "نوع العملية", "member.create")
        click_text(page, "تطبيق")
        page.wait("document.querySelectorAll('.in-audit details').length === 1")
        filtered_text = page.text()
        assert "إضافة موظف" in filtered_text
        click_text(page, "تصدير الصفحة CSV")
        deadline = time.monotonic() + 15
        filtered_csv = None
        while time.monotonic() < deadline:
            candidates = list(downloads.glob("*.csv"))
            complete = [candidate for candidate in candidates if candidate != csv_file]
            if complete and not list(downloads.glob("*.crdownload")):
                filtered_csv = complete[-1]
                break
            time.sleep(0.15)
        assert filtered_csv
        with filtered_csv.open(encoding="utf-8-sig", newline="") as handle:
            filtered_rows = list(csv.DictReader(handle))
        assert filtered_rows and all(row["event_type"] == "member.create" for row in filtered_rows)
        write_screenshot(page, screenshots / "audit-desktop.png")
        page.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        write_screenshot(page, screenshots / "audit-mobile.png")
        page.call("Emulation.clearDeviceMetricsOverride")

        # Check analyst role is blocked from both institution panels/API, then
        # reactivate viewer with an empty grant and verify role/session lifecycle.
        analyst_page = chrome_target(ORIGIN + "/settings/members")
        pages.append(analyst_page)
        analyst_token = login(analyst_page, "viewer@bayan.test", password)
        check_limited_role_cdp(analyst_page, "analyst", analyst_token)
        owner_token = login(page, "owner@bayan.test", password)
        page.evaluate("location.href='/settings/members'")
        wait_text(page, "viewer@bayan.test")
        click_member_edit(page, "viewer@bayan.test", "موظف اختبار")
        page.wait("document.querySelector('dialog[open]') !== null")
        page.evaluate("""(() => {
          const checkbox = [...document.querySelectorAll('label')].find(l => l.innerText.includes('تفعيل العضوية'))?.querySelector('input[type=checkbox]');
          if (checkbox?.checked) checkbox.click();
        })()""")
        set_scene_checkbox(page, "v_student_profile", False)
        fill_label(page, "دور الموظف", "viewer")
        click_text(page, "حفظ العضوية")
        page.wait("!document.querySelector('dialog[open]')")
        wait_text(page, "معطّل")
        assert api_request("GET", "/auth/me", analyst_token)[0] == 401
        page.evaluate("""(() => {
          const row = [...document.querySelectorAll('tr')].find(r => r.innerText.includes('viewer@bayan.test'));
          [...(row?.querySelectorAll('button') || [])].find(b => b.getAttribute('aria-label') === 'تعديل موظف اختبار')?.click();
        })()""")
        page.wait("document.querySelector('dialog[open]')")
        page.evaluate("""(() => {
          const checkbox = [...document.querySelectorAll('label')].find(l => l.innerText.includes('تفعيل العضوية'))?.querySelector('input[type=checkbox]');
          if (checkbox && !checkbox.checked) checkbox.click();
        })()""")
        click_text(page, "حفظ العضوية")
        page.wait("""!document.querySelector('dialog[open]') &&
          [...document.querySelectorAll('.in-table tbody tr')].some(row =>
            row.innerText.includes('viewer@bayan.test') && row.innerText.includes('دون مشاهد')
            && row.innerText.includes('نشط'))""")
        fresh = chrome_target(ORIGIN + "/settings/members")
        pages.append(fresh)
        fresh_token = login(fresh, "viewer@bayan.test", password)
        check_limited_role_cdp(fresh, "viewer", fresh_token)
        owner_token = login(page, "owner@bayan.test", password)

        # Add an admin from the owner UI; verify admin cannot edit owner/admin or
        # assign the owner role, and that cross-tenant scoping is rejected.
        page.evaluate("location.href='/settings/members'")
        wait_text(page, "إضافة موظف")
        click_text(page, "إضافة موظف")
        fill_label(page, "اسم الموظف", "مسؤول اختبار")
        fill_label(page, "البريد الإلكتروني", "admin@bayan.test")
        fill_label(page, "كلمة المرور", password)
        fill_label(page, "دور الموظف", "admin")
        click_text(page, "حفظ العضوية")
        wait_text(page, "admin@bayan.test")
        admin_page = chrome_target(ORIGIN + "/settings/members")
        pages.append(admin_page)
        admin_token = login(admin_page, "admin@bayan.test", password)
        wait_text(admin_page, "owner@bayan.test")
        owner_row_buttons = admin_page.evaluate("""(() => {
          const row=[...document.querySelectorAll('tr')].find(r=>r.innerText.includes('owner@bayan.test'));
          return row?.querySelectorAll('button').length ?? -1;
        })()""")
        assert owner_row_buttons == 0
        admin_page.evaluate("""(() => [...document.querySelectorAll('button')].find(b=>b.innerText.includes('إضافة موظف'))?.click())()""")
        admin_page.wait("document.querySelector('dialog[open]')")
        assert admin_page.evaluate("document.querySelectorAll('dialog[open] option[value=owner]').length") == 0
        click_text(admin_page, "إلغاء")
        owner_id = json.loads(api_request("GET", "/auth/me", owner_token)[2])["principal"]["user_id"]
        status, _, _ = api_request("PATCH", "/users/" + owner_id, admin_token, {"role": "viewer"})
        assert status == 403
        status, _, _ = api_request("GET", "/users", admin_token)
        assert status == 200
        # Tenant-header protection checked against a foreign scope.
        request = urllib.request.Request(API + "/users", headers={
            "Authorization": "Bearer " + admin_token, "X-Bayan-Tenant-Id": "foreign-tenant",
        })
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                foreign_status = response.status
        except urllib.error.HTTPError as error:
            foreign_status = error.code
        assert foreign_status == 403
        admin_page.evaluate("location.href='/settings/audit'")
        wait_text(admin_page, "سجل التدقيق")
        select_label(admin_page, "القرار", "denied")
        click_text(admin_page, "تطبيق")
        wait_text(admin_page, "ممنوع")
        write_screenshot(admin_page, screenshots / "audit-denied.png")

        print("PASS: Chrome/CDP enterprise UI smoke completed.")
        print("PASS: login, employee create/edit, grant validation, viewer/analyst/admin authorization and revocation.")
        print("PASS: audit filter, filtered CSV, page-2 CSV, and concurrent-read snapshot IDs/order/no duplicates.")
        print(f"Expected event IDs: {ids_file}")
        print(f"Screenshots: {screenshots}")
        print(f"Download files: {downloads}")
    finally:
        for page in pages:
            try:
                page.close()
            except Exception:
                pass
        if browser_ws:
            try:
                controller = connect(browser_ws, origin="http://localhost", max_size=32 * 1024 * 1024)
                controller.send(json.dumps({"id": 1, "method": "Browser.close"}))
                controller.close()
            except Exception:
                pass


def click_member_edit(page: ChromePage, email: str, name: str):
    ok = page.evaluate(f"""(() => {{
      const row=[...document.querySelectorAll('tr')].find(r=>r.innerText.includes({json.dumps(email)}));
      const button=[...(row?.querySelectorAll('button')||[])].find(b=>b.getAttribute('aria-label')==={json.dumps('تعديل ' + name)});
      if (!button) return false; button.click(); return true;
    }})()""")
    assert ok, f"Member edit action not found for {email}"


def write_screenshot(page: ChromePage, path: Path):
    result = page.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
    path.write_bytes(__import__("base64").b64decode(result["data"]))
