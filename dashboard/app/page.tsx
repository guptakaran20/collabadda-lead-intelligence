"use client";
import { useApi, type J } from "@/lib/api";
import { Async, BigNum, Card, Empty, LeadLink, Pill, ScoreBar, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { Columns, PillColumns } from "@/components/viz/PillColumns";
import { SegDonut } from "@/components/viz/SegDonut";
import { HPillBars, TrackBars } from "@/components/viz/Bars";
import { CountUp } from "@/components/viz/motion";
import { n0 } from "@/lib/format";

const SEN: Record<string, string> = { founder: "Founder", c_level: "C-level", vp: "VP", head: "Head", manager: "Manager" };

const topCols = [
  { header: "Lead", accessorKey: "name", cell: ({ row }: J) => <LeadLink id={row.original.id} name={row.original.name} domain={row.original.domain} /> },
  { header: "Location", accessorFn: (r: J) => [r.city, r.country].filter(Boolean).join(", ") || "-", cell: ({ getValue }: J) => <span className="text-xs text-mute">{getValue()}</span> },
  { header: "Email", accessorKey: "email", cell: ({ getValue }: J) => <span className="num text-xs">{getValue() || <span className="text-dim">-</span>}</span> },
  { header: "Phone", accessorKey: "phone", cell: ({ getValue }: J) => <span className="num text-xs">{getValue() || <span className="text-dim">-</span>}</span> },
  { header: "Instagram", accessorKey: "instagram", cell: ({ getValue }: J) => getValue() ? <Pill tone="pink">@{getValue()}</Pill> : <span className="text-dim">-</span> },
  { header: "Score", accessorKey: "score", cell: ({ getValue }: J) => <ScoreBar score={getValue()} /> },
];

/** Older backends have no `scoring` block: derive what we can so the card still shows rule-based scoring. */
function scoringOf(d: J) {
  if (d.scoring) return d.scoring;
  const h = d.score_hist.map((x: J) => x.value);
  const sum = (a: number[]) => a.reduce((s, x) => s + x, 0);
  return {
    mode: "rule-based", ai_enabled: false, avg: d.kpis.avg_score, median: null, total: d.kpis.total,
    buckets: [{ name: "0-29", value: sum(h.slice(0, 3)) }, { name: "30-59", value: sum(h.slice(3, 6)) }, { name: "60+", value: sum(h.slice(6)) }],
    top_rules_met: [],
  };
}

function Reach({ label, pct, count }: { label: string; pct: number; count: number }) {
  return (
    <div>
      <div className="flex items-baseline justify-between">
        <span className="mono-label">{label}</span>
        <span className="num text-[11px] text-mute">{n0(count)}</span>
      </div>
      <div className="mt-1.5 flex items-center gap-3">
        <div className="big-num w-[70px] text-[24px]"><CountUp value={pct} format={(v) => `${Math.round(v)}%`} /></div>
        <div className="h-[8px] flex-1 overflow-hidden rounded-full bg-track">
          <div className="h-full rounded-full" style={{ width: `${pct}%`, background: "linear-gradient(90deg, var(--bar-bot), var(--bar-top))", boxShadow: "0 0 10px -2px color-mix(in srgb, var(--accent) var(--glow-a), transparent)" }} />
        </div>
      </div>
    </div>
  );
}

export default function Overview() {
  const s = useApi<J>("/api/overview");
  return (
    <Async state={s}>
      {(d) => {
        const k = d.kpis;
        const sc = scoringOf(d);
        const s60 = sc.buckets?.[2]?.value ?? 0;
        const spark = [...d.by_industry, ...d.by_city].sort((a: J, b: J) => b.value - a.value);
        const funnelTop = d.funnel[0]?.value || 1;
        const peak = d.score_hist.reduce((b: J, x: J) => (x.value > b.value ? x : b), d.score_hist[0] ?? { value: 0 });
        return (
          <div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Total leads" sub="Leads · all sources">
              <div className="flex items-end justify-between gap-3">
                <BigNum value={k.total} />
                <div className="mb-1 flex flex-col items-end gap-1">
                  <Pill tone="violet" dot>{d.by_source.length} sources</Pill>
                </div>
              </div>
              <div className="mono-label mb-2 mt-6 !text-[9.5px]">Top industries & cities</div>
              <PillColumns data={spark} height={74} />
            </Card>

            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Email coverage" sub="Leads → email found">
              <DotGauge value={k.with_email.pct} label="With email" size={176} />
              <div className="mt-3 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                <Stat label="Leads" value={n0(k.with_email.count)} />
                <Stat label="Valid + MX" value={n0(k.valid_emails)} />
              </div>
            </Card>

            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Lead score" sub={sc.mode === "ai" ? "Rules + AI" : "Free rule-based"}
              right={<Pill tone="ok" dot>active</Pill>} menu={false}>
              <DotGauge value={sc.avg} suffix="" decimals={0} label="Avg score" size={176} />
              <div className="mt-3 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                <Stat label="Median" value={sc.median ?? "-"} />
                <Stat label="Score 60+" value={n0(s60)} tone="var(--accent-2)" />
              </div>
            </Card>

            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Channel reach" sub="Leads per channel">
              <div className="space-y-4">
                <Reach label="Phone" pct={k.with_phone.pct} count={k.with_phone.count} />
                <Reach label="Instagram" pct={k.with_instagram.pct} count={k.with_instagram.count} />
                <Reach label="LinkedIn" pct={k.with_linkedin.pct} count={k.with_linkedin.count} />
                <Reach label="Crawl success" pct={k.crawl_success_pct} count={k.crawl_ok} />
              </div>
            </Card>

            <Card className="col-span-12 lg:col-span-5" title="Leads by industry" sub="Partnership group · top 5 + other">
              <SegDonut data={d.by_industry} label="Industry tags" />
            </Card>

            <Card className="col-span-12 lg:col-span-7" title="Score distribution" sub="Leads per 10-point bucket · 60+ highlighted">
              <Columns
                data={d.score_hist.map((x: J) => ({ name: x.bucket.split("-")[0], value: x.value }))}
                highlight={(_, i) => i >= 6}
                height={196}
                legend={[
                  { label: "Total", value: <CountUp value={k.total} />, color: "var(--mute)" },
                  { label: "Score 60+", value: <CountUp value={s60} />, color: "var(--bar-top)" },
                  { label: `Peak · ${peak.bucket ?? "-"}`, value: <CountUp value={peak.value} />, color: "var(--accent)" },
                  { label: "Avg / lead", value: <CountUp value={sc.avg} format={(v) => v.toFixed(1)} />, color: "var(--s3)" },
                ]}
              />
            </Card>

            <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Contact coverage" sub="Leads with each channel · %">
              <HPillBars rows={d.coverage} unit="%" max={100} ticks={[0, 50, 100]} labelW={84} />
            </Card>

            <Card className="col-span-12 md:col-span-6 xl:col-span-4" title="Pipeline funnel" sub="Discovered → outreach-ready">
              <HPillBars
                labelW={128} track={18} gap={14}
                rows={d.funnel.map((f: J, i: number) => ({
                  name: f.stage, value: f.value, display: `${Math.round((100 * f.value) / funnelTop)}%`,
                  color: i === d.funnel.length - 1 ? "linear-gradient(90deg, color-mix(in srgb, var(--hi) 80%, black), var(--hi))" : undefined,
                }))}
              />
              <div className="mt-5 flex items-center justify-between border-t border-hair pt-3">
                <span className="mono-label">Outreach-ready</span>
                <span className="num text-[13px]">{n0(d.funnel[d.funnel.length - 1]?.value)} <span className="text-mute">/ {n0(funnelTop)}</span></span>
              </div>
            </Card>

            <Card className="col-span-12 xl:col-span-4" title="Leads by city" sub="Top cities · best highlighted">
              {d.by_city.length ? <TrackBars data={d.by_city} height={178} /> : <Empty title="No cities yet" />}
            </Card>

            {d.decision_makers && (
              <Card className="col-span-12" title="Decision makers" sub="Founders and marketing leads found on brand sites">
                <div className="grid items-center gap-6 md:grid-cols-3">
                  <div>
                    <DotGauge value={d.decision_makers.companies_pct} label="Companies with 1+" size={168} />
                    <div className="num mt-1 text-center text-[11px] text-mute">{n0(d.decision_makers.companies_with_people)} of {n0(k.total)} companies</div>
                  </div>
                  <div>
                    <div className="flex items-end justify-between"><BigNum value={d.decision_makers.people} suffix="people" size={46} /><Pill tone="violet" dot>{n0(d.decision_makers.with_linkedin)} on LinkedIn</Pill></div>
                    <div className="mt-5 grid grid-cols-3 gap-3 border-t border-hair pt-3">
                      <Stat label="Found" value={n0(d.decision_makers.emails_found)} tone="var(--s6)" />
                      <Stat label="Guessed" value={n0(d.decision_makers.emails_guessed)} tone="var(--warn)" />
                      <Stat label="Verified" value={n0(d.decision_makers.emails_verified)} tone="var(--ok)" />
                    </div>
                    <div className="mono-label mt-3 !text-[9.5px]">Emails on people · found on site / pattern guess / SMTP verified</div>
                  </div>
                  <div>
                    <div className="mono-label mb-2 !text-[9.5px]">By seniority</div>
                    {d.decision_makers.by_seniority.length ? (
                      <HPillBars labelW={78} rows={d.decision_makers.by_seniority.map((r: J) => ({ ...r, name: SEN[r.name] ?? r.name }))} />
                    ) : <Empty title="No people yet" body="Run the Decision makers agent." />}
                  </div>
                </div>
              </Card>
            )}

            <Card className="col-span-12 lg:col-span-6" title="Scoring rules met" sub="Share of leads earning each rule">
              {sc.top_rules_met.length ? (
                <HPillBars labelW={190} unit="%" max={100} ticks={[0, 50, 100]}
                  rows={[...sc.top_rules_met].sort((a: J, b: J) => b.pct - a.pct).map((r: J) => ({ name: `${r.rule} +${r.max}`, value: r.pct }))} />
              ) : <Empty title="Restart the backend to see rule breakdown" body="Scores are computed with the free rule-based scorer; the updated backend also reports which rules each lead meets." />}
            </Card>

            <Card className="col-span-12 lg:col-span-6" title="Email types" sub="Classified by the part before the @">
              <HPillBars labelW={100}
                rows={[...d.email_types].sort((a: J, b: J) => b.value - a.value).map((r: J, i: number) => ({ ...r, color: i < 3 ? undefined : "color-mix(in srgb, var(--accent) 38%, var(--track))" }))} />
            </Card>

            <Card className="col-span-12" title="Top 10 leads by score" sub="Highest rule-based score first">
              <DataTable columns={topCols} data={d.top_leads} emptyTitle="No leads yet" emptyBody="Run the discovery pipeline to fill this table." />
            </Card>
          </div>
        );
      }}
    </Async>
  );
}
