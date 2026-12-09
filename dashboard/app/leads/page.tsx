"use client";
import { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ChevronLeft, ChevronRight, Maximize2, X } from "lucide-react";
import type { SortingState } from "@tanstack/react-table";
import { useApi, type J } from "@/lib/api";
import { Card, Pill, ScoreBar, SocialChips, StatusPill } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { LeadDetailView } from "@/components/LeadDetail";
import { StagePill } from "@/components/crm";
import { compact, n0 } from "@/lib/format";

const SORTABLE: Record<string, string> = { name: "name", industry: "industry", location: "city", score: "score", followers: "followers", status: "status" };

const columns = [
  { id: "name", header: "Lead", cell: ({ row }: J) => (
    <div><div className="font-medium text-fg">{row.original.name || row.original.domain}</div><div className="num text-[11px] text-mute">{row.original.domain}</div></div>
  ) },
  { id: "industry", header: "Industry", cell: ({ row }: J) => <span className="block max-w-[150px] truncate text-xs capitalize text-mute" title={row.original.industry || ""}>{row.original.industry || "-"}</span> },
  { id: "location", header: "Location", cell: ({ row }: J) => <span className="text-xs">{[row.original.city, row.original.country].filter(Boolean).join(", ") || "-"}</span> },
  { id: "contact", header: "Contact", enableSorting: false, cell: ({ row }: J) => (
    <div className="num text-[11px]">
      <div className="max-w-[210px] truncate">{row.original.emails[0] || <span className="text-mute">no email</span>}{row.original.emails.length > 1 && <span className="text-mute"> +{row.original.emails.length - 1}</span>}</div>
      <div className="text-mute">{row.original.phones[0] || "no phone"}</div>
    </div>
  ) },
  { id: "socials", header: "Socials", enableSorting: false, cell: ({ row }: J) => <SocialChips socials={row.original.socials} /> },
  { id: "followers", header: "IG followers", cell: ({ row }: J) => <span className="num text-xs">{compact(row.original.followers)}</span> },
  { id: "score", header: "Score", cell: ({ row }: J) => <ScoreBar score={row.original.score} /> },
  { id: "status", header: "Status", cell: ({ row }: J) => <StatusPill status={row.original.status} /> },
  { id: "crm", header: "Deal stage", enableSorting: false, cell: ({ row }: J) => (row.original.crm_stage ? <StagePill stage={row.original.crm_stage} /> : <span className="text-dim">-</span>) },
];

function LeadsInner() {
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState<number | null>(null);
  const qs = sp.toString();
  const state = useApi<J>(`/api/leads?${qs}`);
  const d = state.data;
  const crmStages = useApi<J>(d?.rows?.length ? `/api/crm/stages?ids=${d.rows.map((r: J) => r.id).join(",")}` : null);
  const rows = useMemo(() => (d?.rows || []).map((r: J) => ({ ...r, crm_stage: crmStages.data?.stages?.[String(r.id)] })), [d, crmStages.data]);
  const get = (k: string) => sp.get(k) || "";

  const set = (patch: Record<string, string>) => {
    const next = new URLSearchParams(sp.toString());
    Object.entries(patch).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
    if (!("page" in patch)) next.delete("page");
    router.replace(`${pathname}?${next.toString()}`);
  };
  const sorting: SortingState = useMemo(() => {
    const s = get("sort") || "score";
    const id = Object.keys(SORTABLE).find((k) => SORTABLE[k] === s) || "score";
    return [{ id, desc: (get("dir") || "desc") !== "asc" }];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [qs]);
  const page = Number(get("page") || 1);
  const facets = d?.facets || { countries: [], industries: [], statuses: [], sources: [] };
  const sel = (k: string, label: string, opts: string[]) => (
    <select className="field" value={get(k)} onChange={(e) => set({ [k]: e.target.value })} aria-label={label}>
      <option value="">{label}</option>
      {opts.map((o) => <option key={o} value={o}>{o}</option>)}
    </select>
  );
  const chk = (k: string, label: string) => (
    <label className="inset flex h-[34px] cursor-pointer items-center gap-2 !rounded-full px-3 text-[12.5px]">
      <input type="checkbox" checked={get(k) === "1"} onChange={(e) => set({ [k]: e.target.checked ? "1" : "" })} /> {label}
    </label>
  );
  const num = (k: string, label: string) => (
    <input className="field w-28" type="number" min={0} placeholder={label} value={get(k)} onChange={(e) => set({ [k]: e.target.value })} aria-label={label} />
  );
  const active = ["q", "country", "industry", "source", "status", "has_email", "has_phone", "has_instagram", "min_score", "min_followers"].some((k) => get(k));

  return (
    <div className="space-y-5">
      <Card title="Filters" sub="Narrow the lead list" menu={false} pad="p-[18px]">
        <div className="flex flex-wrap items-center gap-2.5">
          {sel("country", "All countries", facets.countries)}
          {sel("industry", "All industries", facets.industries)}
          {sel("source", "All sources", facets.sources)}
          {sel("status", "All statuses", facets.statuses)}
          {num("min_score", "Min score")}
          {num("min_followers", "Min followers")}
          {chk("has_email", "Has email")}
          {chk("has_phone", "Has phone")}
          {chk("has_instagram", "Has Instagram")}
          {get("q") && <Pill tone="violet">q: {get("q")}</Pill>}
          {active && <button className="btn !h-8" onClick={() => router.replace(pathname)}><X size={13} /> Clear</button>}
        </div>
      </Card>

      <Card
        title={d ? `${n0(d.total)} leads` : "Leads"}
        sub="Click a row to open the lead · sorted server-side"
        right={d && (
          <select className="field" value={get("page_size") || "25"} onChange={(e) => set({ page_size: e.target.value })} aria-label="Rows per page">
            {[25, 50, 100].map((n) => <option key={n} value={n}>{n} / page</option>)}
          </select>
        )}
      >
        {state.error ? <div className="py-10 text-center text-sm text-bad">{state.error}</div> : !d ? (
          <div className="space-y-2">{Array.from({ length: 10 }).map((_, i) => <div key={i} className="h-10 animate-pulse rounded-full bg-surface-2" />)}</div>
        ) : (
          <>
            <DataTable
              columns={columns} data={rows} onRowClick={(r) => setOpen(r.id)}
              manualSort={{ sorting, onSortingChange: (s) => set({ sort: s[0] ? SORTABLE[s[0].id] || "score" : "", dir: s[0] ? (s[0].desc ? "desc" : "asc") : "" }) }}
              emptyTitle="No leads match these filters" emptyBody="Loosen a filter or clear the search to see more."
            />
            {d.total > 0 && (
              <div className="mt-4 flex items-center justify-between text-xs text-mute">
                <span className="num">Page {d.page} of {d.pages}</span>
                <div className="flex gap-2">
                  <button className="icon-btn" disabled={page <= 1} onClick={() => set({ page: String(page - 1) })}><ChevronLeft size={14} /></button>
                  <button className="icon-btn" disabled={page >= d.pages} onClick={() => set({ page: String(page + 1) })}><ChevronRight size={14} /></button>
                </div>
              </div>
            )}
          </>
        )}
      </Card>

      {open != null && (
        <div className="fixed inset-0 z-40 flex justify-end bg-black/60 backdrop-blur-[2px]" onClick={() => setOpen(null)}>
          <aside className="scroll-thin m-2 h-[calc(100%-16px)] w-full max-w-[760px] overflow-y-auto rounded-[24px] border border-hair-2 bg-frame p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="mb-4 flex items-center justify-between">
              <Link href={`/leads/${open}`} className="btn !h-8"><Maximize2 size={13} /> Open full page</Link>
              <button className="icon-btn" onClick={() => setOpen(null)} aria-label="Close"><X size={14} /></button>
            </div>
            <LeadDetailView id={open} />
          </aside>
        </div>
      )}
    </div>
  );
}

export default function LeadsPage() {
  return (
    <Suspense fallback={<div className="card h-96" />}>
      <LeadsInner />
    </Suspense>
  );
}
