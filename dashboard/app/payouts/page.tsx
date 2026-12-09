"use client";
import { useState } from "react";
import Link from "next/link";
import { Check, Download, Undo2 } from "lucide-react";
import type { ColumnDef } from "@tanstack/react-table";
import { send, useApi, type J } from "@/lib/api";
import { inr, STAGE_LABEL } from "@/lib/creators";
import { Card, Kpi, Pill, Skeleton } from "@/components/ui";
import { DataTable } from "@/components/DataTable";

type Tab = "due" | "paid" | "all";

/** Text/date input that saves on blur (or Enter) only when the value changed. */
function Inline({ row, field, type = "text", placeholder, onSave }: { row: J; field: string; type?: string; placeholder: string; onSave: (body: J) => void }) {
  const [v, setV] = useState<string>(row[field] ?? "");
  const commit = () => { if (v !== (row[field] ?? "")) onSave({ [field]: v }); };
  return (
    <input className="field !h-8 !w-[130px] !px-2 text-[12px]" type={type} value={v} placeholder={placeholder} aria-label={placeholder}
      onChange={(e) => setV(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
  );
}

export default function PayoutsPage() {
  const [tab, setTab] = useState<Tab>("due");
  const [err, setErr] = useState("");
  const api = useApi<J>(`/api/agency/payouts?status=${tab}`);
  const t = api.data?.totals;

  async function save(r: J, body: J) {
    setErr("");
    try { await send(`/api/agency/payouts/${r.campaign_id}/${r.creator_id}`, "POST", body); api.reload?.(); }
    catch (e) { setErr((e as Error).message); api.reload?.(); }
  }

  const cols: ColumnDef<J, J>[] = [
    { id: "creator", header: "Creator", accessorKey: "creator_name", cell: ({ row }: J) => <div><div className="font-medium">{row.original.creator_name}</div><div className="text-[11px] text-mute">{row.original.handle ? `@${String(row.original.handle).replace(/^@/, "")}` : ""}</div></div> },
    { id: "campaign", header: "Campaign", accessorKey: "campaign_name", cell: ({ row }: J) => <Link className="hover:underline" href={`/campaigns/${row.original.campaign_id}`}><div>{row.original.campaign_name}</div><div className="text-[11px] text-mute">{row.original.brand || "No brand"}</div></Link> },
    { id: "fee", header: "Fee", accessorKey: "agreed_fee", cell: ({ row }: J) => <span className="num">{inr(row.original.agreed_fee)}</span> },
    { id: "stage", header: "Stage", accessorKey: "stage", cell: ({ row }: J) => <div className="flex flex-col items-start gap-1"><Pill tone={row.original.paid ? "ok" : "mute"} dot>{STAGE_LABEL[row.original.stage] ?? row.original.stage}</Pill>{row.original.days_since_live != null && !row.original.paid && <span className="num text-[10.5px] text-mute">content due {row.original.days_since_live}d ago</span>}</div> },
    { id: "inv", header: "Invoice no", enableSorting: false, cell: ({ row }: J) => <Inline key={`${row.original.creator_id}-${row.original.invoice_no}`} row={row.original} field="invoice_no" placeholder="Invoice no" onSave={(b) => save(row.original, b)} /> },
    { id: "invd", header: "Invoice date", enableSorting: false, cell: ({ row }: J) => <Inline key={`${row.original.creator_id}-${row.original.invoice_date}`} row={row.original} field="invoice_date" type="date" placeholder="Invoice date" onSave={(b) => save(row.original, b)} /> },
    { id: "ref", header: "Payment ref", enableSorting: false, cell: ({ row }: J) => <Inline key={`${row.original.creator_id}-${row.original.payment_ref}`} row={row.original} field="payment_ref" placeholder="Payment ref" onSave={(b) => save(row.original, b)} /> },
    { id: "paidat", header: "Paid on", accessorKey: "paid_at", cell: ({ row }: J) => <span className="num">{row.original.paid_at || "-"}</span> },
    { id: "act", header: "", enableSorting: false, cell: ({ row }: J) => row.original.paid
      ? <button className="btn !h-8" onClick={() => save(row.original, { paid: false })}><Undo2 size={13} /> Undo</button>
      : <button className="btn btn-gold !h-8" onClick={() => save(row.original, { paid: true })}><Check size={13} /> Mark paid</button> },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="disp text-[26px]">Payouts</h1>
          <p className="mt-1.5 text-[13px] text-mute">Creator fees owed from confirmed onward. Invoice details are stored as entered; no tax is calculated.</p>
        </div>
        <a className="btn" href={`/api/agency/payouts.csv?status=${tab}`} download><Download size={13} /> Export CSV</a>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {!t ? [0, 1, 2].map((i) => <Skeleton key={i} h={150} className="!rounded-[20px] border border-hair" />) : (
          <>
            <Kpi label="Due" sub={`${t.due_count} payouts`} value={inr(t.due_amount)} />
            <Kpi label="Paid this month" value={inr(t.paid_this_month)} />
            <Kpi label="Paid all time" sub={`${t.paid_count} payouts`} value={inr(t.paid_all_time)} />
          </>
        )}
      </div>

      <Card menu={false}
        right={<div className="flex gap-1.5" role="tablist">
          {(["due", "paid", "all"] as Tab[]).map((k) => (
            <button key={k} role="tab" aria-selected={tab === k} className={`btn !h-8 capitalize ${tab === k ? "btn-gold" : ""}`} onClick={() => setTab(k)}>{k}</button>
          ))}
        </div>}>
        {err && <p className="mb-3 text-xs text-bad">{err}</p>}
        {api.error ? <p className="text-[13px] text-bad">{api.error}</p>
          : !api.data ? <Skeleton h={200} />
          : <DataTable columns={cols} data={api.data.rows} emptyTitle={tab === "paid" ? "Nothing paid yet" : "No payouts here"} emptyBody="Creators appear once they are confirmed with an agreed fee." />}
      </Card>
    </div>
  );
}
