import { NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import LeftRail from "./LeftRail";
import Frame from "../ui/Frame";

const NAV = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/meetings", label: "Meetings" },
  { to: "/tasks", label: "Tasks" },
  { to: "/search", label: "Search" },
  { to: "/attention", label: "Attention" },
  { to: "/analytics", label: "Analytics", managersOnly: true },
  { to: "/notifications", label: "Notifications" },
  { to: "/settings", label: "Settings" },
];

export default function AppShell() {
  const { user } = useAuth();
  return (
    <div className="shell">
      <Frame className="shell__frame">
        <LeftRail />
        <div>
          <header className="topbar">
            <nav className="tabs" aria-label="Main">
              {NAV.filter((n) => !n.managersOnly || user?.role !== "EMPLOYEE").map((n) => (
                <NavLink key={n.to} to={n.to} end={n.end} className="tab">{n.label}</NavLink>
              ))}
            </nav>
            <div className="topbar__user">
              <span>{user?.employee?.full_name || user?.email}</span>
            </div>
          </header>
          <main><Outlet /></main>
        </div>
      </Frame>
    </div>
  );
}
