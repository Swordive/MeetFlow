import { useCallback, useEffect, useState } from "react";
import { api } from "../../api/client";
import Tabs from "../ui/Tabs";

const EVENTS = ["TASK_ASSIGNED", "TASK_REMINDER", "TASK_OVERDUE", "TASK_ESCALATED", "NEEDS_CLARIFICATION", "MEETING_PROCESSED", "MEETING_FAILED", "MEETING_MOM_PENDING_APPROVAL", "MEETING_MOM_APPROVED", "MEETING_MOM_REJECTED", "MEETING_MOM_REVISION_READY"];
const stamp = (v) => v ? new Date(v).toLocaleString("en-IN") : "—";

export default function IntegrationsPanel() {
  const [tab, setTab] = useState("mail");
  const [mail, setMail] = useState(null);
  const [chats, setChats] = useState([]);
  const [deliveries, setDeliveries] = useState([]);
  const [calendar, setCalendar] = useState([]);
  const [exportConnections, setExportConnections] = useState([]);
  const [recentExports, setRecentExports] = useState([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [chatForm, setChatForm] = useState({ provider: "SLACK", name: "", webhook_url: "", subscribed_events: ["TASK_ESCALATED", "MEETING_FAILED"] });
  const [showChatForm, setShowChatForm] = useState(false);
  const [editingChat, setEditingChat] = useState(null);
  const [chatEditForm, setChatEditForm] = useState({ name: "", webhook_url: "", subscribed_events: [] });
  const [exportProvider, setExportProvider] = useState("JIRA");
  const [exportForm, setExportForm] = useState({ name: "", site_url: "https://", account_email: "", api_token: "", project_key: "", issue_type: "Task", tenant_id: "", client_id: "", client_secret: "", plan_id: "", bucket_id: "" });
  const [showExportForm, setShowExportForm] = useState(false);
  const [editingExport, setEditingExport] = useState(null);
  const [exportEditForm, setExportEditForm] = useState({ name: "", site_url: "", account_email: "", project_key: "", issue_type: "Task", api_token: "", plan_id: "", bucket_id: "", client_secret: "" });

  const load = useCallback(async () => {
    setError("");
    try {
      if (tab === "mail") setMail(await api("/admin/integrations"));
      if (tab === "chat") {
        const [items, sent] = await Promise.all([api("/admin/chat-integrations"), api("/admin/chat-integrations/deliveries", { params: { limit: 100 } })]);
        setChats(items); setDeliveries(sent);
      }
      if (tab === "calendar") setCalendar(await api("/admin/calendar-integrations"));
      if (tab === "exports") {
        const [items, sent] = await Promise.all([api("/task-exports/connections"), api("/task-exports/recent", { params: { limit: 100 } })]);
        setExportConnections(items); setRecentExports(sent);
      }
    } catch (e) { setError(e.message); }
  }, [tab]);
  useEffect(() => { load(); }, [load]);

  async function run(key, fn, success) {
    setBusy(key); setError(""); setMessage("");
    try { const out = await fn(); setMessage(success || out?.message || "Saved."); await load(); return out; }
    catch (e) { setError(e.message); return null; }
    finally { setBusy(""); }
  }

  async function connectMail(provider) {
    const out = await run(`mail-${provider}`, () => api(`/admin/integrations/${provider}/connect`, { method: "POST" }), `Opening ${provider} authorisation…`);
    if (out?.authorization_url) window.location.assign(out.authorization_url);
  }
  async function testEmail() { await run("test-email", () => api("/admin/integrations/test-email", { method: "POST" }), "Test email request completed."); }
  async function disconnectMail(id) {
    if (!window.confirm("Disconnect this mail account? Mail delivery through this account will stop.")) return;
    await run(`mail-disconnect-${id}`, () => api(`/admin/integrations/${id}`, { method: "DELETE" }), "Mail account disconnected.");
  }

  async function saveChat(e) {
    e.preventDefault();
    const out = await run("chat-save", () => api("/admin/chat-integrations", { method: "POST", body: chatForm }), "Chat destination created.");
    if (out) { setChatForm({ provider: "SLACK", name: "", webhook_url: "", subscribed_events: ["TASK_ESCALATED", "MEETING_FAILED"] }); setShowChatForm(false); }
  }
  async function updateChat(e) {
    e.preventDefault();
    if (!editingChat) return;
    const body = { name: chatEditForm.name, subscribed_events: chatEditForm.subscribed_events };
    if (chatEditForm.webhook_url.trim()) body.webhook_url = chatEditForm.webhook_url.trim();
    const out = await run(`chat-edit-${editingChat}`, () => api(`/admin/chat-integrations/${editingChat}`, { method: "PATCH", body }), "Chat destination updated.");
    if (out) { setEditingChat(null); setChatEditForm({ name: "", webhook_url: "", subscribed_events: [] }); }
  }
  function beginEditChat(item) {
    setEditingChat(item.id);
    setChatEditForm({ name: item.name, webhook_url: "", subscribed_events: [...item.subscribed_events] });
    setShowChatForm(false);
  }
  function changeChatEditEvent(event) {
    setChatEditForm((prev) => ({ ...prev, subscribed_events: prev.subscribed_events.includes(event) ? prev.subscribed_events.filter((x) => x !== event) : [...prev.subscribed_events, event] }));
  }
  async function testChat(id) { await run(`chat-test-${id}`, () => api(`/admin/chat-integrations/${id}/test`, { method: "POST" }), "Test message sent to the provider."); }
  async function toggleChat(item) { await run(`chat-toggle-${item.id}`, () => api(`/admin/chat-integrations/${item.id}`, { method: "PATCH", body: { is_active: !item.is_active } }), "Chat destination updated."); }
  async function deleteChat(item) {
    if (!window.confirm(`Remove ${item.name}? This revokes its webhook and cancels unsent deliveries.`)) return;
    await run(`chat-delete-${item.id}`, () => api(`/admin/chat-integrations/${item.id}`, { method: "DELETE" }), "Chat destination removed.");
  }
  function changeEvent(event) {
    setChatForm((prev) => ({ ...prev, subscribed_events: prev.subscribed_events.includes(event) ? prev.subscribed_events.filter((x) => x !== event) : [...prev.subscribed_events, event] }));
  }

  async function connectCalendar(provider) {
    const out = await run(`calendar-connect-${provider}`, () => api(`/admin/calendar-integrations/${provider.toLowerCase()}/connect`, { method: "POST" }), `Opening ${provider} Calendar authorisation…`);
    if (out?.authorization_url) window.location.assign(out.authorization_url);
  }
  async function disconnectCalendar(item) {
    if (!window.confirm(`Disconnect ${item.provider} calendar for ${item.account_email}? Existing linked events remain in the audit history.`)) return;
    await run(`calendar-disconnect-${item.id}`, () => api(`/admin/calendar-integrations/${item.id}`, { method: "DELETE" }), "Calendar disconnected.");
  }
  async function copyConnectionId(id) {
    try {
      if (!navigator.clipboard?.writeText) throw new Error("Clipboard access is unavailable");
      await navigator.clipboard.writeText(id);
      setMessage("Calendar connection ID copied.");
    } catch {
      setMessage(`Connection ID: ${id}`);
    }
  }

  async function saveExport(e) {
    e.preventDefault();
    const body = exportProvider === "JIRA"
      ? { provider: "JIRA", name: exportForm.name, site_url: exportForm.site_url, account_email: exportForm.account_email, api_token: exportForm.api_token, project_key: exportForm.project_key, issue_type: exportForm.issue_type || "Task" }
      : { provider: "PLANNER", name: exportForm.name, tenant_id: exportForm.tenant_id, client_id: exportForm.client_id, client_secret: exportForm.client_secret, plan_id: exportForm.plan_id, bucket_id: exportForm.bucket_id || null };
    const out = await run("export-save", () => api("/task-exports/connections", { method: "POST", body }), "Export destination created.");
    if (out) { setShowExportForm(false); setExportForm({ name: "", site_url: "https://", account_email: "", api_token: "", project_key: "", issue_type: "Task", tenant_id: "", client_id: "", client_secret: "", plan_id: "", bucket_id: "" }); }
  }
  function beginEditExport(item) {
    const config = item.settings || {};
    setEditingExport(item);
    setExportEditForm({ name: item.name, site_url: config.site_url || "", account_email: config.account_email || "", project_key: config.project_key || "", issue_type: config.issue_type || "Task", api_token: "", plan_id: config.plan_id || "", bucket_id: config.bucket_id || "", client_secret: "" });
  }
  async function updateExport(e) {
    e.preventDefault();
    if (!editingExport) return;
    const body = { name: exportEditForm.name };
    if (editingExport.provider === "JIRA") {
      Object.assign(body, { site_url: exportEditForm.site_url, account_email: exportEditForm.account_email, project_key: exportEditForm.project_key, issue_type: exportEditForm.issue_type });
      if (exportEditForm.api_token.trim()) body.api_token = exportEditForm.api_token.trim();
    } else {
      Object.assign(body, { plan_id: exportEditForm.plan_id, bucket_id: exportEditForm.bucket_id || null });
      if (exportEditForm.client_secret.trim()) body.client_secret = exportEditForm.client_secret.trim();
    }
    const out = await run(`export-edit-${editingExport.id}`, () => api(`/task-exports/connections/${editingExport.id}`, { method: "PATCH", body }), "Export connection updated.");
    if (out) { setEditingExport(null); setExportEditForm({ name: "", site_url: "", account_email: "", project_key: "", issue_type: "Task", api_token: "", plan_id: "", bucket_id: "", client_secret: "" }); }
  }
  async function testExport(id) { await run(`export-test-${id}`, () => api(`/task-exports/connections/${id}/test`, { method: "POST" }), "Connection test completed."); }
  async function toggleExport(item) { await run(`export-toggle-${item.id}`, () => api(`/task-exports/connections/${item.id}`, { method: "PATCH", body: { is_active: !item.is_active } }), "Export destination updated."); }
  async function deleteExport(item) {
    if (!window.confirm(`Disable and remove ${item.name}? Stored credentials will be cleared while export history is retained.`)) return;
    await run(`export-delete-${item.id}`, () => api(`/task-exports/connections/${item.id}`, { method: "DELETE" }), "Export destination removed.");
  }

  return <div className="manage-section">
    <div><span className="label">Connected services</span><p className="muted">Mail delivery, Slack and Teams notifications, Google/Microsoft Calendar, and Planner/Jira exports.</p></div>
    <Tabs value={tab} onChange={(v) => { setTab(v); setError(""); setMessage(""); }} tabs={[{ value: "mail", label: "Mail" }, { value: "chat", label: "Slack / Teams" }, { value: "calendar", label: "Calendars" }, { value: "exports", label: "Planner / Jira" }]}/>
    {error && <p className="form-error" role="alert">{error}</p>}{message && <p className="success-note">{message}</p>}

    {tab === "mail" && mail && <>
      <section className="detail-grid"><div><span className="label">Active mail backend</span><h2>{mail.active_mail_backend}</h2><p className="muted">The backend uses this provider for assignment and notification emails.</p></div><div><span className="label">OAuth readiness</span><p>Gmail: {mail.configured?.gmail ? "Configured" : "Not configured"}</p><p>Microsoft: {mail.configured?.microsoft ? "Configured" : "Not configured"}</p><button className="small-action" onClick={testEmail} disabled={!!busy}>Send test email to me</button></div></section>
      <div className="action-row"><button className="small-action" onClick={() => connectMail("gmail")} disabled={!mail.configured?.gmail || !!busy}>Connect Gmail</button><button className="small-action" onClick={() => connectMail("microsoft")} disabled={!mail.configured?.microsoft || !!busy}>Connect Microsoft</button></div>
      <div className="rows">{mail.connections?.map((c) => <div className="data-row" key={c.id}><div><strong>{c.provider} · {c.account_email}</strong><p className="muted">{c.is_active ? "Active" : "Disconnected"} · Expires {stamp(c.expires_at)}</p><small>{c.scopes || "Scopes not reported"}</small></div><button className="small-action" onClick={() => disconnectMail(c.id)} disabled={!!busy || !c.is_active}>Disconnect</button></div>)}{!mail.connections?.length && <p className="empty">No mail accounts are connected.</p>}</div>
      <p className="muted">OAuth client configuration and MAIL_BACKEND are controlled by backend environment variables. Connecting an account here stores its encrypted provider grant.</p>
    </>}

    {tab === "chat" && <>
      <div className="list-head"><p className="muted">Selected notification events are posted asynchronously to the destination.</p><button className="small-action" onClick={() => setShowChatForm((v) => !v)}>Add destination</button></div>
      {showChatForm && <form className="form-panel management-form" onSubmit={saveChat}><span className="label">New chat destination</span><label className="field"><span className="label">Provider</span><select value={chatForm.provider} onChange={(e) => setChatForm({ ...chatForm, provider: e.target.value })}><option value="SLACK">Slack Incoming Webhook</option><option value="TEAMS">Microsoft Teams Workflow</option></select></label><label className="field"><span className="label">Destination name</span><input required maxLength="100" value={chatForm.name} onChange={(e) => setChatForm({ ...chatForm, name: e.target.value })}/></label><label className="field"><span className="label">Webhook URL</span><input type="url" required value={chatForm.webhook_url} onChange={(e) => setChatForm({ ...chatForm, webhook_url: e.target.value })} placeholder="https://…"/></label><span className="label">Subscribe to events</span><div className="event-grid">{EVENTS.map((event) => <label className="check-field" key={event}><input type="checkbox" checked={chatForm.subscribed_events.includes(event)} onChange={() => changeEvent(event)}/>{event.replaceAll("_", " ")}</label>)}</div><div className="action-row"><button className="small-action" disabled={busy === "chat-save" || chatForm.subscribed_events.length === 0}>Save destination</button><button type="button" className="text-button" onClick={() => setShowChatForm(false)}>Cancel</button></div><p className="muted">Webhook URLs are stored encrypted and are never returned by the API. Use HTTPS URLs from Slack Incoming Webhooks or Teams Workflows.</p></form>}
      {editingChat && <form className="form-panel management-form" onSubmit={updateChat}><span className="label">Edit chat destination</span><label className="field"><span className="label">Name</span><input required maxLength="100" value={chatEditForm.name} onChange={(e) => setChatEditForm({ ...chatEditForm, name: e.target.value })}/></label><label className="field"><span className="label">Replace webhook URL (optional)</span><input type="url" value={chatEditForm.webhook_url} onChange={(e) => setChatEditForm({ ...chatEditForm, webhook_url: e.target.value })} placeholder="Leave blank to keep the current encrypted URL"/></label><span className="label">Subscribed events</span><div className="event-grid">{EVENTS.map((event) => <label className="check-field" key={event}><input type="checkbox" checked={chatEditForm.subscribed_events.includes(event)} onChange={() => changeChatEditEvent(event)}/>{event.replaceAll("_", " ")}</label>)}</div><div className="action-row"><button className="small-action" disabled={!!busy || chatEditForm.subscribed_events.length === 0}>Save changes</button><button type="button" className="text-button" onClick={() => setEditingChat(null)}>Cancel</button></div></form>}
      <div className="rows">{chats.map((c) => <article className="data-row" key={c.id}><div><strong>{c.name} · {c.provider}</strong><p className="muted">{c.is_active ? "Active" : "Disabled"} · Last success {stamp(c.last_success_at)}</p><small>{c.subscribed_events.map((x) => x.replaceAll("_", " ")).join(" · ")}</small></div><div className="row-actions"><button className="text-button" onClick={() => testChat(c.id)}>Test</button><button className="text-button" onClick={() => beginEditChat(c)}>Edit</button><button className="text-button" onClick={() => toggleChat(c)}>{c.is_active ? "Disable" : "Enable"}</button><button className="text-button danger-link" onClick={() => deleteChat(c)}>Remove</button></div></article>)}{chats.length === 0 && <p className="empty">No chat destinations configured.</p>}</div>
      <section className="manage-panel"><span className="label">Recent delivery attempts</span><div className="rows">{deliveries.map((d) => <div className="data-row" key={d.id}><div><strong>{d.title}</strong><small>{d.event_type} · {d.status} · {d.attempts} attempt(s)</small>{d.error && <p className="form-error">{d.error}</p>}</div><small>{stamp(d.sent_at || d.created_at)}</small></div>)}{deliveries.length === 0 && <p className="muted">No delivery attempts yet.</p>}</div></section>
    </>}

    {tab === "calendar" && <>
      <div className="list-head"><p className="muted">Connect a primary calendar account. Managers can then explicitly sync meeting events and task deadlines.</p></div>
      <div className="action-row"><button className="small-action" onClick={() => connectCalendar("GOOGLE")} disabled={!!busy}>Connect Google Calendar</button><button className="small-action" onClick={() => connectCalendar("MICROSOFT")} disabled={!!busy}>Connect Outlook Calendar</button></div>
      <div className="rows">{calendar.map((c) => <div className="data-row" key={c.id}><div><strong>{c.provider} · {c.account_email}</strong><p className="muted">{c.is_active ? "Active" : "Disconnected"} · Calendar: {c.calendar_id}</p><small>{c.scopes || "Scopes not reported"}</small><small className="mono connection-id">Connection ID · {c.id}</small></div><div className="row-actions"><button className="text-button" onClick={() => copyConnectionId(c.id)}>Copy ID</button><button className="small-action" disabled={!c.is_active || !!busy} onClick={() => disconnectCalendar(c)}>Disconnect</button></div></div>)}{calendar.length === 0 && <p className="empty">No calendar accounts are connected.</p>}</div>
      <p className="muted">Calendar sync is one-way from MeetFlow. External edits are not imported. A conflict is reported before publishing; a manager can explicitly retry after reviewing the busy windows.</p>
    </>}

    {tab === "exports" && <>
      <div className="list-head"><p className="muted">Add a one-way destination for manager-triggered task exports.</p><button className="small-action" onClick={() => setShowExportForm((v) => !v)}>Add destination</button></div>
      {showExportForm && <form className="form-panel management-form" onSubmit={saveExport}><span className="label">New task export connection</span><label className="field"><span className="label">Provider</span><select value={exportProvider} onChange={(e) => setExportProvider(e.target.value)}><option value="JIRA">Jira Cloud</option><option value="PLANNER">Microsoft Planner</option></select></label><label className="field"><span className="label">Connection name</span><input required value={exportForm.name} onChange={(e) => setExportForm({ ...exportForm, name: e.target.value })}/></label>
        {exportProvider === "JIRA" ? <><label className="field"><span className="label">Jira Cloud site URL</span><input type="url" required placeholder="https://your-site.atlassian.net" value={exportForm.site_url} onChange={(e) => setExportForm({ ...exportForm, site_url: e.target.value })}/></label><div className="form-grid"><label className="field"><span className="label">Service account email</span><input type="email" required value={exportForm.account_email} onChange={(e) => setExportForm({ ...exportForm, account_email: e.target.value })}/></label><label className="field"><span className="label">Project key</span><input required maxLength="30" value={exportForm.project_key} onChange={(e) => setExportForm({ ...exportForm, project_key: e.target.value })}/></label></div><label className="field"><span className="label">API token</span><input type="password" required autoComplete="new-password" value={exportForm.api_token} onChange={(e) => setExportForm({ ...exportForm, api_token: e.target.value })}/></label><label className="field"><span className="label">Issue type</span><input value={exportForm.issue_type} onChange={(e) => setExportForm({ ...exportForm, issue_type: e.target.value })}/></label></> : <><div className="form-grid"><label className="field"><span className="label">Entra tenant ID</span><input required value={exportForm.tenant_id} onChange={(e) => setExportForm({ ...exportForm, tenant_id: e.target.value })}/></label><label className="field"><span className="label">Application client ID</span><input required value={exportForm.client_id} onChange={(e) => setExportForm({ ...exportForm, client_id: e.target.value })}/></label></div><label className="field"><span className="label">Client secret</span><input type="password" required autoComplete="new-password" value={exportForm.client_secret} onChange={(e) => setExportForm({ ...exportForm, client_secret: e.target.value })}/></label><label className="field"><span className="label">Existing Planner plan ID</span><input required value={exportForm.plan_id} onChange={(e) => setExportForm({ ...exportForm, plan_id: e.target.value })}/></label><label className="field"><span className="label">Bucket ID (optional)</span><input value={exportForm.bucket_id} onChange={(e) => setExportForm({ ...exportForm, bucket_id: e.target.value })}/></label></>}
        <div className="action-row"><button className="small-action" disabled={busy === "export-save"}>Save connection</button><button type="button" className="text-button" onClick={() => setShowExportForm(false)}>Cancel</button></div><p className="muted">Credentials are encrypted by the backend and never returned. Configure TOKEN_ENCRYPTION_KEY before saving connections.</p>
      </form>}
      {editingExport && <form className="form-panel management-form" onSubmit={updateExport}><span className="label">Edit {editingExport.provider === "JIRA" ? "Jira" : "Planner"} destination</span><label className="field"><span className="label">Connection name</span><input required value={exportEditForm.name} onChange={(e) => setExportEditForm({ ...exportEditForm, name: e.target.value })}/></label>{editingExport.provider === "JIRA" ? <><label className="field"><span className="label">Jira site URL</span><input type="url" required value={exportEditForm.site_url} onChange={(e) => setExportEditForm({ ...exportEditForm, site_url: e.target.value })}/></label><div className="form-grid"><label className="field"><span className="label">Service account email</span><input type="email" required value={exportEditForm.account_email} onChange={(e) => setExportEditForm({ ...exportEditForm, account_email: e.target.value })}/></label><label className="field"><span className="label">Project key</span><input required value={exportEditForm.project_key} onChange={(e) => setExportEditForm({ ...exportEditForm, project_key: e.target.value })}/></label></div><label className="field"><span className="label">Issue type</span><input required value={exportEditForm.issue_type} onChange={(e) => setExportEditForm({ ...exportEditForm, issue_type: e.target.value })}/></label><label className="field"><span className="label">Rotate API token (optional)</span><input type="password" autoComplete="new-password" value={exportEditForm.api_token} onChange={(e) => setExportEditForm({ ...exportEditForm, api_token: e.target.value })} placeholder="Leave blank to keep the current token"/></label></> : <><label className="field"><span className="label">Planner plan ID</span><input required value={exportEditForm.plan_id} onChange={(e) => setExportEditForm({ ...exportEditForm, plan_id: e.target.value })}/></label><label className="field"><span className="label">Bucket ID (optional)</span><input value={exportEditForm.bucket_id} onChange={(e) => setExportEditForm({ ...exportEditForm, bucket_id: e.target.value })}/></label><label className="field"><span className="label">Rotate client secret (optional)</span><input type="password" autoComplete="new-password" value={exportEditForm.client_secret} onChange={(e) => setExportEditForm({ ...exportEditForm, client_secret: e.target.value })} placeholder="Leave blank to keep the current secret"/></label><p className="muted">Tenant ID and client ID are fixed when the connection is created. Delete and recreate this connection to change either value.</p></>}<div className="action-row"><button className="small-action" disabled={!!busy}>Save connection changes</button><button type="button" className="text-button" onClick={() => setEditingExport(null)}>Cancel</button></div></form>}
      <div className="rows">{exportConnections.map((c) => <article className="data-row" key={c.id}><div><strong>{c.name} · {c.provider}</strong><p className="muted">{c.is_active ? "Active" : "Disabled"} · {c.has_credentials ? "Credentials stored" : "Credentials missing"} · Last success {stamp(c.last_success_at)}</p><small className="mono">{c.id}</small></div><div className="row-actions"><button className="text-button" onClick={() => testExport(c.id)}>Test</button><button className="text-button" onClick={() => beginEditExport(c)}>Edit / rotate</button><button className="text-button" onClick={() => toggleExport(c)}>{c.is_active ? "Disable" : "Enable"}</button><button className="text-button danger-link" onClick={() => deleteExport(c)}>Remove</button></div></article>)}{exportConnections.length === 0 && <p className="empty">No task export destinations configured.</p>}</div>
      <section className="manage-panel"><span className="label">Recent exports</span><div className="rows">{recentExports.map((x) => <div className="data-row" key={x.id}><div><strong>{x.connection_name} · {x.provider}</strong><small>{x.status} · Task {x.task_id.slice(0, 8)} · {x.attempts} attempt(s)</small>{x.external_url && <a href={x.external_url} target="_blank" rel="noreferrer">Open external item ↗</a>}{x.error && <p className="form-error">{x.error}</p>}</div><small>{stamp(x.sent_at || x.created_at)}</small></div>)}{recentExports.length === 0 && <p className="muted">No export history yet.</p>}</div></section>
    </>}
  </div>;
}
