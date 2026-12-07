"use client";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Check, CircleDashed, Minus, Pencil, Play, Square, Trash2, X, Zap } from "lucide-react";
import { Card, Empty, Pill } from "@/components/ui";
import { date } from "@/lib/format";
import { send, useApi, type J } from "@/lib/api";

const GROUPS = ["Discover", "Read & enrich", "AI", "Verify & social"];
const OPT_LABEL: Record<string, string> = {
  engine: "Engine", tld: "TLDs", cc_candidates: "Candidates", ai_limit: "AI limit", crawl_limit: "Leads / step",
  verify_limit: "Verify limit", recrawl_days: "Older than (days)", search_limit: "Leads to search", brand_limit: "Brand names",
};
const OPT_HINT: Record<string, string> = {
  cc_candidates: "500", ai_limit: "100", crawl_limit: "default", verify_limit: "100", recrawl_days: "30", search_limit: "50", brand_limit: "200",
};
const OPT_TITLE: Record<string, string> = {
  crawl_limit: "Max leads per crawl / retry / company / people / re-check step (blank = config default)",
  ai_limit: "Max leads sent to the AI provider (AI brand check + scoring)",
};
const DEFAULT_OPTS: J = { engine: "scrapy", tld: "in,com", cc_candidates: 500, ai_limit: 100, crawl_limit: "", verify_limit: "", recrawl_days: 30, search_limit: 50, brand_limit: 200 };
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

export type Cfg = { preset: string; steps: string[]; opts: J };

const fromPreset = (m: J, key: string): Cfg => {
  const p = m.presets[key].params;
  return { preset: key, steps: [...p.steps], opts: { ...DEFAULT_OPTS, ...p } };
};

/** Cfg -> API params: only the options of the selected steps, blanks dropped. */
export function toParams(m: J, c: Cfg): J {
  const out: J = { steps: c.steps };
  for (const s of m.steps) {
    if (!c.steps.includes(s.key)) continue;
    for (const o of s.opts) {
      const v = c.opts[o];
      if (v === "" || v == null) continue;
      out[o] = typeof v === "string" && /^\d+$/.test(v) && o !== "tld" ? Number(v) : v;
    }
  }
  return out;
}

export function Switch({ on, onChange, disabled, label }: { on: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className="relative h-[20px] w-[36px] shrink-0 rounded-full transition-colors disabled:opacity-40"
      style={{ background: on ? "var(--accent)" : "var(--track)", border: "1px solid var(--line-2)" }}>
      <span className="absolute top-[2px] h-[14px] w-[14px] rounded-full transition-all"
        style={{ left: on ? 18 : 2, background: on ? "var(--on-accent)" : "var(--mute)" }} />
    </button>
  );
}

function Confirm({ title, children, confirm, onYes, onNo }: { title: string; children: ReactNode; confirm: string; onYes: () => void; onNo: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={onNo}>
      <div role="dialog" aria-modal="true" className="card w-full max-w-md p-6" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-[15px] font-medium">{title}</h3>
        <div className="mt-3 space-y-2 text-[13px] leading-relaxed text-mute">{children}</div>
        <div className="mt-5 flex justify-end gap-2">
          <button className="btn" onClick={onNo}>Cancel</button>
          <button className="btn btn-gold" onClick={onYes}>{confirm}</button>
        </div>
      </div>
    </div>
  );
}

function OptInput({ name, m, value, onChange, disabled }: { name: string; m: J; value: J; onChange: (v: J) => void; disabled?: boolean }) {
  const opts = name === "engine" ? m.engines : name === "tld" ? m.tlds : null;
  return (
    <label className="flex items-center gap-1.5" title={OPT_TITLE[name]}>
      <span className="eyebrow">{OPT_LABEL[name]}</span>
      {opts ? (
        <select className="field !py-1 text-[12px]" value={value ?? ""} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
          {opts.map((o: string) => <option key={o} value={o}>{o}</option>)}
        </select>
      ) : (
        <input className="field num !py-1 w-[92px] text-[12px]" type="number" min={m.int_limits[name]?.[0]} max={m.int_limits[name]?.[1]}
          placeholder={OPT_HINT[name]} value={value ?? ""} disabled={disabled} onChange={(e) => onChange(e.target.value)} />
      )}
    </label>
  );
}

/** Preset chooser + grouped step checklist with each step's small options. */
export function StepPicker({ m, cfg, setCfg, verifyOn, disabled }: { m: J; cfg: Cfg; setCfg: (c: Cfg) => void; verifyOn: boolean; disabled?: boolean }) {
  // shared options (e.g. crawl_limit) are shown once, on the first selected step that uses them
  const owner = useMemo(() => {
    const seen: Record<string, string> = {};
    for (const s of m.steps) if (cfg.steps.includes(s.key)) for (const o of s.opts) if (!seen[o]) seen[o] = s.key;
    return seen;
  }, [m, cfg.steps]);
  const toggle = (k: string) =>
    setCfg({ ...cfg, preset: "custom", steps: cfg.steps.includes(k) ? cfg.steps.filter((x) => x !== k) : [...cfg.steps, k] });
  const setOpt = (o: string, v: J) => setCfg({ ...cfg, opts: { ...cfg.opts, [o]: v } });
  const igOk = m.ig_available;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="eyebrow mr-1">Preset</span>
        {[...Object.keys(m.presets), "custom"].map((k) => (
          <button key={k} type="button" disabled={disabled} onClick={() => (k === "custom" ? setCfg({ ...cfg, preset: "custom" }) : setCfg(fromPreset(m, k)))}
            className={`btn ${cfg.preset === k ? "btn-gold" : ""}`}>
            {k === "custom" ? "Custom" : m.presets[k].label}
          </button>
        ))}
      </div>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        {GROUPS.map((g) => (
          <div key={g} className="inset p-3">
            <div className="eyebrow mb-2">{g}</div>
            <div className="space-y-2">
              {m.steps.filter((s: J) => s.group === g).map((s: J) => {
                const on = cfg.steps.includes(s.key);
                const block = (s.key === "instagram" && !igOk) || (s.key === "verify_emails" && !verifyOn);
                const hint = s.key === "instagram" && !igOk ? "needs IG_USER_ID + IG_ACCESS_TOKEN in .env"
                  : s.key === "verify_emails" && !verifyOn ? "turn on Email verification first" : "";
                return (
                  <div key={s.key}>
                    <label className={`flex items-center gap-2 text-[13px] ${block ? "opacity-50" : ""}`}>
                      <input type="checkbox" checked={on && !block} disabled={disabled || block} onChange={() => toggle(s.key)} />
                      <span>{s.label}</span>
                      {hint && <span className="num text-[11px] text-mute">· {hint}</span>}
                    </label>
                    {on && !block && s.opts.some((o: string) => owner[o] === s.key) && (
                      <div className="ml-6 mt-1.5 flex flex-wrap gap-x-4 gap-y-1.5">
                        {s.opts.filter((o: string) => owner[o] === s.key).map((o: string) => (
                          <OptInput key={o} name={o} m={m} value={cfg.opts[o]} disabled={disabled} onChange={(v) => setOpt(o, v)} />
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        ))}
      </div>
      <p className="num mt-3 text-[11px] text-mute">Steps always run in a fixed order: discover → AI brand check → read websites → retry failed → company → people → scoring → verify → Instagram → re-check.</p>
    </div>
  );
}

function EmailVerify({ settings, reload }: { settings: J; reload: () => void }) {
  const [ask, setAsk] = useState(false);
  const [err, setErr] = useState("");
  const put = async (body: J) => {
    setErr("");
    try { await send("/api/settings", "PUT", body); } catch (e) { setErr((e as Error).message); }
    reload();
  };
  const s = settings;
  const reacher = s.email_verify_backend === "reacher";
  return (
    <div className="inset mt-4 p-3">
      <div className="flex flex-wrap items-center gap-3">
        <Switch on={!!s.email_verify_enabled} label="Email verification"
          onChange={(v) => (v ? setAsk(true) : put({ email_verify_enabled: false }))} />
        <div>
          <div className="text-[13px] font-medium">Email verification</div>
          <div className="num text-[11px] text-mute">{s.email_verify_enabled ? "ON - mailbox checks use port 25 from this PC" : "OFF (default) - nothing connects to mail servers"}</div>
        </div>
        <label className="ml-auto flex items-center gap-1.5">
          <span className="eyebrow">Backend</span>
          <select className="field !py-1 text-[12px]" value={s.email_verify_backend} onChange={(e) => put({ email_verify_backend: e.target.value })}>
            <option value="builtin">Built-in</option>
            <option value="reacher">Reacher</option>
          </select>
        </label>
        {reacher && (s.reacher_reachable
          ? <Pill tone="ok" dot>Reacher reachable</Pill>
          : <span title="Start it with docker compose -f docker/reacher/docker-compose.yml up -d"><Pill tone="bad" dot>Reacher not reachable</Pill></span>)}
      </div>
      {err && <p className="mt-2 text-xs text-bad">{err}</p>}
      {ask && (
        <Confirm title="Turn on email verification?" confirm="Turn on" onNo={() => setAsk(false)}
          onYes={() => { setAsk(false); put({ email_verify_enabled: true }); }}>
          <p>It checks mailboxes by connecting to recipients&apos; mail servers on <b className="text-fg">your internet connection&apos;s port 25</b> (RCPT only, no email is ever sent).</p>
          <p>There is a daily cap of <b className="text-fg">{s.daily_cap ?? 500}</b> checks.</p>
          <p><b className="text-fg">Never run this from the IP or domain you send outreach from</b> - a mail-server blocklist would hurt your deliverability.</p>
        </Confirm>
      )}
    </div>
  );
}

function StepProgress({ job, labels }: { job: J; labels: Record<string, string> }) {
  const steps: J[] = job?.steps ?? [];
  if (!steps.length) return null;
  const icon = (st: string) =>
    st === "ok" ? <Check size={14} className="text-ok" /> : st === "failed" ? <X size={14} className="text-bad" />
      : st === "skipped" ? <Minus size={14} className="text-mute" />
      : st === "running" ? <span className="pulse h-2 w-2 rounded-full bg-violet" /> : <CircleDashed size={13} className="text-mute" />;
  return (
    <div className="mt-5 border-t border-hair pt-4">
      <div className="eyebrow mb-2">Progress - job #{job.id} · {job.status}</div>
      <ol className="space-y-1.5">
        {steps.map((s) => (
          <li key={s.key} className="flex items-center gap-2.5 text-[13px]">
            <span className="flex w-4 justify-center">{icon(s.status)}</span>
            <span className={s.status === "pending" ? "text-mute" : ""}>{labels[s.key] ?? s.label}</span>
            {s.seconds != null && <span className="num text-[11px] text-mute">{s.seconds}s</span>}
            {s.note && <span className={`num truncate text-[11px] ${s.status === "failed" ? "text-bad" : "text-mute"}`}>{s.note}</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}

export function RunPipeline({ pipeline, onRun, onStop, error }: {
  pipeline: J; onRun: (name: string, p: J) => void; onStop: (id: number) => void; error?: string;
}) {
  const meta = useApi<J>("/api/pipeline/meta");
  const settings = useApi<J>("/api/settings");
  const [cfg, setCfg] = useState<Cfg | null>(null);
  const m = meta.data;
  useEffect(() => { if (m && !cfg) setCfg(fromPreset(m, "full")); }, [m, cfg]);
  const running = pipeline?.status === "running";
  const labels = useMemo(() => Object.fromEntries((m?.steps ?? []).map((s: J) => [s.key, s.label])), [m]);

  if (meta.error?.startsWith("404") || settings.error?.startsWith("404"))
    return <Card title="Run pipeline"><Empty title="Restart the backend to enable the pipeline" body="The running backend does not have the pipeline API yet. Restart it, then reload this page." /></Card>;
  if (!m || !cfg || !settings.data)
    return <Card title="Run pipeline">{meta.error || settings.error ? <p className="text-xs text-bad">{meta.error || settings.error}</p> : <p className="text-xs text-mute">Loading</p>}</Card>;

  const verifyOn = !!settings.data.email_verify_enabled;
  const steps = cfg.steps.filter((k) => !(k === "verify_emails" && !verifyOn) && !(k === "instagram" && !m.ig_available));
  const params = toParams(m, { ...cfg, steps });
  const job = pipeline?.last_job;
  return (
    <Card title="Run pipeline" sub="One click · picked steps run in order" menu={false}
      right={running ? <Pill tone="violet" dot>Running</Pill> : <Pill tone="mute" dot>Idle</Pill>}>
      <StepPicker m={m} cfg={cfg} setCfg={setCfg} verifyOn={verifyOn} disabled={running} />
      <EmailVerify settings={settings.data} reload={() => settings.reload?.()} />
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <span className="num text-[12px] text-mute">{steps.length} step{steps.length === 1 ? "" : "s"} selected</span>
        <div className="flex gap-2">
          <button className="btn btn-gold" disabled={running || !steps.length} onClick={() => onRun("pipeline", params)}><Play size={13} /> Run pipeline</button>
          <button className="btn" disabled={!running} onClick={() => job && onStop(job.id)}><Square size={13} /> Stop</button>
        </div>
      </div>
      {error && <p className="mt-3 text-xs text-bad">{error}</p>}
      <StepProgress job={job?.agent === "pipeline" ? job : null} labels={labels} />
    </Card>
  );
}

const freqText = (s: J) =>
  s.frequency === "hourly" ? `Hourly at :${s.time_of_day.slice(3)}`
    : s.frequency === "daily" ? `Daily ${s.time_of_day}` : `Weekly ${WEEKDAYS[s.weekday].slice(0, 3)} ${s.time_of_day}`;

function ScheduleForm({ m, verifyOn, initial, onSaved, onCancel }: { m: J; verifyOn: boolean; initial: J | null; onSaved: () => void; onCancel: () => void }) {
  const [name, setName] = useState(initial?.name ?? "");
  const [cfg, setCfg] = useState<Cfg>(() => initial
    ? { preset: "custom", steps: [...initial.preset.steps], opts: { ...DEFAULT_OPTS, ...initial.preset } } : fromPreset(m, "full"));
  const [freq, setFreq] = useState(initial?.frequency ?? "daily");
  const [time, setTime] = useState(initial?.time_of_day ?? "02:00");
  const [weekday, setWeekday] = useState(initial?.weekday ?? 0);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    setErr(""); setBusy(true);
    try {
      const body = { name, preset: toParams(m, cfg), frequency: freq, time_of_day: time, weekday };
      if (initial) await send(`/api/schedules/${initial.id}`, "PATCH", body); else await send("/api/schedules", "POST", body);
      onSaved();
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  return (
    <div className="inset mb-4 p-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1"><span className="eyebrow">Name</span>
          <input className="field w-52" maxLength={60} value={name} placeholder="Nightly refresh" onChange={(e) => setName(e.target.value)} /></label>
        <label className="flex flex-col gap-1"><span className="eyebrow">Frequency</span>
          <select className="field" value={freq} onChange={(e) => setFreq(e.target.value)}>
            <option value="hourly">Hourly</option><option value="daily">Daily</option><option value="weekly">Weekly</option>
          </select></label>
        {freq === "weekly" && (
          <label className="flex flex-col gap-1"><span className="eyebrow">Weekday</span>
            <select className="field" value={weekday} onChange={(e) => setWeekday(Number(e.target.value))}>
              {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
            </select></label>
        )}
        <label className="flex flex-col gap-1"><span className="eyebrow">{freq === "hourly" ? "Time (hourly uses the minutes)" : "Time (local)"}</span>
          <input className="field num w-28" type="time" value={time} onChange={(e) => setTime(e.target.value)} /></label>
      </div>
      <div className="mt-4"><StepPicker m={m} cfg={cfg} setCfg={setCfg} verifyOn={verifyOn} /></div>
      {err && <p className="mt-3 text-xs text-bad">{err}</p>}
      <div className="mt-4 flex gap-2">
        <button className="btn btn-gold" disabled={busy || !name.trim() || !cfg.steps.length} onClick={save}>{initial ? "Save changes" : "Create schedule"}</button>
        <button className="btn" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

export function Schedules() {
  const meta = useApi<J>("/api/pipeline/meta");
  const settings = useApi<J>("/api/settings");
  const list = useApi<J>("/api/schedules");
  const [form, setForm] = useState<J | "new" | null>(null);
  const [err, setErr] = useState("");
  const reload = list.reload;
  useEffect(() => {
    const t = setInterval(() => reload?.(), 15000);
    return () => clearInterval(t);
  }, [reload]);
  const act = useCallback(async (fn: () => Promise<unknown>) => {
    setErr("");
    try { await fn(); } catch (e) { setErr((e as Error).message); }
    reload?.();
  }, [reload]);

  if (list.error?.startsWith("404") || meta.error?.startsWith("404"))
    return <Card title="Schedules"><Empty title="Restart the backend to enable schedules" body="The running backend does not have the scheduler API yet." /></Card>;
  const m = meta.data;
  const rows: J[] = list.data?.schedules ?? [];
  const summary = (s: J) => {
    const names = s.preset.steps.map((k: string) => m?.steps.find((x: J) => x.key === k)?.label ?? k);
    return names.length > 3 ? `${names.slice(0, 3).join(", ")} +${names.length - 3}` : names.join(", ");
  };
  return (
    <Card title="Schedules" sub="Runs while the backend is running · local time" menu={false}
      right={<button className="btn" disabled={!m} onClick={() => setForm("new")}><Zap size={13} /> New schedule</button>}>
      {m && form && (
        <ScheduleForm key={form === "new" ? "new" : form.id} m={m} verifyOn={!!settings.data?.email_verify_enabled}
          initial={form === "new" ? null : form} onCancel={() => setForm(null)} onSaved={() => { setForm(null); reload?.(); }} />
      )}
      {err && <p className="mb-3 text-xs text-bad">{err}</p>}
      {!rows.length ? <Empty title="No schedules" body="Create one to run a pipeline automatically (hourly, daily or weekly)." /> : (
        <div className="overflow-x-auto">
          <table className="tbl w-full text-[13px]">
            <thead><tr><th>Name</th><th>Steps</th><th>When</th><th>Next run</th><th>Last result</th><th>On</th><th /></tr></thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id}>
                  <td className="font-medium">{s.name}</td>
                  <td className="max-w-[240px] truncate text-mute" title={s.preset.steps.join(", ")}>{summary(s)}</td>
                  <td className="num">{freqText(s)}</td>
                  <td className="num text-mute">{s.enabled ? date(s.next_run_at) : "paused"}</td>
                  <td className="num text-xs">
                    {s.last_note ? (
                      <span className={s.last_note.startsWith("skipped") ? "text-warn" : s.last_status === "failed" ? "text-bad" : s.last_status === "done" ? "text-ok" : "text-mute"}>
                        {s.last_note.startsWith("skipped") ? s.last_note : `${s.last_status ?? s.last_note}${s.last_run_at ? " · " + date(s.last_run_at) : ""}`}
                      </span>
                    ) : "-"}
                  </td>
                  <td><Switch on={s.enabled} label={`Enable ${s.name}`} onChange={(v) => act(() => send(`/api/schedules/${s.id}`, "PATCH", { enabled: v }))} /></td>
                  <td className="whitespace-nowrap text-right">
                    <button className="btn mr-1" title="Run now" onClick={() => act(() => send(`/api/schedules/${s.id}/run-now`, "POST"))}><Play size={12} /></button>
                    <button className="btn mr-1" title="Edit" onClick={() => setForm(s)}><Pencil size={12} /></button>
                    <button className="btn" title="Delete" onClick={() => { if (window.confirm(`Delete schedule "${s.name}"?`)) act(() => send(`/api/schedules/${s.id}`, "DELETE")); }}><Trash2 size={12} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
