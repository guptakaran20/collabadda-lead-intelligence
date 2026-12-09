"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { CalendarDays, Plus, Search, X } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { CAMPAIGN_STATUSES, NICHES, OBJECTIVES, STAGES, STAGE_COLOR, STAGE_LABEL, STATUS_TONE, TIERS, cnum, inr } from "@/lib/creators";
import { Card, Empty, Pill } from "@/components/ui";
import { ProspectAsync } from "@/components/prospect";
import { Dialog, Field } from "@/components/creators/Dialog";

const fmtDate = (s?: string | null) => (s ? new Date(s + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : null);

function NewCampaign({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const [name, setName] = useState("");
  const [brandQ, setBrandQ] = useState("");
  const [brand, setBrand] = useState<J | null>(null);
  const [objective, setObjective] = useState<string>("awareness");
  const [platforms, setPlatforms] = useState<string[]>(["instagram"]);
  const [budget, setBudget] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [niches, setNiches] = useState<string[]>([]);
  const [tiers, setTiers] = useState<string[]>([]);
  const [brief, setBrief] = useState("");
  const [deliv, setDeliv] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [hits, setHits] = useState<J[]>([]);
  useEffect(() => {
    if (brandQ.trim().length < 2) { setHits([]); return; }
    let dead = false;
    const t = setTimeout(() => {
      fetch(`/api/campaigns/brands?q=${encodeURIComponent(brandQ.trim())}`).then((r) => r.json()).then((d) => !dead && setHits(d.brands ?? [])).catch(() => {});
    }, 250);
    return () => { dead = true; clearTimeout(t); };
  }, [brandQ]);
  const tog = (arr: string[], set: (v: string[]) => void, v: string) => set(arr.includes(v) ? arr.filter((x) => x !== v) : [...arr, v]);
  const chip = (on: boolean) => `h-7 rounded-full px-2.5 text-[11.5px] capitalize ${on ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--accent)]" : "text-mute shadow-[inset_0_0_0_1px_var(--line)] hover:text-fg"}`;

  async function create() {
    setBusy(true); setErr("");
    try {
      const c = await send("/api/campaigns", "POST", {
        name, lead_id: brand?.id ?? null, objective, platforms: platforms.join(","), budget: budget ? Number(budget) : null,
        start_date: start || null, end_date: end || null, target_niches: niches.join(","), target_tiers: tiers.join(","),
        brief: brief || null, deliverables_template: deliv || null,
      });
      onCreated(c.id);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  return (
    <Dialog title="New campaign" sub="Brand, goal, budget and who you want" onClose={onClose}>
      <div className="space-y-4">
        <Field label="Campaign name"><input className="field !max-w-none" value={name} maxLength={140} onChange={(e) => setName(e.target.value)} placeholder="e.g. mCaffeine summer launch" /></Field>
        <div className="space-y-1.5">
          <span className="eyebrow">Brand (from your leads)</span>
          {brand ? (
            <div className="inset flex items-center justify-between !rounded-[12px] px-3 py-2 text-[13px]">
              <span><span className="font-medium">{brand.name || brand.domain}</span> <span className="num text-mute">{brand.domain}</span></span>
              <button className="icon-btn sm" onClick={() => setBrand(null)} aria-label="Clear brand"><X size={12} /></button>
            </div>
          ) : (
            <div className="relative">
              <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-mute" />
              <input className="field w-full !max-w-none !pl-9" placeholder="Search brands by name or domain" value={brandQ} onChange={(e) => setBrandQ(e.target.value)} />
              {hits.length > 0 && (
                <ul className="absolute z-10 mt-1 max-h-48 w-full overflow-y-auto rounded-[12px] border border-hair-2 bg-surface-2 p-1 shadow-lg scroll-thin">
                  {hits.map((h) => (
                    <li key={h.id}><button className="flex w-full items-center justify-between rounded-[8px] px-3 py-2 text-left text-[13px] hover:bg-surface" onClick={() => { setBrand(h); setHits([]); setBrandQ(""); }}>
                      <span>{h.name || h.domain}</span><span className="num text-[11px] text-mute">{h.domain}</span></button></li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Objective"><select className="field !max-w-none" value={objective} onChange={(e) => setObjective(e.target.value)}>{OBJECTIVES.map((o) => <option key={o} value={o}>{o}</option>)}</select></Field>
          <Field label="Budget ₹"><input className="field !max-w-none" inputMode="numeric" value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="500000" /></Field>
          <Field label="Start"><input type="date" className="field !max-w-none" value={start} onChange={(e) => setStart(e.target.value)} /></Field>
          <Field label="End"><input type="date" className="field !max-w-none" value={end} onChange={(e) => setEnd(e.target.value)} /></Field>
        </div>
        <div className="space-y-1.5"><span className="eyebrow">Platforms</span>
          <div className="flex gap-1.5">{["instagram", "youtube"].map((p) => <button key={p} className={chip(platforms.includes(p))} onClick={() => tog(platforms, setPlatforms, p)}>{p}</button>)}</div></div>
        <div className="space-y-1.5"><span className="eyebrow">Target niches</span>
          <div className="flex flex-wrap gap-1.5">{NICHES.map((n) => <button key={n} className={chip(niches.includes(n))} onClick={() => tog(niches, setNiches, n)}>{n}</button>)}</div></div>
        <div className="space-y-1.5"><span className="eyebrow">Target tiers</span>
          <div className="flex flex-wrap gap-1.5">{TIERS.map((n) => <button key={n} className={chip(tiers.includes(n))} onClick={() => tog(tiers, setTiers, n)}>{n}</button>)}</div></div>
        <Field label="Deliverables per creator"><input className="field !max-w-none" value={deliv} onChange={(e) => setDeliv(e.target.value)} placeholder="1 reel + 2 stories" /></Field>
        <Field label="Brief / idea"><textarea className="field !max-w-none h-24 py-2" value={brief} onChange={(e) => setBrief(e.target.value)} placeholder="What should creators make, key messages, dos and don'ts" /></Field>
        {err && <p className="text-xs text-bad">{err}</p>}
        <div className="flex justify-end gap-2">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-gold" disabled={busy || !name.trim()} onClick={create}>Create campaign</button>
        </div>
      </div>
    </Dialog>
  );
}

export default function CampaignsPage() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const res = useApi<J>(`/api/campaigns?status=${status}&q=${encodeURIComponent(q)}`);
  return (
    <div className="space-y-4">
      {open && <NewCampaign onClose={() => setOpen(false)} onCreated={(id) => { window.location.href = `/campaigns/${id}`; }} />}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-mute" />
          <input className="field w-full !max-w-none !pl-9" placeholder="Search campaigns" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="flex flex-wrap gap-1.5">
          {["", ...CAMPAIGN_STATUSES].map((s) => (
            <button key={s} onClick={() => setStatus(s)}
              className={`h-8 rounded-full px-3.5 text-[12.5px] capitalize ${status === s ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>{s || "All"}</button>
          ))}
        </div>
        <button className="btn btn-gold" onClick={() => setOpen(true)}><Plus size={13} /> New campaign</button>
      </div>
      <ProspectAsync state={res} skeleton={<div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{[0, 1, 2].map((i) => <div key={i} className="card h-56 animate-pulse" />)}</div>}>
        {(d: J) => d.campaigns.length === 0 ? (
          <Empty title="No campaigns yet" body="Create a campaign for a brand, then shortlist creators from the Creators page." />
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {d.campaigns.map((c: J) => {
              const pct = c.budget ? Math.min(100, Math.round((100 * c.spend) / c.budget)) : 0;
              const over = c.budget && c.spend > c.budget;
              return (
                <Link key={c.id} href={`/campaigns/${c.id}`} className="block">
                  <Card title={c.name} sub={c.brand ? c.brand.name || c.brand.domain : "No brand linked"} menu={false}
                    right={<Pill tone={STATUS_TONE[c.status] ?? "mute"} dot>{c.status}</Pill>}>
                    <div className="space-y-4">
                      <div>
                        <div className="mb-1.5 flex items-baseline justify-between text-[12px]">
                          <span className="num text-[15px]">{inr(c.spend)}</span>
                          <span className="num text-mute">of {c.budget ? inr(c.budget) : "no budget set"}</span>
                        </div>
                        <div className="h-[6px] overflow-hidden rounded-full bg-track">
                          <div className="h-full rounded-full" style={{ width: `${pct}%`, background: over ? "var(--bad)" : "linear-gradient(90deg, var(--bar-bot), var(--bar-top))" }} />
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12px] text-mute">
                        <span className="inline-flex items-center gap-1.5 capitalize"><span className="text-fg">{c.objective}</span></span>
                        {(c.start_date || c.end_date) && <span className="num inline-flex items-center gap-1.5"><CalendarDays size={12} />{fmtDate(c.start_date) || "?"} - {fmtDate(c.end_date) || "?"}</span>}
                        <span className="num">{cnum(c.creator_count)} creators</span>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {STAGES.filter((s) => c.stage_counts?.[s] > 0).map((s) => (
                          <span key={s} className="num inline-flex items-center gap-1.5 rounded-full px-2 py-[3px] text-[10.5px] text-mute shadow-[inset_0_0_0_1px_var(--line)]">
                            <span className="h-1.5 w-1.5 rounded-full" style={{ background: STAGE_COLOR[s] }} />{STAGE_LABEL[s]} {c.stage_counts[s]}
                          </span>
                        ))}
                        {!c.creator_count && <span className="text-[12px] text-dim">No creators yet</span>}
                      </div>
                    </div>
                  </Card>
                </Link>
              );
            })}
          </div>
        )}
      </ProspectAsync>
    </div>
  );
}
