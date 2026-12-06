"use client";
import { useApi, type J } from "@/lib/api";
import { Async, BigNum, Card, Empty, Kpi, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { HPillBars, SegLegend } from "@/components/viz/Bars";
import { SegDonut } from "@/components/viz/SegDonut";
import { n0 } from "@/lib/format";

const cols = [
  { header: "Source", accessorKey: "source", cell: ({ getValue }: J) => <span className="font-medium capitalize">{getValue()}</span> },
  { header: "Leads", accessorKey: "leads", cell: ({ getValue }: J) => <span className="num">{n0(getValue())}</span> },
  { header: "With contact", accessorKey: "with_contact", cell: ({ getValue }: J) => <span className="num">{n0(getValue())}</span> },
  { header: "Contact yield", accessorKey: "contact_yield_pct", cell: ({ getValue }: J) => <span className="num text-violet-hi">{getValue()}%</span> },
  { header: "Email yield", accessorKey: "email_yield_pct", cell: ({ getValue }: J) => <span className="num">{getValue()}%</span> },
  { header: "Crawl failed", accessorKey: "failed", cell: ({ getValue }: J) => <span className="num text-mute">{n0(getValue())}</span> },
  { header: "Avg score", accessorKey: "avg_score", cell: ({ getValue }: J) => <span className="num">{getValue()}</span> },
];

const STACK = [
  { label: "Has email", color: "var(--s1)" },
  { label: "Contact, no email", color: "var(--s2)" },
  { label: "No contact", color: "color-mix(in srgb, var(--mute) 45%, var(--track))" },
];

export default function PipelinePage() {
  const s = useApi<J>("/api/sources");
  return (
    <Async state={s}>
      {(d) => {
        const ok = d.crawl.find((x: J) => x.name === "ok")?.value ?? 0;
        const failed = d.crawl.find((x: J) => x.name === "failed")?.value ?? 0;
        const top = d.funnel[0]?.value || 1;
        return (
          <div className="grid grid-cols-12 gap-4">
            <Kpi className="col-span-6 xl:col-span-3" label="Total leads" value={d.total} sub="All sources" />
            <Kpi className="col-span-6 xl:col-span-3" label="Sources" value={d.sources.length} sub="Active feeds" />
            <Card className="col-span-6 xl:col-span-3" title="Crawl success" sub="Sites read OK">
              <DotGauge value={ok + failed ? Math.round((100 * ok) / (ok + failed)) : 0} label={`${n0(ok)} ok`} size={140} dots={32} />
            </Card>
            <Card className="col-span-6 xl:col-span-3" title="Crawl failed" sub="Unreachable or blocked">
              <BigNum value={failed} />
              <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                <Stat label="Failure rate" value={ok + failed ? `${((100 * failed) / (ok + failed)).toFixed(1)}%` : "-"} tone="var(--bad)" />
                <Stat label="Crawled" value={n0(ok + failed)} />
              </div>
            </Card>
            {!d.sources.length ? (
              <Card className="col-span-12"><Empty title="No sources yet" body="Sources appear once leads are discovered." /></Card>
            ) : (
              <>
                <Card className="col-span-12 lg:col-span-7" title="Contact yield by source" sub="Stacked by contact status" right={<SegLegend items={STACK} />}>
                  <HPillBars labelW={110} valueW={64} track={20} gap={18}
                    rows={d.sources.map((x: J) => ({
                      name: x.source, value: x.leads, display: `${x.contact_yield_pct}%`,
                      segments: [
                        { value: x.with_email, color: "linear-gradient(90deg, var(--bar-bot), var(--bar-top))", label: STACK[0].label },
                        { value: x.with_contact - x.with_email, color: STACK[1].color, label: STACK[1].label },
                        { value: x.leads - x.with_contact, color: "color-mix(in srgb, var(--mute) 30%, var(--track))", label: STACK[2].label },
                      ],
                    }))} />
                  <p className="mono-label mt-5 border-t border-hair pt-3">Bar length = leads · value = contact yield</p>
                </Card>
                <Card className="col-span-12 lg:col-span-5" title="Leads by source" sub="Share of discovered leads">
                  <SegDonut data={d.sources.map((x: J) => ({ name: x.source, value: x.leads }))} label="Leads" size={190} />
                </Card>
                <Card className="col-span-12" title="Source performance" sub="Yield and quality per source">
                  <DataTable columns={cols} data={d.sources} />
                </Card>
              </>
            )}
            <Card className="col-span-12 lg:col-span-7" title="Pipeline funnel" sub="Discovered → outreach-ready">
              <HPillBars labelW={130} valueW={86} track={18} gap={14}
                rows={d.funnel.map((f: J, i: number) => ({
                  name: f.stage, value: f.value, display: `${n0(f.value)} · ${Math.round((100 * f.value) / top)}%`,
                  color: i === d.funnel.length - 1 ? "linear-gradient(90deg, color-mix(in srgb, var(--hi) 80%, black), var(--hi))" : undefined,
                }))} />
            </Card>
            <Card className="col-span-12 lg:col-span-5" title="Crawl outcome" sub="Website reader results">
              <HPillBars labelW={110} track={18} gap={16}
                rows={d.crawl.map((x: J) => ({ name: x.name, value: x.value, color: x.name === "failed" ? "var(--hi)" : x.name === "ok" ? undefined : "var(--s3)" }))} />
            </Card>
          </div>
        );
      }}
    </Async>
  );
}
