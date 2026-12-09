"use client";
import { useEffect, useState } from "react";
import { safeUrl } from "@/lib/format";
import { Check, Copy, ExternalLink, Hammer, ShieldAlert, SkipForward, MessageSquareReply, RotateCcw } from "lucide-react";
import { send, useApi, useMe, type J } from "@/lib/api";
import { BigNum, Card, LeadLink, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { DncPill, LiIcon, ProspectAsync } from "@/components/prospect";
import { n0 } from "@/lib/format";

const TABS = [["todo", "To do"], ["sent", "Sent"], ["replied", "Replied"], ["skipped", "Skipped"], ["", "All"]] as const;
const dueLabel = (iso?: string | null) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "");

function CopyBtn({ text }: { text: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button className="btn !h-7 !px-3 !text-[12px]" onClick={async () => {
      try { await navigator.clipboard.writeText(text); } catch {
        const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove();
      }
      setOk(true); setTimeout(() => setOk(false), 1500);
    }}>
      {ok ? <Check size={12} /> : <Copy size={12} />} {ok ? "Copied" : "Copy"}
    </button>
  );
}

export default function LinkedInPage() {
  const [tab, setTab] = useState<string>("todo");
  const [me, setMe] = useState("");
  const [limit, setLimit] = useState("20");
  const [minScore, setMinScore] = useState("50");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const login = useMe().data?.user;
  // Logged-in teammates are the assignee by default; open mode keeps the free-text name.
  useEffect(() => { try { setMe(login?.name || localStorage.getItem("li_assignee") || ""); } catch { /* private mode */ } }, [login]);
  const state = useApi<J>(`/api/outreach?assigned_to=*&assignee=${encodeURIComponent(me.trim())}${tab ? `&status=${tab}` : ""}`);
  const d = state.data;

  async function build() {
    setBusy(true);
    try {
      const r = await send("/api/outreach/linkedin/build", "POST", { limit: Number(limit) || 20, min_score: Number(minScore) || 0 });
      setMsg({ ok: true, text: `Added ${r.created} tasks · skipped ${r.skipped_queued} already queued and ${r.skipped_suppressed} do-not-contact` });
      state.reload?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function mark(id: number, status: string) {
    try {
      const r = await send(`/api/outreach/${id}`, "PATCH", status === "sent" && me.trim() ? { status, assigned_to: me.trim() } : { status });
      if (r.cap_exceeded) setMsg({ ok: false, text: `Over the daily cap: ${r.daily.sent_today} of ${r.daily.cap} LinkedIn actions today. Pause for today to keep your account safe.` });
      else setMsg(null);
      state.reload?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  function saveMe(v: string) { setMe(v); try { localStorage.setItem("li_assignee", v); } catch { /* private mode */ } }

  const columns = [
    { id: "person", header: "Person", cell: ({ row }: J) => (
      <div className="min-w-[140px]">
        <div className="flex items-center gap-2"><span className="font-medium text-fg">{row.original.person_name}</span></div>
        <div className="max-w-[190px] truncate text-[11.5px] text-mute" title={row.original.person_title || ""}>{row.original.person_title || "-"}</div>
      </div>
    ) },
    { id: "company", header: "Company", cell: ({ row }: J) => (
      <div className="flex items-center gap-2">
        <LeadLink id={row.original.lead_id} name={row.original.company} domain={row.original.domain} />
        <span className="num rounded-full bg-surface-2 px-1.5 py-0.5 text-[10px] text-mute" title="Lead score">{row.original.score}</span>
      </div>
    ) },
    { id: "profile", header: "Profile", cell: ({ row }: J) => (
      <a href={safeUrl(row.original.linkedin_url)} target="_blank" rel="noopener noreferrer" className="btn !h-7 !px-3 !text-[12px]">
        <LiIcon size={12} /> Open profile <ExternalLink size={11} />
      </a>
    ) },
    { id: "message", header: "Connection note", cell: ({ row }: J) => (
      <div className="flex min-w-[260px] max-w-[360px] flex-col items-start gap-2">
        <p className="text-[12px] leading-relaxed text-mute">{row.original.message}</p>
        <div className="flex items-center gap-2"><CopyBtn text={row.original.message || ""} /><span className="num text-[10px] text-dim">{(row.original.message || "").length}/300</span></div>
      </div>
    ) },
    { id: "status", header: "Status", cell: ({ row }: J) => {
      const t = row.original;
      return (
        <div className="flex min-w-[210px] flex-col gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {t.status === "todo" && <Pill tone="mute" dot>to do</Pill>}
            {t.status === "sent" && <Pill tone="violet" dot>sent</Pill>}
            {t.status === "replied" && <Pill tone="ok" dot>replied</Pill>}
            {t.status === "skipped" && <Pill tone="mute">skipped</Pill>}
            {t.status === "sent" && t.due_at && (t.follow_up_due
              ? <Pill tone="gold" dot>follow up now</Pill>
              : <span className="num text-[10.5px] text-mute">follow up {dueLabel(t.due_at)}</span>)}
            {t.suppressed && <DncPill />}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {t.status !== "sent" && <button className="btn btn-gold !h-7 !px-3 !text-[12px]" onClick={() => mark(t.id, "sent")}><Check size={12} /> Sent</button>}
            {t.status !== "replied" && <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => mark(t.id, "replied")}><MessageSquareReply size={12} /> Replied</button>}
            {t.status !== "skipped" && <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => mark(t.id, "skipped")}><SkipForward size={12} /> Skip</button>}
            {t.status !== "todo" && <button className="icon-btn sm" aria-label="Back to to do" title="Back to to do" onClick={() => mark(t.id, "todo")}><RotateCcw size={12} /></button>}
          </div>
        </div>
      );
    } },
  ];

  return (
    <ProspectAsync state={state} skeleton={<div className="card h-96" />}>
      {() => {
        const day = d.daily;
        const pctCap = Math.min(100, Math.round((100 * day.sent_today) / Math.max(1, day.cap)));
        const dueNow = d.tasks.filter((t: J) => t.follow_up_due).length;
        return (
          <div className="space-y-4">
            <div className="inset flex items-start gap-3 !rounded-[18px] px-4 py-3.5 text-[13px]">
              <ShieldAlert size={16} className="mt-0.5 shrink-0 text-[var(--warn)]" />
              <p><span className="font-medium">Send manually from your own LinkedIn. No automation — keeps accounts safe.</span>{" "}
                <span className="text-mute">This page only prepares the list and the note. Open each profile, paste the note into the connection request yourself, then press Sent.</span></p>
            </div>

            <div className="grid grid-cols-12 gap-4">
              <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Today's LinkedIn actions" sub={`Daily safety cap · ${day.cap} per person`}
                right={day.exceeded ? <Pill tone="bad" dot>over cap</Pill> : day.at_cap ? <Pill tone="gold" dot>cap reached</Pill> : <Pill tone="ok" dot>within cap</Pill>}>
                <DotGauge value={pctCap} suffix="%" label={`${day.sent_today} of ${day.cap}`} size={170} />
                <div className="mt-2 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                  <Stat label="Sent today" value={n0(day.sent_today)} tone={day.exceeded ? "var(--bad)" : undefined} />
                  <Stat label="Remaining" value={n0(day.remaining)} />
                </div>
                {(day.exceeded || day.at_cap) && (
                  <p className="mt-3 text-[12px] leading-relaxed text-bad">
                    {day.exceeded ? "You are over the daily cap." : "You have reached the daily cap."} Stop for today: sending more connection requests can get the account restricted.
                  </p>
                )}
                <label className="mt-4 flex flex-col gap-1">
                  <span className="eyebrow">Working as (counts toward your own cap)</span>
                  <input className="field" placeholder="your name" value={me} maxLength={60} onChange={(e) => saveMe(e.target.value)} />
                </label>
              </Card>

              <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Build queue" sub="Top-scoring leads with a known LinkedIn profile">
                <div className="flex flex-wrap items-end gap-3">
                  <label className="flex flex-col gap-1"><span className="eyebrow">People</span>
                    <input className="field w-24" type="number" min={1} max={500} value={limit} onChange={(e) => setLimit(e.target.value)} /></label>
                  <label className="flex flex-col gap-1"><span className="eyebrow">Min lead score</span>
                    <input className="field w-28" type="number" min={0} max={100} value={minScore} onChange={(e) => setMinScore(e.target.value)} /></label>
                  <button className="btn btn-gold" disabled={busy} onClick={build}><Hammer size={13} /> Build queue</button>
                </div>
                <p className="mt-4 text-[12px] leading-relaxed text-mute">Skips anyone already queued and anyone on the do-not-contact list. Notes are written from the lead&apos;s AI summary and pitch, under 300 characters.</p>
                {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
              </Card>

              <Card className="col-span-12 xl:col-span-4" title="Queue" sub="All tasks">
                <BigNum value={(d.counts.todo ?? 0) + (d.counts.sent ?? 0) + (d.counts.replied ?? 0) + (d.counts.skipped ?? 0)} />
                <div className="mt-5 grid grid-cols-2 gap-3">
                  <Stat label="To do" value={n0(d.counts.todo)} />
                  <Stat label="Sent" value={n0(d.counts.sent)} tone="var(--accent-2)" />
                  <Stat label="Replied" value={n0(d.counts.replied)} tone="var(--ok)" />
                  <Stat label="Follow-ups due" value={n0(dueNow)} tone={dueNow ? "var(--warn)" : undefined} />
                </div>
                <p className="mt-4 text-[12px] text-mute">Marking Sent sets a follow-up reminder {d.follow_up_days} days later.</p>
              </Card>
            </div>

            <Card title="Tasks" sub="Open the profile, paste the note, then mark the result" menu={false}
              right={(
                <div className="flex flex-wrap gap-1.5">
                  {TABS.map(([k, label]) => (
                    <button key={k} onClick={() => setTab(k)}
                      className={`h-8 rounded-full px-3.5 text-[12.5px] transition-colors ${tab === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>
                      {label}{k ? <span className="num ml-1.5 text-[10.5px] text-mute">{d.counts[k] ?? 0}</span> : null}
                    </button>
                  ))}
                </div>
              )}>
              <DataTable columns={columns} data={d.tasks} pageSize={25}
                emptyTitle={tab === "todo" ? "Nothing to send" : "No tasks here"}
                emptyBody="Use Build queue above, or tick people on the People page and choose Queue for LinkedIn." />
            </Card>
          </div>
        );
      }}
    </ProspectAsync>
  );
}
