import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { TownCreationScreen } from "../auth/TownCreationScreen";
import { WelcomeScreen } from "../auth/WelcomeScreen";
import { AuthProvider, useAuth } from "./providers/AuthProvider";
import { EventProvider } from "./providers/EventProvider";
import { useWorkspace, WorkspaceProvider } from "./providers/WorkspaceProvider";
import { WorldPage } from "./WorldPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

function SocioAIRoutes() {
  const { loading, user } = useAuth();
  const { loading: wsLoading, activeWorkspace } = useWorkspace();
  const navigate = useNavigate();

  if (loading || (user && wsLoading)) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#e3f0f4] text-sm font-semibold text-[#1e3a8a]">
        <div className="flex items-center gap-2.5 rounded-2xl border border-[#dbeafe] bg-white px-5 py-3 shadow-sm">
          <span className="h-2.5 w-2.5 rounded-full bg-[#2563eb]" />
          Loading SocioAI...
        </div>
      </div>
    );
  }

  return (
    <Routes>
      <Route
        path="/"
        element={
          user ? (
            <Navigate to={activeWorkspace ? "/world" : "/onboarding"} replace />
          ) : (
            <WelcomeScreen />
          )
        }
      />
      <Route
        path="/login"
        element={user ? <Navigate to="/world" replace /> : <WelcomeScreen />}
      />
      <Route
        path="/onboarding"
        element={
          user ? (
            <TownCreationScreen onCreated={() => navigate("/world", { replace: true })} />
          ) : (
            <Navigate to="/" replace />
          )
        }
      />
      <Route
        path="/world"
        element={
          !user ? (
            <Navigate to="/" replace />
          ) : !activeWorkspace ? (
            <Navigate to="/onboarding" replace />
          ) : (
            <WorldPage />
          )
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function SocioAIApp() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <WorkspaceProvider>
            <EventProvider>
              <SocioAIRoutes />
            </EventProvider>
          </WorkspaceProvider>
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
