"use client";
import { Suspense, useMemo, useState } from "react";
import { safeUrl } from "@/lib/format";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Ban, ChevronLeft, ChevronRight, ListPlus, Search, Send, X } from "lucide-react";
import type { SortingState } from "@tanstack/react-table";
import { send, useApi, type J } from "@/lib/api";
import { Card, Kpi, LeadLink, Pill, ScoreBar } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { PillColumns } from "@/components/viz/PillColumns";
import { SegDonut } from "@/components/viz/SegDonut";
import {
  AddToListDialog, DncPill, EmailBadge, LiIcon, ProspectAsync, SEN_LABEL, SEN_ORDER, SeniorityPill, useSelection,
} from "@/components/prospect";
import { n0 } from "@/lib/format";

const SORTABLE: Record<string, string> = { name: "name", title: "title", seniority: "seniority", company: "company", email: "confidence", score: "score" };
const cap = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

function PeopleInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const qs = sp.toString();
  const state = useApi<J>(`/api/people?${qs}`);
  const d = state.data;
  const get = (k: string) => sp.get(k) || "";
  const multi = (k: string) => get(k).split(",").filter(Boolean);
  const { sel, toggle, setMany, clear } = useSelection();
  const [dialog, setDialog] = useState(false);
  const [toast, setToast] = useState<{ ok: boolean; text: string } | null>(null);
  const [search, setSearch] = useState(get("q"));

  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(sp.toString());
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    if (!("page" in patch)) next.delete("page");
    router.replace(`${pathname}?${next.toString()}`);
  };
  const flip = (k: string, v: string) => {
    const cur = multi(k);
    set({ [k]: (cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]).join(",") });
  };
  const sorting: SortingState = useMemo(() => {
    const s = get("sort") || "score";
    const id = Object.keys(SORTABLE).find((k) => SORTABLE[k] === s) || "score";
    return [{ id, desc: (get("dir") || "desc") !== "asc" }];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qs]);
  const page = Number(get("page") || 1);
  const f = d?.facets;
  const active = ["q", "seniority", "department", "industry", "city", "email_status", "min_confidence", "has_linkedin", "has_email", "platform", "tech"].some((k) => get(k));
  const rows: J[] = d?.rows ?? [];
  const pageIds = rows.map((r) => r.id);
  const allOn = pageIds.length > 0 && pageIds.every((i) => sel.has(i));
  const ids = [...sel];

  async function act(fn: () => Promise<string>) {
    try { setToast({ ok: true, text: await fn() }); clear(); state.reload?.(); }
    catch (e) { setToast({ ok: false, text: (e as Error).message }); }
  }
  const queue = () => act(async () => {
    const r = await send("/api/outreach/linkedin/queue", "POST", { ids });
    return `Queued ${r.created} for LinkedIn · skipped ${r.skipped_queued} already queued, ${r.skipped_suppressed} do-not-contact, ${r.skipped_no_linkedin} without a LinkedIn URL`;
  });
  const dnc = () => {
    if (!window.confirm(`Add ${ids.length} ${ids.length === 1 ? "person" : "people"} to the do-not-contact list? They will be excluded from exports and the LinkedIn queue.`)) return;
    return act(async () => {
      const r = await send("/api/suppression", "POST", { kind: "person", values: ids.map(String), reason: "Marked from People table" });
      return `Added ${r.added} to do-not-contact`;
    });
  };

  const columns = [
    { id: "select", enableSorting: false,
      header: () => <input type="checkbox" aria-label="Select page" checked={allOn} onChange={(e) => setMany(pageIds, e.target.checked)} />,
      cell: ({ row }: J) => <input type="checkbox" aria-label="Select" checked={sel.has(row.original.id)} onClick={(e) => e.stopPropagation()} onChange={() => toggle(row.original.id)} /> },
    { id: "name", header: "Name", cell: ({ row }: J) => (
      <div className="flex items-center gap-2"><span className="font-medium text-fg">{row.original.name}</span>{row.original.suppressed && <DncPill />}</div>
    ) },
    { id: "title", header: "Title", cell: ({ row }: J) => <span className="block max-w-[200px] truncate text-xs text-mute" title={row.original.title || ""}>{row.original.title || "-"}</span> },
    { id: "seniority", header: "Seniority", cell: ({ row }: J) => <SeniorityPill v={row.original.seniority} /> },
    { id: "company", header: "Company", cell: ({ row }: J) => <LeadLink id={row.original.lead_id} name={row.original.company} domain={row.original.domain} /> },
    { id: "email", header: "Email", cell: ({ row }: J) => row.original.email ? (
      <div className="flex flex-col gap-1">
        <span className="num block max-w-[210px] truncate text-[11.5px]" title={row.original.email}>{row.original.email}</span>
        <EmailBadge group={row.original.status_group} confidence={row.original.email_confidence} />
      </div>
    ) : <span className="text-dim">-</span> },
    { id: "linkedin", header: "LinkedIn", enableSorting: false, cell: ({ row }: J) => row.original.linkedin_url ? (
      <a href={safeUrl(row.original.linkedin_url)} target="_blank" rel="noopener noreferrer" className="icon-btn sm" aria-label={`${row.original.name} on LinkedIn`} title="Open LinkedIn profile"><LiIcon size={12} /></a>
    ) : <span className="text-dim">-</span> },
    { id: "score", header: "Score", cell: ({ row }: J) => <ScoreBar score={row.original.score ?? 0} /> },
  ];

  const check = (k: string, v: string, label: string, count?: number) => (
    <label key={v} className="flex cursor-pointer items-center gap-2 py-[3px] text-[12.5px]">
      <input type="checkbox" checked={multi(k).includes(v)} onChange={() => flip(k, v)} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {count != null && <span className="num text-[10.5px] text-mute">{count}</span>}
    </label>
  );
  const section = (title: string, body: React.ReactNode) => (
    <div className="border-t border-hair pt-3.5 first:border-0 first:pt-0"><div className="mono-label mb-2">{title}</div>{body}</div>
  );
  const select = (k: string, label: string, opts: J[]) => (
    <select className="field w-full !max-w-none" value={get(k)} onChange={(e) => set({ [k]: e.target.value })} aria-label={label}>
      <option value="">{label}</option>
      {opts.map((o) => <option key={o.name} value={o.name}>{o.name} ({o.value})</option>)}
    </select>
  );
  const sen = [...(f?.seniority ?? [])].sort((a: J, b: J) => SEN_ORDER.indexOf(a.name) - SEN_ORDER.indexOf(b.name));
  const conf = Number(get("min_confidence") || 0);
  const sum = d?.summary;
  const senData = [...(d?.by_seniority ?? [])].sort((a: J, b: J) => SEN_ORDER.indexOf(a.name) - SEN_ORDER.indexOf(b.name)).map((x: J) => ({ ...x, name: SEN_LABEL[x.name] ?? x.name }));

  return (
    <ProspectAsync state={state} skeleton={<div className="card h-96" />}>
      {() => (
        <div className="space-y-4">
          <div className="grid grid-cols-12 gap-4">
            <Kpi className="col-span-6 xl:col-span-3" label="People" sub="Decision makers found" value={sum.total} />
            <Kpi className="col-span-6 xl:col-span-3" label="With email" sub={`${sum.total ? Math.round((100 * sum.with_email) / sum.total) : 0}% of people`} value={sum.with_email} />
            <Kpi className="col-span-6 xl:col-span-3" label="Verified email" sub="SMTP-checked mailbox" value={sum.verified} />
            <Kpi className="col-span-6 xl:col-span-3" label="With LinkedIn" sub="Profile URL known" value={sum.with_linkedin} />
            <Card className="col-span-12 lg:col-span-5" title="By department" sub="Filtered people · top 5 + other">
              <SegDonut data={d.by_department.map((x: J) => ({ ...x, name: cap(x.name) }))} label="People" size={190} />
            </Card>
            <Card className="col-span-12 lg:col-span-7" title="By seniority" sub="Founder → manager">
              <PillColumns data={senData} height={150} />
            </Card>
          </div>

          <div className="grid grid-cols-12 items-start gap-4">
            <Card className="col-span-12 lg:col-span-3 lg:sticky lg:top-4" title="Filters" sub="Narrow the people list" menu={false}
              right={active ? <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => { setSearch(""); router.replace(pathname); }}><X size={12} /> Clear</button> : undefined}>
              <div className="space-y-3.5">
                <form onSubmit={(e) => { e.preventDefault(); set({ q: search.trim() }); }} className="relative">
                  <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-mute" />
                  <input className="field w-full !pl-8" placeholder="Name, title or company" value={search} onChange={(e) => setSearch(e.target.value)} onBlur={() => search.trim() !== get("q") && set({ q: search.trim() })} />
                </form>
                {section("Seniority", <div>{sen.map((o: J) => check("seniority", o.name, SEN_LABEL[o.name] ?? o.name, o.value))}</div>)}
                {section("Department", <div>{(f?.department ?? []).map((o: J) => check("department", o.name, cap(o.name), o.value))}</div>)}
                {section("Industry", select("industry", "All industries", f?.industry ?? []))}
                {section("City", select("city", "All cities", f?.city ?? []))}
                {section("Email status", <div>
                  {(f?.email_status ?? []).map((o: J) => check("email_status", o.name, cap(o.name), o.value))}
                  <label className="mt-1 flex cursor-pointer items-center gap-2 py-[3px] text-[12.5px]"><input type="checkbox" checked={get("has_email") === "1"} onChange={(e) => set({ has_email: e.target.checked ? "1" : "" })} /> Has any email</label>
                </div>)}
                {section("Min email confidence", (
                  <div>
                    <input type="range" min={0} max={100} step={5} value={conf} className="w-full" style={{ accentColor: "var(--accent)" }} aria-label="Minimum email confidence"
                      onChange={(e) => set({ min_confidence: e.target.value === "0" ? "" : e.target.value })} />
                    <div className="num flex justify-between text-[10.5px] text-mute"><span>0</span><span className="text-fg">{conf}%+</span><span>100</span></div>
                  </div>
                ))}
                {section("LinkedIn", <label className="flex cursor-pointer items-center gap-2 text-[12.5px]"><input type="checkbox" checked={get("has_linkedin") === "1"} onChange={(e) => set({ has_linkedin: e.target.checked ? "1" : "" })} /> Has LinkedIn profile</label>)}
                {section("Platform", select("platform", "Any platform", f?.platform ?? []))}
                {section("Tech used", select("tech", "Any tech", f?.tech ?? []))}
              </div>
            </Card>

            <Card className="col-span-12 lg:col-span-9" title={`${n0(d.total)} people`} sub="Tick rows to add to a list, queue for LinkedIn or mark do-not-contact"
              right={(
                <select className="field" value={get("page_size") || "25"} onChange={(e) => set({ page_size: e.target.value })} aria-label="Rows per page">
                  {[25, 50, 100].map((n) => <option key={n} value={n}>{n} / page</option>)}
                </select>
              )}>
              {(sel.size > 0 || toast) && (
                <div className="inset mb-4 flex flex-wrap items-center gap-2.5 px-3.5 py-2.5">
                  {sel.size > 0 ? (
                    <>
                      <Pill tone="violet" dot>{sel.size} selected</Pill>
                      <button className="btn !h-8" onClick={() => setDialog(true)}><ListPlus size={13} /> Add to list</button>
                      <button className="btn !h-8" onClick={queue}><Send size={13} /> Queue for LinkedIn</button>
                      <button className="btn !h-8" onClick={dnc}><Ban size={13} /> Do not contact</button>
                      <button className="btn !h-8" onClick={clear}>Clear</button>
                    </>
                  ) : null}
                  {toast && <span className={`text-xs ${toast.ok ? "text-ok" : "text-bad"} ${sel.size ? "ml-auto" : ""}`}>{toast.text}</span>}
                </div>
              )}
              <DataTable
                columns={columns} data={rows}
                manualSort={{ sorting, onSortingChange: (s) => set({ sort: s[0] ? SORTABLE[s[0].id] || "score" : "", dir: s[0] ? (s[0].desc ? "desc" : "asc") : "" }) }}
                emptyTitle="No people match these filters" emptyBody="Loosen a filter, or run the Decision makers agent to find more people."
              />
              {d.total > 0 && (
                <div className="mt-4 flex items-center justify-between text-xs text-mute">
                  <span className="num">Page {d.page} of {d.pages}</span>
                  <div className="flex gap-2">
                    <button className="icon-btn" disabled={page <= 1} onClick={() => set({ page: String(page - 1) })} aria-label="Previous page"><ChevronLeft size={14} /></button>
                    <button className="icon-btn" disabled={page >= d.pages} onClick={() => set({ page: String(page + 1) })} aria-label="Next page"><ChevronRight size={14} /></button>
                  </div>
                </div>
              )}
            </Card>
          </div>

          {dialog && <AddToListDialog ids={ids} kind="people" onClose={() => setDialog(false)}
            onDone={(text) => { setDialog(false); setToast({ ok: true, text }); clear(); }} />}
        </div>
      )}
    </ProspectAsync>
  );
}

export default function PeoplePage() {
  return (
    <Suspense fallback={<div className="card h-96" />}>
      <PeopleInner />
    </Suspense>
  );
}
