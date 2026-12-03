import { Navigate } from "react-router-dom";
import { useState } from "react";
import { useAuth } from "../context/AuthContext";
import Tabs from "../components/ui/Tabs";
import DirectoryPanel from "../components/management/DirectoryPanel";
import AccountsPanel from "../components/management/AccountsPanel";
import OperationsPanel from "../components/management/OperationsPanel";
import IntegrationsPanel from "../components/management/IntegrationsPanel";

export default function Management() {
  const { user } = useAuth();
  const canManage = ["MANAGER", "ADMIN", "SUPER_ADMIN"].includes(user?.role);
  const isAdmin = ["ADMIN", "SUPER_ADMIN"].includes(user?.role);
  const [tab, setTab] = useState("directory");
  if (!canManage) return <Navigate to="/" replace />;

  const tabs = [
    { value: "directory", label: "Directory" },
    ...(isAdmin ? [
      { value: "accounts", label: "Accounts" },
      { value: "operations", label: "Operations" },
      { value: "integrations", label: "Integrations" },
    ] : []),
  ];

  return <div className="page management-page">
    <header className="page-head"><span className="label">Workspace controls</span><h1 className="display title">Manage.</h1><p className="muted">People, access, operational records and connected services.</p></header>
    <Tabs value={tab} onChange={setTab} tabs={tabs}/>
    {tab === "directory" && <DirectoryPanel isAdmin={isAdmin}/>}
    {tab === "accounts" && isAdmin && <AccountsPanel/>}
    {tab === "operations" && isAdmin && <OperationsPanel/>}
    {tab === "integrations" && isAdmin && <IntegrationsPanel/>}
  </div>;
}
