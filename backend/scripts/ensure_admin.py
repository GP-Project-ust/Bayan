#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""بذر حساب المشرف الافتتاحي — يعمل وقت بناء Vercel وقبل النشر.

الشروط (كلها إلزامية — بلا أي منها يتخطى البذر بصمت):
  1) DATABASE_URL مضبوط (قاعدة منصة Neon)
  2) ADMIN_EMAIL + ADMIN_INITIAL_PASSWORD مضبوطان
  3) جدول bay_users فارغ (لا يُلمس أي حساب موجود أبداً)

بعد أول دخول ناجح: غيّر كلمة المرور من الواجهة واحذف ADMIN_INITIAL_PASSWORD
من متغيرات البيئة. الفشل هنا لا يعطّل البناء — الحوكمة تبقى مقفلة 401
(الفشل المغلق) ويظهر التحذير في سجل البناء.
"""

from __future__ import annotations

import sys

sys.path.insert(0, ".")

from app.core.config import get_settings  # noqa: E402
from app.services.auth import (  # noqa: E402
    AuthenticationError,
    PostgresAuthRepository,
    hash_password,
)
from app.services.auth.service import AuthService  # noqa: E402


def main() -> int:
    settings = get_settings()
    email = (settings.admin_email or "").strip().lower()
    password = settings.admin_initial_password or ""
    tenant = (settings.admin_tenant_id or "university-demo").strip() or "university-demo"

    if not settings.database_url or "postgres" not in settings.database_url:
        print("[admin-seed] تخطي: DATABASE_URL غير مضبوط أو ليس PostgreSQL.")
        return 0
    if not email or not password:
        print("[admin-seed] تخطي: ADMIN_EMAIL/ADMIN_INITIAL_PASSWORD غير مضبوطين.")
        return 0

    repository = PostgresAuthRepository(database_url=settings.database_url)
    if repository.count_users() > 0:
        print(f"[admin-seed] تخطي: يوجد مستخدمون بالفعل — لا يُلمس أي حساب.")
        return 0

    try:
        repository.create_user(
            email=email,
            password_hash=hash_password(password),
            display_name="مدير منصة بيان",
            tenant_id=tenant,
        )
    except ValueError as exc:
        print(f"[admin-seed] فشل سياسة كلمة المرور: {exc}")
        return 0

    # تحقق إيجابي فوري: الدخول بالبيانات نفسها يجب أن ينجح قبل النشر
    service = AuthService(repository=repository)
    try:
        session = service.login(email=email, password=password)
        print(f"[admin-seed] تم إنشاء مشرف التهيئة ({email}) على المستأجر {tenant}.")
        print("[admin-seed] تحقق الدخول بعد البذر: ناجح ✓")
        service.logout(session["token"])
        return 0
    except AuthenticationError as exc:
        print(f"[admin-seed] فشل تحقق الدخول بعد البذر: {exc.message}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
