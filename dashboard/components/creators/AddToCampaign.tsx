"use client";
import { useState } from "react";
import { send, useApi, type J } from "@/lib/api";
import { STATUS_TONE } from "@/lib/creators";
import { Pill } from "@/components/ui";
import { Dialog, Field } from "./Dialog";

/** Pick an open campaign and add the selected creators as "shortlisted". */
export function AddToCampaign({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (msg: string) => void }) {
  const list = useApi<J>("/api/campaigns");
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const campaigns: J[] = (list.data?.campaigns ?? []).filter((c: J) => c.status !== "completed" && c.status !== "cancelled");
  const target = pick || (campaigns[0] ? String(campaigns[0].id) : "");
  async function go() {
    setBusy(true); setErr("");
    try {
      const r = await send(`/api/campaigns/${target}/creators`, "POST", { ids });
      const name = campaigns.find((c) => String(c.id) === target)?.name;
      onDone(`Added ${r.added} to "${name}"${r.already_in_campaign ? ` · ${r.already_in_campaign} already in it` : ""}${r.blacklisted_skipped ? ` · ${r.blacklisted_skipped} blacklisted skipped` : ""}`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  return (
    <Dialog title="Add to campaign" sub={`${ids.length} selected creator${ids.length === 1 ? "" : "s"}`} onClose={onClose} width={440}>
      <div className="space-y-3">
        {list.loading ? <p className="text-xs text-mute">Loading campaigns...</p> : !campaigns.length ? (
          <p className="text-[13px] text-mute">No open campaigns yet. Create one on the <a className="underline" href="/campaigns">Campaigns</a> page first.</p>
        ) : (
          <Field label="Campaign">
            <select className="field !max-w-none" value={target} onChange={(e) => setPick(e.target.value)}>
              {campaigns.map((c) => <option key={c.id} value={c.id}>{c.name}{c.brand ? ` - ${c.brand.name || c.brand.domain}` : ""}</option>)}
            </select>
            <span className="mt-1"><Pill tone={STATUS_TONE[campaigns.find((c) => String(c.id) === target)?.status] ?? "mute"} dot>{campaigns.find((c) => String(c.id) === target)?.status}</Pill></span>
          </Field>
        )}
        {err && <p className="text-xs text-bad">{err}</p>}
        <div className="flex justify-end gap-2 pt-1">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-gold" disabled={busy || !target} onClick={go}>Add to campaign</button>
        </div>
      </div>
    </Dialog>
  );
}
