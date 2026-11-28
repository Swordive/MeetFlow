import { Link } from "react-router-dom";
import { ArrowDown, ArrowRight } from "lucide-react";

// Primary action: a round yellow button with an arrow, and a text label beside it.
// Pass `to` to render a link, otherwise it is a <button>.
export default function RoundButton({ to, children, direction = "right", ...rest }) {
  const Icon = direction === "down" ? ArrowDown : ArrowRight;
  const inner = (
    <>
      <span className="round-btn__dot"><Icon size={18} strokeWidth={1.75} /></span>
      <span>{children}</span>
    </>
  );
  return to ? (
    <Link className="round-btn" to={to} {...rest}>{inner}</Link>
  ) : (
    <button className="round-btn" {...rest}>{inner}</button>
  );
}
