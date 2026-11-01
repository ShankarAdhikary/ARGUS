import { FormEvent, useCallback, useEffect, useState } from "react";
import { adminMfaReset, createUser, knownJurisdictions, listUsers, resetUserPassword, unlockUser, updateUser, type NewUser } from "../lib/api";
import type { ManagedUser, Role } from "../types";
import { useT } from "../i18n";

const ROLES: Role[] = ["investigator", "analyst", "supervisor", "admin"];
const EMPTY: NewUser = { employee_id: "", full_name: "", role: "investigator", jurisdiction: "", email: "", phone: "" };

/** Administrator's account screen: create, edit, deactivate, reset password, unlock, reset 2-step. */
export default function AdminUsers() {
  const t = useT();
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [status, setStatus] = useState<"" | "active" | "inactive">("");
  const [data, setData] = useState<{ total: number; users: ManagedUser[] } | null>(null);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<NewUser>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [edit, setEdit] = useState<Partial<ManagedUser>>({});
  const [temp, setTemp] = useState<{ id: string; password: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [places, setPlaces] = useState<string[]>([]);

  const load = useCallback(() => {
    setError("");
    listUsers({ q: q.trim() || undefined, role: role || undefined, active: status === "" ? undefined : status === "active" })
      .then(setData).catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not load accounts."));
  }, [q, role, status]);
  useEffect(() => { const h = setTimeout(load, 250); return () => clearTimeout(h); }, [load]);
  useEffect(() => { knownJurisdictions().then(setPlaces).catch(() => undefined); }, []);

  const say = (ok: boolean, text: string) => setMsg({ ok, text });
  const fail = (e: unknown) => say(false, e instanceof Error ? e.message : "Request failed.");

  async function create(e: FormEvent) {
    e.preventDefault();
    try {
      const out = await createUser({ ...form, email: form.email || undefined, phone: form.phone || undefined });
      setTemp({ id: out.user.employee_id, password: out.temporary_password }); setCopied(false);
      say(true, out.unknown_jurisdiction ? `${t("users.created")} ${t("users.unknown_jurisdiction")}` : t("users.created"));
      setForm(EMPTY); setCreating(false); load();
    } catch (err) { fail(err); }
  }
  async function save(u: ManagedUser) {
    try {
      const out = await updateUser(u.employee_id, edit);
      say(true, `${t("users.updated")} ${("role" in edit || "jurisdiction" in edit || "active" in edit) ? (out.sessions_ended ? t("users.sessions_ended") : t("users.sessions_not_ended")) : ""}`);
      setEditing(null); setEdit({}); load();
    } catch (err) { fail(err); }
  }
  async function toggleActive(u: ManagedUser) {
    if (u.active && !window.confirm(t("users.confirm_deactivate", { name: u.full_name }))) return;
    try { const out = await updateUser(u.employee_id, { active: !u.active }); say(true, `${t("users.updated")} ${out.sessions_ended ? t("users.sessions_ended") : t("users.sessions_not_ended")}`); load(); } catch (err) { fail(err); }
  }
  async function reset(u: ManagedUser) {
    if (!window.confirm(t("users.confirm_reset", { name: u.full_name }))) return;
    try { const out = await resetUserPassword(u.employee_id); setTemp({ id: u.employee_id, password: out.temporary_password }); setCopied(false); load(); } catch (err) { fail(err); }
  }
  async function copy() {
    if (!temp) return;
    try { await navigator.clipboard.writeText(temp.password); setCopied(true); } catch { /* shown on screen for manual copy */ }
  }

  const field = (label: string, el: React.ReactNode) => <label>{label}{el}</label>;

  return (
    <section aria-labelledby="users-h">
      <div className="card-title"><h2 id="users-h" className="card-heading">{t("users.title")}</h2>
        <button type="button" onClick={() => setCreating((v) => !v)}>{creating ? t("users.cancel") : `+ ${t("users.new_user")}`}</button></div>
      <p className="hint">{t("users.hint")}</p>

      {temp && (
        <div className="card temp-password" role="alert">
          <strong>{t("users.temp_title")}: {temp.id}</strong>
          <code className="temp-value">{temp.password}</code>
          <p className="hint">{t("users.temp_note")}</p>
          <div className="page-actions">
            <button type="button" className="secondary" onClick={() => void copy()}>{copied ? t("users.copied") : t("users.copy")}</button>
            <button type="button" onClick={() => setTemp(null)}>{t("users.dismiss")}</button>
          </div>
        </div>
      )}

      {creating && (
        <form className="card merge-form" onSubmit={create}>
          {field(t("users.f_id"), <input value={form.employee_id} onChange={(e) => setForm({ ...form, employee_id: e.target.value })} required minLength={3} maxLength={64} />)}
          {field(t("users.f_name"), <input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required minLength={2} maxLength={100} />)}
          {field(t("users.f_role"), <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>{ROLES.map((r) => <option key={r} value={r}>{r}</option>)}</select>)}
          {field(t("users.f_jurisdiction"), <input list="jurisdictions" value={form.jurisdiction} onChange={(e) => setForm({ ...form, jurisdiction: e.target.value })} required={form.role === "investigator"} maxLength={100} />)}
          {field(t("users.f_email"), <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} maxLength={254} />)}
          {field(t("users.f_phone"), <input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} maxLength={30} />)}
          <p className="hint merge-reason">{t("users.jurisdiction_hint")}</p>
          <button>{t("users.create")}</button>
        </form>
      )}
      <datalist id="jurisdictions">{places.map((p) => <option key={p} value={p} />)}</datalist>

      <div className="filter-grid" style={{ marginTop: 12 }}>
        <input aria-label={t("users.search")} placeholder={t("users.search")} value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label={t("users.f_role")} value={role} onChange={(e) => setRole(e.target.value)}><option value="">{t("users.all_roles")}</option>{ROLES.map((r) => <option key={r} value={r}>{r}</option>)}</select>
        <select aria-label={t("users.col_status")} value={status} onChange={(e) => setStatus(e.target.value as "" | "active" | "inactive")}>
          <option value="">{t("users.all_status")}</option><option value="active">{t("users.active")}</option><option value="inactive">{t("users.inactive")}</option>
        </select>
      </div>
      {msg && <p className={msg.ok ? "hint" : "error"} role={msg.ok ? "status" : "alert"}>{msg.text}</p>}
      {error && <p className="error" role="alert">{error.includes("identity provider") ? t("users.managed_externally") : error}</p>}
      {data && <p className="hint">{t("users.total", { n: data.total })}</p>}

      <div className="table-wrap">
        <table className="audit-table">
          <thead><tr><th>{t("users.col_id")}</th><th>{t("users.col_name")}</th><th>{t("users.col_role")}</th><th>{t("users.col_jurisdiction")}</th><th>{t("users.col_status")}</th><th>{t("users.col_login")}</th><th>{t("users.col_actions")}</th></tr></thead>
          <tbody>
            {(data?.users ?? []).map((u) => (
              <tr key={u.employee_id} className={u.active ? "" : "row-inactive"}>
                {editing === u.employee_id ? (
                  <td colSpan={7}>
                    <div className="merge-form">
                      {field(t("users.f_name"), <input defaultValue={u.full_name} onChange={(e) => setEdit({ ...edit, full_name: e.target.value })} />)}
                      {field(t("users.f_role"), <select defaultValue={u.role} onChange={(e) => setEdit({ ...edit, role: e.target.value as Role })}>{ROLES.map((r) => <option key={r} value={r}>{r}</option>)}</select>)}
                      {field(t("users.f_jurisdiction"), <input list="jurisdictions" defaultValue={u.jurisdiction} onChange={(e) => setEdit({ ...edit, jurisdiction: e.target.value })} />)}
                      {field(t("users.f_email"), <input defaultValue={u.email ?? ""} onChange={(e) => setEdit({ ...edit, email: e.target.value })} />)}
                      {field(t("users.f_phone"), <input defaultValue={u.phone ?? ""} onChange={(e) => setEdit({ ...edit, phone: e.target.value })} />)}
                      <div className="page-actions"><button type="button" onClick={() => void save(u)}>{t("users.save")}</button><button type="button" className="secondary" onClick={() => { setEditing(null); setEdit({}); }}>{t("users.cancel")}</button></div>
                    </div>
                  </td>
                ) : (<>
                  <td><strong>{u.employee_id}</strong></td>
                  <td>{u.full_name}<br /><span className="hint">{u.email ?? ""}</span></td>
                  <td>{u.role}</td>
                  <td>{u.jurisdiction || "—"}</td>
                  <td>
                    <span className={`status-pill ${u.active ? "status-open" : "status-closed"}`}>{u.active ? t("users.active") : t("users.inactive")}</span>
                    {u.mfa_enabled && <span className="chip">{t("users.mfa_on")}</span>}
                    {u.must_change_password && <span className="chip">{t("users.must_change")}</span>}
                  </td>
                  <td>{u.last_login_at ? new Date(u.last_login_at).toLocaleString() : t("users.never")}</td>
                  <td className="user-actions">
                    <button type="button" className="link-btn" onClick={() => { setEditing(u.employee_id); setEdit({}); }}>{t("users.edit")}</button>
                    <button type="button" className="link-btn" onClick={() => void toggleActive(u)}>{u.active ? t("users.deactivate") : t("users.reactivate")}</button>
                    <button type="button" className="link-btn" onClick={() => void reset(u)}>{t("users.reset_password")}</button>
                    <button type="button" className="link-btn" onClick={() => void unlockUser(u.employee_id).then(() => say(true, t("users.unlocked"))).catch(fail)}>{t("users.unlock")}</button>
                    <button type="button" className="link-btn" onClick={() => { if (window.confirm(t("users.confirm_mfa", { name: u.full_name }))) void adminMfaReset(u.employee_id).then(() => say(true, t("users.mfa_reset_done"))).catch(fail); }}>{t("users.reset_mfa")}</button>
                  </td>
                </>)}
              </tr>
            ))}
            {data && !data.users.length && <tr><td colSpan={7} className="hint">{t("users.none")}</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
