"use client";
import Link from "next/link";
import { useApi, type J } from "@/lib/api";
import { Async, Card, Kpi, Pill } from "@/components/ui";
import { DataTable } from "@/components/DataTable";

const side = (idKey: string, nameKey: string, domKey: string) => ({ row }: J) => (
  <Link href={`/leads/${row.original[idKey]}`} className="group">
    <div className="font-medium group-hover:text-violet-hi">{row.original[nameKey]}</div>
    <div className="num text-[11px] text-mute">{row.original[domKey]}</div>
  </Link>
);
const cols = [
  { header: "Lead A", accessorKey: "a_name", cell: side("lead_a", "a_name", "a_domain") },
  { header: "Lead B", accessorKey: "b_name", cell: side("lead_b", "b_name", "b_domain") },
  { header: "City", accessorKey: "city", cell: ({ getValue }: J) => <span className="text-xs">{getValue() || "-"}</span> },
  { header: "Match", accessorKey: "score", cell: ({ getValue }: J) => <Pill tone="gold">{Number(getValue()).toFixed(2)}</Pill> },
  { header: "Reason", accessorKey: "reason", cell: ({ getValue }: J) => <span className="text-xs text-mute">{getValue() || "-"}</span> },
];

export default function DuplicatesPage() {
  const s = useApi<J>("/api/duplicates");
  return (
    <Async state={s}>
      {(d) => {
        const high = d.rows.filter((r: J) => Number(r.score) >= 0.9).length;
        const cities = new Set(d.rows.map((r: J) => r.city).filter(Boolean)).size;
        return (
          <div className="grid grid-cols-12 gap-4">
            <Kpi className="col-span-12 md:col-span-4" label="Flagged pairs" value={d.total} sub="Pending review" />
            <Kpi className="col-span-6 md:col-span-4" label="Strong matches" value={high} sub="Similarity ≥ 0.90" />
            <Kpi className="col-span-6 md:col-span-4" label="Cities affected" value={cities} sub="Same-city pairs" />
            <Card className="col-span-12" title="Possible duplicate leads" sub="Same-city leads with very similar names">
              <DataTable columns={cols} data={d.rows} pageSize={15}
                emptyTitle="No duplicates flagged" emptyBody="No pending pairs. Duplicate detection compares lead names within the same city." />
            </Card>
          </div>
        );
      }}
    </Async>
  );
}
