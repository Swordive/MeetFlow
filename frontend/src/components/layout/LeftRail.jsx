import { Link, useNavigate } from "react-router-dom";
import { ArrowLeft, LogOut, Search } from "lucide-react";
import { useAuth } from "../../context/AuthContext";

export default function LeftRail() {
  const navigate = useNavigate();
  const { logout } = useAuth();
  return (
    <nav className="rail" aria-label="Quick actions">
      <div className="rail__group">
        <Link to="/" aria-label="MeetFlow home"><span className="brand-mark" /></Link>
        <button onClick={() => navigate(-1)} aria-label="Go back"><ArrowLeft size={18} strokeWidth={1.5} /></button>
      </div>
      <div className="rail__group">
        <button onClick={logout} aria-label="Sign out"><LogOut size={18} strokeWidth={1.5} /></button>
        <Link to="/meetings" aria-label="Search meetings"><Search size={18} strokeWidth={1.5} /></Link>
      </div>
    </nav>
  );
}
