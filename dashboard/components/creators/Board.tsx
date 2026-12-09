"use client";
import { useState } from "react";
import { Check, ChevronDown, ChevronUp, Copy, ExternalLink, MessageSquare, Save, Trash2 } from "lucide-react";
import { send, type J } from "@/lib/api";
import { safeUrl } from "@/lib/format";
import { COMMITTED, STAGES, STAGE_COLOR, STAGE_LABEL, avatarColor, cnum, erColor, igUrl, initials, inr, ytUrl } from "@/lib/creators";
import { Field } from "./Dialog";
import { QueueDraft } from "@/components/MessageActions";

const METRICS = ["views", "likes", "comments", "shares", "saves", "clicks", "conversions"] as const;

function CopyBtn({ text }: { text: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button className="btn !h-8" onClick={async () => { try { await navigator.clipboard.writeText(text); setOk(true); setTimeout(() => setOk(false), 1500); } catch { /* clipboard blocked */ } }}>
      {ok ? <Check size={13} /> : <Copy size={13} />} {ok ? "Copied" : "Copy"}
    </button>
  );
}

function Editor({ cid, row, onSaved, onRemoved }: { cid: number; row: J; onSaved: () => void; onRemoved: () => void }) {
  const init: Record<string, string> = {};
  for (const k of [...METRICS, "agreed_fee", "deliverables", "content_due", "content_url", "post_url", "notes"]) init[k] = row[k] == null ? "" : String(row[k]);
  const [f, setF] = useState(init);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [draft, setDraft] = useState<J | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v }));
  async function save() {
    setBusy(true); setMsg(null);
    const body: J = {};
    for (const k of [...METRICS, "agreed_fee"]) body[k] = f[k].trim() === "" ? null : Number(f[k].replace(/,/g, ""));
    for (const k of ["deliverables", "content_due", "content_url", "post_url", "notes"]) body[k] = f[k].trim() || null;
    try { await send(`/api/campaigns/${cid}/creators/${row.creator_id}`, "PATCH", body); setMsg({ ok: true, text: "Saved" }); onSaved(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function outreach() {
    setBusy(true); setMsg(null);
    try { setDraft(await send(`/api/campaigns/${cid}/outreach`, "POST", { creator_id: row.creator_id })); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  const inp = (k: string, label: string, extra: J = {}) => (
    <Field label={label} key={k}><input className="field !h-8 !max-w-none !px-2.5 !text-[12px]" value={f[k]} onChange={(e) => set(k, e.target.value)} {...extra} /></Field>
  );
  return (
    <div className="mt-3 space-y-3 border-t border-hair pt-3" onClick={(e) => e.stopPropagation()}>
      <div className="grid grid-cols-2 gap-2">
        {inp("agreed_fee", "Agreed fee ₹", { inputMode: "numeric" })}
        {inp("content_due", "Content due", { type: "date" })}
        <div className="col-span-2">{inp("deliverables", "Deliverables", { placeholder: "1 reel + 2 stories" })}</div>
        <div className="col-span-2">{inp("content_url", "Draft / content link", { placeholder: "https://" })}</div>
        <div className="col-span-2">{inp("post_url", "Live post link", { placeholder: "https://" })}</div>
      </div>
      <div className="eyebrow">Post metrics</div>
      <div className="grid grid-cols-3 gap-2">{METRICS.map((m) => inp(m, m, { inputMode: "numeric" }))}</div>
      {inp("notes", "Notes")}
      {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
      <div className="flex flex-wrap gap-1.5">
        <button className="btn btn-gold !h-8" disabled={busy} onClick={save}><Save size={13} /> Save</button>
        <button className="btn !h-8" disabled={busy} onClick={outreach}><MessageSquare size={13} /> Draft message</button>
        <button className="btn !h-8" onClick={async () => { if (window.confirm("Remove this creator from the campaign?")) { await send(`/api/campaigns/${cid}/creators/${row.creator_id}`, "DELETE"); onRemoved(); } }}><Trash2 size={13} /> Remove</button>
      </div>
      {draft && (
        <div className="space-y-2">
          <textarea className="field !max-w-none h-36 py-2 text-[12.5px]" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />
          <div className="flex items-center justify-between gap-2">
            <span className="num text-[11px] text-mute">{draft.text.length} chars{draft.ai_used ? " · AI draft" : " · template"} · not sent · copy it, or queue it for approval</span>
            <CopyBtn text={draft.text} />
          </div>
          <QueueDraft type="creator" id={row.creator_id} text={draft.text} />
          {draft.note && <p className="text-[11px] text-mute">{draft.note}</p>}
        </div>
      )}
    </div>
  );
}

/** Pipeline board: one column per stage, native HTML5 drag-and-drop to move a creator between stages. */
export function Board({ cid, rows, onChanged }: { cid: number; rows: J[]; onChanged: () => void }) {
  const [over, setOver] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [err, setErr] = useState("");
  async function move(creatorId: number, stage: string) {
    const cur = rows.find((r) => r.creator_id === creatorId);
    if (!cur || cur.stage === stage) return;
    setErr("");
    try { await send(`/api/campaigns/${cid}/creators/${creatorId}`, "PATCH", { stage }); onChanged(); }
    catch (e) { setErr((e as Error).message); }
  }
  return (
    <div>
      {err && <p className="mb-2 text-xs text-bad">{err}</p>}
      <div className="scroll-thin flex gap-3 overflow-x-auto pb-3">
        {STAGES.map((s) => {
          const list = rows.filter((r) => r.stage === s);
          const fees = list.reduce((a, r) => a + (r.agreed_fee || 0), 0);
          return (
            <div key={s} className={`w-[270px] shrink-0 rounded-[18px] border p-3 transition-colors ${over === s ? "border-[var(--accent)] bg-surface-2" : "border-hair bg-surface"}`}
              onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = "move"; if (over !== s) setOver(s); }}
              onDragLeave={() => setOver((o) => (o === s ? null : o))}
              onDrop={(e) => { e.preventDefault(); setOver(null); const id = Number(e.dataTransfer.getData("text/plain")); if (id) move(id, s); }}>
              <div className="mb-3 flex items-center justify-between px-1">
                <span className="flex items-center gap-2 text-[12.5px] font-medium"><span className="h-2 w-2 rounded-full" style={{ background: STAGE_COLOR[s] }} />{STAGE_LABEL[s]}</span>
                <span className="num text-[11px] text-mute">{list.length}{fees && COMMITTED.has(s) ? ` · ${inr(fees)}` : ""}</span>
              </div>
              <div className="min-h-[60px] space-y-2">
                {list.map((r) => {
                  const ig = safeUrl(igUrl(r.instagram_handle)), yt = safeUrl(ytUrl(r)), post = safeUrl(r.post_url);
                  return (
                    <div key={r.creator_id} draggable onDragStart={(e) => { e.dataTransfer.setData("text/plain", String(r.creator_id)); e.dataTransfer.effectAllowed = "move"; }}
                      className="inset cursor-grab !rounded-[14px] p-3 active:cursor-grabbing">
                      <div className="flex items-center gap-2.5">
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[10.5px] font-medium text-white"
                          style={{ background: `linear-gradient(140deg, color-mix(in srgb, ${avatarColor(r.creator_name)} 70%, white), ${avatarColor(r.creator_name)})` }}>{initials(r.creator_name)}</span>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] font-medium">{r.creator_name}</div>
                          <div className="truncate text-[11px] text-mute">
                            {ig ? <a className="hover:text-fg hover:underline" href={ig} target="_blank" rel="noopener noreferrer">@{r.instagram_handle}</a> : yt ? <a className="hover:text-fg hover:underline" href={yt} target="_blank" rel="noopener noreferrer">{r.youtube_handle || "YouTube"}</a> : "-"}
                          </div>
                        </div>
                        <button className="icon-btn sm" aria-label={open === r.creator_id ? "Collapse" : "Edit details"} onClick={() => setOpen(open === r.creator_id ? null : r.creator_id)}>
                          {open === r.creator_id ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                        </button>
                      </div>
                      <div className="num mt-2 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-mute">
                        <span>{cnum(r.followers)}</span>
                        {r.engagement_rate != null && <span style={{ color: erColor(r.engagement_rate, r.tier) }}>ER {r.engagement_rate}%</span>}
                        <span className="text-fg">{r.agreed_fee ? inr(r.agreed_fee) : r.rate_reel ? `~${inr(r.rate_reel)}` : "no fee"}</span>
                        {r.views ? <span>{cnum(r.views)} views</span> : null}
                        {post && <a href={post} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} aria-label="Open post"><ExternalLink size={11} /></a>}
                      </div>
                      {r.deliverables && <div className="mt-1.5 truncate text-[11px] text-dim" title={r.deliverables}>{r.deliverables}</div>}
                      {open === r.creator_id && <Editor key={r.creator_id + ":" + r.stage} cid={cid} row={r} onSaved={onChanged} onRemoved={() => { setOpen(null); onChanged(); }} />}
                    </div>
                  );
                })}
                {!list.length && <div className="rounded-[12px] border border-dashed border-hair px-3 py-4 text-center text-[11px] text-dim">Drop here</div>}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
