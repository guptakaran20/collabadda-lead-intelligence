"use client";
import { useEffect, useRef, useState } from "react";
import { CalendarClock, Flame, Maximize2, Search, X } from "lucide-react";
import Link from "next/link";
import { send, useApi, useMe, type J } from "@/lib/api";
import { Avatar } from "@/components/crm";
import { Card, Empty, Pill, Stat } from "@/components/ui";
import { LeadDetailView } from "@/components/LeadDetail";
import { dueDay, inr, STAGE_TONE } from "@/lib/crm";

const TONE_VAR: Record<string, string> = {
  mute: "var(--mute)", sky: "var(--s6)", violet: "var(--accent-2)", pink: "var(--s2)", gold: "var(--warn)", ok: "var(--ok)", bad: "var(--bad)",
};

function LeadCard({ lead, onOpen, onDragStart, dragging }: { lead: J; onOpen: () => void; onDragStart: (e: React.DragEvent) => void; dragging: boolean }) {
  return (
    <div draggable onDragStart={onDragStart} onClick={onOpen} role="button" tabIndex={0}
      onKeyDown={(e) => { if (e.key === "Enter") onOpen(); }}
      className={`inset cursor-grab select-none px-3 py-2.5 transition-[transform,opacity,border-color] duration-200 hover:-translate-y-px hover:border-hair-2 active:cursor-grabbing ${dragging ? "opacity-40" : ""}`}>
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13px] font-medium" title={lead.name || lead.domain}>{lead.name || lead.domain}</div>
          <div className="num truncate text-[10.5px] text-mute">{lead.domain}</div>
        </div>
        <Avatar name={lead.owner_name} size={22} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <span className="num rounded-full bg-surface-2 px-2 py-[3px] text-[10.5px] leading-none" title="Lead score">{lead.score ?? 0}</span>
        {lead.hot_lead && <Pill tone="gold"><Flame size={10} /> hot</Pill>}
        {lead.deal_value != null && <span className="num ml-auto text-[11.5px] text-fg">{inr(lead.deal_value)}</span>}
      </div>
      {lead.next_action_at && (
        <div className={`num mt-2 flex items-center gap-1 text-[10.5px] ${lead.overdue ? "text-bad" : "text-mute"}`} title={lead.next_action || "Next action"}>
          <CalendarClock size={11} /> {dueDay(lead.next_action_at)}{lead.overdue && " · overdue"}
          {lead.next_action && <span className="ml-1 truncate normal-case text-dim">{lead.next_action}</span>}
        </div>
      )}
    </div>
  );
}

export default function CrmPage() {
  const me = useMe();
  const meta = useApi<J>("/api/crm/meta");
  const [owner, setOwner] = useState("");
  const [q, setQ] = useState("");
  const [dq, setDq] = useState("");
  const [per, setPer] = useState(25);
  const [open, setOpen] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const [board, setBoard] = useState<J[] | null>(null);
  const [drag, setDrag] = useState<{ id: number; from: string } | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const qs = (extra: Record<string, string>) => new URLSearchParams(Object.entries({ owner, q: dq, ...extra }).filter(([, v]) => v)).toString();
  const api = useApi<J>(`/api/crm/board?${qs({ per_column: String(per) })}`);
  const sum = useApi<J>(`/api/crm/summary?${qs({})}`);
  const t = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => { clearTimeout(t.current); t.current = setTimeout(() => setDq(q.trim()), 300); return () => clearTimeout(t.current); }, [q]);
  useEffect(() => { if (api.data) setBoard(api.data.stages); }, [api.data]);
  const reload = () => { api.reload?.(); sum.reload?.(); };

  async function drop(stage: string) {
    const d = drag; setDrag(null); setOver(null);
    if (!d || d.from === stage || !board) return;
    const card = board.flatMap((c) => c.leads).find((l: J) => l.id === d.id);
    if (!card) return;
    setErr("");
    const val = card.deal_value || 0;
    setBoard(board.map((c) => c.stage === d.from ? { ...c, count: c.count - 1, deal_value: c.deal_value - val, leads: c.leads.filter((l: J) => l.id !== d.id) }
      : c.stage === stage ? { ...c, count: c.count + 1, deal_value: c.deal_value + val, leads: [card, ...c.leads] } : c));
    try { await send(`/api/crm/leads/${d.id}`, "PATCH", { crm_stage: stage }); } catch (e) { setErr((e as Error).message); }
    reload();
  }

  const s = sum.data;
  const owners: J[] = meta.data?.owners || [];
  const user = me.data?.user;

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {([
          ["Pipeline value", s ? inr(s.pipeline_value) : "-", "Open deals, INR"],
          ["Open deals", s ? String(s.open_deals) : "-", "Contacted to negotiation"],
          ["Won this month", s ? inr(s.won_this_month.value) : "-", s ? `${s.won_this_month.count} deals` : ""],
          ["Overdue follow-ups", s ? String(s.overdue_next_actions) : "-", "Next action date passed"],
        ] as const).map(([label, value, sub], i) => (
          <Card key={label} title={label} sub={sub} menu={false} pad="p-[18px]">
            <div className="big-num text-[34px]" style={i === 3 && s?.overdue_next_actions ? { color: "var(--bad)" } : undefined}>{value}</div>
          </Card>
        ))}
      </div>

      <Card title="Brand deals" sub="Drag a card to move it between stages" menu={false} pad="p-[18px]"
        right={s?.per_owner?.length ? <div className="hidden gap-4 lg:flex">{s.per_owner.slice(0, 4).map((o: J) => <Stat key={o.owner_id} label={o.name} value={`${o.open_deals} open`} />)}</div> : undefined}>
        <div className="flex flex-wrap items-center gap-2.5">
          <select className="field" value={owner} onChange={(e) => setOwner(e.target.value)} aria-label="Owner">
            <option value="">All owners</option>
            {user && <option value="me">Mine</option>}
            <option value="unassigned">Unassigned</option>
            {owners.map((o) => <option key={o.id} value={String(o.id)}>{o.name}</option>)}
          </select>
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-mute" />
            <input className="field w-64 !pl-8" placeholder="Search brand or domain" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
          </div>
          {(owner || q) && <button className="btn !h-8" onClick={() => { setOwner(""); setQ(""); }}><X size={13} /> Clear</button>}
          {err && <span className="text-xs text-bad">{err}</span>}
        </div>
      </Card>

      {api.error && !board ? <Empty title="Could not load the board" body={api.error} /> : !board ? (
        <div className="flex gap-3 overflow-hidden">{Array.from({ length: 5 }).map((_, i) => <div key={i} className="card h-80 w-[272px] shrink-0 animate-pulse" />)}</div>
      ) : (
        <div className="scroll-thin -mx-1 flex gap-3 overflow-x-auto px-1 pb-3">
          {board.map((col) => {
            const tone = TONE_VAR[STAGE_TONE[col.stage] ?? "mute"];
            const hot = over === col.stage && drag?.from !== col.stage;
            return (
              <section key={col.stage} aria-label={col.label}
                onDragOver={(e) => { if (drag) { e.preventDefault(); setOver(col.stage); } }}
                onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver((o) => (o === col.stage ? null : o)); }}
                onDrop={(e) => { e.preventDefault(); drop(col.stage); }}
                className="card flex max-h-[calc(100vh-260px)] min-h-[220px] w-[272px] shrink-0 flex-col !rounded-[18px] p-3 transition-[border-color,background-color,box-shadow] duration-200"
                style={hot ? { borderColor: tone, boxShadow: `0 0 0 1px ${tone}, 0 10px 30px -12px ${tone}` } : undefined}>
                <header className="mb-2.5 flex items-center gap-2 px-1">
                  <span className="h-2 w-2 rounded-full" style={{ background: tone }} />
                  <h3 className="text-[13px] font-medium">{col.label}</h3>
                  <span className="num rounded-full bg-surface-2 px-1.5 py-0.5 text-[10px] text-mute">{col.count}</span>
                  {col.deal_value > 0 && <span className="num ml-auto text-[11px] text-mute">{inr(col.deal_value)}</span>}
                </header>
                <div className="scroll-thin flex-1 space-y-2 overflow-y-auto pr-0.5">
                  {col.leads.map((l: J) => (
                    <LeadCard key={l.id} lead={l} dragging={drag?.id === l.id} onOpen={() => setOpen(l.id)}
                      onDragStart={(e) => { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(l.id)); setDrag({ id: l.id, from: col.stage }); }} />
                  ))}
                  {!col.leads.length && <div className="num rounded-[14px] border border-dashed border-hair-2 px-3 py-6 text-center text-[11px] text-dim">Drop a deal here</div>}
                  {col.count > col.leads.length && (
                    <button className="btn !h-8 w-full !text-[12px]" onClick={() => setPer((p) => p + 25)}>Show more ({col.count - col.leads.length} left)</button>
                  )}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {open != null && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/60 backdrop-blur-[2px]" onClick={() => { setOpen(null); reload(); }}>
          <aside className="scroll-thin m-2 h-[calc(100%-16px)] w-full max-w-[760px] overflow-y-auto rounded-[24px] border border-hair-2 bg-frame p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <Link href={`/leads/${open}`} className="btn !h-8"><Maximize2 size={13} /> Open full page</Link>
              <button className="icon-btn" onClick={() => { setOpen(null); reload(); }} aria-label="Close"><X size={14} /></button>
            </div>
            <LeadDetailView id={open} />
          </aside>
        </div>
      )}
    </div>
  );
}
