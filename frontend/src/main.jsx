import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import Chat from "./chat/Chat.jsx";

const Dashboard = lazy(() => import("./dashboard/Dashboard.jsx"));
const onDashboard = location.pathname.replace(/\/$/, "") === "/dashboard";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    {onDashboard ? <Suspense fallback={<p className="hint">Loading the dashboard…</p>}><Dashboard /></Suspense> : <Chat />}
  </StrictMode>,
);
