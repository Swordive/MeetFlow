import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { formatDate, meetingStatus } from "../api/format";
import { useAuth } from "../context/AuthContext";
import { useCountUp } from "../hooks/useCountUp";
import Orb from "../components/visual/Orb";
import Reveal, { MaskLine } from "../components/ui/Reveal";
import RoundButton from "../components/ui/RoundButton";
import HairlineRow from "../components/ui/HairlineRow";
import Label from "../components/ui/Label";

function Stat({ value, label, alert, i }) {
  const shown = useCountUp(value ?? 0);
  return <Reveal i={i} className={`stat ${alert && value > 0 ? "stat--alert" : ""}`}><span className="stat__n">{value == null ? "–" : shown}</span><Label>{label}</Label></Reveal>;
}

export default function Dashboard() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    api("/dashboard").then((d) => live && setData(d)).catch((e) => live && setError(e instanceof ApiError ? e.message : "Unable to load your dashboard."));
    return () => { live = false; };
  }, []);
  const canCreate = user && user.role !== "EMPLOYEE";
  return <div className="page">
    <section className="hero"><Orb className="hero__orb"/><h1 className="display title"><MaskLine i={0}>Meetings end.</MaskLine><MaskLine i={1}>Work starts.</MaskLine></h1><Reveal i={3} as="p" className="hero__sub">Every recording becomes minutes, decisions and tasks with an owner and a deadline.</Reveal>{canCreate && <Reveal i={4}><RoundButton to="/meetings/new">New meeting</RoundButton></Reveal>}</section>
    {error && <p className="form-error" role="alert">{error}</p>}
    <section className="stats" aria-label="Overview"><Stat i={5} value={data?.open_tasks} label="Open tasks"/><Stat i={6} value={data?.completed_last_30_days} label="Completed (30d)"/><Stat i={7} value={data?.due_next_7_days} label="Due next 7 days"/><Stat i={8} value={data?.overdue_tasks} label="Overdue" alert/></section>
    <Reveal i={9} as="section"><div className="list-head" style={{marginBottom:"var(--sp-4)"}}><h2 className="display" style={{fontSize:"var(--fs-28)"}}>Recent meetings.</h2><Link to="/meetings">View all</Link></div><div className="rows">{data && data.recent_meetings.length===0 && <div className="empty"><p>No meetings yet.</p><p className="muted">{canCreate ? "Create a meeting and upload its recording." : "Meetings you attend will show up here."}</p></div>}{data?.recent_meetings.map(m=>{const s=meetingStatus(m.status);return <HairlineRow key={m.id} to={`/meetings/${m.id}`} title={m.title} date={formatDate(m.scheduled_start||m.created_at)} status={s.label} statusKind={s.kind}/>})}</div></Reveal>
  </div>;
}
