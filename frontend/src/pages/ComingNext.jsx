import { useLocation } from "react-router-dom";
import Reveal, { MaskLine } from "../components/ui/Reveal";

const TITLES = { "/meetings": "Meetings", "/tasks": "Tasks", "/notifications": "Notifications", "/settings": "Settings" };

// Placeholder for screens that are built in later stages, so the navigation never dead-ends.
export default function ComingNext() {
  const { pathname } = useLocation();
  const title = TITLES[pathname] || (pathname.startsWith("/meetings") ? "Meetings" : "Not found");
  return (
    <div className="page">
      <header className="page-head">
        <span className="label">COMING NEXT</span>
        <h1 className="display title"><MaskLine>{title}.</MaskLine></h1>
        <p className="muted">A focused workspace for this part of the meeting workflow.</p>
      </header>
      <Reveal i={2} className="empty">
        <p>This screen isn't built yet.</p>
        <p className="muted">It arrives in an upcoming stage. The Dashboard and sign-in are live.</p>
      </Reveal>
    </div>
  );
}
