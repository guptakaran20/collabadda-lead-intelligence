"use client";
import { useEffect, useState, type ReactNode } from "react";
import { RotateCcw, X } from "lucide-react";
import { send, useApi, type ApiState, type J } from "@/lib/api";
import { Async, Card, Empty, Pill, type Tone } from "./ui";

/** LinkedIn "in" glyph (lucide v1 ships no brand icons). */
export function LiIcon({ size = 14 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden>
      <path d="M20.45 20.45h-3.56v-5.57c0-1.33-.03-3.04-1.85-3.04-1.85 0-2.14 1.45-2.14 2.94v5.67H9.35V9h3.41v1.56h.05c.48-.9 1.64-1.85 3.37-1.85 3.6 0 4.27 2.37 4.27 5.45v6.29zM5.34 7.43a2.07 2.07 0 1 1 0-4.13 2.07 2.07 0 0 1 0 4.13zM7.12 20.45H3.56V9h3.56v11.45zM22.22 0H1.77C.79 0 0 .77 0 1.73v20.54C0 23.23.79 24 1.77 24h20.45c.98 0 1.78-.77 1.78-1.73V1.73C24 .77 23.2 0 22.22 0z" />
    </svg>
  );
}

const SEN_TONE: Record<string, Tone> = { founder: "violet", c_level: "pink", vp: "sky", head: "sky", manager: "mute" };
export const SEN_LABEL: Record<string, string> = { founder: "Founder", c_level: "C-level", vp: "VP", head: "Head", manager: "Manager" };

export function SeniorityPill({ v }: { v?: string | null }) {
  if (!v) return <span className="text-dim">-</span>;
  return <Pill tone={SEN_TONE[v] ?? "mute"}>{SEN_LABEL[v] ?? v}</Pill>;
}

const BADGE: Record<string, { tone: Tone; label: string }> = {
  verified: { tone: "ok", label: "verified" }, found: { tone: "sky", label: "found" }, guess: { tone: "gold", label: "guess" },
};

/** Email status badge: found on the site / SMTP verified / pattern guess, with confidence %. */
export function EmailBadge({ group, confidence }: { group?: string; confidence?: number | null }) {
  const b = group ? BADGE[group] : undefined;
  if (!b) return null;
  return (
    <span className="inline-flex items-center gap-1.5">
      <Pill tone={b.tone} dot>{b.label}</Pill>
      {confidence ? <span className="num text-[10.5px] text-mute">{confidence}%</span> : null}
    </span>
  );
}

export const statusGroup = (s?: string | null) =>
  s === "verified" ? "verified" : s === "found" ? "found" : s === "pattern_guess" || s === "catch_all_guess" ? "guess" : "none";

export function DncPill() {
  return <span title="On your do-not-contact list: excluded from exports and the LinkedIn queue"><Pill tone="bad" dot>do not contact</Pill></span>;
}

export const SEN_ORDER = ["founder", "c_level", "vp", "head", "manager"];

/** Async wrapper: a 404 from the API means the running backend predates the prospecting endpoints. */
export function ProspectAsync<T>({ state, children, skeleton }: { state: ApiState<T>; children: (d: T) => ReactNode; skeleton?: ReactNode }) {
  if (state.error?.startsWith("404"))
    return (
      <Empty icon={<RotateCcw size={18} />} title="Restart the backend to enable this page"
        body="The running backend does not have the prospecting API yet. Restart it (python -m leadagent serve), then reload this page." />
    );
  return <Async state={state} skeleton={skeleton}>{children}</Async>;
}

export function Modal({ title, sub, onClose, children }: { title: string; sub?: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-[2px]" onClick={onClose}>
      <div className="w-full max-w-[440px]" onClick={(e) => e.stopPropagation()}>
        <Card title={title} sub={sub} menu={false} right={<button className="icon-btn sm" onClick={onClose} aria-label="Close"><X size={13} /></button>}>
          {children}
        </Card>
      </div>
    </div>
  );
}

/** Pick an existing list (of the right kind) or create a new one, then add ids to it. */
export function AddToListDialog({ ids, kind, onClose, onDone }: { ids: number[]; kind: "people" | "companies"; onClose: () => void; onDone: (msg: string) => void }) {
  const lists = useApi<J>(`/api/lists?kind=${kind}`);
  const [pick, setPick] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const existing: J[] = lists.data?.lists ?? [];
  const target = name.trim() ? "new" : pick || (existing[0] ? String(existing[0].id) : "");

  async function go() {
    setBusy(true); setErr("");
    try {
      let id = Number(target);
      let label = existing.find((l) => l.id === id)?.name;
      if (target === "new") {
        const l = await send("/api/lists", "POST", { name: name.trim(), kind });
        id = l.id; label = l.name;
      }
      const r = await send(`/api/lists/${id}/items`, "POST", { ids });
      onDone(`Added ${r.added} of ${ids.length} to "${label}"`);
    } catch (e) {
      setErr((e as Error).message); setBusy(false);
    }
  }
  return (
    <Modal title="Add to list" sub={`${ids.length} selected ${kind === "people" ? "people" : "companies"}`} onClose={onClose}>
      <div className="space-y-3">
        {existing.length > 0 && (
          <label className="flex flex-col gap-1">
            <span className="eyebrow">Existing list</span>
            <select className="field !max-w-none" value={name.trim() ? "" : target} disabled={!!name.trim()} onChange={(e) => setPick(e.target.value)}>
              {existing.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.count})</option>)}
            </select>
          </label>
        )}
        <label className="flex flex-col gap-1">
          <span className="eyebrow">{existing.length ? "Or create a new list" : "New list name"}</span>
          <input className="field" placeholder="e.g. Skincare founders" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
        </label>
        {err && <p className="text-xs text-bad">{err}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-gold" disabled={busy || !target || lists.loading} onClick={go}>Add</button>
        </div>
      </div>
    </Modal>
  );
}

/** Tiny hook for a Set of selected ids. */
export function useSelection() {
  const [sel, setSel] = useState<Set<number>>(new Set());
  const toggle = (id: number) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const setMany = (ids: number[], on: boolean) => setSel((s) => { const n = new Set(s); ids.forEach((i) => (on ? n.add(i) : n.delete(i))); return n; });
  return { sel, toggle, setMany, clear: () => setSel(new Set()) };
}
