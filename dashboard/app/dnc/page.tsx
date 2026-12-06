"use client";
import { useState } from "react";
import { Ban, Plus, Trash2 } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { BigNum, Card, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { ProspectAsync } from "@/components/prospect";
import { date, n0 } from "@/lib/format";

const HINT: Record<string, string> = {
  email: "name@brand.com", domain: "brand.com (blocks every address and person at that company)", phone: "+91 98765 43210",
};

export default function DncPage() {
  const state = useApi<J>("/api/suppression");
  const [kind, setKind] = useState("email");
  const [value, setValue] = useState("");
  const [reason, setReason] = useState("");
  const [err, setErr] = useState("");
  const [ok, setOk] = useState("");

  async function add() {
    if (!value.trim()) return;
    try {
      const r = await send("/api/suppression", "POST", { kind, value: value.trim(), reason: reason.trim() });
      setErr(""); setOk(r.added ? "Added" : "Already on the list"); setValue(""); setReason(""); state.reload?.();
    } catch (e) { setErr((e as Error).message); setOk(""); }
  }
  async function remove(r: J) {
    if (!window.confirm(`Remove ${r.label} from the do-not-contact list? They can then appear in exports and the LinkedIn queue again.`)) return;
    try { await send(`/api/suppression/${r.id}`, "DELETE"); state.reload?.(); } catch (e) { setErr((e as Error).message); }
  }
  const columns = [
    { id: "kind", header: "Type", cell: ({ row }: J) => <Pill tone={row.original.kind === "domain" ? "pink" : row.original.kind === "person" ? "violet" : "sky"}>{row.original.kind}</Pill> },
    { id: "value", header: "Value", cell: ({ row }: J) => <span className="num text-[12.5px]">{row.original.label}</span> },
    { id: "reason", header: "Reason", cell: ({ row }: J) => <span className="block max-w-[320px] truncate text-xs text-mute" title={row.original.reason || ""}>{row.original.reason || "-"}</span> },
    { id: "added", header: "Added", cell: ({ row }: J) => <span className="num text-xs text-mute">{date(row.original.added_at)}</span> },
    { id: "rm", header: "", enableSorting: false, cell: ({ row }: J) => (
      <button className="icon-btn sm" onClick={() => remove(row.original)} aria-label="Remove" title="Remove from list"><Trash2 size={12} /></button>
    ) },
  ];
  return (
    <ProspectAsync state={state} skeleton={<div className="card h-96" />}>
      {(d) => {
        const by = (k: string) => d.items.filter((x: J) => x.kind === k).length;
        return (
          <div className="grid grid-cols-12 items-start gap-4">
            <Card className="col-span-12 lg:col-span-4" title="Add to do-not-contact" sub="Excluded from CSV exports and the LinkedIn queue" menu={false}
              right={<span className="text-bad"><Ban size={16} /></span>}>
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); add(); }}>
                <label className="flex flex-col gap-1"><span className="eyebrow">Type</span>
                  <select className="field !max-w-none" value={kind} onChange={(e) => setKind(e.target.value)}>
                    <option value="email">Email address</option><option value="domain">Domain</option><option value="phone">Phone number</option>
                  </select></label>
                <label className="flex flex-col gap-1"><span className="eyebrow">Value</span>
                  <input className="field" placeholder={HINT[kind]} value={value} onChange={(e) => setValue(e.target.value)} /></label>
                <label className="flex flex-col gap-1"><span className="eyebrow">Reason (optional)</span>
                  <input className="field" placeholder="e.g. asked to be removed" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
                <button className="btn btn-gold w-full" type="submit" disabled={!value.trim()}><Plus size={13} /> Add</button>
                {err && <p className="text-xs text-bad">{err}</p>}
                {ok && !err && <p className="text-xs text-ok">{ok}</p>}
              </form>
              <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-4">
                <div className="col-span-2"><div className="mono-label">Total entries</div><BigNum value={d.total} size={34} /></div>
                <Stat label="Emails" value={n0(by("email"))} /><Stat label="Domains" value={n0(by("domain"))} />
                <Stat label="Phones" value={n0(by("phone"))} /><Stat label="People" value={n0(by("person"))} />
              </div>
            </Card>
            <Card className="col-span-12 lg:col-span-8" title={`${n0(d.total)} entries`} sub="Matches are flagged on leads, people and contacts" menu={false}>
              <DataTable columns={columns} data={d.items} pageSize={25} emptyTitle="Nobody is blocked yet"
                emptyBody="Add an email, domain or phone above, or tick people on the People page and choose Do not contact." />
            </Card>
          </div>
        );
      }}
    </ProspectAsync>
  );
}
