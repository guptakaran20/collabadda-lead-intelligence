"use client";
import { use, useMemo, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Check, Copy, Download, FileText, Pencil, Plus, Sparkles, Wand2 } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { ColumnDef } from "@tanstack/react-table";
import { send, useApi, type J } from "@/lib/api";
import { n0 } from "@/lib/format";
import { CAMPAIGN_STATUSES, STATUS_TONE, cnum, erColor, inr, money } from "@/lib/creators";
import { Card, Kpi, Pill, ScoreBar } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { ProspectAsync } from "@/components/prospect";
import { Board } from "@/components/creators/Board";
import { Dialog, Field } from "@/components/creators/Dialog";
import { QueueDraft } from "@/components/MessageActions";

const TT = { contentStyle: { background: "var(--card-2)", border: "1px solid var(--line-2)", borderRadius: 12, fontSize: 12, color: "var(--fg)" }, cursor: { fill: "color-mix(in srgb, var(--fg) 5%, transparent)" } };
const AXIS = { stroke: "var(--mute)", fontSize: 11, tickLine: false, axisLine: false } as const;
type Msg = { ok: boolean; text: string } | null;

function SuggestPanel({ cid, onAdded }: { cid: number; onAdded: () => void }) {
  const [res, setRes] = useState<J | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [sel, setSel] = useState<Set<number>>(new Set());
  async function run(ai: boolean) {
    setBusy(true); setMsg(null);
    try { const r = await send(`/api/campaigns/${cid}/suggest`, "POST", { ai, limit: 15 }); setRes(r); setSel(new Set(r.suggestions.slice(0, 5).map((s: J) => s.creator_id))); if (r.note) setMsg({ ok: false, text: r.note }); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function add() {
    try { const r = await send(`/api/campaigns/${cid}/creators`, "POST", { ids: [...sel] }); setMsg({ ok: true, text: `Added ${r.added} to the shortlist` }); setRes((p: J) => ({ ...p, suggestions: p.suggestions.filter((s: J) => !sel.has(s.creator_id)) })); setSel(new Set()); onAdded(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  return (
    <Card title="Suggested creators" sub="Rule score on niche, tier, ER vs norm, fee vs budget, platform" menu={false}
      right={<div className="flex gap-1.5">
        <button className="btn !h-8" disabled={busy} onClick={() => run(false)}><Wand2 size={13} /> Suggest</button>
        <button className="btn btn-gold !h-8" disabled={busy} onClick={() => run(true)}><Sparkles size={13} /> Suggest with AI</button>
      </div>}>
      {msg && <p className={`mb-3 text-xs ${msg.ok ? "text-ok" : "text-mute"}`}>{msg.text}</p>}
      {!res ? <p className="text-[13px] text-mute">Ranks creators in your database that are not in this campaign yet. Set target niches and tiers on the campaign for sharper results.</p> : (
        <>
          <div className="scroll-thin overflow-x-auto">
            <table className="tbl w-full text-[13px]">
              <thead><tr><th /><th>Creator</th><th>Followers</th><th>ER</th><th>Reel fee</th><th>Fit</th><th>Why</th></tr></thead>
              <tbody>
                {res.suggestions.map((s: J) => (
                  <tr key={s.creator_id}>
                    <td><input type="checkbox" checked={sel.has(s.creator_id)} onChange={() => setSel((p) => { const n = new Set(p); if (n.has(s.creator_id)) n.delete(s.creator_id); else n.add(s.creator_id); return n; })} aria-label={`Select ${s.name}`} /></td>
                    <td><div className="font-medium">{s.name}</div><div className="text-[11px] text-mute">{s.handle ? (s.platform === "instagram" ? "@" : "") + s.handle : ""}</div></td>
                    <td className="num">{cnum(s.followers)} <span className="text-[10.5px] text-mute">{s.tier}</span></td>
                    <td className="num" style={{ color: erColor(s.engagement_rate, s.tier) }}>{s.engagement_rate == null ? "-" : `${s.engagement_rate}%`}</td>
                    <td className="num">{inr(s.rate_reel)}</td>
                    <td><ScoreBar score={s.score} /></td>
                    <td className="max-w-[300px] text-[11.5px] text-mute">{s.ai_reason || s.reasons.join(" · ") || "-"}{s.quality_flags.some((f: string) => f.includes("engagement") || f.includes("views")) && <span className="ml-1 text-[var(--warn)]">check quality</span>}</td>
                  </tr>
                ))}
                {!res.suggestions.length && <tr><td colSpan={7} className="text-mute">No more creators to suggest. Add creators on the Creators page.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="mt-3"><button className="btn btn-gold" disabled={!sel.size} onClick={add}><Plus size={13} /> Add {sel.size || ""} to shortlist</button></div>
        </>
      )}
    </Card>
  );
}

const OBJECTIVES = ["awareness", "engagement", "conversions", "ugc"];
/** Edit name, objective, budget, dates, targets, deliverables and brief (PATCH /api/campaigns/{id}). */
function EditCampaign({ c, onClose, onSaved }: { c: J; onClose: () => void; onSaved: () => void }) {
  const [f, setF] = useState<Record<string, string>>({
    name: c.name || "", objective: c.objective || "awareness", budget: c.budget ? String(c.budget) : "",
    start_date: c.start_date || "", end_date: c.end_date || "", platforms: c.platforms || "",
    target_niches: c.target_niches || "", target_tiers: c.target_tiers || "",
    deliverables_template: c.deliverables_template || "", brief: c.brief || "",
  });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v }));
  async function save() {
    setBusy(true); setErr("");
    const body: J = { ...f, budget: f.budget.trim() ? Number(f.budget.replace(/[,₹\s]/g, "")) : null };
    for (const k of ["start_date", "end_date"]) if (!body[k]) body[k] = null;
    try { await send(`/api/campaigns/${c.id}`, "PATCH", body); onSaved(); onClose(); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  const inp = (k: string, label: string, extra: J = {}) => (
    <Field label={label}><input className="field !max-w-none" value={f[k]} onChange={(e) => set(k, e.target.value)} {...extra} /></Field>
  );
  return (
    <Dialog title="Edit campaign" sub="Changes save to the campaign; nothing is sent" onClose={onClose} width={640}>
      <div className="grid grid-cols-2 gap-3">
        <div className="col-span-2">{inp("name", "Name")}</div>
        <Field label="Objective"><select className="field !max-w-none" value={f.objective} onChange={(e) => set("objective", e.target.value)}>
          {OBJECTIVES.map((o) => <option key={o} value={o}>{o}</option>)}</select></Field>
        {inp("budget", "Budget ₹", { inputMode: "numeric" })}
        {inp("start_date", "Start", { type: "date" })}
        {inp("end_date", "End", { type: "date" })}
        {inp("platforms", "Platforms", { placeholder: "instagram,youtube" })}
        {inp("target_tiers", "Target tiers", { placeholder: "micro,mid" })}
        <div className="col-span-2">{inp("target_niches", "Target niches", { placeholder: "beauty,lifestyle" })}</div>
        <div className="col-span-2">{inp("deliverables_template", "Default deliverables", { placeholder: "1 reel + 2 stories" })}</div>
        <Field label="Brief" className="col-span-2"><textarea className="field !max-w-none h-32 py-2" value={f.brief} onChange={(e) => set("brief", e.target.value)} /></Field>
      </div>
      {err && <p className="mt-3 text-xs text-bad">{err}</p>}
      <div className="mt-4 flex justify-end gap-2">
        <button className="btn" onClick={onClose}>Cancel</button>
        <button className="btn btn-gold" disabled={busy || !f.name.trim()} onClick={save}>Save changes</button>
      </div>
    </Dialog>
  );
}

function ProposalPanel({ cid, brandId }: { cid: number; brandId?: number }) {
  const [res, setRes] = useState<J | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [copied, setCopied] = useState(false);
  async function gen(ai: boolean) {
    setBusy(true); setErr("");
    try { const r = await send(`/api/campaigns/${cid}/proposal`, "POST", { ai }); setRes(r); setText(r.text); }
    catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  return (
    <Card title="Brand proposal" sub="Editable draft. Nothing is sent from here" menu={false}
      right={<div className="flex gap-1.5">
        <button className="btn !h-8" disabled={busy} onClick={() => gen(false)}><FileText size={13} /> Template</button>
        <button className="btn btn-gold !h-8" disabled={busy} onClick={() => gen(true)}><Sparkles size={13} /> Draft with AI</button>
      </div>}>
      {err && <p className="mb-2 text-xs text-bad">{err}</p>}
      {!res ? <p className="text-[13px] text-mute">Builds a short proposal from the campaign brief and the creators currently in the pipeline (followers, ER, fee, estimated reach and CPV). Without an AI key you get the template draft.</p> : (
        <div className="space-y-2">
          <textarea className="field !max-w-none h-80 w-full py-2.5 text-[13px] leading-relaxed" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11.5px] text-mute">{res.ai_used ? "AI draft" : "Template draft"}{res.estimated_reach ? ` · est. reach ${cnum(res.estimated_reach)} views` : ""}{res.estimated_cpv ? ` · est. CPV ${money(res.estimated_cpv)}` : ""}{res.note ? ` · ${res.note}` : ""}</span>
            <button className="btn !h-8" onClick={async () => { try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* blocked */ } }}>
              {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied" : "Copy"}
            </button>
          </div>
          {brandId ? <QueueDraft type="lead" id={brandId} text={text} subject="Influencer campaign proposal" />
            : <p className="text-[11.5px] text-mute">Link a brand to this campaign to queue the proposal for sending.</p>}
        </div>
      )}
    </Card>
  );
}

function ReportView({ rep, cid }: { rep: J; cid: number }) {
  const viewsData = useMemo(() => rep.creators.filter((c: J) => c.views).sort((a: J, b: J) => b.views - a.views).map((c: J) => ({ name: c.name, views: c.views })), [rep]);
  const spendData = [{ name: "Budget", v: rep.budget ?? 0, c: "var(--s1)" }, { name: "Committed", v: rep.spend, c: rep.budget && rep.spend > rep.budget ? "var(--bad)" : "var(--s2)" }, { name: "Paid", v: rep.paid, c: "var(--ok)" }];
  const nameOf = (id: number) => rep.creators.find((c: J) => c.creator_id === id)?.name;
  const cols: ColumnDef<J, J>[] = [
    { id: "name", header: "Creator", accessorKey: "name", cell: ({ row }: J) => <div><div className="font-medium">{row.original.name}</div><div className="text-[11px] text-mute">{row.original.stage.replace("_", " ")}</div></div> },
    { id: "fee", header: "Fee", accessorKey: "agreed_fee", cell: ({ row }: J) => <span className="num">{inr(row.original.agreed_fee)}</span> },
    { id: "views", header: "Views", accessorKey: "views", cell: ({ row }: J) => <span className="num">{cnum(row.original.views)}</span> },
    { id: "eng", header: "Engagements", accessorKey: "engagements", cell: ({ row }: J) => <span className="num">{cnum(row.original.engagements)}</span> },
    { id: "er", header: "ER", accessorKey: "er", cell: ({ row }: J) => <span className="num">{row.original.er == null ? "-" : `${row.original.er}%`}</span> },
    { id: "cpv", header: "CPV", accessorKey: "cpv", cell: ({ row }: J) => <span className="num">{money(row.original.cpv, 3)}</span> },
    { id: "cpe", header: "CPE", accessorKey: "cpe", cell: ({ row }: J) => <span className="num">{money(row.original.cpe)}</span> },
    { id: "conv", header: "Conv.", accessorKey: "conversions", cell: ({ row }: J) => <span className="num">{n0(row.original.conversions)}</span> },
    { id: "cpa", header: "Cost / conv.", accessorKey: "cost_per_conversion", cell: ({ row }: J) => <span className="num">{money(row.original.cost_per_conversion)}</span> },
  ];
  return (
    <div className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Views per creator" sub="Recorded post views" menu={false}>
          {viewsData.length ? (
            <div style={{ height: 260 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={viewsData} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="var(--line)" />
                  <XAxis dataKey="name" {...AXIS} interval={0} tickFormatter={(v: string) => (v.length > 10 ? v.slice(0, 9) + "…" : v)} />
                  <YAxis {...AXIS} tickFormatter={(v: number) => cnum(v)} />
                  <Tooltip {...TT} formatter={(v) => [n0(Number(v)), "Views"]} />
                  <Bar dataKey="views" radius={[8, 8, 0, 0]} maxBarSize={44}>
                    {viewsData.map((_: J, i: number) => <Cell key={i} fill={i === 0 ? "var(--hi)" : "var(--s1)"} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : <p className="text-[13px] text-mute">Record post metrics on the pipeline to see views here.</p>}
        </Card>
        <Card title="Spend vs budget" sub="Committed = fees of confirmed creators and later" menu={false}>
          <div style={{ height: 260 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={spendData} layout="vertical" margin={{ top: 8, right: 16, left: 8, bottom: 0 }}>
                <CartesianGrid horizontal={false} stroke="var(--line)" />
                <XAxis type="number" {...AXIS} tickFormatter={(v: number) => cnum(v)} />
                <YAxis type="category" dataKey="name" {...AXIS} width={80} />
                <Tooltip {...TT} formatter={(v) => [inr(Number(v)), ""]} />
                <Bar dataKey="v" radius={[0, 8, 8, 0]} maxBarSize={34}>{spendData.map((d, i) => <Cell key={i} fill={d.c} />)}</Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
      </div>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {[["Reach (views)", cnum(rep.totals.reach)], ["Engagements", cnum(rep.totals.engagements)], ["Clicks", cnum(rep.totals.clicks)], ["Conversions", n0(rep.totals.conversions)]].map(([l, v]) => (
          <Card key={l} title={l} menu={false}><div className="num text-[24px]">{v}</div></Card>
        ))}
      </div>
      <Card title="Best performers" menu={false}>
        <div className="flex flex-wrap gap-x-8 gap-y-3 text-[13px]">
          {([["Most views", rep.best.most_views], ["Best ER", rep.best.best_er], ["Lowest CPV", rep.best.lowest_cpv]] as [string, number[]][]).map(([l, ids]) => (
            <div key={l}><div className="eyebrow mb-1.5">{l}</div>
              <div className="flex flex-wrap gap-1.5">{ids.length ? ids.map((id, i) => <Pill key={id} tone={i === 0 ? "ok" : "mute"}>{nameOf(id)}</Pill>) : <span className="text-dim">-</span>}</div></div>
          ))}
        </div>
      </Card>
      <Card title="Per creator" sub="CPV and CPE use the fee of creators at confirmed or later" menu={false}
        right={<a className="btn !h-8" href={`/api/campaigns/${cid}/report.csv`} download><Download size={13} /> Export CSV</a>}>
        <DataTable columns={cols} data={rep.creators} emptyTitle="No creators in this campaign yet" />
      </Card>
    </div>
  );
}

export default function CampaignPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const cid = Number(id);
  const camp = useApi<J>(`/api/campaigns/${cid}`);
  const rep = useApi<J>(`/api/campaigns/${cid}/report`);
  const [tab, setTab] = useState<"pipeline" | "report">("pipeline");
  const [panel, setPanel] = useState<"" | "suggest" | "proposal">("");
  const [editing, setEditing] = useState(false);
  const [err, setErr] = useState("");
  const reload = () => { camp.reload?.(); rep.reload?.(); };
  async function setStatus(status: string) {
    setErr("");
    try { await send(`/api/campaigns/${cid}`, "PATCH", { status }); reload(); } catch (e) { setErr((e as Error).message); }
  }
  return (
    <div>
      <Link href="/campaigns" className="eyebrow mb-5 inline-flex items-center gap-2 hover:!text-fg"><ArrowLeft size={12} /> All campaigns</Link>
      <ProspectAsync state={camp}>
        {(c: J) => {
          const r: J | null = rep.data;
          const pct = c.budget ? Math.min(100, Math.round((100 * c.spend) / c.budget)) : 0;
          return (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h1 className="disp text-[26px]">{c.name}</h1>
                  <p className="mt-1.5 text-[13px] text-mute">
                    {c.brand ? <Link className="hover:text-fg hover:underline" href={`/leads/${c.brand.id}`}>{c.brand.name || c.brand.domain}</Link> : "No brand linked"}
                    <span className="num"> · {c.objective}{c.start_date ? ` · ${c.start_date}${c.end_date ? ` to ${c.end_date}` : ""}` : ""}</span>
                  </p>
                  {(c.target_niches || c.target_tiers) && <div className="mt-2 flex flex-wrap gap-1.5">{[...(c.target_niches || "").split(","), ...(c.target_tiers || "").split(",")].filter(Boolean).map((t: string) => <Pill key={t} tone="violet">{t}</Pill>)}</div>}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select className="field !h-9" value={c.status} onChange={(e) => setStatus(e.target.value)} aria-label="Campaign status">
                    {CAMPAIGN_STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
                  </select>
                  <Pill tone={STATUS_TONE[c.status] ?? "mute"} dot>{c.status}</Pill>
                  <button className={`btn ${panel === "suggest" ? "!border-[var(--accent)]" : ""}`} onClick={() => setPanel(panel === "suggest" ? "" : "suggest")}><Sparkles size={13} /> Suggest creators</button>
                  <button className={`btn ${panel === "proposal" ? "!border-[var(--accent)]" : ""}`} onClick={() => setPanel(panel === "proposal" ? "" : "proposal")}><FileText size={13} /> Draft proposal</button>
                  <button className="btn" onClick={() => setEditing(true)}><Pencil size={13} /> Edit</button>
                  <Link className="btn" href={`/campaigns/${cid}/report`}><FileText size={13} /> Brand report</Link>
                  <a className="btn" href={`/api/campaigns/${cid}/report.csv`} download><Download size={13} /> Export report</a>
                </div>
              </div>
              {err && <p className="text-xs text-bad">{err}</p>}
              {editing && <EditCampaign c={c} onClose={() => setEditing(false)} onSaved={reload} />}

              <div className="grid grid-cols-2 gap-4 xl:grid-cols-5">
                <Kpi label="Budget used" sub={c.budget ? `of ${inr(c.budget)}` : "No budget set"} value={inr(c.spend)}>
                  <div className="h-[6px] overflow-hidden rounded-full bg-track"><div className="h-full rounded-full" style={{ width: `${pct}%`, background: c.budget && c.spend > c.budget ? "var(--bad)" : "linear-gradient(90deg, var(--bar-bot), var(--bar-top))" }} /></div>
                </Kpi>
                <Kpi label="Creators confirmed" sub={`${c.creator_count} in pipeline`} value={r ? r.confirmed_creators : "-"} />
                <Kpi label="Views" sub="Recorded post views" value={r ? cnum(r.totals.views) : "-"} />
                <Kpi label="Engagement rate" sub="Engagements / views" value={r?.er == null ? "-" : `${r.er}%`} />
                <Kpi label="Cost per view" sub={r?.cpe != null ? `CPE ${money(r.cpe)}` : "CPE -"} value={r?.cpv == null ? "-" : money(r.cpv, 3)} />
              </div>

              {panel === "suggest" && <SuggestPanel cid={cid} onAdded={reload} />}
              {panel === "proposal" && <ProposalPanel cid={cid} brandId={c.brand?.id} />}

              <div className="flex gap-1.5">
                {([["pipeline", "Pipeline"], ["report", "Report"]] as const).map(([k, l]) => (
                  <button key={k} onClick={() => setTab(k)} className={`h-8 rounded-full px-3.5 text-[12.5px] ${tab === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>{l}</button>
                ))}
              </div>
              {tab === "pipeline" ? (
                c.creators.length ? <Board cid={cid} rows={c.creators} onChanged={reload} />
                  : <p className="rounded-[16px] border border-dashed border-hair-2 px-6 py-10 text-center text-[13px] text-mute">No creators yet. Use <span className="text-fg">Suggest creators</span> above, or select creators on the <Link className="underline" href="/creators">Creators</Link> page and press Add to campaign.</p>
              ) : r ? <ReportView rep={r} cid={cid} /> : <div className="card h-40 animate-pulse" />}
            </div>
          );
        }}
      </ProspectAsync>
    </div>
  );
}
