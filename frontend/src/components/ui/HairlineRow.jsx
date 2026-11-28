import { Link } from "react-router-dom";

// One list row separated by hairlines: title on the left, meta on the right.
export default function HairlineRow({ to, title, date, status, statusKind = "" }) {
  const body = (
    <>
      <span className="row__title">{title}</span>
      <span className="row__meta mono row__date">{date}</span>
      <span className="row__meta">
        <span className={`status-dot ${statusKind ? `status-dot--${statusKind}` : ""}`} />
        {status}
      </span>
    </>
  );
  return to ? <Link to={to} className="row">{body}</Link> : <div className="row">{body}</div>;
}
