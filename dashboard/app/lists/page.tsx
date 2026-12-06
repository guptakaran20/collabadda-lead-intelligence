"use client";
import { useEffect, useState } from "react";
import { safeUrl } from "@/lib/format";
import { Check, Download, Pencil, Plus, Trash2, X } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { Card, Empty, LeadLink, Pill, ScoreBar } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DncPill, EmailBadge, LiIcon, ProspectAsync, SeniorityPill, statusGroup } from "@/components/prospect";
import { date, n0 } from "@/lib/format";

function ListView({ id, onChanged, onDeleted }: { id: number; onChanged: () => void; onDeleted: () => void }) {
  const s = useApi<J>(`/api/lists/${id}`);
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { setEditing(false); setErr(""); }, [id]);
  const d = s.data;
  const kind = d?.list.kind;

  async function rename() {
    try { await send(`/api/lists/${id}`, "PATCH", { name }); setEditing(false); setErr(""); s.reload?.(); onChanged(); }
    catch (e) { setErr((e as Error).message); }
  }
  async function del() {
    if (!window.confirm(`Delete the list "${d.list.name}"? The ${kind === "people" ? "people" : "companies"} in it are not deleted.`)) return;
    try { await send(`/api/lists/${id}`, "DELETE"); onDeleted(); } catch (e) { setErr((e as Error).message); }
  }
  async function remove(itemId: number) {
    try { await send(`/api/lists/${id}/items/${itemId}`, "DELETE"); s.reload?.(); onChanged(); } catch (e) { setErr((e as Error).message); }
  }
  const rm = { id: "rm", header: "", enableSorting: false, cell: ({ row }: J) => (
    <button className="icon-btn sm" aria-label="Remove from list" title="Remove from list" onClick={() => remove(row.original.id)}><X size={12} /></button>
  ) };
  const peopleCols = [
    { id: "name", header: "Name", cell: ({ row }: J) => <div className="flex items-center gap-2"><span className="font-medium">{row.original.name}</span>{row.original.suppressed && <DncPill />}</div> },
    { id: "title", header: "Title", cell: ({ row }: J) => <span className="block max-w-[180px] truncate text-xs text-mute">{row.original.title || "-"}</span> },
    { id: "sen", header: "Seniority", cell: ({ row }: J) => <SeniorityPill v={row.original.seniority} /> },
    { id: "co", header: "Company", cell: ({ row }: J) => <LeadLink id={row.original.lead_id} name={row.original.company} domain={row.original.domain} /> },
    { id: "email", header: "Email", cell: ({ row }: J) => row.original.email ? (
      <div className="flex flex-col gap-1"><span className="num text-[11.5px]">{row.original.email}</span><EmailBadge group={statusGroup(row.original.email_status)} confidence={row.original.email_confidence} /></div>
    ) : <span className="text-dim">-</span> },
    { id: "li", header: "LinkedIn", cell: ({ row }: J) => row.original.linkedin_url ? <a href={safeUrl(row.original.linkedin_url)} target="_blank" rel="noopener noreferrer" className="icon-btn sm" aria-label="LinkedIn"><LiIcon size={12} /></a> : <span className="text-dim">-</span> },
    rm,
  ];
  const companyCols = [
    { id: "name", header: "Company", cell: ({ row }: J) => <div className="flex items-center gap-2"><LeadLink id={row.original.id} name={row.original.name} domain={row.original.domain} />{row.original.suppressed && <DncPill />}</div> },
    { id: "ind", header: "Industry", cell: ({ row }: J) => <span className="block max-w-[160px] truncate text-xs capitalize text-mute">{row.original.industry || "-"}</span> },
    { id: "city", header: "City", cell: ({ row }: J) => <span className="text-xs">{row.original.city || "-"}</span> },
    { id: "email", header: "Emails", cell: ({ row }: J) => <span className="num text-[11.5px]">{row.original.emails[0] || <span className="text-dim">-</span>}{row.original.emails.length > 1 && <span className="text-mute"> +{row.original.emails.length - 1}</span>}</span> },
    { id: "score", header: "Score", cell: ({ row }: J) => <ScoreBar score={row.original.score ?? 0} /> },
    rm,
  ];

  return (
    <ProspectAsync state={s} skeleton={<div className="card h-72" />}>
      {() => (
        <Card
          title={editing ? undefined : d.list.name}
          sub={`${kind === "people" ? "People" : "Companies"} list · ${n0(d.count)} items · created ${date(d.list.created_at)}`}
          menu={false}
          right={(
            <div className="flex flex-wrap items-center gap-2">
              <a className="btn !h-8" href={`/api/lists/${id}/export.csv`} download><Download size={13} /> Export CSV</a>
              <button className="icon-btn sm" onClick={() => { setName(d.list.name); setEditing(true); }} aria-label="Rename list" title="Rename"><Pencil size={13} /></button>
              <button className="icon-btn sm" onClick={del} aria-label="Delete list" title="Delete list"><Trash2 size={13} /></button>
            </div>
          )}
        >
          {editing && (
            <form className="mb-4 flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); rename(); }}>
              <input className="field w-64" autoFocus value={name} maxLength={80} onChange={(e) => setName(e.target.value)} aria-label="List name" />
              <button className="icon-btn sm" type="submit" aria-label="Save name"><Check size={13} /></button>
              <button className="icon-btn sm" type="button" onClick={() => setEditing(false)} aria-label="Cancel"><X size={13} /></button>
            </form>
          )}
          {err && <p className="mb-3 text-xs text-bad">{err}</p>}
          <p className="mb-3 text-[11.5px] text-mute">Do-not-contact items stay visible here but are left out of the CSV export.</p>
          <DataTable columns={kind === "people" ? peopleCols : companyCols} data={d.items} pageSize={25}
            emptyTitle="This list is empty" emptyBody={kind === "people" ? "Tick people on the People page and choose Add to list." : "Open a lead and choose Add to list."} />
        </Card>
      )}
    </ProspectAsync>
  );
}

export default function ListsPage() {
  const lists = useApi<J>("/api/lists");
  const [sel, setSel] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("people");
  const [err, setErr] = useState("");
  const items: J[] = lists.data?.lists ?? [];
  const active = sel != null && items.some((l) => l.id === sel) ? sel : items[0]?.id ?? null;

  async function create() {
    if (!name.trim()) return;
    try {
      const l = await send("/api/lists", "POST", { name: name.trim(), kind });
      setName(""); setErr(""); setSel(l.id); lists.reload?.();
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <ProspectAsync state={lists} skeleton={<div className="card h-96" />}>
      {() => (
        <div className="grid grid-cols-12 items-start gap-4">
          <Card className="col-span-12 lg:col-span-4" title="Your lists" sub={`${items.length} lists`} menu={false}>
            <form className="mb-4 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); create(); }}>
              <input className="field min-w-0 flex-1" placeholder="New list name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} aria-label="New list name" />
              <select className="field" value={kind} onChange={(e) => setKind(e.target.value)} aria-label="List type">
                <option value="people">People</option>
                <option value="companies">Companies</option>
              </select>
              <button className="btn btn-gold" type="submit" disabled={!name.trim()}><Plus size={13} /> Create</button>
            </form>
            {err && <p className="mb-3 text-xs text-bad">{err}</p>}
            {!items.length ? <Empty title="No lists yet" body="Create one here, then add people from the People page." /> : (
              <ul className="space-y-1.5">
                {items.map((l) => (
                  <li key={l.id}>
                    <button onClick={() => setSel(l.id)}
                      className={`flex h-11 w-full items-center gap-3 rounded-[14px] px-3.5 text-left text-[13px] transition-colors ${active === l.id ? "bg-surface-2 shadow-[inset_0_0_0_1px_var(--line)]" : "hover:bg-surface"}`}>
                      <span className="min-w-0 flex-1 truncate font-medium">{l.name}</span>
                      <Pill tone={l.kind === "people" ? "violet" : "sky"}>{l.kind}</Pill>
                      <span className="num w-8 text-right text-xs text-mute">{n0(l.count)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <div className="col-span-12 lg:col-span-8">
            {active != null ? (
              <ListView key={active} id={active} onChanged={() => lists.reload?.()} onDeleted={() => { setSel(null); lists.reload?.(); }} />
            ) : <Card title="List items" menu={false}><Empty title="Select or create a list" /></Card>}
          </div>
        </div>
      )}
    </ProspectAsync>
  );
}
