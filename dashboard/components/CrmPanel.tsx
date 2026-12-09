"use client";
import { useEffect, useState } from "react";
import { Save, Trash2 } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { Card, Empty, Pill } from "./ui";
import { Avatar } from "./crm";
import { dueDay, inr, STAGE_LABEL, STAGES, when } from "@/lib/crm";

const label = (s?: string | null) => (s ? STAGE_LABEL[s] ?? s : "none");

function describe(a: J): string {
  const d = a.detail || {};
  switch (a.kind) {
    case "stage": return `Stage: ${label(d.from)} → ${label(d.to)}`;
    case "owner": return `Owner: ${d.from || "none"} → ${d.to || "none"}`;
    case "deal_value": return `Deal value: ${inr(d.from)} → ${inr(d.to)}`;
    case "next_action": return d.action || d.at ? `Next action: ${d.action || "(no text)"}${d.at ? ` on ${dueDay(d.at)}` : ""}` : "Next action cleared";
    case "lost_reason": return `Lost reason: ${d.reason}`;
    case "note": return `Added a note: “${d.preview}”`;
    case "note_deleted": return "Deleted a note";
    default: return a.kind;
  }
}

/** CRM section of the lead page: stage, owner, deal value, next action, notes thread and activity timeline. */
export function CrmPanel({ leadId }: { leadId: number }) {
  const meta = useApi<J>("/api/crm/meta");
  const crm = useApi<J>(`/api/crm/leads/${leadId}`);
  const notes = useApi<J>(`/api/crm/leads/${leadId}/notes`);
  const act = useApi<J>(`/api/crm/leads/${leadId}/activity?limit=50`);
  const [value, setValue] = useState("");
  const [na, setNa] = useState("");
  const [nat, setNat] = useState("");
  const [lost, setLost] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const c = crm.data;

  useEffect(() => {
    if (!c) return;
    setValue(c.deal_value != null ? String(c.deal_value) : "");
    setNa(c.next_action || ""); setNat((c.next_action_at || "").slice(0, 10)); setLost(c.lost_reason || "");
  }, [c]);

  const refresh = () => { crm.reload?.(); notes.reload?.(); act.reload?.(); };
  async function run(fn: () => Promise<J>, ok?: string) {
    setMsg(null);
    try { await fn(); if (ok) setMsg({ ok: true, text: ok }); refresh(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  const patch = (body: J, ok?: string) => run(() => send(`/api/crm/leads/${leadId}`, "PATCH", body), ok);
  const owners: J[] = meta.data?.owners || [];
  const me = meta.data?.me;
  const dirty = !!c && (value !== (c.deal_value != null ? String(c.deal_value) : "") || na !== (c.next_action || "") || nat !== (c.next_action_at || "").slice(0, 10) || (c.crm_stage === "lost" && lost !== (c.lost_reason || "")));
  const digits = value.replace(/[^\d]/g, "");

  if (crm.error?.startsWith("404") && !c) return null; // lead missing or backend without CRM: stay quiet
  return (
    <>
      <Card className="col-span-12 @3xl:col-span-6" title="Deal" sub="Stage, owner and next step"
        right={c?.overdue ? <Pill tone="bad" dot>follow-up overdue</Pill> : undefined}>
        {!c ? <div className="h-40 animate-pulse rounded-[14px] bg-surface-2" /> : (
          <div className="space-y-3.5">
            <div className="grid gap-3 @xl:grid-cols-2">
              <label className="block"><span className="mono-label">Stage</span>
                <select className="field mt-1.5 w-full !max-w-none" value={c.crm_stage} onChange={(e) => patch({ crm_stage: e.target.value })}>
                  {STAGES.map((s) => <option key={s} value={s}>{STAGE_LABEL[s]}</option>)}
                </select></label>
              <label className="block"><span className="mono-label">Owner</span>
                <div className="mt-1.5 flex items-center gap-2">
                  <Avatar name={c.owner_name} size={28} />
                  <select className="field w-full !max-w-none" value={c.owner_id ?? ""} disabled={!owners.length}
                    onChange={(e) => patch({ owner_id: e.target.value ? Number(e.target.value) : null })}>
                    <option value="">Unassigned</option>
                    {owners.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </select>
                </div>
                {!owners.length ? <span className="mt-1 block text-[11px] text-dim">Create the first admin on the login page to assign owners.</span>
                  : me && c.owner_id !== me.id && <button type="button" className="mt-1 text-[11.5px] text-violet-hi hover:underline" onClick={() => patch({ owner_id: me.id })}>Assign to me</button>}
              </label>
            </div>
            <div className="grid gap-3 @xl:grid-cols-2">
              <label className="block"><span className="mono-label">Deal value (INR)</span>
                <input className="field num mt-1.5 w-full" inputMode="numeric" placeholder="e.g. 1250000" value={value} onChange={(e) => setValue(e.target.value)} />
                {digits && <span className="num mt-1 block text-[11px] text-mute">{inr(Number(digits))}</span>}
              </label>
              <label className="block"><span className="mono-label">Next action on</span>
                <input className="field num mt-1.5 w-full" type="date" value={nat} onChange={(e) => setNat(e.target.value)} /></label>
            </div>
            <label className="block"><span className="mono-label">Next action</span>
              <input className="field mt-1.5 w-full" maxLength={300} placeholder="e.g. Send rate card to marketing head" value={na} onChange={(e) => setNa(e.target.value)} /></label>
            {c.crm_stage === "lost" && (
              <label className="block"><span className="mono-label">Lost reason</span>
                <input className="field mt-1.5 w-full" maxLength={300} placeholder="Budget, timing, went with another agency..." value={lost} onChange={(e) => setLost(e.target.value)} /></label>
            )}
            <div className="flex items-center gap-3">
              <button className="btn btn-primary" disabled={!dirty}
                onClick={() => patch({ deal_value: digits || null, next_action: na, next_action_at: nat || null, ...(c.crm_stage === "lost" ? { lost_reason: lost } : {}) }, "Saved")}>
                <Save size={13} /> Save
              </button>
              {msg && <span className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</span>}
            </div>
          </div>
        )}
      </Card>

      <Card className="col-span-12 @3xl:col-span-6" title="Notes" sub={`${notes.data?.notes?.length ?? 0} notes`}>
        <form className="mb-4 space-y-2" onSubmit={(e) => { e.preventDefault(); if (!note.trim()) return; run(() => send(`/api/crm/leads/${leadId}/notes`, "POST", { body: note })).then(() => setNote("")); }}>
          <textarea className="field !h-auto w-full !rounded-[14px] py-2.5" rows={3} maxLength={4000} placeholder="Call summary, objections, what they asked for..." value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn !h-8" disabled={!note.trim()}>Add note</button>
        </form>
        {!notes.data?.notes?.length ? <Empty title="No notes yet" body="Write down what was said so the whole team can pick up the thread." /> : (
          <ul className="scroll-thin max-h-[340px] space-y-2 overflow-y-auto pr-1">
            {notes.data.notes.map((n: J) => (
              <li key={n.id} className="inset group px-3.5 py-2.5">
                <div className="flex items-center gap-2">
                  <Avatar name={n.user_name} size={20} />
                  <span className="text-[12px] font-medium">{n.user_name || "Team"}</span>
                  <span className="num text-[10.5px] text-dim">{when(n.created_at)}</span>
                  <button className="icon-btn sm ml-auto opacity-0 transition-opacity focus-visible:opacity-100 group-hover:opacity-100" aria-label="Delete note" title="Delete note"
                    onClick={() => run(() => send(`/api/crm/notes/${n.id}`, "DELETE"))}><Trash2 size={12} /></button>
                </div>
                <p className="mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-relaxed">{n.body}</p>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="col-span-12" title="Activity" sub="Every stage, owner and value change">
        {!act.data?.activity?.length ? <Empty title="No activity yet" body="Changes to the deal and notes show up here." /> : (
          <ol className="relative space-y-3 border-l border-hair-2 pl-5">
            {act.data.activity.map((a: J) => (
              <li key={a.id} className="relative text-[12.5px]">
                <span className="absolute -left-[25px] top-1.5 h-2 w-2 rounded-full bg-[var(--accent)]" />
                <span>{describe(a)}</span>
                <span className="num ml-2 text-[10.5px] text-dim">{a.user_name || "system"} · {when(a.created_at)}</span>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </>
  );
}
