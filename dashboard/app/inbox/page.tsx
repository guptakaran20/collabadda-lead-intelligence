"use client";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { Ban, FileText, Save, Search, Sparkles } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { Card, Empty, Pill } from "@/components/ui";
import { ChannelIcon, MsgAsync, MsgStatus, SetupCard, Ticks, fmtTime, usePoll } from "@/components/messaging";

type Msg = { ok: boolean; text: string } | null;
const CHANNELS = [["", "All"], ["whatsapp", "WhatsApp"], ["email", "Email"]] as const;

function Bubble({ m }: { m: J }) {
  const reduced = !!useReducedMotion();
  const out = m.direction === "out";
  const queued = out && ["draft", "approved", "not_configured", "blocked", "failed", "sending"].includes(m.status);
  return (
    <motion.div className={`flex ${out ? "justify-end" : "justify-start"}`}
      initial={reduced ? false : { opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.25, ease: [0.22, 1, 0.36, 1] }}>
      <div className={`max-w-[78%] rounded-[16px] px-3.5 py-2.5 text-[13px] leading-relaxed ${out ? "rounded-br-[5px]" : "rounded-bl-[5px]"} ${queued ? "border border-dashed border-hair-2" : ""}`}
        style={out && !queued ? { background: "color-mix(in srgb, var(--accent) 22%, var(--card-2))" } : !out ? { background: "var(--card-2)" } : undefined}>
        {m.subject && <div className="mb-1 text-[12px] font-medium text-fg">{m.subject}</div>}
        <div className="whitespace-pre-wrap break-words">{m.body}</div>
        {m.template_name && <div className="num mt-1.5 text-[10.5px] text-dim">template: {m.template_name}</div>}
        <div className="mt-1.5 flex items-center justify-end gap-2 text-[10.5px] text-mute">
          {m.ai ? <span title="Written by AI, reviewed by you">AI</span> : null}
          {queued && <MsgStatus status={m.status} />}
          <span className="num">{fmtTime(m.sent_at || m.created_at)}</span>
          {out && !queued && <Ticks status={m.status} />}
        </div>
        {m.error && queued && <div className="mt-1 text-[11px] text-bad">{m.error}</div>}
      </div>
    </motion.div>
  );
}

function Composer({ th, tpls, onChange }: { th: J; tpls: J[]; onChange: () => void }) {
  const c = th.conversation;
  const wa = c.channel === "whatsapp";
  const open = c.window.open;
  const [mode, setMode] = useState<"template" | "text">(wa && !open ? "template" : "text");
  const [tpl, setTpl] = useState("");
  const [params, setParams] = useState<string[]>([]);
  const [body, setBody] = useState("");
  const [subject, setSubject] = useState("");
  const [goal, setGoal] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const approved = useMemo(() => tpls.filter((t) => t.status === "APPROVED" && t.sendable), [tpls]);
  const picked = approved.find((t) => `${t.name}|${t.language}` === tpl);
  const blocked = !!th.suppressed || c.opted_out;
  const textOk = !wa || open;

  useEffect(() => { setMsg(null); setMode(wa && !open ? "template" : "text"); }, [c.id, wa, open]);
  useEffect(() => { setParams(Array.from({ length: picked?.params_needed || 0 }, () => "")); }, [tpl, picked?.params_needed]);

  const preview = picked ? picked.body_text.replace(/\{\{\s*(\d+)\s*\}\}/g, (m: string, n: string) => params[Number(n) - 1] || m) : "";

  async function run(fn: () => Promise<J>, ok: string) {
    setBusy(true); setMsg(null);
    try { await fn(); setMsg({ ok: true, text: ok }); setBody(""); setGoal(""); onChange(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  const save = () => run(() => send("/api/messaging/drafts", "POST", mode === "template" && wa
    ? { conversation_id: c.id, template_name: picked?.name, language: picked?.language, params }
    : { conversation_id: c.id, body, subject }), "Saved as a draft. Approve it in the Outbox to send.");
  const aiDraft = () => run(() => send("/api/messaging/drafts/ai", "POST", { conversation_id: c.id, goal }), "AI draft saved. Review and approve it in the Outbox.");

  if (blocked)
    return (
      <div className="inset flex items-center gap-2.5 !rounded-[14px] px-4 py-3 text-[12.5px] text-mute">
        <Ban size={14} className="shrink-0 text-bad" /> {c.opted_out ? "This contact opted out. Nothing can be sent." : `Blocked: ${th.suppressed}.`}
      </div>
    );

  return (
    <div className="space-y-2.5">
      {wa && (
        <div className="flex items-center justify-between gap-2">
          <div className="flex gap-1.5">
            {(["template", "text"] as const).map((m) => (
              <button key={m} disabled={m === "text" && !textOk} onClick={() => setMode(m)}
                className={`h-7 rounded-full px-3 text-[12px] disabled:opacity-40 ${mode === m ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:text-fg"}`}>
                {m === "template" ? "Template" : "Free text"}
              </button>
            ))}
          </div>
          {open
            ? <Pill tone="ok" dot>24h window open · {c.window.hours_left}h left</Pill>
            : <Pill tone="gold" dot>window closed · templates only</Pill>}
        </div>
      )}
      {wa && mode === "template" ? (
        <>
          <select className="field w-full !max-w-none" value={tpl} onChange={(e) => setTpl(e.target.value)}>
            <option value="">{approved.length ? "Pick an approved template" : "No templates yet. Sync them in the Outbox."}</option>
            {approved.map((t) => <option key={`${t.name}|${t.language}`} value={`${t.name}|${t.language}`}>{t.name} ({t.language}, {t.category})</option>)}
          </select>
          {picked && (
            <>
              {params.map((p, i) => (
                <input key={i} className="field w-full" placeholder={`Value for {{${i + 1}}}`} value={p}
                  onChange={(e) => setParams(params.map((x, j) => (j === i ? e.target.value : x)))} />
              ))}
              <div className="inset whitespace-pre-wrap px-3.5 py-2.5 text-[12.5px] text-mute">{preview}</div>
            </>
          )}
        </>
      ) : (
        <>
          {!wa && <input className="field w-full" placeholder="Subject" maxLength={200} value={subject} onChange={(e) => setSubject(e.target.value)} />}
          <textarea className="field h-24 w-full resize-none py-2.5" placeholder={wa ? "Reply to this contact" : "Email body"} value={body} onChange={(e) => setBody(e.target.value)} />
        </>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <button className="btn btn-gold" disabled={busy || (wa && mode === "template" ? !picked || params.some((p) => !p.trim()) : !body.trim())} onClick={save}>
          <Save size={13} /> Save draft
        </button>
        <input className="field min-w-[140px] flex-1" placeholder="AI goal (optional)" maxLength={300} value={goal} onChange={(e) => setGoal(e.target.value)} />
        <button className="btn" disabled={busy || !textOk} onClick={aiDraft} title={textOk ? "Draft with AI, then review it" : "Outside the 24h window AI free text cannot be sent"}>
          <Sparkles size={13} /> AI draft
        </button>
      </div>
      {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text} {msg.ok && <Link href="/outbox" className="underline">Open Outbox</Link>}</p>}
    </div>
  );
}

export default function InboxPage() {
  const [channel, setChannel] = useState("");
  const [needs, setNeeds] = useState(false);
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const st = useApi<J>("/api/messaging/status");
  const list = useApi<J>(`/api/messaging/conversations?per_page=100${channel ? `&channel=${channel}` : ""}${needs ? "&needs_reply=true" : ""}${q.trim() ? `&q=${encodeURIComponent(q.trim())}` : ""}`);
  const th = useApi<J>(sel ? `/api/messaging/conversations/${sel}` : null);
  const tpls = useApi<J>("/api/messaging/templates");
  const bottom = useRef<HTMLDivElement>(null);
  const reloadAll = () => { list.reload?.(); th.reload?.(); st.reload?.(); };
  usePoll(reloadAll, 15000);

  useEffect(() => { bottom.current?.scrollIntoView({ block: "end" }); }, [th.data?.messages?.length, sel]);
  // ?conv=123 (from a "Message" button elsewhere) opens that conversation.
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get("conv"));
    if (id > 0) setSel(id);
  }, []);
  async function open(id: number) {
    setSel(id);
    try { await send(`/api/messaging/conversations/${id}/read`, "POST"); list.reload?.(); st.reload?.(); } catch { /* not critical */ }
  }
  async function optOut(id: number) {
    if (!confirm("Mark this contact as opted out? They are added to the do-not-contact list and no message can be sent.")) return;
    try { await send(`/api/messaging/conversations/${id}/opt-out`, "POST"); reloadAll(); } catch { /* shown by reload */ }
  }

  return (
    <MsgAsync state={st} skeleton={<div className="card h-96" />}>
      {(s: J) => (
        <div className="grid grid-cols-12 gap-4">
          <Card className="col-span-12 lg:col-span-4 xl:col-span-3" pad="p-0" menu={false}>
            <div className="space-y-2.5 border-b border-hair p-4">
              <div className="flex items-center justify-between">
                <h2 className="text-[14.5px] font-medium tracking-[-0.01em]">Inbox</h2>
                {s.unread > 0 && <Pill tone="violet" dot>{s.unread} unread</Pill>}
              </div>
              <div className="relative">
                <Search size={13} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-mute" />
                <input className="field w-full !pl-8" placeholder="Search name or number" value={q} onChange={(e) => setQ(e.target.value)} />
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {CHANNELS.map(([k, l]) => (
                  <button key={k} onClick={() => setChannel(k)}
                    className={`h-7 rounded-full px-3 text-[12px] ${channel === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:text-fg"}`}>{l}</button>
                ))}
                <button onClick={() => setNeeds(!needs)}
                  className={`h-7 rounded-full px-3 text-[12px] ${needs ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:text-fg"}`}>Needs reply</button>
              </div>
            </div>
            <div className="scroll-thin max-h-[calc(100vh-300px)] min-h-[320px] overflow-y-auto">
              <MsgAsync state={list} skeleton={<div className="h-40" />}>
                {(d: J) => d.conversations.length === 0 ? (
                  <div className="p-4"><Empty title="No conversations" body="Replies from contacts land here. Start one from the People page, or save a draft for a contact." /></div>
                ) : d.conversations.map((c: J) => (
                  <button key={c.id} onClick={() => open(c.id)}
                    className={`flex w-full items-start gap-3 border-b border-hair px-4 py-3 text-left transition-colors hover:bg-surface-2 ${sel === c.id ? "bg-surface-2" : ""}`}>
                    <span className="mt-0.5"><ChannelIcon channel={c.channel} /></span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2">
                        <span className={`truncate text-[13px] ${c.unread ? "font-semibold text-fg" : "font-medium"}`}>{c.name || c.address}</span>
                        <span className="num shrink-0 text-[10.5px] text-dim">{fmtTime(c.last_inbound_at || c.last_outbound_at)}</span>
                      </span>
                      <span className="mt-0.5 block truncate text-[12px] text-mute">{c.last_direction === "out" ? "You: " : ""}{c.preview || "No messages yet"}</span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                        {c.unread > 0 && <Pill tone="violet" dot>{c.unread} new</Pill>}
                        {c.opted_out && <Pill tone="bad">opted out</Pill>}
                        {c.drafts > 0 && <Pill tone="gold">{c.drafts} draft{c.drafts > 1 ? "s" : ""}</Pill>}
                      </span>
                    </span>
                  </button>
                ))}
              </MsgAsync>
            </div>
          </Card>

          <Card className="col-span-12 lg:col-span-8 xl:col-span-6" pad="p-0" menu={false}>
            {!sel ? (
              <div className="p-6"><Empty icon={<FileText size={18} />} title="Pick a conversation" body="Everything you send is saved as a draft first and goes out only after you approve it in the Outbox." /></div>
            ) : (
              <MsgAsync state={th} skeleton={<div className="h-96" />}>
                {(t: J) => (
                  <div className="flex min-h-[420px] flex-col">
                    <header className="flex items-center justify-between gap-3 border-b border-hair px-5 py-3.5">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2"><ChannelIcon channel={t.conversation.channel} />
                          <span className="truncate text-[14px] font-medium">{t.conversation.name || t.conversation.address}</span></div>
                        <div className="num mt-0.5 truncate text-[11px] text-mute">{t.conversation.address}{t.conversation.company ? ` · ${t.conversation.company}` : ""}</div>
                      </div>
                      <div className="flex items-center gap-2">
                        {t.conversation.opted_out && <Pill tone="bad" dot>opted out</Pill>}
                        {!t.conversation.opted_out && <button className="btn !h-8 !px-3 !text-[12px]" onClick={() => optOut(t.conversation.id)}><Ban size={12} /> Opt out</button>}
                      </div>
                    </header>
                    <div className="scroll-thin flex-1 space-y-2.5 overflow-y-auto px-5 py-4" style={{ maxHeight: "calc(100vh - 460px)", minHeight: 200 }}>
                      {t.messages.length === 0 && <p className="py-8 text-center text-xs text-mute">No messages yet.</p>}
                      {t.messages.map((m: J) => <Bubble key={m.id} m={m} />)}
                      <div ref={bottom} />
                    </div>
                    <div className="border-t border-hair p-4">
                      <MsgAsync state={tpls}>{(tp: J) => <Composer key={t.conversation.id} th={t} tpls={tp.templates} onChange={reloadAll} />}</MsgAsync>
                    </div>
                  </div>
                )}
              </MsgAsync>
            )}
          </Card>

          <div className="col-span-12 xl:col-span-3"><SetupCard st={s} /></div>
        </div>
      )}
    </MsgAsync>
  );
}
