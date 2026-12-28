import { z } from "zod";
import type { NormalizedEvent } from "../types/domain";
import { socioApi } from "./api";

export const NormalizedEventSchema = z.object({
  seq: z.number().optional(),
  event_id: z.string(),
  type: z.string(),
  timestamp: z.string(),
  workspace_id: z.string().nullable(),
  mission_id: z.string().nullable(),
  actor_id: z.string(),
  data: z.record(z.string(), z.unknown()),
});

export function parseNormalizedEvent(raw: unknown): NormalizedEvent | null {
  const res = NormalizedEventSchema.safeParse(raw);
  return res.success ? (res.data as NormalizedEvent) : null;
}

export class EventStreamClient {
  private seen = new Set<string>();
  private cursor = -1;
  private sse: EventSource | null = null;
  private pollTimer: number | null = null;
  private stopped = false;

  constructor(
    private readonly opts: {
      workspaceId?: string | null;
      preferPolling?: boolean;
      onEvent: (evt: NormalizedEvent) => void;
      onStatusChange: (connected: boolean, mode: "sse" | "poll") => void;
      onReconnect?: () => void;
    },
  ) {}

  start(): void {
    this.stopped = false;
    if (this.opts.preferPolling) {
      this.startPolling();
    } else {
      this.startSse();
    }
  }

  stop(): void {
    this.stopped = true;
    this.sse?.close();
    this.sse = null;
    if (this.pollTimer !== null) {
      window.clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  private accept(evt: NormalizedEvent): void {
    if (this.seen.has(evt.event_id)) return;
    this.seen.add(evt.event_id);
    if (this.seen.size > 500) {
      const first = this.seen.values().next().value;
      if (first) this.seen.delete(first);
    }
    if (typeof evt.seq === "number" && evt.seq > this.cursor) {
      this.cursor = evt.seq;
    }
    this.opts.onEvent(evt);
  }

  private startPolling(): void {
    if (this.stopped) return;
    const tick = async () => {
      if (this.stopped) return;
      try {
        const res = await socioApi.pollOutbox(this.cursor, this.opts.workspaceId);
        this.opts.onStatusChange(true, "poll");
        if (this.cursor < 0) {
          this.cursor = res.latest_seq;
          return;
        }
        this.cursor = Math.max(this.cursor, res.latest_seq);
        for (const evt of res.events) this.accept(evt);
      } catch {
        this.opts.onStatusChange(false, "poll");
      }
    };
    void tick();
    this.pollTimer = window.setInterval(() => void tick(), 2500);
  }

  private startSse(): void {
    const qs = this.opts.workspaceId
      ? `?workspace_id=${encodeURIComponent(this.opts.workspaceId)}`
      : "";
    const es = new EventSource(`/api/events/stream${qs}`, { withCredentials: true });
    this.sse = es;
    let errors = 0;

    es.onopen = () => {
      const wasReconnect = errors > 0;
      errors = 0;
      this.opts.onStatusChange(true, "sse");
      if (wasReconnect) this.opts.onReconnect?.();
    };
    es.onerror = () => {
      errors += 1;
      this.opts.onStatusChange(false, "sse");
      if (errors >= 2 && !this.stopped) {
        es.close();
        this.sse = null;
        this.startPolling();
      }
    };
    const handle = (rawEvent: Event) => {
      const msg = rawEvent as MessageEvent<string>;
      try {
        const parsed = parseNormalizedEvent(JSON.parse(msg.data));
        if (parsed) this.accept(parsed);
      } catch {
        // ignore keepalives
      }
    };
    es.onmessage = handle;
    for (const evtName of [
      "workspace.created",
      "mission.created",
      "mission.plan.ready",
      "mission.queued",
      "mission.stage.started",
      "mission.completed",
      "mission.failed",
      "mission.cancelled",
      "mission.cancel_requested",
      "mission.human_review_required",
      "mission.unable_to_verify",
      "verification.completed",
      "control.emergency_stop",
      "control.resumed",
      "discovery.decision",
      "reputation.updated",
      "security.rejected",
      "task.stage",
      "task.verified",
    ]) {
      es.addEventListener(evtName, handle);
    }
  }
}
