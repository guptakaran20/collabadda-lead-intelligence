"use client";
import { useState } from "react";
import { Check, Pencil, RefreshCw, Send, X } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { Card, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { Modal } from "@/components/prospect";
import { ChannelIcon, MsgAsync, MsgStatus, SetupCard, fmtTime, usePoll } from "@/components/messaging";

type Msg = { ok: boolean; text: string } | null;
const TABS = [["draft", "Drafts"], ["approved", "Approved"], ["sent,delivered,read", "Sent"], ["failed,blocked,not_configured", "Needs attention"], ["", "All"]] as const;
const BULK_CAP = 50;

function EditDialog({ m, onClose, onDone }: { m: J; onClose: () => void; onDone: () => void }) {
  const [body, setBody] = useState<string>(m.template_name ? "" : m.body || "");
  const [subject, setSubject] = useState<string>(m.subject || "");
  const [params, setParams] = useState<string[]>(m.params || []);
  const [err, setErr] = useState("");
  async function save() {
    try {
      await send(`/api/messaging/messages/${m.id}`, "PATCH", m.template_name ? { params } : { body, subject });
      onDone();
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <Modal title="Edit message" sub={`${m.recipient_name || m.address} · saving puts it back to draft`} onClose={onClose}>
      <div className="space-y-2.5">
        {m.template_name ? (
          <>
            <div className="num text-[11px] text-mute">template: {m.template_name}</div>
            {params.map((p, i) => <input key={i} className="field w-full" placeholder={`Value for {{${i + 1}}}`} value={p} onChange={(e) => setParams(params.map((x, j) => (j === i ? e.target.value : x)))} />)}
          </>
        ) : (
          <>
            {m.channel === "email" && <input className="field w-full" placeholder="Subject" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />}
            <textarea className="field h-36 w-full resize-none py-2.5" value={body} onChange={(e) => setBody(e.target.value)} />
          </>
        )}
        {err && <p className="text-xs text-bad">{err}</p>}
        <button className="btn btn-gold" onClick={save}>Save changes</button>
      </div>
    </Modal>
  );
}

export default function OutboxPage() {
  const [tab, setTab] = useState<string>("draft");
  const [sel, setSel] = useState<Set<number>>(new Set());
  const [edit, setEdit] = useState<J | null>(null);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);
  const st = useApi<J>("/api/messaging/status");
  const list = useApi<J>(`/api/messaging/messages?per_page=300${tab ? `&status=${encodeURIComponent(tab)}` : ""}`);
  const reload = () => { st.reload?.(); list.reload?.(); setSel(new Set()); };
  usePoll(() => { st.reload?.(); list.reload?.(); }, 20000);

  async function act(fn: () => Promise<J>, ok: (r: J) => string) {
    setBusy(true); setMsg(null);
    try { const r = await fn(); setMsg({ ok: true, text: ok(r) }); reload(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  const approveSel = () => act(() => send("/api/messaging/messages/approve", "POST", { ids: [...sel] }),
    (r) => `Approved ${r.approved}${r.blocked ? ` · ${r.blocked} blocked (opted out / do-not-contact)` : ""}${r.skipped ? ` · ${r.skipped} skipped` : ""}`);
  const sendNow = () => act(() => send("/api/messaging/send-approved", "POST", { limit: 20 }),
    (r) => `Sent ${r.sent}${r.deferred_cap ? ` · ${r.deferred_cap} waiting for tomorrow's cap` : ""}${r.not_configured ? ` · ${r.not_configured} not sent (channel not configured)` : ""}${r.blocked ? ` · ${r.blocked} blocked` : ""}${r.failed ? ` · ${r.failed} failed` : ""}`);
  const syncTpl = () => act(() => send("/api/messaging/templates/sync", "POST"), (r) => `Synced ${r.synced} templates (${r.approved} approved)`);
  const one = (id: number, what: "approve" | "reject" | "requeue", label: string) => act(() => send(`/api/messaging/messages/${id}/${what}`, "POST"), () => label);

  const toggle = (id: number) => setSel((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const columns = (rows: J[]) => {
    const drafts = rows.filter((r) => r.status === "draft").map((r) => r.id);
    return [
      { id: "sel", header: () => (
        <input type="checkbox" aria-label="Select all drafts" disabled={!drafts.length}
          checked={drafts.length > 0 && drafts.slice(0, BULK_CAP).every((i) => sel.has(i))}
          onChange={(e) => setSel(e.target.checked ? new Set(drafts.slice(0, BULK_CAP)) : new Set())} />
      ), enableSorting: false, cell: ({ row }: J) => row.original.status === "draft"
        ? <input type="checkbox" aria-label="Select" checked={sel.has(row.original.id)} onChange={() => toggle(row.original.id)} /> : null },
      { id: "to", header: "Recipient", accessorFn: (r: J) => r.recipient_name || r.address, cell: ({ row }: J) => {
        const m = row.original;
        return (
          <div className="flex min-w-[160px] items-start gap-2.5">
            <span className="mt-0.5"><ChannelIcon channel={m.channel} /></span>
            <div className="min-w-0">
              <div className="truncate font-medium text-fg">{m.recipient_name || m.address}</div>
              <div className="num truncate text-[11px] text-mute">{m.address}{m.company && m.company !== m.recipient_name ? ` · ${m.company}` : ""}</div>
            </div>
          </div>
        );
      } },
      { id: "msg", header: "Message", enableSorting: false, cell: ({ row }: J) => {
        const m = row.original;
        return (
          <div className="min-w-[260px] max-w-[460px]">
            {m.subject && <div className="text-[12px] font-medium">{m.subject}</div>}
            <div className="line-clamp-3 whitespace-pre-wrap text-[12px] text-mute" title={m.body}>{m.body}</div>
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              {m.template_name && <span className="num text-[10.5px] text-dim">template: {m.template_name}</span>}
              {m.category && <Pill tone="mute">{m.category}</Pill>}
              {m.ai ? <Pill tone="violet">AI</Pill> : null}
            </div>
          </div>
        );
      } },
      { id: "status", header: "Status", accessorKey: "status", cell: ({ row }: J) => {
        const m = row.original;
        return (
          <div className="min-w-[110px] space-y-1">
            <MsgStatus status={m.status} />
            {m.error && <div className="max-w-[200px] text-[11px] leading-snug text-bad">{m.error}</div>}
            <div className="num text-[10.5px] text-dim">{m.approved_by ? `by ${m.approved_by} · ` : ""}{fmtTime(m.sent_at || m.approved_at || m.created_at)}</div>
          </div>
        );
      } },
      { id: "actions", header: "", enableSorting: false, cell: ({ row }: J) => {
        const m = row.original;
        return (
          <div className="flex gap-1.5">
            {m.status === "draft" && <button className="icon-btn sm" title="Approve" aria-label="Approve" disabled={busy} onClick={() => one(m.id, "approve", "Approved")}><Check size={13} /></button>}
            {["draft", "approved", "not_configured"].includes(m.status) && <button className="icon-btn sm" title="Edit" aria-label="Edit" onClick={() => setEdit(m)}><Pencil size={12} /></button>}
            {["failed", "not_configured"].includes(m.status) && <button className="icon-btn sm" title="Back to drafts" aria-label="Back to drafts" onClick={() => one(m.id, "requeue", "Moved back to drafts")}><RefreshCw size={12} /></button>}
            {["draft", "approved", "failed", "not_configured"].includes(m.status) && <button className="icon-btn sm" title="Reject" aria-label="Reject" onClick={() => one(m.id, "reject", "Rejected")}><X size={13} /></button>}
          </div>
        );
      } },
    ];
  };

  return (
    <MsgAsync state={st} skeleton={<div className="card h-96" />}>
      {(s: J) => (
        <div className="space-y-4">
          <div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12 xl:col-span-8" title="Approval queue" sub="Nothing is sent until you approve it"
              right={s.queue.not_configured > 0 ? <Pill tone="gold" dot>{s.queue.not_configured} waiting for setup</Pill> : undefined}>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <Stat label="Drafts" value={s.queue.draft} tone={s.queue.draft ? "var(--warn)" : undefined} />
                <Stat label="Approved, unsent" value={s.queue.approved} tone={s.queue.approved ? "var(--accent-2)" : undefined} />
                <Stat label="WhatsApp today" value={`${s.whatsapp.sent_today} / ${s.whatsapp.cap}`} />
                <Stat label="Email today" value={`${s.email.sent_today} / ${s.email.cap}`} />
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2">
                <button className="btn btn-gold" disabled={busy || !sel.size} onClick={approveSel}><Check size={13} /> Approve selected ({sel.size})</button>
                <button className="btn" disabled={busy || !s.queue.approved} onClick={sendNow}><Send size={13} /> Send approved now</button>
                <button className="btn" disabled={busy || !s.whatsapp.can_sync_templates} onClick={syncTpl} title={s.whatsapp.can_sync_templates ? "" : "Set WA_WABA_ID and WA_ACCESS_TOKEN"}><RefreshCw size={13} /> Sync templates</button>
                <span className="text-[11px] text-dim">Bulk approve is capped at {BULK_CAP}. Sending respects the daily caps.</span>
              </div>
              {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
            </Card>
            <div className="col-span-12 xl:col-span-4"><SetupCard st={s} /></div>
          </div>

          <Card title="Messages" sub="Review, edit, approve or reject" menu={false}
            right={(
              <div className="flex flex-wrap items-center gap-1.5">
                {TABS.map(([k, l]) => (
                  <button key={k} onClick={() => { setTab(k); setSel(new Set()); }}
                    className={`h-8 rounded-full px-3.5 text-[12.5px] ${tab === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>{l}</button>
                ))}
              </div>
            )}>
            <MsgAsync state={list} skeleton={<div className="h-40" />}>
              {(d: J) => <DataTable columns={columns(d.messages)} data={d.messages} pageSize={25} emptyTitle="Nothing here" emptyBody="Drafts from the Inbox, AI drafts and sequences appear here for approval." />}
            </MsgAsync>
          </Card>
          {edit && <EditDialog m={edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); reload(); }} />}
        </div>
      )}
    </MsgAsync>
  );
}
