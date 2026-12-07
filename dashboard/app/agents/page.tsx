"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Download, Square, Play, Sparkles, Upload } from "lucide-react";
import { BigNum, Card, Empty, PageSkeleton, Pill, Stat } from "@/components/ui";
import { DotGauge } from "@/components/viz/DotGauge";
import { PillColumns } from "@/components/viz/PillColumns";
import { date, n0 } from "@/lib/format";
import { useApi, type J } from "@/lib/api";
import { RunPipeline, Schedules } from "@/components/PipelinePanel";

async function call(path: string, init?: RequestInit) {
  const r = await fetch(path, { ...init, headers: { ...(init?.headers as Record<string, string> | undefined), "X-Requested-With": "leadagent" } });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { msg = (await r.json()).detail || msg; } catch { /* keep default */ }
    const e = new Error(msg) as Error & { status: number };
    e.status = r.status;
    throw e;
  }
  return r.json();
}

const ts = (s?: string | null) => (s ? new Date(s).getTime() : 0);
function dur(ms: number) {
  const s = Math.max(0, Math.round(ms / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}
const TITLES: Record<string, string> = {
  discover: "Discovery", crawl: "Website reader", enrich: "Scoring", instagram: "Instagram", pipeline: "Pipeline",
  company: "Company profile", people: "Decision makers", recrawl: "Re-check old leads", retry_failed: "Retry failed sites",
  cc_import: "Common Crawl domains", discovery_cc: "Bulk discovery", ai_discovery: "AI brand check", verify_emails: "Email verification",
};
const STATUS_TONE: Record<string, "mute" | "ok" | "bad" | "violet"> = {
  running: "violet", done: "ok", failed: "bad", cancelled: "mute", queued: "mute",
};

function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

function Readiness({ a }: { a: J }) {
  if (a.name === "enrich") return <span title="Free rule-based scoring always runs"><Pill tone="ok" dot>Free rule-based · active</Pill></span>;
  if (a.name === "pipeline" && a.readiness === "rule_based") return <span title={a.readiness_note}><Pill tone="gold" dot>Ready · IG optional</Pill></span>;
  if (a.readiness === "off") return <span title={a.readiness_note}><Pill tone="mute" dot>Off</Pill></span>;
  const tone = a.readiness === "ready" ? "ok" : a.readiness === "needs_token" ? "bad" : "mute";
  const label = a.readiness === "ready" ? "Ready" : a.readiness === "needs_token" ? "Needs token" : "Rule-based only";
  return <span title={a.readiness_note}><Pill tone={tone} dot>{label}</Pill></span>;
}

function ParamInputs({ params, values, onChange, disabled }: {
  params: J[]; values: J; onChange: (k: string, v: J) => void; disabled: boolean;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      {params.map((p) => (
        <label key={p.name} className="flex flex-col gap-1">
          {p.type === "bool" ? (
            <span className="flex h-[34px] items-center gap-2 text-[13px]">
              <input type="checkbox" checked={!!values[p.name]} disabled={disabled}
                onChange={(e) => onChange(p.name, e.target.checked)} />
              {p.label}
            </span>
          ) : (
            <>
              <span className="eyebrow">{p.label}</span>
              {p.type === "select" ? (
                <select className="field" value={values[p.name] ?? ""} disabled={disabled}
                  onChange={(e) => onChange(p.name, e.target.value)}>
                  {p.options.map((o: string) => <option key={o} value={o}>{o || "all default"}</option>)}
                </select>
              ) : (
                <input className="field w-28" type="number" min={p.min} max={p.max} placeholder="no limit"
                  value={values[p.name] ?? ""} disabled={disabled}
                  onChange={(e) => onChange(p.name, e.target.value)} />
              )}
            </>
          )}
        </label>
      ))}
    </div>
  );
}

function cleanParams(params: J[], values: J) {
  const out: J = {};
  for (const p of params) {
    const v = values[p.name];
    if (p.type === "int") { if (v !== "" && v != null) out[p.name] = Number(v); }
    else if (p.type === "bool") out[p.name] = !!v;
    else if (v) out[p.name] = v;
  }
  return out;
}

function LastRun({ a, now }: { a: J; now: number }) {
  const j = a.last_job;
  if (a.status === "running") {
    const start = ts(j?.started_at);
    return <span className="num flex items-center gap-1.5 text-xs text-violet-hi"><span className="pulse h-1.5 w-1.5 rounded-full bg-violet" />Running {start ? dur(now - start) : ""}</span>;
  }
  if (!j) return <span className="num text-xs text-mute">Idle - never run</span>;
  return (
    <span className="num text-xs text-mute">
      Idle - last run {date(j.started_at)} ({j.status}){j.summary?.headline ? `: ${j.summary.headline}` : ""}
    </span>
  );
}

function ScoringInfo({ scoring }: { scoring: J }) {
  const ai = !!scoring?.ai_enabled;
  return (
    <div className="inset mt-4 flex items-center gap-4 p-3">
      <div className="w-[120px] shrink-0"><DotGauge value={scoring?.avg ?? 0} suffix="" label="Avg score" size={120} dots={28} scale={null} /></div>
      <div className="min-w-0 space-y-2 text-[12.5px]">
        <div className="flex items-center gap-2"><Check size={13} className="shrink-0 text-ok" /> <span>Free rule-based scoring <span className="text-mute">· always on, no key needed</span></span></div>
        <div className="flex items-start gap-2 text-mute">
          <Sparkles size={13} className="mt-0.5 shrink-0" style={{ color: ai ? "var(--ok)" : "var(--mute)" }} />
          {ai ? <span><span className="text-fg">AI summaries: on</span> · fit score blended into rules</span>
            : <span>AI summaries: off — add <span className="num text-fg">ANTHROPIC_API_KEY</span> to enable (optional add-on)</span>}
        </div>
        {scoring?.median != null && <div className="num text-[11px] text-mute">median {scoring.median} · {n0(scoring.buckets?.[2]?.value)} leads 60+</div>}
      </div>
    </div>
  );
}

function AgentCard({ a, now, onRun, onStop, error, scoring }: {
  a: J; now: number; onRun: (name: string, p: J) => void; onStop: (id: number) => void; error?: string; scoring?: J;
}) {
  const [vals, setVals] = useState<J>(() => Object.fromEntries(a.params.filter((p: J) => p.default !== undefined).map((p: J) => [p.name, p.default])));
  const running = a.status === "running";
  const off = a.readiness === "off";
  const isScore = a.name === "enrich";
  const isDomainImport = a.name === "cc_import";
  return (
    <Card title={a.title} sub={isScore ? "Rule-based · active" : isDomainImport ? undefined : `agent · ${a.name}`} right={<Readiness a={a} />}>
      <p className="min-h-10 text-[13px] leading-relaxed text-mute">{a.description}</p>
      {!isScore && a.readiness !== "ready" && <p className="num mt-1 text-[11px] text-mute">{a.readiness_note}</p>}
      {isScore && <ScoringInfo scoring={scoring} />}
      <div className="mt-3"><LastRun a={a} now={now} /></div>
      <div className="mt-4 flex flex-wrap items-end justify-between gap-3">
        <ParamInputs params={a.params} values={vals} disabled={running} onChange={(k, v) => setVals((s: J) => ({ ...s, [k]: v }))} />
        <div className="flex gap-2">
          <button className="btn btn-gold" disabled={running || off} title={off ? a.readiness_note : undefined} onClick={() => onRun(a.name, cleanParams(a.params, vals))}>
            {isDomainImport ? <><Download size={13} /> Download domains</> : <><Play size={13} /> Run</>}
          </button>
          <button className="btn" disabled={!running} onClick={() => a.last_job && onStop(a.last_job.id)}>
            <Square size={13} /> Stop
          </button>
        </div>
      </div>
      {error && <p className="mt-3 text-xs text-bad">{error}</p>}
    </Card>
  );
}

function Seeds({ onUploaded }: { onUploaded: () => void }) {
  const [files, setFiles] = useState<J[] | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const load = useCallback(() => call("/api/seeds").then((d) => setFiles(d.files)).catch(() => setFiles([])), []);
  useEffect(() => { load(); }, [load]);
  async function upload(f: File | undefined) {
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const d = await call("/api/seeds/upload", { method: "POST", body: fd });
      setMsg({ ok: true, text: `Saved ${d.saved}` });
      setFiles(d.files);
      onUploaded();
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    }
  }
  return (
    <Card title="Seed files" sub="CSV: name,website,instagram · TXT: one IG username per line">
      {!files ? null : !files.length ? <Empty title="No seed files" /> : (
        <table className="tbl w-full text-[13px]">
          <thead><tr><th>File</th><th>Rows</th><th>Updated</th></tr></thead>
          <tbody>
            {files.map((f) => (
              <tr key={f.name}>
                <td className="num">{f.name}</td><td className="num">{n0(f.rows)}</td><td className="num text-mute">{date(f.modified)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <label className="btn mt-4 cursor-pointer">
        <Upload size={13} /> Upload .csv or .txt
        <input type="file" accept=".csv,.txt" className="hidden"
          onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {msg && <span className={`ml-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</span>}
    </Card>
  );
}

function LogViewer({ id }: { id: number }) {
  const [job, setJob] = useState<J>(null);
  const box = useRef<HTMLPreElement>(null);
  useEffect(() => {
    let dead = false, t: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const j = await call(`/api/jobs/${id}`);
        if (dead) return;
        setJob(j);
        if (j.status === "running" || j.status === "queued") t = setTimeout(tick, 2000);
      } catch { if (!dead) t = setTimeout(tick, 4000); }
    };
    setJob(null);
    tick();
    return () => { dead = true; clearTimeout(t); };
  }, [id]);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [job?.log]);
  return (
    <Card title={`Log - job #${id}`} sub={job ? `${TITLES[job.agent] ?? job.agent} - ${job.status}${job.exit_code != null ? ` (exit ${job.exit_code})` : ""}` : "Loading"}>
      <pre ref={box} className="num inset scroll-thin max-h-80 overflow-auto whitespace-pre-wrap p-4 text-[12px] leading-5 text-fg/85">
        {job ? job.log || "(no output yet)" : ""}
      </pre>
    </Card>
  );
}

function History({ jobs, now, sel, onSel }: { jobs: J[]; now: number; sel: number | null; onSel: (id: number) => void }) {
  if (!jobs.length) return <Empty title="No runs yet" body="Run an agent above and it will show up here." />;
  return (
    <div className="overflow-x-auto">
      <table className="tbl w-full text-[13px]">
        <thead><tr><th>Agent</th><th>Started</th><th>Duration</th><th>Status</th><th>Result</th></tr></thead>
        <tbody>
          {jobs.map((j) => {
            const end = j.finished_at ? ts(j.finished_at) : now;
            return (
              <tr key={j.id} onClick={() => onSel(j.id)} className={`cursor-pointer ${sel === j.id ? "[&>td]:bg-surface-2" : ""}`}>
                <td className="font-medium">{TITLES[j.agent] ?? j.agent}</td>
                <td className="num text-mute">{date(j.started_at)}</td>
                <td className="num">{dur(end - ts(j.started_at))}</td>
                <td><Pill tone={STATUS_TONE[j.status] ?? "mute"}>{j.status}</Pill></td>
                <td className="num text-xs">{j.summary?.headline || "-"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function AgentsPage() {
  const [agents, setAgents] = useState<J[] | null>(null);
  const [jobs, setJobs] = useState<J[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [missing, setMissing] = useState(false);
  const [cardErr, setCardErr] = useState<Record<string, string>>({});
  const [sel, setSel] = useState<number | null>(null);
  const overview = useApi<J>("/api/overview");
  const anyRunning = !!agents?.some((a) => a.status === "running");
  const now = useNow(anyRunning);

  const load = useCallback(async () => {
    try {
      const [a, j] = await Promise.all([call("/api/agents"), call("/api/jobs?limit=30")]);
      setAgents(a.agents); setJobs(j.jobs); setErr(null); setMissing(false);
    } catch (e) {
      const s = (e as { status?: number }).status;
      if (s === 404) setMissing(true); else setErr((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, anyRunning ? 3000 : 15000);
    return () => clearInterval(t);
  }, [load, anyRunning]);

  async function run(name: string, params: J) {
    setCardErr((s) => ({ ...s, [name]: "" }));
    try {
      const j = await call(`/api/agents/${name}/run`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
      });
      setSel(j.id);
    } catch (e) {
      setCardErr((s) => ({ ...s, [name]: (e as Error).message }));
    }
    load();
  }
  async function stop(id: number) {
    try { await call(`/api/jobs/${id}/cancel`, { method: "POST" }); } catch { /* already finished */ }
    load();
  }

  if (missing)
    return <Empty title="Restart the backend to enable agents" body="The running backend does not have the agents API yet. Restart it, then reload this page." />;
  if (err)
    return <Empty title="Could not load agents" body={<>{err}. Is the backend running and is <span className="num">API_URL</span> correct?</>} />;
  if (!agents) return <PageSkeleton />;

  const pipeline = agents.find((a) => a.name === "pipeline");
  const domainImport = agents.find((a) => a.name === "cc_import");
  const cards = agents.filter((a) => a !== pipeline && a !== domainImport);
  const finished = jobs.filter((j) => j.status === "done" || j.status === "failed");
  const nDone = finished.filter((j) => j.status === "done").length;
  const okRate = finished.length ? (100 * nDone) / finished.length : 0;
  const durations = [...jobs].reverse().map((j) => ({
    name: `#${j.id} ${TITLES[j.agent] ?? j.agent}`,
    value: Math.max(1, Math.round(((j.finished_at ? ts(j.finished_at) : now) - ts(j.started_at)) / 1000)),
  }));
  const runningNames = agents.filter((a) => a.status === "running").map((a) => a.title);
  const sc = overview.data?.scoring ?? (overview.data ? { avg: overview.data.kpis.avg_score } : null);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-12 gap-4">
        <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Recent runs" sub="Last 30 jobs · seconds per run">
          <div className="flex items-end justify-between">
            <BigNum value={jobs.length} />
            <Pill tone={runningNames.length ? "violet" : "mute"} dot>{runningNames.length ? `${runningNames.length} running` : "all idle"}</Pill>
          </div>
          <div className="mt-6">{durations.length ? <PillColumns data={durations} height={70} unit="s" /> : <Empty title="No runs yet" />}</div>
        </Card>
        <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Success rate" sub="Done vs failed runs">
          <DotGauge value={Math.round(okRate)} label="Succeeded" size={160} />
          <div className="mt-2 grid grid-cols-2 gap-3 border-t border-hair pt-3">
            <Stat label="Done" value={nDone} tone="var(--ok)" />
            <Stat label="Failed" value={finished.length - nDone} tone="var(--bad)" />
          </div>
        </Card>
        <Card className="col-span-12 xl:col-span-4" title="Lead scoring" sub="Rule-based · always on" right={<Pill tone="ok" dot>active</Pill>}>
          <BigNum value={sc?.avg ?? 0} decimals={1} suffix="avg / 100" />
          <div className="mt-5 grid grid-cols-2 gap-3">
            <Stat label="Last scored" value={date(agents.find((a) => a.name === "enrich")?.last_job?.started_at)} />
            <Stat label="AI summaries" value={sc?.ai_enabled ? "on" : "off · optional"} tone={sc?.ai_enabled ? "var(--ok)" : "var(--mute)"} />
          </div>
          <p className="mt-4 text-[12px] leading-relaxed text-mute">Every lead gets a 0–100 score from contacts, socials, industry and followers. No API key required.</p>
        </Card>
      </div>
      {domainImport && <AgentCard a={domainImport} now={now} onRun={run} onStop={stop} error={cardErr.cc_import} />}
      <RunPipeline pipeline={pipeline} onRun={run} onStop={stop} error={cardErr.pipeline} />
      <Schedules />
      <div className="pt-2">
        <h2 className="text-[14.5px] font-medium tracking-[-0.01em]">Advanced: run single agents</h2>
        <p className="mono-label mt-1.5">Run one agent on its own with custom limits</p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {cards.map((a) => <AgentCard key={a.name} a={a} now={now} onRun={run} onStop={stop} error={cardErr[a.name]} scoring={sc} />)}
      </div>
      <Seeds onUploaded={load} />
      <Card title="Run history" sub="Click a row to see its log">
        <History jobs={jobs} now={now} sel={sel} onSel={setSel} />
      </Card>
      {sel != null && <LogViewer id={sel} />}
    </div>
  );
}
