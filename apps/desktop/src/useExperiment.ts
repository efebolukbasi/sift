import { useEffect, useState, useRef } from "react";
import {
  api,
  message,
  native,
  profiles,
  session,
  type Profile,
} from "./native";
import type { Draft } from "./data";

import type { ModelSelection, Research } from "./researchTypes";
export type CellOutput = {
  output_type: string;
  text?: string;
  ename?: string;
  evalue?: string;
  data?: Record<string, unknown>;
};
export type LiveCell = {
  id: string;
  cell_type: string;
  source: string;
  execution_count: number | null;
  outputs?: CellOutput[];
  metadata: { sift?: { status?: string; run?: string; code_hash?: string } };
};
export type Entry = {
  seq: number;
  run: string | null;
  kind: string;
  title: string;
  detail: string;
  cell: string | null;
  at: string;
};
export type Snapshot = Draft & {
  state: string;
  kernel: string;
  run: string | null;
  active_cell: string | null;
  cells: LiveCell[];
  events: Entry[];
  research?: Research | null;
  model_selection?: ModelSelection | null;
};
export function useExperiment(draft: Draft | undefined, engine: string) {
  const reveal = useRef<((index: number, focus: () => boolean) => void) | null>(
    null,
  );
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null),
    [error, setError] = useState(""),
    [connected, setConnected] = useState(false);
  const [items, setItems] = useState<Profile[]>([]),
    [profile, setProfile] = useState(""),
    [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    setSnapshot(null);
    setError("");
    setSelected(null);
    setConnected(false);
    if (!draft || !native || engine !== "ready") return;
    const project = draft;
    let closed = false,
      sock: WebSocket | undefined,
      retry: number | undefined;
    void profiles()
      .then((ps) => {
        if (!closed) {
          setItems(ps);
          setProfile(
            (old) => ps.find((p) => p.id === old)?.id ?? ps[0]?.id ?? "",
          );
        }
      })
      .catch((e) => {
        if (!closed) setError(message(e));
      });
    async function connect() {
      try {
        const initial = await api<Snapshot>("/projects", project);
        if (closed) return;
        setSnapshot(initial);
        const host = await session();
        if (closed) return;
        sock = new WebSocket(
          host.url.replace(/^http/, "ws") + "/projects/" + project.id + "/live",
        );
        sock.onopen = () => sock?.send(JSON.stringify({ token: host.token }));
        sock.onmessage = (e) => {
          if (!closed) {
            setSnapshot(JSON.parse(e.data));
            setConnected(true);
            setError("");
          }
        };
        sock.onclose = () => {
          if (!closed) {
            setConnected(false);
            retry = window.setTimeout(connect, 1200);
          }
        };
      } catch (e) {
        if (!closed) {
          setError(message(e));
          retry = window.setTimeout(connect, 1800);
        }
      }
    }
    void connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      sock?.close();
    };
  }, [draft, engine]);
  return {
    reveal,
    snapshot,
    connected,
    error,
    items,
    profile,
    setProfile,
    selected,
    setSelected,
  };
}
export type Experiment = ReturnType<typeof useExperiment>;
