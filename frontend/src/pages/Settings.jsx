import { useEffect, useState } from "react";
import { api, downloadFile } from "../api/client";
import { useAuth } from "../context/AuthContext";
import Tabs from "../components/ui/Tabs";

const commaList = (value) => (value || "").split(",").map((x) => x.trim()).filter(Boolean);
const toForm = (s) => ({
  organisation_name: s.organisation_name || "", timezone: s.timezone || "Asia/Kolkata", auto_assign_enabled: !!s.auto_assign_enabled,
  high_confidence_threshold: s.high_confidence_threshold ?? 0.85, medium_confidence_threshold: s.medium_confidence_threshold ?? 0.65,
  reminder_schedule_hours: (s.reminder_schedule_hours || []).join(", "), notify_managers_on_overdue: !!s.notify_managers_on_overdue,
  task_escalation_enabled: !!s.task_escalation_enabled, unacknowledged_escalation_hours: s.unacknowledged_escalation_hours ?? 24,
  overdue_escalation_hours: (s.overdue_escalation_hours || []).join(", "), task_escalation_max_attempts: s.task_escalation_max_attempts ?? 3,
  mom_formats: s.mom_formats || ["PDF", "DOCX"], mom_template: s.mom_template || "default", data_retention_days: s.data_retention_days ?? "",
  company_vocabulary: (s.company_vocabulary || []).join(", "),
});

function PersonalSettings({ user }) {
  const { logout } = useAuth();
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function exportAccount() {
    setBusy(true); setError(""); setMessage("");
    try { await downloadFile("/auth/account/export", "meetflow-account-export.json"); setMessage("Account export prepared."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function deleteAccount(e) {
    e.preventDefault(); setBusy(true); setError(""); setMessage("");
    try { await api("/auth/account", { method: "DELETE", body: { confirmation } }); await logout(); }
    catch (e) { setError(e.message); setBusy(false); }
  }
  return <div className="manage-section">
    <section className="manage-panel"><span className="label">Your account</span><div className="detail-grid"><div><span className="label">Email</span><h2>{user?.email}</h2><p className="muted">{user?.is_verified ? "Verified" : "Not verified"}</p></div><div><span className="label">Access level</span><h2>{user?.role}</h2><p className="muted">{user?.is_active ? "Active account" : "Inactive account"}</p></div><div><span className="label">Employee record</span><p>{user?.employee?.full_name || "Not linked"}</p><p className="muted">{user?.employee?.employee_code || ""}</p></div></div></section>
    <section className="manage-panel"><span className="label">Personal data export</span><p className="muted">Download the profile, records directly created by this account, and available audit history as JSON. Original audio files and every organisation record are not included.</p><button className="small-action" disabled={busy} onClick={exportAccount}>{busy ? "Preparing…" : "Export my account data"}</button></section>
    <section className="manage-panel danger-panel"><span className="label">Delete account</span><p className="muted">This anonymises your login account and revokes sessions. Meeting, recording, transcript, task and organisation records are retained, with historical references kept against an anonymised account identifier.</p><form className="inline-form" onSubmit={deleteAccount}><label className="field"><span className="label">Type DELETE MY ACCOUNT to confirm</span><input required value={confirmation} onChange={(e) => setConfirmation(e.target.value)} placeholder="DELETE MY ACCOUNT"/></label><button className="small-action danger-action" disabled={busy || confirmation !== "DELETE MY ACCOUNT"}>{busy ? "Deleting…" : "Delete account"}</button></form></section>
    {error && <p className="form-error">{error}</p>}{message && <p className="success-note">{message}</p>}
  </div>;
}

function SecuritySettings() {
  const [status, setStatus] = useState(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState(null);
  const [recoveryCodes, setRecoveryCodes] = useState([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [showDisable, setShowDisable] = useState(false);

  async function load() { try { setStatus(await api("/auth/2fa/status")); setError(""); } catch (e) { setError(e.message); } }
  useEffect(() => { load(); }, []);

  async function begin(e) {
    e.preventDefault(); setBusy(true); setError(""); setMessage("");
    try { setSetup(await api("/auth/2fa/setup", { method: "POST", body: { password } })); setCode(""); setMessage("Setup started. Add the secret to your authenticator app, then verify a current code."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function enable(e) {
    e.preventDefault(); setBusy(true); setError("");
    try { const out = await api("/auth/2fa/enable", { method: "POST", body: { code } }); setRecoveryCodes(out.recovery_codes || []); setSetup(null); setPassword(""); setCode(""); await load(); setMessage(out.warning || "Two-factor authentication enabled."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function disable(e) {
    e.preventDefault(); setBusy(true); setError("");
    try { await api("/auth/2fa/disable", { method: "POST", body: { password, code } }); setShowDisable(false); setSetup(null); setPassword(""); setCode(""); setRecoveryCodes([]); await load(); setMessage("Two-factor authentication disabled."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  async function regenerate(e) {
    e.preventDefault(); setBusy(true); setError("");
    try { const out = await api("/auth/2fa/recovery-codes/regenerate", { method: "POST", body: { password, code } }); setRecoveryCodes(out.recovery_codes || []); setPassword(""); setCode(""); setMessage(out.warning || "New recovery codes generated."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  return <div className="manage-section">
    <section className="manage-panel"><span className="label">Authenticator-based two-factor authentication</span>
      {status && <p className="muted">Status: {status.enabled ? "Enabled" : "Not enabled"} · Recovery codes remaining: {status.recovery_codes_remaining}</p>}
      {!status?.enabled && !setup && <form className="inline-form" onSubmit={begin}><label className="field"><span className="label">Confirm your password to begin setup</span><input type="password" required autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)}/></label><button className="small-action" disabled={busy}>Set up 2FA</button></form>}
      {setup && <div className="totp-setup"><p>Enter this key manually in an authenticator app, or open the provisioning URI on a supported device.</p><div className="secret-box"><span className="label">One-time setup secret</span><code>{setup.secret}</code></div><p className="muted">Issuer: {setup.issuer} · Account: {setup.account} · Setup expires in {setup.expires_in}s</p><details><summary className="text-button">Show provisioning URI</summary><p className="mono uri-text">{setup.provisioning_uri}</p></details><form className="inline-form" onSubmit={enable}><label className="field"><span className="label">6-digit authenticator code</span><input inputMode="numeric" autoComplete="one-time-code" required minLength="6" maxLength="32" value={code} onChange={(e) => setCode(e.target.value)}/></label><button className="small-action" disabled={busy}>Verify and enable</button></form></div>}
      {status?.enabled && <div className="action-row"><button className="small-action" onClick={() => setShowDisable((v) => !v)}>Disable 2FA</button></div>}
      {showDisable && <form className="inline-form" onSubmit={disable}><label className="field"><span className="label">Current password</span><input type="password" required value={password} onChange={(e) => setPassword(e.target.value)}/></label><label className="field"><span className="label">Authenticator or recovery code</span><input required value={code} onChange={(e) => setCode(e.target.value)}/></label><button className="small-action danger-action" disabled={busy}>Confirm disable</button></form>}
    </section>
    {status?.enabled && <section className="manage-panel"><span className="label">Recovery codes</span><p className="muted">Each code can be used once. Regenerating them invalidates all previous codes.</p><form className="inline-form" onSubmit={regenerate}><label className="field"><span className="label">Current password</span><input type="password" required value={password} onChange={(e) => setPassword(e.target.value)}/></label><label className="field"><span className="label">Authenticator or recovery code</span><input required value={code} onChange={(e) => setCode(e.target.value)}/></label><button className="small-action" disabled={busy}>Regenerate recovery codes</button></form></section>}
    {recoveryCodes.length > 0 && <section className="manage-panel"><span className="label">Save these recovery codes now</span><p className="form-error">They are shown only once. Store them somewhere secure.</p><div className="recovery-grid">{recoveryCodes.map((v) => <code key={v}>{v}</code>)}</div><button className="small-action" onClick={() => navigator.clipboard?.writeText(recoveryCodes.join("\n"))}>Copy codes</button></section>}
    {error && <p className="form-error">{error}</p>}{message && <p className="success-note">{message}</p>}
  </div>;
}

function VoiceProfileSettings() {
  const [profile, setProfile] = useState(null);
  const [file, setFile] = useState(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() { try { setProfile(await api("/employees/me/voice-profile")); } catch (e) { setError(e.message); } }
  useEffect(() => { load(); }, []);
  async function consent() { setBusy(true); setError(""); try { const out = await api("/employees/me/voice-profile/consent", { method: "POST" }); setMessage(out.message); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); } }
  async function revoke() { if (!window.confirm("Revoke voice-profile consent and delete the stored voice vector and sample recording?")) return; setBusy(true); setError(""); try { const out = await api("/employees/me/voice-profile", { method: "DELETE" }); setMessage(out.message); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); } }
  async function upload(e) { e.preventDefault(); if (!file) return; setBusy(true); setError(""); try { const fd = new FormData(); fd.append("file", file); const out = await api("/employees/me/voice-profile/sample", { method: "POST", body: fd }); setMessage(out.message); setFile(null); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); } }
  async function rebuild() { setBusy(true); setError(""); try { const out = await api("/employees/me/voice-profile/rebuild", { method: "POST" }); setMessage(out.message); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); } }
  return <div className="manage-section"><section className="manage-panel"><span className="label">Speaker recognition consent</span><p className="muted">This optional feature stores a voice embedding for matching your speaker label in later meetings. It is separate from consent to record a particular meeting. Revoking consent deletes the stored voice vector and retained sample.</p>{profile && <p>Status: {profile.consent_given ? "Consent granted" : "Not enrolled"} · {profile.enrolled ? "Voice profile enrolled" : "No profile yet"} · Sample stored: {profile.sample_stored ? "Yes" : "No"}{profile.enrollment_status ? ` · ${profile.enrollment_status}` : ""}</p>}<div className="action-row">{!profile?.consent_given ? <button className="small-action" disabled={busy} onClick={consent}>Give consent</button> : <button className="small-action danger-action" disabled={busy} onClick={revoke}>Revoke consent and delete data</button>}</div></section>
    {profile?.consent_given && <section className="manage-panel"><span className="label">Add or rebuild voice sample</span><p className="muted">Upload a short recording of only you speaking, ideally 30–60 seconds in a quiet place. The recording is kept so the profile can be rebuilt.</p><form className="inline-form" onSubmit={upload}><input type="file" accept="audio/*,.wav,.mp3,.m4a,.flac,.ogg" required onChange={(e) => setFile(e.target.files?.[0] || null)}/><button className="small-action" disabled={busy || !file}>Upload sample</button></form><button className="text-button" disabled={busy || !profile.sample_stored} onClick={rebuild}>Rebuild from stored sample</button></section>}
    {error && <p className="form-error">{error}</p>}{message && <p className="success-note">{message}</p>}</div>;
}

function OrganisationSettings() {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  async function load() { try { const out = await api("/admin/settings"); setSettings(out); setForm(toForm(out)); setError(""); } catch (e) { setError(e.message); } }
  useEffect(() => { load(); }, []);
  function set(key, value) { setForm((prev) => ({ ...prev, [key]: value })); }
  async function save(e) {
    e.preventDefault(); setBusy(true); setError(""); setMessage("");
    const body = {
      organisation_name: form.organisation_name, timezone: form.timezone, auto_assign_enabled: form.auto_assign_enabled,
      high_confidence_threshold: Number(form.high_confidence_threshold), medium_confidence_threshold: Number(form.medium_confidence_threshold),
      reminder_schedule_hours: commaList(form.reminder_schedule_hours).map(Number), notify_managers_on_overdue: form.notify_managers_on_overdue,
      task_escalation_enabled: form.task_escalation_enabled, unacknowledged_escalation_hours: Number(form.unacknowledged_escalation_hours),
      overdue_escalation_hours: commaList(form.overdue_escalation_hours).map(Number), task_escalation_max_attempts: Number(form.task_escalation_max_attempts),
      mom_formats: form.mom_formats, mom_template: form.mom_template, data_retention_days: form.data_retention_days === "" ? null : Number(form.data_retention_days),
      company_vocabulary: commaList(form.company_vocabulary),
    };
    try { const out = await api("/admin/settings", { method: "PUT", body }); setSettings(out); setForm(toForm(out)); setMessage("Organisation settings saved."); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  if (!form) return <div className="manage-section">{error ? <p className="form-error">{error}</p> : <p className="muted">Loading organisation settings…</p>}</div>;
  return <div className="manage-section"><form className="form-panel management-form" onSubmit={save}>
    <span className="label">Organisation</span><div className="form-grid"><label className="field"><span className="label">Organisation name</span><input required maxLength="200" value={form.organisation_name} onChange={(e) => set("organisation_name", e.target.value)}/></label><label className="field"><span className="label">Timezone</span><input required value={form.timezone} onChange={(e) => set("timezone", e.target.value)} placeholder="Asia/Kolkata"/></label></div>
    <span className="label">Meeting analysis and assignment</span><label className="check-field"><input type="checkbox" checked={form.auto_assign_enabled} onChange={(e) => set("auto_assign_enabled", e.target.checked)}/> Enable automatic task assignment when confidence is high</label><div className="form-grid"><label className="field"><span className="label">High confidence threshold (0–1)</span><input type="number" min="0.01" max="1" step="0.01" required value={form.high_confidence_threshold} onChange={(e) => set("high_confidence_threshold", e.target.value)}/></label><label className="field"><span className="label">Medium confidence threshold (0–1)</span><input type="number" min="0.01" max="1" step="0.01" required value={form.medium_confidence_threshold} onChange={(e) => set("medium_confidence_threshold", e.target.value)}/></label></div><label className="field"><span className="label">Reminder schedule (hours relative to deadline, comma-separated)</span><input value={form.reminder_schedule_hours} onChange={(e) => set("reminder_schedule_hours", e.target.value)} placeholder="-48, -24, 0, 24"/></label><label className="check-field"><input type="checkbox" checked={form.notify_managers_on_overdue} onChange={(e) => set("notify_managers_on_overdue", e.target.checked)}/> Notify managers about overdue tasks</label>
    <span className="label">Task escalation (Stage 11)</span><label className="check-field"><input type="checkbox" checked={form.task_escalation_enabled} onChange={(e) => set("task_escalation_enabled", e.target.checked)}/> Enable automatic task escalation</label><div className="form-grid"><label className="field"><span className="label">Unacknowledged task threshold (hours)</span><input type="number" min="1" max="720" required value={form.unacknowledged_escalation_hours} onChange={(e) => set("unacknowledged_escalation_hours", e.target.value)}/></label><label className="field"><span className="label">Maximum delivery attempts</span><input type="number" min="1" max="10" required value={form.task_escalation_max_attempts} onChange={(e) => set("task_escalation_max_attempts", e.target.value)}/></label></div><label className="field"><span className="label">Overdue escalation thresholds (hours, comma-separated)</span><input value={form.overdue_escalation_hours} onChange={(e) => set("overdue_escalation_hours", e.target.value)} placeholder="72, 168"/></label>
    <span className="label">Minutes and retention</span><div className="event-grid">{["PDF", "DOCX", "HTML"].map((f) => <label className="check-field" key={f}><input type="checkbox" checked={form.mom_formats.includes(f)} onChange={(e) => set("mom_formats", e.target.checked ? [...form.mom_formats, f] : form.mom_formats.filter((x) => x !== f))}/>{f}</label>)}</div><div className="form-grid"><label className="field"><span className="label">MoM template name</span><input value={form.mom_template} onChange={(e) => set("mom_template", e.target.value)}/></label><label className="field"><span className="label">Data retention (days)</span><input type="number" min="1" value={form.data_retention_days} onChange={(e) => set("data_retention_days", e.target.value)} placeholder="No policy set"/></label></div><label className="field"><span className="label">Company vocabulary (comma-separated)</span><textarea rows="2" value={form.company_vocabulary} onChange={(e) => set("company_vocabulary", e.target.value)} placeholder="Product names, acronyms, technical terms"/></label>
    <button className="round-btn" disabled={busy}>{busy ? "Saving…" : "Save organisation settings"}</button>
  </form>{error && <p className="form-error">{error}</p>}{message && <p className="success-note">{message}</p>}<p className="muted">Daily digest scheduling is controlled by backend environment settings (DAILY_DIGEST_ENABLED and DAILY_DIGEST_SEND_HOUR); it has no per-user API control. Delivery runs automatically through the existing scheduler and email worker.</p></div>;
}

export default function Settings() {
  const { user } = useAuth();
  const isAdmin = ["ADMIN", "SUPER_ADMIN"].includes(user?.role);
  const [tab, setTab] = useState("account");
  const tabs = [
    { value: "account", label: "Account" }, { value: "security", label: "Security" },
    ...(user?.employee_id ? [{ value: "voice", label: "Voice profile" }] : []),
    ...(isAdmin ? [{ value: "organisation", label: "Organisation" }] : []),
  ];
  return <div className="page"><header className="page-head"><span className="label">Preferences and privacy</span><h1 className="display title">Settings.</h1><p className="muted">Account, authentication, privacy controls and organisation policy.</p></header><Tabs value={tab} onChange={setTab} tabs={tabs}/>{tab === "account" && <PersonalSettings user={user} />}{tab === "security" && <SecuritySettings/>}{tab === "voice" && user?.employee_id && <VoiceProfileSettings/>}{tab === "organisation" && isAdmin && <OrganisationSettings/>}</div>;
}
