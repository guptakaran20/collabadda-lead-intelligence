"use client";
import { useState } from "react";
import { Archive, Plus, Square, Trash2, Users, Zap } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { Card, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { ChannelIcon, MsgAsync, SetupCard, fmtTime } from "@/components/messaging";

type Msg = { ok: boolean; text: string } | null;
type Step = { delay_days: string; template: string; params: string[]; body: string; subject: string; category: string };
const blank = (first: boolean): Step => ({ delay_days: first ? "0" : "3", template: "", params: [], body: "", subject: "", category: "" });
const EN_TONE: Record<string, "ok" | "violet" | "mute"> = { active: "violet", completed: "ok", stopped: "mute" };

function Builder({ tpls, onCreated }: { tpls: J[]; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [channel, setChannel] = useState<"whatsapp" | "email">("whatsapp");
  const [steps, setSteps] = useState<Step[]>([blank(true)]);
  const [stopOnReply, setStopOnReply] = useState(true);
  const [auto, setAuto] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const approved = tpls.filter((t) => t.status === "APPROVED" && t.sendable);
  const set = (i: number, patch: Partial<Step>) => setSteps(steps.map((s, j) => (j === i ? { ...s, ...patch } : s)));

  async function create() {
    setMsg(null);
    const body = {
      name, channel, stop_on_reply: stopOnReply, auto_approve_followups: auto,
      steps: steps.map((s) => ({
        delay_days: Number(s.delay_days) || 0, category: s.category || undefined,
        ...(channel === "whatsapp" && s.template ? (() => { const [n, l] = s.template.split("|"); return { template_name: n, language: l, params: s.params }; })() : {}),
        ...(s.body ? { body: s.body } : {}), ...(channel === "email" ? { subject: s.subject } : {}),
      })),
    };
    try {
      await send("/api/messaging/sequences", "POST", body);
      setMsg({ ok: true, text: "Sequence created." }); setName(""); setSteps([blank(true)]); onCreated();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  return (
    <Card title="New sequence" sub="Follow-ups become drafts when due; you still approve them">
      <div className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <input className="field min-w-[200px] flex-1" placeholder="Name, e.g. Beauty brands intro" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          <select className="field" value={channel} onChange={(e) => { setChannel(e.target.value as "whatsapp" | "email"); setSteps([blank(true)]); }}>
            <option value="whatsapp">WhatsApp</option><option value="email">Email</option>
          </select>
        </div>
        {steps.map((s, i) => (
          <div key={i} className="inset space-y-2 px-3.5 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="mono-label">Step {i + 1}</span>
              <label className="flex items-center gap-1.5 text-[12px] text-mute">{i === 0 ? "start after" : "wait"}
                <input className="field w-16 !px-2 text-center" type="number" min={0} max={120} step="0.5" value={s.delay_days} onChange={(e) => set(i, { delay_days: e.target.value })} /> days
              </label>
              {steps.length > 1 && <button className="icon-btn sm ml-auto" aria-label="Remove step" onClick={() => setSteps(steps.filter((_, j) => j !== i))}><Trash2 size={12} /></button>}
            </div>
            {channel === "whatsapp" && (
              <select className="field w-full !max-w-none" value={s.template} onChange={(e) => {
                const t = approved.find((x) => `${x.name}|${x.language}` === e.target.value);
                set(i, { template: e.target.value, params: Array.from({ length: t?.params_needed || 0 }, (_, k) => (k === 0 ? "{first_name}" : k === 1 ? "{company}" : "")) });
              }}>
                <option value="">{i === 0 ? "Pick an approved template (required)" : "Free text (only inside the 24h window) or pick a template"}</option>
                {approved.map((t) => <option key={`${t.name}|${t.language}`} value={`${t.name}|${t.language}`}>{t.name} ({t.language})</option>)}
              </select>
            )}
            {channel === "whatsapp" && s.template && s.params.map((p, k) => (
              <input key={k} className="field w-full" placeholder={`Value for {{${k + 1}}}. Use {first_name} or {company}`} value={p}
                onChange={(e) => set(i, { params: s.params.map((x, j) => (j === k ? e.target.value : x)) })} />
            ))}
            {channel === "email" && <input className="field w-full" placeholder="Subject" maxLength={200} value={s.subject} onChange={(e) => set(i, { subject: e.target.value })} />}
            {(channel === "email" || !s.template || i > 0) && (
              <textarea className="field h-20 w-full resize-none py-2" placeholder="Message. Use {first_name} and {company}."
                value={s.body} onChange={(e) => set(i, { body: e.target.value })} disabled={channel === "whatsapp" && !!s.template} />
            )}
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <button className="btn !h-8" disabled={steps.length >= 10} onClick={() => setSteps([...steps, blank(false)])}><Plus size={13} /> Add step</button>
          <label className="flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={stopOnReply} onChange={(e) => setStopOnReply(e.target.checked)} /> Stop when they reply</label>
          <label className="flex items-center gap-2 text-[12.5px] text-mute"><input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} /> Auto-approve follow-ups (step 2+)</label>
        </div>
        {auto && <p className="text-[11.5px] text-[var(--warn)]">Follow-ups will then be sent without a human check, still within the daily caps. Leave this off while you are starting out.</p>}
        <button className="btn btn-gold" disabled={!name.trim()} onClick={create}><Zap size={13} /> Create sequence</button>
        {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
      </div>
    </Card>
  );
}

function EnrollCard({ seqs, onDone }: { seqs: J[]; onDone: () => void }) {
  const lists = useApi<J>("/api/lists");
  const [seq, setSeq] = useState("");
  const [src, setSrc] = useState<"list" | "ids">("list");
  const [listId, setListId] = useState("");
  const [kind, setKind] = useState("person");
  const [ids, setIds] = useState("");
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);

  async function enroll() {
    setBusy(true); setMsg(null);
    try {
      const parsed = ids.split(/[\s,;]+/).filter(Boolean).map(Number);
      if (src === "ids" && (!parsed.length || parsed.some((n) => !Number.isInteger(n)))) throw new Error("Enter numeric ids separated by commas");
      const body = src === "list" ? { list_id: Number(listId) } : { recipients: parsed.map((id) => ({ type: kind, id })) };
      const r = await send(`/api/messaging/sequences/${seq}/enroll`, "POST", body);
      setMsg({ ok: true, text: `Enrolled ${r.enrolled} · ${r.suppressed} do-not-contact · ${r.no_address} no phone/email · ${r.already_enrolled} already in` });
      onDone();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  const ready = seq && (src === "list" ? listId : ids.trim());
  return (
    <Card title="Enroll contacts" sub="From a list or a selection of ids">
      <div className="space-y-2.5">
        <select className="field w-full !max-w-none" value={seq} onChange={(e) => setSeq(e.target.value)}>
          <option value="">Pick a sequence</option>
          {seqs.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.channel})</option>)}
        </select>
        <div className="flex gap-1.5">
          {(["list", "ids"] as const).map((m) => (
            <button key={m} onClick={() => setSrc(m)} className={`h-7 rounded-full px-3 text-[12px] ${src === m ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:text-fg"}`}>{m === "list" ? "From a list" : "By ids"}</button>
          ))}
        </div>
        {src === "list" ? (
          <select className="field w-full !max-w-none" value={listId} onChange={(e) => setListId(e.target.value)}>
            <option value="">{lists.data?.lists?.length ? "Pick a list" : "No lists yet (create one on the Lists page)"}</option>
            {(lists.data?.lists || []).map((l: J) => <option key={l.id} value={l.id}>{l.name} ({l.kind}, {l.count})</option>)}
          </select>
        ) : (
          <div className="flex gap-2">
            <select className="field" value={kind} onChange={(e) => setKind(e.target.value)}><option value="person">People ids</option><option value="lead">Company ids</option><option value="creator">Creator ids</option></select>
            <input className="field flex-1" placeholder="12, 15, 40" value={ids} onChange={(e) => setIds(e.target.value)} />
          </div>
        )}
        <button className="btn btn-gold" disabled={busy || !ready} onClick={enroll}><Users size={13} /> Enroll</button>
        {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
        <p className="text-[11.5px] leading-relaxed text-mute">Do-not-contact and opted-out contacts are skipped. People use their saved phone or email.</p>
      </div>
    </Card>
  );
}

export default function SequencesPage() {
  const [filter, setFilter] = useState("");
  const [msg, setMsg] = useState<Msg>(null);
  const st = useApi<J>("/api/messaging/status");
  const seqs = useApi<J>("/api/messaging/sequences");
  const enr = useApi<J>(`/api/messaging/enrollments?per_page=200${filter ? `&status=${filter}` : ""}`);
  const tpls = useApi<J>("/api/messaging/templates");
  const reload = () => { seqs.reload?.(); enr.reload?.(); st.reload?.(); };

  async function act(fn: () => Promise<J>, ok: (r: J) => string) {
    try { const r = await fn(); setMsg({ ok: true, text: ok(r) }); reload(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  const tick = () => act(() => send("/api/messaging/tick", "POST"), (r) => `${r.drafted} draft(s) created · ${r.stopped} stopped · ${r.completed} completed`);

  const seqCols = [
    { id: "name", header: "Sequence", accessorKey: "name", cell: ({ row }: J) => (
      <div className="flex min-w-[170px] items-center gap-2.5"><ChannelIcon channel={row.original.channel} />
        <div><div className="font-medium text-fg">{row.original.name}</div>
          <div className="text-[11px] text-mute">{row.original.steps.length} step{row.original.steps.length > 1 ? "s" : ""} · {row.original.stop_on_reply ? "stops on reply" : "keeps going after reply"}</div></div></div>
    ) },
    { id: "steps", header: "Timeline", enableSorting: false, cell: ({ row }: J) => (
      <div className="flex max-w-[320px] flex-wrap gap-1">
        {row.original.steps.map((s: J, i: number) => <Pill key={i} tone="mute">{i === 0 ? "" : `+${s.delay_days}d `}{s.template_name || "text"}</Pill>)}
      </div>
    ) },
    { id: "enr", header: "Enrolled", enableSorting: false, cell: ({ row }: J) => {
      const e = row.original.enrollments || {};
      return <span className="num text-[12px]">{e.active || 0} active · {e.completed || 0} done · {e.stopped || 0} stopped</span>;
    } },
    { id: "auto", header: "Follow-ups", enableSorting: false, cell: ({ row }: J) => row.original.auto_approve_followups ? <Pill tone="gold" dot>auto-approved</Pill> : <Pill tone="ok" dot>need approval</Pill> },
    { id: "x", header: "", enableSorting: false, cell: ({ row }: J) => (
      <button className="icon-btn sm" title="Archive (stops active enrollments)" aria-label="Archive"
        onClick={() => confirm("Archive this sequence and stop its active enrollments?") && act(() => send(`/api/messaging/sequences/${row.original.id}`, "DELETE"), () => "Archived")}><Archive size={12} /></button>
    ) },
  ];
  const enrCols = [
    { id: "who", header: "Contact", accessorFn: (r: J) => r.recipient_name || r.address, cell: ({ row }: J) => (
      <div className="min-w-[150px]"><div className="font-medium text-fg">{row.original.recipient_name || row.original.address}</div>
        <div className="num text-[11px] text-mute">{row.original.address}</div></div>
    ) },
    { id: "seq", header: "Sequence", accessorKey: "sequence_name" },
    { id: "step", header: "Step", accessorKey: "step", cell: ({ row }: J) => <span className="num">{Math.min(row.original.step + 1, row.original.steps_total)} / {row.original.steps_total}</span> },
    { id: "status", header: "Status", accessorKey: "status", cell: ({ row }: J) => (
      <div><Pill tone={EN_TONE[row.original.status] ?? "mute"} dot>{row.original.status}</Pill>
        {row.original.stop_reason && <div className="mt-1 max-w-[220px] text-[11px] text-mute">{row.original.stop_reason}</div>}</div>
    ) },
    { id: "next", header: "Next step", accessorKey: "next_run_at", cell: ({ row }: J) => row.original.status === "active" ? <span className="num text-[12px]">{fmtTime(row.original.next_run_at)}</span> : <span className="text-dim">-</span> },
    { id: "stop", header: "", enableSorting: false, cell: ({ row }: J) => row.original.status === "active" ? (
      <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => act(() => send(`/api/messaging/enrollments/${row.original.id}/stop`, "POST"), () => "Stopped")}><Square size={11} /> Stop</button>
    ) : null },
  ];

  return (
    <MsgAsync state={st} skeleton={<div className="card h-96" />}>
      {(s: J) => (
        <div className="space-y-4">
          <div className="grid grid-cols-12 gap-4">
            <div className="col-span-12 xl:col-span-5"><MsgAsync state={tpls}>{(t: J) => <Builder tpls={t.templates} onCreated={reload} />}</MsgAsync></div>
            <div className="col-span-12 space-y-4 md:col-span-6 xl:col-span-3">
              <MsgAsync state={seqs}>{(d: J) => <EnrollCard seqs={d.sequences} onDone={reload} />}</MsgAsync>
              <Card title="Run now" sub="The scheduler does this automatically" menu={false}>
                <div className="mb-3 grid grid-cols-2 gap-3"><Stat label="Drafts waiting" value={s.queue.draft} /><Stat label="Approved" value={s.queue.approved} /></div>
                <button className="btn" onClick={tick}><Zap size={13} /> Create due drafts</button>
                {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
              </Card>
            </div>
            <div className="col-span-12 md:col-span-6 xl:col-span-4"><SetupCard st={s} /></div>
          </div>

          <Card title="Sequences" sub="Each step becomes a draft in the Outbox" menu={false}>
            <MsgAsync state={seqs} skeleton={<div className="h-32" />}>
              {(d: J) => <DataTable columns={seqCols} data={d.sequences} emptyTitle="No sequences yet" emptyBody="Build one above: a template first, then follow-ups a few days apart." />}
            </MsgAsync>
          </Card>

          <Card title="Enrollments" sub="Stops automatically on reply, opt-out or bounce" menu={false}
            right={(
              <div className="flex gap-1.5">
                {([["", "All"], ["active", "Active"], ["stopped", "Stopped"], ["completed", "Completed"]] as const).map(([k, l]) => (
                  <button key={k} onClick={() => setFilter(k)} className={`h-8 rounded-full px-3.5 text-[12.5px] ${filter === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>{l}</button>
                ))}
              </div>
            )}>
            <MsgAsync state={enr} skeleton={<div className="h-32" />}>
              {(d: J) => <DataTable columns={enrCols} data={d.enrollments} pageSize={25} emptyTitle="No enrollments" emptyBody="Enroll a list or a selection of contacts to start a sequence." />}
            </MsgAsync>
          </Card>
        </div>
      )}
    </MsgAsync>
  );
}
