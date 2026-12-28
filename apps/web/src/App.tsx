import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./features/auth/AuthContext";
import { AppLayout } from "./layouts/AppLayout";
import { LoginPage } from "./pages/LoginPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { RepositoriesPage } from "./features/repositories/RepositoriesPage";
import { SnapshotExplorerPage } from "./features/snapshots/SnapshotExplorerPage";
import { SearchPage } from "./features/search/SearchPage";
import { JobsPage } from "./features/jobs/JobsPage";
import { ModelsPage } from "./features/models/ModelsPage";
import { BenchmarkLabPage } from "./features/evaluation/BenchmarkLabPage";

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return (
      <div className="login-shell">
        <div className="muted">Checking session…</div>
      </div>
    );
  }
  if (!user) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }
  return <>{children}</>;
}

export default function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/"
          element={
            <ProtectedRoute>
              <AppLayout />
            </ProtectedRoute>
          }
        >
          <Route index element={<DashboardPage />} />
          <Route path="repositories" element={<RepositoriesPage />} />
          <Route path="repositories/:repoId/snapshots" element={<SnapshotExplorerPage />} />
          <Route path="search" element={<SearchPage />} />
          <Route path="jobs" element={<JobsPage />} />
          <Route path="models" element={<ModelsPage />} />
          <Route path="benchmarks" element={<BenchmarkLabPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AuthProvider>
  );
}
