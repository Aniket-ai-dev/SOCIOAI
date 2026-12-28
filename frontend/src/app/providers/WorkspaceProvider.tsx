import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { socioApi } from "../../services/api";
import type { WorkspaceSummary } from "../../types/domain";
import { useAuth } from "./AuthProvider";

interface WorkspaceContextValue {
  loading: boolean;
  workspaces: WorkspaceSummary[];
  activeWorkspace: WorkspaceSummary | null;
  selectWorkspace: (id: string) => void;
  createWorkspace: (name: string) => Promise<WorkspaceSummary>;
  refreshWorkspaces: () => Promise<void>;
}

const LAST_WS_KEY = "socioai_active_ws_id";
const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [loading, setLoading] = useState(false);
  const [loadedForUserId, setLoadedForUserId] = useState<string | null>(null);
  const hasLoadedRef = useRef(false);
  const [workspaces, setWorkspaces] = useState<WorkspaceSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(() =>
    sessionStorage.getItem(LAST_WS_KEY),
  );

  const refreshWorkspaces = useCallback(async () => {
    if (!user) {
      setWorkspaces([]);
      setLoadedForUserId(null);
      hasLoadedRef.current = false;
      return;
    }
    // Only trigger full-screen loading on initial fetch — never unmount WorldPage on refresh!
    if (!hasLoadedRef.current) setLoading(true);
    try {
      const list = await socioApi.workspaces();
      setWorkspaces(list);
      setActiveId((prev) => {
        if (prev && list.some((w) => w.workspace_id === prev)) return prev;
        const first = list[0]?.workspace_id ?? null;
        if (first) sessionStorage.setItem(LAST_WS_KEY, first);
        return first;
      });
    } finally {
      hasLoadedRef.current = true;
      setLoadedForUserId(user.user_id);
      setLoading(false);
    }
  }, [user]);

  useEffect(() => {
    void refreshWorkspaces();
  }, [refreshWorkspaces]);

  const selectWorkspace = useCallback((id: string) => {
    setActiveId(id);
    sessionStorage.setItem(LAST_WS_KEY, id);
  }, []);

  const createWorkspace = useCallback(async (name: string) => {
    const ws = await socioApi.createWorkspace({ name });
    setWorkspaces((prev) => [ws, ...prev]);
    setActiveId(ws.workspace_id);
    sessionStorage.setItem(LAST_WS_KEY, ws.workspace_id);
    return ws;
  }, []);

  const activeWorkspace =
    workspaces.find((w) => w.workspace_id === activeId) ?? workspaces[0] ?? null;
  const needsInitialLoad = Boolean(user) && loadedForUserId !== user?.user_id;

  return (
    <WorkspaceContext.Provider
      value={{
        loading: loading || needsInitialLoad,
        workspaces,
        activeWorkspace,
        selectWorkspace,
        createWorkspace,
        refreshWorkspaces,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}
