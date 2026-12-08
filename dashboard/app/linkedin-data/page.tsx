"use client";
import { useState } from "react";
import { Download, ExternalLink, LogOut, Play, Plus, RotateCcw, ShieldAlert, Trash2, Users } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { safeUrl, n0 } from "@/lib/format";
import { Card, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { LiIcon, ProspectAsync } from "@/components/prospect";

const TABS = [["done", "Read"], ["pending", "Queued"], ["failed", "Failed"], ["", "All"]] as const;
type Msg = { ok: boolean; text: string } | null;

function ConnectCard({ st, onDone }: { st: J; onDone: () => void }) {
  const [mode, setMode] = useState<"password" | "cookie">("password");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [liAt, setLiAt] = useState("");
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);

  async function connect() {
    setBusy(true); setMsg(null);
    try {
      const body = mode === "password" ? { email, password, label } : { li_at: liAt, label };
      await send("/api/linkedin-data/connect", "POST", body);
      setPassword(""); setLiAt("");
      setMsg({ ok: true, text: "Connected. The password was not saved, only the login session." });
      onDone();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setPassword("");
    setBusy(false);
  }
  async function disconnect() {
    try { await send("/api/linkedin-data/disconnect", "POST"); onDone(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  return (
    <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="LinkedIn account" sub="One real account, chosen by you"
      right={st.blocked ? <Pill tone="bad" dot>blocked</Pill> : st.connected ? <Pill tone="ok" dot>connected</Pill> : <Pill tone="mute" dot>not connected</Pill>}>
      {st.connected ? (
        <div className="space-y-3">
          <p className="text-[13px]"><span className="text-mute">Account:</span> <span className="font-medium">{st.account || "-"}</span></p>
          <p className="text-[12px] text-mute">Connected {st.connected_at ? new Date(st.connected_at).toLocaleString("en-GB") : ""}</p>
          {st.blocked && <p className="text-[12px] leading-relaxed text-bad">{st.blocked}. Open this account in a normal browser, clear any check LinkedIn shows, then disconnect and connect again.</p>}
          <button className="btn" disabled={st.running} onClick={disconnect}><LogOut size={13} /> Disconnect</button>
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex gap-1.5">
            {(["password", "cookie"] as const).map((m) => (
              <button key={m} onClick={() => setMode(m)}
                className={`h-8 rounded-full px-3.5 text-[12.5px] ${mode === m ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:text-fg"}`}>
                {m === "password" ? "Email + password" : "li_at cookie"}
              </button>
            ))}
          </div>
          {mode === "password" ? (
            <>
              <input className="field w-full" placeholder="LinkedIn email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
              <input className="field w-full" type="password" placeholder="Password (used once, not saved)" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
            </>
          ) : (
            <input className="field w-full" type="password" placeholder="li_at cookie value" autoComplete="off" value={liAt} onChange={(e) => setLiAt(e.target.value)} />
          )}
          <input className="field w-full" placeholder="Label, e.g. whose account (optional)" maxLength={80} value={label} onChange={(e) => setLabel(e.target.value)} />
          <button className="btn btn-gold" disabled={busy || (mode === "password" ? !email || !password : !liAt)} onClick={connect}>
            <LiIcon size={13} /> {busy ? "Logging in (up to 1 min)..." : "Connect"}
          </button>
          <p className="text-[11.5px] leading-relaxed text-mute">
            If LinkedIn asks for a code or CAPTCHA, the login stops. Log in normally in your browser, then use the li_at cookie option
            (browser DevTools → Application → Cookies → linkedin.com → li_at).
          </p>
        </div>
      )}
      {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
    </Card>
  );
}

export default function LinkedInDataPage() {
  const [tab, setTab] = useState<string>("done");
  const [urls, setUrls] = useState("");
  const [fromPeople, setFromPeople] = useState("50");
  const [msg, setMsg] = useState<Msg>(null);
  const st = useApi<J>("/api/linkedin-data/status");
  const list = useApi<J>(`/api/linkedin-data/profiles?per_page=200${tab ? `&status=${tab}` : ""}`);
  const reload = () => { st.reload?.(); list.reload?.(); };

  async function act(fn: () => Promise<J>, ok: (r: J) => string) {
    try { const r = await fn(); setMsg({ ok: true, text: ok(r) }); reload(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  const addUrls = () => act(() => send("/api/linkedin-data/urls", "POST", { urls }),
    (r) => { setUrls(""); return `Queued ${r.added} · ${r.already_queued} already queued · ${r.invalid} not profile URLs`; });
  const addPeople = () => act(() => send("/api/linkedin-data/from-people", "POST", { limit: Number(fromPeople) || 50 }),
    (r) => `Queued ${r.added} people from the People table`);
  const runNow = () => act(() => send("/api/agents/linkedin_profiles/run", "POST", {}),
    () => "Run started. Progress is on the Agents page; this page refreshes when you reload it.");
  const retry = () => act(() => send("/api/linkedin-data/retry-failed", "POST"), (r) => `Re-queued ${r.requeued}`);
  const del = (id: number) => act(() => send(`/api/linkedin-data/profiles/${id}`, "DELETE"), () => "Removed");

  const columns = [
    { id: "person", header: "Person", cell: ({ row }: J) => {
      const p = row.original;
      return (
        <div className="min-w-[170px]">
          <div className="font-medium text-fg">{p.name || "-"}</div>
          <div className="max-w-[220px] truncate text-[11.5px] text-mute" title={p.title || ""}>{p.title ? `${p.title}${p.company ? ` · ${p.company}` : ""}` : p.company || ""}</div>
          {p.location && <div className="text-[11px] text-dim">{p.location}</div>}
        </div>
      );
    } },
    { id: "contact", header: "Contact", cell: ({ row }: J) => {
      const p = row.original;
      return (
        <div className="flex min-w-[160px] flex-col gap-0.5 text-[12px]">
          {p.email ? <span>{p.email}</span> : <span className="text-dim">no email visible</span>}
          {p.phone && <span>{p.phone}</span>}
          {p.website && <a className="text-mute underline" href={safeUrl(p.website)} target="_blank" rel="noopener noreferrer">{p.website}</a>}
        </div>
      );
    } },
    { id: "exp", header: "Experience", cell: ({ row }: J) => (
      <ul className="min-w-[240px] max-w-[380px] space-y-0.5 text-[11.5px]">
        {(row.original.experiences || []).slice(0, 5).map((e: J, i: number) => (
          <li key={i}><span className="text-fg">{e.position_title || "-"}</span> <span className="text-mute">@ {e.institution_name || "-"}</span>
            <span className="num ml-1 text-dim">{[e.from_date, e.to_date].filter(Boolean).join(" – ")}</span></li>
        ))}
        {(row.original.experiences || []).length > 5 && <li className="text-dim">+{row.original.experiences.length - 5} more</li>}
        {row.original.status === "failed" && <li className="text-bad">{row.original.error}</li>}
        {row.original.status === "pending" && <li className="text-dim">queued</li>}
      </ul>
    ) },
    { id: "edu", header: "Education", cell: ({ row }: J) => (
      <ul className="min-w-[150px] max-w-[240px] space-y-0.5 text-[11.5px] text-mute">
        {(row.original.educations || []).slice(0, 3).map((e: J, i: number) => <li key={i}>{[e.degree, e.institution_name].filter(Boolean).join(", ")}</li>)}
      </ul>
    ) },
    { id: "actions", header: "", cell: ({ row }: J) => (
      <div className="flex gap-1.5">
        <a href={safeUrl(row.original.linkedin_url)} target="_blank" rel="noopener noreferrer" className="icon-btn sm" title="Open profile"><ExternalLink size={12} /></a>
        <button className="icon-btn sm" title="Remove" aria-label="Remove" onClick={() => del(row.original.id)}><Trash2 size={12} /></button>
      </div>
    ) },
  ];

  return (
    <ProspectAsync state={st} skeleton={<div className="card h-96" />}>
      {(s: J) => {
        const pct = Math.min(100, Math.round((100 * s.used_today) / Math.max(1, s.cap)));
        return (
          <div className="space-y-4">
            <div className="inset flex items-start gap-3 !rounded-[18px] px-4 py-3.5 text-[13px]">
              <ShieldAlert size={16} className="mt-0.5 shrink-0 text-[var(--warn)]" />
              <p><span className="font-medium">Reads profiles with one LinkedIn account, at most {s.cap} a day.</span>{" "}
                <span className="text-mute">This is against LinkedIn&apos;s terms and the account can be restricted, so use an account you can afford to lose. Emails and phones show only for people this account is connected to; for everyone else the email finder guesses a work email.</span></p>
            </div>

            <div className="grid grid-cols-12 gap-4">
              <ConnectCard st={s} onDone={reload} />

              <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Today" sub={`Daily cap ${s.cap} · ~${s.delay_seconds}s between profiles`}
                right={s.running ? <Pill tone="violet" dot>running</Pill> : s.remaining ? <Pill tone="ok" dot>within cap</Pill> : <Pill tone="gold" dot>cap reached</Pill>}>
                <DotGauge value={pct} suffix="%" label={`${s.used_today} of ${s.cap}`} size={150} />
                <div className="mt-2 grid grid-cols-3 gap-3 border-t border-hair pt-3">
                  <Stat label="Queued" value={n0(s.counts.pending)} />
                  <Stat label="Read" value={n0(s.counts.done)} tone="var(--ok)" />
                  <Stat label="Failed" value={n0(s.counts.failed)} tone={s.counts.failed ? "var(--bad)" : undefined} />
                </div>
                <div className="mt-4 flex flex-wrap gap-2">
                  <button className="btn btn-gold" disabled={!s.connected || !!s.blocked || s.running || !s.remaining || !s.counts.pending} onClick={runNow}><Play size={13} /> Read queued now</button>
                  {s.counts.failed > 0 && <button className="btn" onClick={retry}><RotateCcw size={13} /> Retry failed</button>}
                </div>
              </Card>

              <Card className="col-span-12 xl:col-span-4" title="Add profiles" sub="Paste URLs, one per line">
                <textarea className="field h-28 w-full py-2" placeholder={"https://www.linkedin.com/in/someone/\nhttps://www.linkedin.com/in/another/"} value={urls} onChange={(e) => setUrls(e.target.value)} />
                <div className="mt-2 flex flex-wrap items-end gap-2">
                  <button className="btn btn-gold" disabled={!urls.trim()} onClick={addUrls}><Plus size={13} /> Queue URLs</button>
                  <span className="mx-1 text-[11px] text-dim">or</span>
                  <input className="field w-20" type="number" min={1} max={1000} value={fromPeople} onChange={(e) => setFromPeople(e.target.value)} />
                  <button className="btn" onClick={addPeople}><Users size={13} /> From People</button>
                </div>
                {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
              </Card>
            </div>

            <Card title="Profiles" sub="Experience, education and the contact fields this account can see" menu={false}
              right={(
                <div className="flex flex-wrap items-center gap-1.5">
                  {TABS.map(([k, l]) => (
                    <button key={k} onClick={() => setTab(k)}
                      className={`h-8 rounded-full px-3.5 text-[12.5px] ${tab === k ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>{l}</button>
                  ))}
                  <a className="btn !h-8" href="/api/linkedin-data/export.csv" download><Download size={13} /> CSV</a>
                </div>
              )}>
              <ProspectAsync state={list} skeleton={<div className="h-40" />}>
                {(d: J) => <DataTable columns={columns} data={d.profiles} pageSize={25} emptyTitle="No profiles here" emptyBody="Queue some URLs above, then press Read queued now." />}
              </ProspectAsync>
            </Card>
          </div>
        );
      }}
    </ProspectAsync>
  );
}
