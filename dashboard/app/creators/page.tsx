"use client";
import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Compass, Download, FolderPlus, Plus, RefreshCw, Search, Upload } from "lucide-react";
import type { ColumnDef, SortingState } from "@tanstack/react-table";
import { send, useApi, type J } from "@/lib/api";
import { n0, safeUrl } from "@/lib/format";
import { FLAG_LABEL, FLAG_SERIOUS, NICHES, TIERS, TIER_RANGE, avatarColor, cnum, erColor, igUrl, initials, inr, money, ytUrl } from "@/lib/creators";
import { Card, Pill } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { ProspectAsync, useSelection } from "@/components/prospect";
import { CreatorDrawer } from "@/components/creators/CreatorDrawer";
import { AddToCampaign } from "@/components/creators/AddToCampaign";
import { Discover } from "@/components/creators/Discover";

type Filters = { q: string; platform: string; niche: string[]; tier: string[]; city: string; language: string; min_followers: string; max_followers: string; min_er: string; max_rate: string; status: string };
const EMPTY: Filters = { q: "", platform: "", niche: [], tier: [], city: "", language: "", min_followers: "", max_followers: "", min_er: "", max_rate: "", status: "" };
const SERVER_SORT = new Set(["followers", "er", "rate", "cpv", "name", "views"]);

function useDebounced<T>(v: T, ms = 350) {
  const [d, setD] = useState(v);
  useEffect(() => { const t = setTimeout(() => setD(v), ms); return () => clearTimeout(t); }, [v, ms]);
  return d;
}

function toQuery(f: Filters, extra: Record<string, string> = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    const s = Array.isArray(v) ? v.join(",") : v;
    if (s) p.set(k, s);
  }
  for (const [k, v] of Object.entries(extra)) if (v) p.set(k, v);
  return p.toString();
}

function Chips({ options, value, onChange }: { options: string[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {options.map((o) => {
        const on = value.includes(o);
        return (
          <button key={o} onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}
            className={`h-7 rounded-full px-2.5 text-[11.5px] capitalize ${on ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--accent)]" : "text-mute shadow-[inset_0_0_0_1px_var(--line)] hover:text-fg"}`}>{o}</button>
        );
      })}
    </div>
  );
}

export default function CreatorsPage() {
  const [f, setF] = useState<Filters>(EMPTY);
  const [sorting, setSorting] = useState<SortingState>([{ id: "followers", desc: true }]);
  const [page, setPage] = useState(1);
  const [drawer, setDrawer] = useState<number | "new" | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [discoverOpen, setDiscoverOpen] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  // ?id=123 (from the Ctrl+K search) opens that creator's drawer.
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("id"));
    if (id > 0) setDrawer(id);
  }, []);
  const { sel, toggle, setMany, clear } = useSelection();
  const df = useDebounced(f);
  const sort = sorting[0];
  const query = useMemo(() => toQuery(df, { page: String(page), per_page: "50", sort: sort && SERVER_SORT.has(sort.id) ? sort.id : "followers", order: sort?.desc === false ? "asc" : "desc" }), [df, page, sort]);
  const res = useApi<J>(`/api/creators?${query}`);
  const st = useApi<J>("/api/creators/status");
  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => { setF((p) => ({ ...p, [k]: v })); setPage(1); };
  const facets: J = res.data?.facets ?? {};
  const rows: J[] = res.data?.rows ?? [];
  const nicheOptions = useMemo(() => {
    const seen = Object.keys(facets.niches ?? {});
    return [...new Set([...NICHES, ...seen])].slice(0, 24);
  }, [facets.niches]);

  async function importCsv(file: File | undefined) {
    if (!file) return;
    setBusy(true); setMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await fetch("/api/creators/import", { method: "POST", headers: { "X-Requested-With": "leadagent" }, body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `${r.status} ${r.statusText}`);
      setMsg({ ok: true, text: `Imported: ${d.created} new, ${d.merged} merged, ${d.skipped} skipped${d.errors?.length ? ` · ${d.errors.length} row errors (first: ${d.errors[0]})` : ""}` });
      res.reload?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function refreshStats() {
    const ids = sel.size ? [...sel] : rows.map((r) => r.id);
    if (!ids.length) return;
    setBusy(true); setMsg(null);
    try {
      const r = await send("/api/creators/refresh", "POST", { ids: ids.slice(0, 200) });
      if (!r.configured) setMsg({ ok: false, text: r.message });
      else setMsg({ ok: !r.stopped, text: `Updated ${r.updated} of ${ids.length}${r.note ? ` · ${r.note}` : ""}${r.stopped ? ` · Stopped: ${r.stopped}` : ""}` });
      res.reload?.(); st.reload?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function bulkStatus(status: string) {
    try { const r = await send("/api/creators/bulk", "POST", { ids: [...sel], status }); setMsg({ ok: true, text: `Marked ${r.updated} as ${status}` }); clear(); res.reload?.(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  const allOn = rows.length > 0 && rows.every((r) => sel.has(r.id));
  const columns: ColumnDef<J, J>[] = [
    { id: "sel", enableSorting: false, header: () => <input type="checkbox" aria-label="Select page" checked={allOn} onChange={(e) => setMany(rows.map((r) => r.id), e.target.checked)} onClick={(e) => e.stopPropagation()} />,
      cell: ({ row }: J) => <input type="checkbox" aria-label="Select" checked={sel.has(row.original.id)} onChange={() => toggle(row.original.id)} onClick={(e) => e.stopPropagation()} /> },
    { id: "name", header: "Creator", cell: ({ row }: J) => {
      const c = row.original;
      const ig = safeUrl(igUrl(c.instagram_handle)), yt = safeUrl(ytUrl(c));
      return (
        <div className="flex min-w-[190px] items-center gap-3">
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[11.5px] font-medium text-white"
            style={{ background: `linear-gradient(140deg, color-mix(in srgb, ${avatarColor(c.name)} 70%, white), ${avatarColor(c.name)})` }}>{initials(c.name)}</span>
          <div className="min-w-0">
            <div className="truncate font-medium">{c.name}{c.status === "blacklisted" && <span className="ml-2"><Pill tone="bad">blacklisted</Pill></span>}{c.status === "active" && <span className="ml-2"><Pill tone="ok">active</Pill></span>}</div>
            <div className="flex gap-2 text-[11.5px] text-mute">
              {ig && <a className="hover:text-fg hover:underline" href={ig} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}>@{c.instagram_handle}</a>}
              {yt && <a className="hover:text-fg hover:underline" href={yt} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}>{c.youtube_handle || "YouTube"}</a>}
              {c.city && <span className="text-dim">{c.city}</span>}
            </div>
          </div>
        </div>
      );
    } },
    { id: "platform", header: "Platform", enableSorting: false, cell: ({ row }: J) => {
      const c = row.original;
      return (
        <div className="flex gap-1">
          {c.instagram_handle && <Pill tone={c.primary_platform === "instagram" ? "pink" : "mute"}>IG</Pill>}
          {(c.youtube_handle || c.youtube_channel_id) && <Pill tone={c.primary_platform === "youtube" ? "bad" : "mute"}>YT</Pill>}
          {!c.instagram_handle && !c.youtube_handle && !c.youtube_channel_id && <Pill>{c.primary_platform}</Pill>}
        </div>
      );
    } },
    { id: "followers", header: "Followers", cell: ({ row }: J) => {
      const c = row.original;
      return <div className="num"><span>{cnum(c.followers)}</span>{c.tier && <span className="ml-1.5 text-[10.5px] text-mute" title={TIER_RANGE[c.tier]}>{c.tier}</span>}</div>;
    } },
    { id: "er", header: "ER", cell: ({ row }: J) => {
      const c = row.original;
      return <span className="num" style={{ color: erColor(c.engagement_rate, c.tier) }} title={c.tier ? `Tier ${c.tier}` : undefined}>{c.engagement_rate == null ? "-" : `${c.engagement_rate}%`}</span>;
    } },
    { id: "views", header: "Avg views", cell: ({ row }: J) => <span className="num">{cnum(row.original.avg_views)}</span> },
    { id: "rate", header: "Rates", cell: ({ row }: J) => {
      const c = row.original;
      return (
        <div className="num min-w-[110px] text-[11.5px] leading-snug">
          {c.rate_reel != null && <div>Reel <span className="text-fg">{inr(c.rate_reel)}</span></div>}
          {c.rate_video != null && <div>Video <span className="text-fg">{inr(c.rate_video)}</span></div>}
          {c.rate_post != null && <div className="text-mute">Post {inr(c.rate_post)}</div>}
          {c.rate_story != null && <div className="text-mute">Story {inr(c.rate_story)}</div>}
          {c.rate_reel == null && c.rate_video == null && c.rate_post == null && c.rate_story == null && <span className="text-dim">-</span>}
        </div>
      );
    } },
    { id: "cpv", header: "CPV est.", cell: ({ row }: J) => <span className="num text-mute">{row.original.cpv_estimate == null ? "-" : money(row.original.cpv_estimate, 2)}</span> },
    { id: "niche", header: "Niche", enableSorting: false, cell: ({ row }: J) => (
      <div className="flex max-w-[190px] flex-wrap gap-1">{(row.original.niche || "").split(",").filter(Boolean).slice(0, 3).map((n: string) => <Pill key={n} tone="violet">{n}</Pill>)}</div>
    ) },
    { id: "flags", header: "Quality", enableSorting: false, cell: ({ row }: J) => {
      const fl: string[] = row.original.quality_flags || [];
      if (!fl.length) return <Pill tone="ok" dot>clean</Pill>;
      return <div className="flex max-w-[200px] flex-wrap gap-1">{fl.map((x) => <span key={x} title={FLAG_LABEL[x] || x}><Pill tone={FLAG_SERIOUS.has(x) ? "bad" : "gold"}>{x.replace(/_/g, " ")}</Pill></span>)}</div>;
    } },
  ];

  const csvHref = `/api/creators/export.csv?${toQuery(df)}`;
  return (
    <div className="space-y-4">
      {drawer != null && <CreatorDrawer id={drawer} onClose={() => setDrawer(null)} onChanged={(m) => { if (m) setMsg({ ok: true, text: m }); res.reload?.(); }} />}
      {discoverOpen && <Discover onClose={() => setDiscoverOpen(false)} onAdded={(m) => { setMsg({ ok: true, text: m }); res.reload?.(); st.reload?.(); }} />}
      {addOpen && <AddToCampaign ids={[...sel]} onClose={() => setAddOpen(false)} onDone={(m) => { setAddOpen(false); setMsg({ ok: true, text: m }); clear(); }} />}

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[240px] flex-1">
          <Search size={14} className="pointer-events-none absolute left-3.5 top-1/2 -translate-y-1/2 text-mute" />
          <input className="field w-full !max-w-none !pl-9" placeholder="Search name, handle, niche, city" value={f.q} onChange={(e) => set("q", e.target.value)} />
        </div>
        <button className="btn btn-gold" onClick={() => setDrawer("new")}><Plus size={13} /> Add creator</button>
        <button className="btn" onClick={() => setDiscoverOpen(true)} title="Find new creators via the official YouTube Data API"><Compass size={13} /> Discover</button>
        <label className={`btn cursor-pointer ${busy ? "opacity-40" : ""}`}><Upload size={13} /> Import CSV
          <input type="file" accept=".csv,.txt" className="hidden" disabled={busy} onChange={(e) => { importCsv(e.target.files?.[0]); e.target.value = ""; }} />
        </label>
        <a className="btn" href={csvHref} download><Download size={13} /> Export</a>
        <button className="btn" disabled={busy || !rows.length} onClick={refreshStats} title="Official YouTube Data API / Instagram Business Discovery only"><RefreshCw size={13} /> Refresh stats{sel.size ? ` (${sel.size})` : ""}</button>
      </div>

      {st.data && (!st.data.youtube.configured || !st.data.instagram.configured) && (
        <p className="text-[11.5px] text-mute">
          {!st.data.youtube.configured && <>Add <span className="num">YOUTUBE_API_KEY</span> to .env to refresh YouTube stats. </>}
          {!st.data.instagram.configured && <>Add <span className="num">IG_USER_ID</span> and <span className="num">IG_ACCESS_TOKEN</span> to .env to refresh Instagram stats. </>}
          {st.data.youtube.configured && <span className="num">YouTube quota today: {n0(st.data.youtube.units_used_today)} / {n0(st.data.youtube.units_cap)} units.</span>}
        </p>
      )}
      {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}

      <div className="grid gap-4 lg:grid-cols-[250px_minmax(0,1fr)]">
        <Card title="Filters" sub="Narrow the database" menu={false} right={<button className="text-[11.5px] text-mute hover:text-fg" onClick={() => { setF(EMPTY); setPage(1); }}>Reset</button>} className="h-fit">
          <div className="space-y-4">
            <label className="flex flex-col gap-1"><span className="eyebrow">Platform</span>
              <select className="field !max-w-none" value={f.platform} onChange={(e) => set("platform", e.target.value)}>
                <option value="">All</option><option value="instagram">Instagram</option><option value="youtube">YouTube</option><option value="other">Other</option>
              </select></label>
            <div className="space-y-1.5"><span className="eyebrow">Tier</span>
              <Chips options={[...TIERS]} value={f.tier} onChange={(v) => set("tier", v)} /></div>
            <div className="space-y-1.5"><span className="eyebrow">Niche</span>
              <Chips options={nicheOptions} value={f.niche} onChange={(v) => set("niche", v)} /></div>
            <label className="flex flex-col gap-1"><span className="eyebrow">City</span>
              <select className="field !max-w-none" value={f.city} onChange={(e) => set("city", e.target.value)}>
                <option value="">All</option>{Object.keys(facets.cities ?? {}).map((c) => <option key={c} value={c}>{c} ({facets.cities[c]})</option>)}
              </select></label>
            <label className="flex flex-col gap-1"><span className="eyebrow">Language</span>
              <select className="field !max-w-none" value={f.language} onChange={(e) => set("language", e.target.value)}>
                <option value="">All</option>{Object.keys(facets.languages ?? {}).map((c) => <option key={c} value={c}>{c} ({facets.languages[c]})</option>)}
              </select></label>
            <div className="grid grid-cols-2 gap-2">
              <label className="flex flex-col gap-1"><span className="eyebrow">Min followers</span><input className="field !max-w-none" inputMode="numeric" placeholder="10000" value={f.min_followers} onChange={(e) => set("min_followers", e.target.value)} /></label>
              <label className="flex flex-col gap-1"><span className="eyebrow">Max followers</span><input className="field !max-w-none" inputMode="numeric" placeholder="500000" value={f.max_followers} onChange={(e) => set("max_followers", e.target.value)} /></label>
              <label className="flex flex-col gap-1"><span className="eyebrow">Min ER %</span><input className="field !max-w-none" inputMode="decimal" placeholder="2" value={f.min_er} onChange={(e) => set("min_er", e.target.value)} /></label>
              <label className="flex flex-col gap-1"><span className="eyebrow">Max rate ₹</span><input className="field !max-w-none" inputMode="numeric" placeholder="25000" value={f.max_rate} onChange={(e) => set("max_rate", e.target.value)} /></label>
            </div>
            <label className="flex flex-col gap-1"><span className="eyebrow">Status</span>
              <select className="field !max-w-none" value={f.status} onChange={(e) => set("status", e.target.value)}>
                <option value="">All</option><option value="prospect">Prospect</option><option value="active">Active</option><option value="blacklisted">Blacklisted</option>
              </select></label>
          </div>
        </Card>

        <Card title="Creators" sub={res.data ? `${n0(res.data.total)} match` : "Loading"} menu={false}
          right={sel.size > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="num text-[12px] text-mute">{sel.size} selected</span>
              <button className="btn btn-gold !h-8" onClick={() => setAddOpen(true)}><FolderPlus size={13} /> Add to campaign</button>
              <button className="btn !h-8" onClick={() => bulkStatus("active")}>Mark active</button>
              <button className="btn !h-8" onClick={() => bulkStatus("blacklisted")}>Blacklist</button>
              <button className="btn !h-8" onClick={clear}>Clear</button>
            </div>
          ) : undefined}>
          <ProspectAsync state={res} skeleton={<div className="h-64 animate-pulse rounded-[14px] bg-surface-2" />}>
            {(d: J) => (
              <>
                <DataTable columns={columns} data={d.rows} manualSort={{ sorting, onSortingChange: (s) => { setSorting(s); setPage(1); } }}
                  onRowClick={(c) => setDrawer(c.id)} emptyTitle="No creators match" emptyBody="Import a CSV, add a creator by hand, or loosen the filters." />
                {d.pages > 1 && (
                  <div className="mt-3 flex items-center justify-between text-xs text-mute">
                    <span className="num">Page {d.page} / {d.pages} - {n0(d.total)} creators</span>
                    <div className="flex gap-2">
                      <button className="icon-btn sm" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft size={14} /></button>
                      <button className="icon-btn sm" disabled={page >= d.pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight size={14} /></button>
                    </div>
                  </div>
                )}
              </>
            )}
          </ProspectAsync>
        </Card>
      </div>
    </div>
  );
}
