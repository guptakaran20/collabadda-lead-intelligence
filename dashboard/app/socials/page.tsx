"use client";
import { useApi, type J } from "@/lib/api";
import { Async, BigNum, Card, Kpi, LeadLink, Pill } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { HPillBars } from "@/components/viz/Bars";
import { SERIES } from "@/components/viz/SegDonut";
import { n0 } from "@/lib/format";

const cols = [
  { header: "Lead", accessorKey: "name", cell: ({ row }: J) => <LeadLink id={row.original.id} name={row.original.name} domain={row.original.domain} /> },
  { header: "Industry", accessorKey: "industry", cell: ({ getValue }: J) => <span className="text-xs capitalize text-mute">{getValue() || "-"}</span> },
  { header: "City", accessorKey: "city", cell: ({ getValue }: J) => <span className="text-xs">{getValue() || "-"}</span> },
  { header: "Other socials", accessorKey: "platforms", cell: ({ getValue }: J) => (
    <div className="flex flex-wrap gap-1">{getValue() ? String(getValue()).split(",").map((p) => <Pill key={p}>{p}</Pill>) : <span className="text-xs text-dim">none</span>}</div>
  ) },
  { header: "Score", accessorKey: "score", cell: ({ getValue }: J) => <span className="num">{getValue()}</span> },
];

export default function SocialsPage() {
  const s = useApi<J>("/api/socials");
  return (
    <Async state={s}>
      {(d) => {
        const c = (n: string) => d.coverage.find((x: J) => x.name === n) ?? { count: 0, value: 0 };
        const gapPct = d.total ? Math.round((100 * d.missing_count) / d.total) : 0;
        return (
          <div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="LinkedIn" sub="Leads → LinkedIn page">
              <DotGauge value={c("LinkedIn").value} label={`${n0(c("LinkedIn").count)} leads`} size={160} />
            </Card>
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Instagram" sub="Leads → Instagram handle">
              <DotGauge value={c("Instagram").value} label={`${n0(c("Instagram").count)} leads`} size={160} />
            </Card>
            <Kpi className="col-span-12 md:col-span-6 xl:col-span-3" label="No IG or LinkedIn" value={d.missing_count} sub="Outreach gap">
              <div className="h-[8px] overflow-hidden rounded-full bg-track">
                <div className="h-full rounded-full" style={{ width: `${gapPct}%`, background: "var(--hi)", boxShadow: "0 0 12px -2px color-mix(in srgb, var(--hi) var(--glow-a), transparent)" }} />
              </div>
              <div className="num mt-2 text-[11px] text-mute">{gapPct}% of {n0(d.total)} leads</div>
            </Kpi>
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Avg platforms" sub="Per lead · of 6 tracked">
              <BigNum value={d.avg_platforms} decimals={1} suffix="/ 6" />
              <div className="mt-6 flex gap-1.5">
                {Array.from({ length: 6 }, (_, i) => (
                  <div key={i} className="h-[10px] flex-1 rounded-full" style={{ background: i < Math.round(d.avg_platforms) ? SERIES[i] : "var(--track)" }} />
                ))}
              </div>
            </Card>
            <Card className="col-span-12 lg:col-span-6" title="Platform coverage" sub="Leads with a profile on each platform · %">
              <HPillBars rows={d.coverage.map((x: J, i: number) => ({ ...x, color: SERIES[i % 6] }))} unit="%" max={100} ticks={[0, 25, 50, 75, 100]} labelW={90} track={16} gap={16} />
            </Card>
            <Card className="col-span-12 lg:col-span-6" title="Channel overlap" sub="Leads combining channels">
              <HPillBars labelW={230} track={16} gap={16}
                rows={d.cooccurrence.map((x: J) => ({ name: x.name, value: x.value, display: `${x.pct}%`, color: x.name.startsWith("No") ? "var(--hi)" : undefined }))} />
            </Card>
            <Card className="col-span-12" title="Leads missing Instagram and LinkedIn" sub={`${n0(d.missing_count)} leads · highest score first`}>
              <DataTable columns={cols} data={d.missing} pageSize={10} emptyTitle="Every lead has Instagram or LinkedIn" />
            </Card>
          </div>
        );
      }}
    </Async>
  );
}
