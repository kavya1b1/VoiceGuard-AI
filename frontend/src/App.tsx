import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { LoadingPanel } from "./components/StatusBadges";
import { AuthProvider, useAuth } from "./hooks/useAuth";
import { DashboardLayout } from "./layouts/DashboardLayout";
import { AnalyticsPage } from "./pages/AnalyticsPage";
import { AuditLogsPage } from "./pages/AuditLogsPage";
import { ConversationAuditsPage } from "./pages/ConversationAuditsPage";
import { ConversationDetailPage } from "./pages/ConversationDetailPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { PolicyManagementPage } from "./pages/PolicyManagementPage";
import { SystemHealthPage } from "./pages/SystemHealthPage";

function AppRoutes() {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 p-6">
        <div className="w-full max-w-sm">
          <LoadingPanel label="Restoring VoiceGuard session..." />
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <Routes>
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  }

  return (
    <Routes>
      <Route element={<DashboardLayout />}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/conversations" element={<ConversationAuditsPage />} />
        <Route path="/conversations/:id" element={<ConversationDetailPage />} />
        <Route path="/policies" element={<PolicyManagementPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        <Route path="/audit-logs" element={<AuditLogsPage />} />
        <Route path="/system-health" element={<SystemHealthPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AuthProvider>
  );
}
