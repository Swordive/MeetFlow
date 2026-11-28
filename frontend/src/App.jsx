import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./context/AuthContext";
import AppShell from "./components/layout/AppShell";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import { Meetings, NewMeeting, MeetingDetail } from "./pages/Meetings";
import Tasks from "./pages/Tasks";
import Notifications from "./pages/Notifications";
import Settings from "./pages/Settings";
function Protected({children}){const {user,booting}=useAuth();const location=useLocation();if(booting)return <div className="loading-screen">Loading Homingo…</div>;if(!user)return <Navigate to="/login" replace state={{from:location.pathname}}/>;return children;}
export default function App(){return <Routes><Route path="/login" element={<Login/>}/><Route element={<Protected><AppShell/></Protected>}><Route index element={<Dashboard/>}/><Route path="meetings" element={<Meetings/>}/><Route path="meetings/new" element={<NewMeeting/>}/><Route path="meetings/:id" element={<MeetingDetail/>}/><Route path="tasks" element={<Tasks/>}/><Route path="notifications" element={<Notifications/>}/><Route path="settings" element={<Settings/>}/><Route path="*" element={<Dashboard/>}/></Route></Routes>;}
