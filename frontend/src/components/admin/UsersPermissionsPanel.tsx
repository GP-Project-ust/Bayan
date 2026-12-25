"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Check,
  Database,
  Edit3,
  Plus,
  RefreshCw,
  Shield,
  User as UserIcon,
  UserCheck,
  UserX,
  X,
} from "lucide-react";

import type { AuthPrincipal } from "@/lib/auth";
import {
  canEdit,
  errorText,
  PRIMARY_ROLES,
  request,
  roles,
  USER_PERMISSION_LABELS,
  USER_PERMISSION_PRESETS,
  USER_PERMISSIONS,
  viewNames,
  type Member,
} from "@/lib/institution/admin";

interface GrantableScene {
  id: string;
  name_ar: string;
}

const DEFAULT_NEW_PERMS = [
  "chat.use",
  "reports.create",
  "documents.read",
  "conversations.export",
];

function ViewsScopeSelector({
  scenes,
  valueText,
  onChange,
}: {
  scenes: GrantableScene[];
  valueText: string;
  onChange: (nextText: string) => void;
}) {
  const selected = viewNames(valueText);

  const toggle = (sceneId: string) => {
    const next = selected.includes(sceneId)
      ? selected.filter((i) => i !== sceneId)
      : [...selected, sceneId];
    onChange(next.join("، "));
  };

  return (
    <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 text-xs font-bold text-[#0A2342]">
          <Database className="h-3.5 w-3.5 text-[#007681]" />
          نطاق الجداول والمشاهد المسموحة (تخصيص / حجب الجداول)
        </div>
        {selected.length > 0 && (
          <button
            type="button"
            onClick={() => onChange("")}
            className="text-[11px] font-semibold text-rose-600 hover:underline"
          >
            إلغاء التقييد (السماح بالكل)
          </button>
        )}
      </div>
      <p className="text-[11px] text-slate-500">
        عند اختيار جداول أو مشاهد محددة، يُحجب تلقائياً كل جدول آخر عن هذا المستخدم. تركها فارغة يعني السماح بجميع الجداول المتاحة.
      </p>

      {scenes.length > 0 ? (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {scenes.map((sc) => {
            const active = selected.includes(sc.id);
            return (
              <button
                key={sc.id}
                type="button"
                onClick={() => toggle(sc.id)}
                className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs font-medium transition ${
                  active
                    ? "border-[#007681] bg-[#007681] text-white shadow-xs"
                    : "border-slate-200 bg-white text-slate-600 hover:border-[#007681]/50 hover:bg-[#EFFBFC]"
                }`}
              >
                {active && <Check className="h-3 w-3" />}
                <span>{sc.name_ar || sc.id}</span>
                {sc.name_ar && sc.name_ar !== sc.id && (
                  <span dir="ltr" className="text-[10px] opacity-75">
                    ({sc.id})
                  </span>
                )}
              </button>
            );
          })}
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-slate-300 bg-white px-3 py-2 text-xs text-slate-500">
          لم تُكتشف جداول بعد — اربط قاعدة البيانات من تبويب «قاعدة البيانات» لتظهر الجداول والمشاهد هنا تلقائياً.
        </div>
      )}
    </div>
  );
}

export function UsersPermissionsPanel({ currentUser }: { currentUser: AuthPrincipal }) {
  const [members, setMembers] = useState<Member[]>([]);
  const [scenes, setScenes] = useState<GrantableScene[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Create form state
  const [showCreate, setShowCreate] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newRole, setNewRole] = useState<"user" | "admin">("user");
  const [newPerms, setNewPerms] = useState<string[]>(DEFAULT_NEW_PERMS);
  const [newViewsText, setNewViewsText] = useState("");
  const [saving, setSaving] = useState(false);

  // Edit modal state
  const [editing, setEditing] = useState<Member | null>(null);
  const [editRole, setEditRole] = useState<"user" | "admin">("user");
  const [editPerms, setEditPerms] = useState<string[]>(DEFAULT_NEW_PERMS);
  const [editViewsText, setEditViewsText] = useState("");
  const [editActive, setEditActive] = useState(true);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const res = await request("/users?limit=100&offset=0");
      const list = (await res.json()) as Member[];
      setMembers(list);
      try {
        const sRes = await request("/users/grantable-scenes");
        setScenes((await sRes.json()) as GrantableScene[]);
      } catch {
        setScenes([]);
      }
    } catch (err) {
      setError(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const togglePerm = (list: string[], perm: string): string[] =>
    list.includes(perm) ? list.filter((p) => p !== perm) : [...list, perm];

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setNotice("");
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        display_name: displayName.trim(),
        email: email.trim(),
        password,
        role: newRole,
        allowed_views: newRole === "user" ? viewNames(newViewsText) : [],
      };
      if (newRole === "user") {
        body.permissions = newPerms;
      }
      await request("/users", { method: "POST", body: JSON.stringify(body) });
      setNotice(`تم إنشاء حساب «${displayName.trim()}» بنجاح.`);
      setDisplayName("");
      setEmail("");
      setPassword("");
      setNewRole("user");
      setNewPerms(DEFAULT_NEW_PERMS);
      setNewViewsText("");
      setShowCreate(false);
      await loadData();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  const openEdit = (member: Member) => {
    setError("");
    setNotice("");
    setEditing(member);
    const isAdminMember = member.role === "admin" || member.role === "owner";
    setEditRole(isAdminMember ? "admin" : "user");
    setEditPerms(
      member.permissions && member.permissions.length > 0
        ? member.permissions.filter((p) => p in USER_PERMISSION_LABELS)
        : DEFAULT_NEW_PERMS,
    );
    setEditViewsText((member.allowed_views ?? []).join("، "));
    setEditActive(member.membership_active);
  };

  const handleUpdate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    setError("");
    setNotice("");
    setSaving(true);
    try {
      const body: Record<string, unknown> = {
        role: editRole,
        allowed_views: editRole === "user" ? viewNames(editViewsText) : [],
        is_active: editActive,
      };
      if (editRole === "user") {
        body.permissions = editPerms;
      }
      await request(`/users/${encodeURIComponent(editing.user_id)}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
      setNotice(`تم تحديث صلاحيات ونطاق جداول «${editing.display_name}» بنجاح.`);
      setEditing(null);
      await loadData();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-[#0A2342]">المستخدمون والصلاحيات</h2>
          <p className="mt-0.5 text-sm text-slate-500">
            دوران واضحان فقط: مسؤول تقنية المعلومات بصلاحية كاملة، ومستخدم بصلاحيات مخصصة وجداول محددة.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadData}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            تحديث
          </button>
          <button
            type="button"
            onClick={() => {
              setShowCreate((v) => !v);
              setError("");
              setNotice("");
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#007681] px-4 py-2 text-xs font-bold text-white shadow-sm hover:bg-[#00636D]"
          >
            {showCreate ? <X className="h-4 w-4" /> : <Plus className="h-4 w-4" />}
            {showCreate ? "إغلاق النموذج" : "إضافة مستخدم جديد"}
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800"
        >
          {error}
        </div>
      )}
      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          {notice}
        </div>
      )}

      {/* نموذج إضافة مستخدم جديد */}
      {showCreate && (
        <form
          onSubmit={handleCreate}
          className="space-y-5 rounded-2xl border border-[#007681]/30 bg-white p-6 shadow-sm"
        >
          <h3 className="text-base font-bold text-[#0A2342]">إنشاء حساب مستخدم جديد</h3>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700">الاسم الكامل</label>
              <input
                type="text"
                required
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="مثال: أ. سارة محمد"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">البريد الإلكتروني</label>
              <input
                type="email"
                required
                dir="ltr"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="user@institution.edu"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                كلمة المرور المؤقتة (8+ أحرف ورقم)
              </label>
              <input
                type="password"
                required
                minLength={8}
                dir="ltr"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-sm text-[#0F172A] focus:border-[#007681] focus:bg-white focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700">نوع الحساب</label>
            <div className="mt-1.5 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {PRIMARY_ROLES.map((r) => {
                const selected = newRole === r.id;
                return (
                  <button
                    key={r.id}
                    type="button"
                    onClick={() => setNewRole(r.id)}
                    className={`flex items-start gap-3 rounded-xl border p-3.5 text-right transition ${
                      selected
                        ? "border-[#007681] bg-[#EFFBFC] ring-2 ring-[#007681]/15"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <div
                      className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${
                        selected ? "bg-[#007681] text-white" : "bg-slate-100 text-slate-500"
                      }`}
                    >
                      {r.id === "admin" ? (
                        <Shield className="h-4 w-4" />
                      ) : (
                        <UserIcon className="h-4 w-4" />
                      )}
                    </div>
                    <div>
                      <div className="text-sm font-bold text-[#0A2342]">{r.label}</div>
                      <div className="mt-0.5 text-xs text-slate-500">{r.description}</div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {newRole === "user" && (
            <>
              <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-bold text-[#0A2342]">
                    الصلاحيات الممنوحة لهذا المستخدم
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {USER_PERMISSION_PRESETS.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => setNewPerms([...preset.permissions])}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-[#007681] hover:bg-[#EFFBFC]"
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {USER_PERMISSIONS.map((perm) => {
                    const checked = newPerms.includes(perm.id);
                    return (
                      <label
                        key={perm.id}
                        className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 transition ${
                          checked
                            ? "border-[#007681]/50 bg-white shadow-sm"
                            : "border-slate-200/70 bg-white/50 opacity-80"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => setNewPerms((prev) => togglePerm(prev, perm.id))}
                          className="mt-1 h-4 w-4 rounded border-slate-300 text-[#007681] focus:ring-[#007681]"
                        />
                        <div>
                          <div className="text-xs font-bold text-[#0F172A]">{perm.label_ar}</div>
                          <div className="text-[11px] text-slate-500">{perm.description_ar}</div>
                        </div>
                      </label>
                    );
                  })}
                </div>
              </div>

              <ViewsScopeSelector
                scenes={scenes}
                valueText={newViewsText}
                onChange={setNewViewsText}
              />
            </>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              إلغاء
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-xl bg-[#007681] px-5 py-2 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
            >
              {saving ? "جارٍ الإنشاء..." : "إنشاء المستخدم"}
            </button>
          </div>
        </form>
      )}

      {/* جدول المستخدمين */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        {loading ? (
          <div className="p-8 text-center text-sm text-slate-500">جارٍ تحميل قائمة المستخدمين…</div>
        ) : members.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">لا يوجد مستخدمون مسجلون بعد.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-right text-sm">
              <thead className="border-b border-slate-200 bg-slate-50/80 text-xs font-semibold text-slate-500">
                <tr>
                  <th className="px-5 py-3.5">المستخدم</th>
                  <th className="px-4 py-3.5">الدور</th>
                  <th className="px-4 py-3.5">الصلاحيات</th>
                  <th className="px-4 py-3.5">الجداول / المشاهد</th>
                  <th className="px-4 py-3.5">الحالة</th>
                  <th className="px-5 py-3.5 text-left">إجراء</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {members.map((m) => {
                  const isAdm = m.role === "admin" || m.role === "owner";
                  const editable = canEdit(currentUser, m);
                  const visiblePerms = (m.permissions ?? []).filter(
                    (p) => p in USER_PERMISSION_LABELS,
                  );
                  return (
                    <tr key={m.user_id} className="hover:bg-slate-50/60">
                      <td className="px-5 py-4">
                        <div className="font-semibold text-[#0A2342]">
                          {m.display_name}
                          {m.user_id === currentUser.user_id && (
                            <span className="mr-2 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">
                              أنت
                            </span>
                          )}
                        </div>
                        <div className="mt-0.5 text-xs text-slate-500" dir="ltr">
                          {m.email}
                        </div>
                      </td>
                      <td className="px-4 py-4">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ${
                            isAdm
                              ? "bg-[#0A2342] text-white"
                              : "bg-[#EFFBFC] text-[#007681]"
                          }`}
                        >
                          {isAdm ? (
                            <Shield className="h-3 w-3 text-[#46D4DF]" />
                          ) : (
                            <UserIcon className="h-3 w-3" />
                          )}
                          {m.role ? roles[m.role] : "غير محدد"}
                        </span>
                      </td>
                      <td className="px-4 py-4">
                        {isAdm ? (
                          <span className="text-xs font-medium text-slate-500">
                            كامل صلاحيات النظام
                          </span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {visiblePerms.length > 0 ? (
                              visiblePerms.map((p) => (
                                <span
                                  key={p}
                                  className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700"
                                >
                                  {USER_PERMISSION_LABELS[p]}
                                </span>
                              ))
                            ) : (
                              <span className="text-xs text-slate-400">بلا صلاحيات</span>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-4">
                        {isAdm || m.allowed_views.length === 0 ? (
                          <span className="text-xs text-slate-500">جميع الجداول المتاحة</span>
                        ) : (
                          <div className="flex flex-wrap gap-1">
                            {m.allowed_views.map((v) => (
                              <span
                                key={v}
                                dir="ltr"
                                className="rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 font-mono text-[11px] font-medium text-amber-900"
                              >
                                {v}
                              </span>
                            ))}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-4">
                        {m.is_active ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700">
                            <UserCheck className="h-3 w-3" />
                            نشط
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-700">
                            <UserX className="h-3 w-3" />
                            موقوف
                          </span>
                        )}
                      </td>
                      <td className="px-5 py-4 text-left">
                        {editable ? (
                          <button
                            type="button"
                            onClick={() => openEdit(m)}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-[#007681] hover:text-[#007681]"
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                            تعديل
                          </button>
                        ) : (
                          <span className="text-xs text-slate-400">—</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* نافذة تعديل صلاحيات وجداول المستخدم */}
      {editing && (
        <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-slate-900/50 p-4 backdrop-blur-xs">
          <form
            onSubmit={handleUpdate}
            className="my-8 w-full max-w-xl space-y-5 rounded-2xl bg-white p-6 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-[#0A2342]">
                  تعديل صلاحيات وجداول: {editing.display_name}
                </h3>
                <p className="text-xs text-slate-500" dir="ltr">
                  {editing.email}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              {PRIMARY_ROLES.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  onClick={() => setEditRole(r.id)}
                  className={`rounded-xl border p-3 text-right text-xs font-bold transition ${
                    editRole === r.id
                      ? "border-[#007681] bg-[#EFFBFC] text-[#007681]"
                      : "border-slate-200 bg-white text-slate-600"
                  }`}
                >
                  {r.label}
                </button>
              ))}
            </div>

            {editRole === "user" && (
              <>
                <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-xs font-bold text-[#0A2342]">الصلاحيات المخصصة</span>
                    <div className="flex gap-1">
                      {USER_PERMISSION_PRESETS.map((preset) => (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => setEditPerms([...preset.permissions])}
                          className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-[#007681]"
                        >
                          {preset.label}
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    {USER_PERMISSIONS.map((perm) => (
                      <label
                        key={perm.id}
                        className="flex cursor-pointer items-center gap-2.5 rounded-lg bg-white px-3 py-2 text-xs"
                      >
                        <input
                          type="checkbox"
                          checked={editPerms.includes(perm.id)}
                          onChange={() => setEditPerms((prev) => togglePerm(prev, perm.id))}
                          className="h-4 w-4 rounded border-slate-300 text-[#007681]"
                        />
                        <span className="font-semibold text-[#0F172A]">{perm.label_ar}</span>
                      </label>
                    ))}
                  </div>
                </div>

                <ViewsScopeSelector
                  scenes={scenes}
                  valueText={editViewsText}
                  onChange={setEditViewsText}
                />
              </>
            )}

            <label className="flex items-center justify-between rounded-xl border border-slate-200 px-4 py-3 text-xs font-semibold text-slate-700">
              <span>حالة الحساب (نشط / موقوف)</span>
              <input
                type="checkbox"
                checked={editActive}
                onChange={(e) => setEditActive(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#007681]"
              />
            </label>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditing(null)}
                className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600"
              >
                إلغاء
              </button>
              <button
                type="submit"
                disabled={saving}
                className="rounded-xl bg-[#007681] px-5 py-2 text-xs font-bold text-white hover:bg-[#00636D] disabled:opacity-60"
              >
                {saving ? "جارٍ الحفظ..." : "حفظ التغييرات"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
