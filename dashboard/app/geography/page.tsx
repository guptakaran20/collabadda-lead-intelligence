"use client";
import { useApi, type J } from "@/lib/api";
import { Async, Card, Empty } from "@/components/ui";
import { Heatmap } from "@/components/charts";
import { HPillBars, TrackBars } from "@/components/viz/Bars";
import { SegDonut } from "@/components/viz/SegDonut";

export default function GeographyPage() {
  const s = useApi<J>("/api/geography");
  return (
    <Async state={s}>
      {(d) => (
        <div className="grid grid-cols-12 gap-4">
          <Card className="col-span-12 lg:col-span-5" title="Industry mix" sub="Top 5 industries + other">
            <SegDonut data={d.industries} label="Industry tags" />
          </Card>
          <Card className="col-span-12 lg:col-span-7" title="Leads by city" sub="Top 15 cities · best highlighted">
            {d.cities.length ? <TrackBars data={d.cities} height={250} /> : <Empty title="No cities yet" />}
            <div className="mt-5 flex flex-wrap gap-x-4 gap-y-1.5 border-t border-hair pt-3">
              {d.cities.slice(0, 8).map((c: J) => (
                <span key={c.name} className="num text-[11px] text-mute"><span className="text-fg">{c.name.slice(0, 3).toUpperCase()}</span> {c.name}</span>
              ))}
            </div>
          </Card>
          <Card className="col-span-12 lg:col-span-8" title="Leads by industry" sub="Top 30 industries">
            <HPillBars rows={d.industries} labelW={200} track={12} gap={10} />
          </Card>
          <Card className="col-span-12 lg:col-span-4" title="Leads by country" sub="Country of record">
            <HPillBars rows={d.countries.map((x: J, i: number) => ({ ...x, color: i ? "var(--s6)" : undefined }))} labelW={90} track={16} gap={16} />
          </Card>
          <Card className="col-span-12" title="Industry × contact coverage" sub="Share of leads in each top industry reachable by channel">
            <Heatmap rows={d.matrix} cols={[
              { key: "email", label: "Email" }, { key: "phone", label: "Phone" },
              { key: "instagram", label: "Instagram" }, { key: "linkedin", label: "LinkedIn" },
            ]} />
          </Card>
        </div>
      )}
    </Async>
  );
}
