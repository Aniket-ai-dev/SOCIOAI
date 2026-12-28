import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { EventStreamClient } from "../../services/eventClient";
import type { NormalizedEvent } from "../../types/domain";
import { useWorkspace } from "./WorkspaceProvider";

interface EventContextValue {
  connected: boolean;
  transportMode: "sse" | "poll";
  latestEvent: NormalizedEvent | null;
  recentEvents: NormalizedEvent[];
}

const EventContext = createContext<EventContextValue | null>(null);

export function EventProvider({
  preferPolling = false,
  children,
}: {
  preferPolling?: boolean;
  children: ReactNode;
}) {
  const { activeWorkspace } = useWorkspace();
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [transportMode, setTransportMode] = useState<"sse" | "poll">(
    preferPolling ? "poll" : "sse",
  );
  const [latestEvent, setLatestEvent] = useState<NormalizedEvent | null>(null);
  const [recentEvents, setRecentEvents] = useState<NormalizedEvent[]>([]);
  const invalidateTimer = useRef<number | null>(null);

  useEffect(() => {
    const scheduleInvalidate = () => {
      if (invalidateTimer.current !== null) return;
      invalidateTimer.current = window.setTimeout(() => {
        invalidateTimer.current = null;
        void qc.invalidateQueries({ queryKey: ["worldState"] });
        void qc.invalidateQueries({ queryKey: ["missions"] });
      }, 450);
    };

    const client = new EventStreamClient({
      workspaceId: activeWorkspace?.workspace_id ?? null,
      preferPolling,
      onEvent: (evt) => {
        setLatestEvent(evt);
        setRecentEvents((prev) => [evt, ...prev].slice(0, 40));
        scheduleInvalidate();
      },
      onStatusChange: (ok, mode) => {
        setConnected(ok);
        setTransportMode(mode);
      },
      onReconnect: scheduleInvalidate,
    });
    client.start();
    return () => {
      client.stop();
      if (invalidateTimer.current !== null) {
        window.clearTimeout(invalidateTimer.current);
        invalidateTimer.current = null;
      }
    };
  }, [activeWorkspace?.workspace_id, preferPolling, qc]);

  return (
    <EventContext.Provider value={{ connected, transportMode, latestEvent, recentEvents }}>
      {children}
    </EventContext.Provider>
  );
}

export function useEvents(): EventContextValue {
  const ctx = useContext(EventContext);
  if (!ctx) throw new Error("useEvents must be used inside EventProvider");
  return ctx;
}
