"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Pencil, Plus, RefreshCw, X } from "lucide-react";
import type { AuthPrincipal } from "@/lib/auth";
import { canEdit, pageSize, request, roles, viewNames, type Member, type Role } from "@/lib/institution/admin";
import { Pager } from "./Pager";
import { onboardingApi } from "@/lib/onboarding-api";

type Props = {user: AuthPrincipal; report: (e: unknown) => string};
export function MemberPanel({user, report}: Props) {
  const [members, setMembers] = useState<Member[]>([]);
  const [offset, setOffset] = useState(0);
  const [version, refresh] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editor, setEditor] = useState<Member | "new" | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    setBusy(true); setError(""); setMembers([]);
    request("/users?limit=" + (pageSize + 1) + "&offset=" + offset, {signal: abort.signal})
      .then(r => r.json()).then(rows => { if (!abort.signal.aborted) setMembers(rows); })
      .catch(e => { if (!abort.signal.aborted) setError(report(e)); })
      .finally(() => { if (!abort.signal.aborted) setBusy(false); });
    return () => abort.abort();
  }, [offset, version, report]);
  return <section className="in-card" aria-labelledby="member-list-heading">
    <div className="in-heading"><h2 id="member-list-heading">موظفو المؤسسة</h2><div className="in-actions">
      <button className="in-icon" aria-label="تحديث قائمة الموظفين" disabled={busy} onClick={() => refresh(n => n+1)}><RefreshCw size={16}/></button>
      <button className="in-primary" onClick={() => { setNotice(""); setEditor("new"); }}><Plus size={17}/>إضافة موظف</button></div>
    </div>
    {notice && <div className="in-success" role="status">{notice}</div>}
    {error && <div className="in-error" role="alert">{error}</div>}
    {busy ? <p className="in-message" role="status">جارٍ تحميل الموظفين…</p> : !error && (members.length ?
      <div className="in-table-wrap"><table className="in-table"><caption className="sr-only">عضويات المؤسسة وأدوار الموظفين</caption>
        <thead><tr><th>الموظف</th><th>الدور</th><th>المشاهد المسموحة</th><th>الحالة</th><th><span className="sr-only">الإجراء</span></th></tr></thead>
        <tbody>{members.slice(0,pageSize).map(m => <tr key={m.membership_id}>
          <td><b dir="auto">{m.display_name}</b>{m.user_id === user.user_id && <small className="in-self">أنت</small>}<span className="in-sub" dir="ltr">{m.email}</span></td>
          <td>{m.role ? roles[m.role] : "دور تقني"}</td>
          <td>{m.role === "owner" || m.role === "admin" ? "إدارة فقط — دون صلاحية محادثة" : m.allowed_views.length ? <span dir="ltr">{m.allowed_views.join(", ")}</span> : "دون مشاهد"}</td>
          <td><span className={"in-badge " + (m.is_active ? "is-ok" : "")}>{m.is_active ? "نشط" : "معطّل"}</span></td>
          <td>{canEdit(user,m) && <button className="in-link" aria-label={"تعديل " + m.display_name} onClick={() => {setNotice("");setEditor(m);}}><Pencil size={14}/>تعديل</button>}</td>
        </tr>)}</tbody></table></div> : <div className="in-message">لا توجد عضويات في هذه الصفحة.</div>)}
    <Pager size={pageSize} offset={offset} next={members.length > pageSize} busy={busy} change={setOffset}/>
    {editor && <MemberEditor user={user} report={report} member={editor === "new" ? null : editor}
      close={() => setEditor(null)} saved={name => {setNotice("تم حفظ عضوية " + name + ".");setEditor(null);setOffset(0);refresh(n=>n+1);}}/>}
  </section>;
}

function MemberEditor({user, report, member, close, saved}: Props & {
  member: Member | null; close: () => void; saved: (name: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [role, setRole] = useState<Role>(member?.role ?? "viewer");
  const [views, setViews] = useState(member?.allowed_views.join("\n") ?? "");
  const [active, setActive] = useState(member?.membership_active ?? true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sceneOptions, setSceneOptions] = useState<{id: string; name_ar: string}[]>([]);
  const [sceneError, setSceneError] = useState("");
  const [loadingScenes, setLoadingScenes] = useState(true);
  const locked = useRef(false);
  const allowed = role === "analyst" || role === "viewer";
  useEffect(() => {
    const controller = new AbortController();
    async function loadScenes() {
      try {
        const organizations = await onboardingApi.listOrganizations();
        const lists = await Promise.all(organizations.map(async org => {
          const result = await request(`/onboarding/organizations/${encodeURIComponent(org.id)}/scenes`, {signal: controller.signal});
          return result.json() as Promise<{id: string; name_ar: string; approved: boolean}[]>;
        }));
        if (!controller.signal.aborted) setSceneOptions(Array.from(new Map(lists.flat()
          .filter(scene => scene.approved).map(scene => [scene.id, scene])).values()));
      } catch (e) { if (!controller.signal.aborted) setSceneError(report(e)); }
      finally { if (!controller.signal.aborted) setLoadingScenes(false); }
    }
    void loadScenes();
    return () => controller.abort();
  }, [report]);
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => { node.close(); };
  }, []);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (locked.current) return;
    const data = new FormData(e.currentTarget);
    const names = allowed ? viewNames(views) : [];
    if (names.length > 200 || names.some(n => n.length > 200)) {
      setError("الحد الأقصى 200 مشهد و200 حرف لكل اسم."); return;
    }
    const payload: Record<string, unknown> = {};
    if (member) {
      if (role !== member.role) payload.role = role;
      if (active !== member.membership_active) payload.is_active = active;
      if (JSON.stringify(names) !== JSON.stringify(member.allowed_views)) payload.allowed_views = names;
      if (!Object.keys(payload).length) { close(); return; }
    } else {
      Object.assign(payload, {display_name: String(data.get("name")).trim(), email: String(data.get("email")).trim(),
        password: data.get("password"), role, allowed_views: names});
      if (!payload.display_name) { setError("أدخل اسم الموظف."); return; }
    }
    setError(""); setBusy(true); locked.current = true;
    try {
      const res = await request(member ? "/users/" + encodeURIComponent(member.user_id) : "/users",
        {method: member ? "PATCH" : "POST", body: JSON.stringify(payload)});
      const updated: Member = await res.json();
      saved(updated.display_name);
    } catch(e) { setError(report(e)); } finally { locked.current = false; setBusy(false); }
  }
  return <dialog ref={dialog} className="in-dialog" aria-labelledby="member-editor-title"
    onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <form onSubmit={submit}>
      <div className="in-heading"><h2 id="member-editor-title">{member ? "تعديل عضوية" : "إضافة موظف"}</h2>
        <button type="button" className="in-icon" aria-label="إغلاق" disabled={busy} onClick={close}><X size={18}/></button></div>
      <div className="in-form"><fieldset disabled={busy}>
      {member ? <div className="in-person"><b>{member.display_name}</b><span dir="ltr">{member.email}</span></div> : <>
        <label>اسم الموظف<input name="name" autoComplete="off" maxLength={200} required/></label>
        <label>البريد الإلكتروني<input name="email" dir="ltr" type="email" autoComplete="off" maxLength={160} required
          aria-describedby="member-email-help"/></label>
        <small id="member-email-help">بريد جديد غير مسجّل في بيان؛ لا يتم ربط الحسابات القائمة تلقائيًا.</small>
        <label>كلمة المرور<input name="password" dir="ltr" type="password" autoComplete="new-password" required
          minLength={8} maxLength={128} aria-describedby="password-help"/></label>
        <small id="password-help">من 8 إلى 128 حرفًا، وتتضمن حرفًا ورقمًا.</small></>}
      <label>دور الموظف<select value={role} onChange={e => setRole(e.target.value as Role)}>
        {(Object.keys(roles) as Role[]).filter(r => r !== "owner" || user.roles.includes("owner")).map(r => <option key={r} value={r}>{roles[r]}</option>)}
      </select></label>
      {allowed && <div>
        <p className="font-semibold">المشاهد المسموحة</p>
        <small>اختر المشاهد المعتمدة فقط. عدم اختيار أي مشهد يمنع الاستعلام عن البيانات.</small>
        {loadingScenes && <p role="status">جارٍ تحميل مشاهد المؤسسة…</p>}
        {sceneError && <p role="alert" className="in-error">{sceneError} — لم تُغيّر المنح الحالية.</p>}
        {!loadingScenes && !sceneError && sceneOptions.length === 0 && <p className="in-message">لا توجد مشاهد معتمدة. اعتمد المشاهد من إدارة مصادر المؤسسة أولًا.</p>}
        {sceneOptions.map(scene => <label key={scene.id} className="in-check">
          <input type="checkbox" checked={viewNames(views).includes(scene.id)} onChange={e => {
            const selected = viewNames(views);
            setViews((e.target.checked ? [...selected, scene.id] : selected.filter(id => id !== scene.id)).join("\n"));
          }}/><span>{scene.name_ar} <small dir="ltr">{scene.id}</small></span>
        </label>)}
        {viewNames(views).filter(id => !sceneOptions.some(scene => scene.id === id)).map(id => <label key={id} className="in-check">
          <input type="checkbox" checked onChange={() => setViews(viewNames(views).filter(value => value !== id).join("\n"))}/>
          <span dir="ltr">{id}</span><small>منحة حالية — أزلها لسحبها</small>
        </label>)}
      </div>}
      {member && <label className="in-check"><input type="checkbox" checked={active} onChange={e=>setActive(e.target.checked)}/>تفعيل العضوية</label>}
      {member && !member.account_active && <small>الحساب الأساسي معطّل. تفعيل العضوية وحده لا يتيح تسجيل الدخول.</small>}
      {member && <small>تغيير الدور أو المشاهد أو حالة العضوية ينهي جلسات الموظف الحالية.</small>}
      </fieldset>{error && <div className="in-error" role="alert">{error}</div>}</div>
      <div className="in-footer"><button className="in-primary" type="submit" disabled={busy}>{busy ? "جارٍ الحفظ…" : "حفظ العضوية"}</button>
        <button className="in-secondary" type="button" disabled={busy} onClick={close}>إلغاء</button></div>
    </form>
  </dialog>;
}
