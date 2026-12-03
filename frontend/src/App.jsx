import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./context/AuthContext";
import AppShell from "./components/layout/AppShell";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import { Meetings, NewMeeting, MeetingDetail } from "./pages/Meetings";
import Tasks from "./pages/Tasks";
import TaskDetail from "./pages/TaskDetail";
import Management from "./pages/Management";
import Notifications from "./pages/Notifications";
import Settings from "./pages/Settings";
// Added for backend Stages 7 and 8
import Room from "./pages/Room";
import GuestJoin from "./pages/GuestJoin";
import Acknowledge from "./pages/Acknowledge";
import Register from "./pages/Register";
import VerifyEmail from "./pages/VerifyEmail";
import ForgotPassword from "./pages/ForgotPassword";
import OAuthCallback from "./pages/OAuthCallback";
import Attention from "./pages/Attention";
import Analytics from "./pages/Analytics";
import SearchAsk from "./pages/SearchAsk";

// Only signed-in people may see these pages; everyone else is sent to the login screen.
function Protected({ children }) {
  const { user, booting } = useAuth();
  const location = useLocation();
  if (booting) return <div className="loading-screen">Loading MeetFlow…</div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

export default function App() {
  return (
    <Routes>
      {/* Public pages: no account needed */}
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/verify-email" element={<VerifyEmail />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ForgotPassword />} />
      <Route path="/auth/callback" element={<OAuthCallback />} />
      <Route path="/join" element={<GuestJoin />} />
      <Route path="/acknowledge" element={<Acknowledge />} />

      {/* Signed-in pages */}
      <Route element={<Protected><AppShell /></Protected>}>
        <Route index element={<Dashboard />} />
        <Route path="meetings" element={<Meetings />} />
        <Route path="meetings/new" element={<NewMeeting />} />
        <Route path="meetings/:id" element={<MeetingDetail />} />
        <Route path="meetings/:id/room" element={<Room />} />
        <Route path="tasks" element={<Tasks />} />
        <Route path="tasks/:id" element={<TaskDetail />} />
        <Route path="manage" element={<Management />} />
        <Route path="search" element={<SearchAsk />} />
        <Route path="attention" element={<Attention />} />
        <Route path="analytics" element={<Analytics />} />
        <Route path="notifications" element={<Notifications />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Dashboard />} />
      </Route>
    </Routes>
  );
}
