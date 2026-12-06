"use client";
import { useApi, type J } from "@/lib/api";
import { safeUrl } from "@/lib/format";
import { Async, BigNum, Card, LeadLink, Pill, Stat } from "@/components/ui";
import { HPillBars } from "@/components/viz/Bars";
import { DataTable } from "@/components/DataTable";
import { date, n0 } from "@/lib/format";

const lead = { header: "Lead", accessorKey: "name", cell: ({ row }: J) => <LeadLink id={row.original.lead_id ?? row.original.id} name={row.original.name} domain={row.original.domain} /> };

const invalidCols = [
  { header: "Email", accessorKey: "value", cell: ({ getValue }: J) => <span className="num text-xs">{getValue()}</span> },
  lead,
  { header: "Check", id: "chk", enableSorting: false, cell: ({ row }: J) => (
    <div className="flex gap-1">
      {row.original.valid === 0 && <Pill tone="bad">invalid format</Pill>}
      {row.original.mx_ok === 0 && <Pill tone="bad">no MX</Pill>}
    </div>
  ) },
];
const failedCols = [
  lead,
  { header: "Status", accessorKey: "status_code", cell: ({ getValue }: J) => <Pill tone="bad">{getValue() ?? "ERR"}</Pill> },
  { header: "Error", accessorKey: "error", cell: ({ getValue }: J) => <span className="num line-clamp-2 max-w-md text-xs text-bad">{getValue() || "No error text logged"}</span> },
  { header: "Website", accessorKey: "website", cell: ({ getValue }: J) => getValue() ? <a className="num text-xs text-violet-hi hover:underline" href={safeUrl(getValue())} target="_blank" rel="noopener noreferrer">{String(getValue()).replace(/^https?:\/\//, "")}</a> : "-" },
];
const plainCols = [lead, { header: "Website", accessorKey: "website", cell: ({ getValue }: J) => <span className="num text-xs text-mute">{getValue() || "-"}</span> }];
const staleCols = [lead, { header: "Last crawled", accessorKey: "last_crawled_at", cell: ({ getValue }: J) => <span className="num text-xs">{date(getValue())}</span> }];

export default function QualityPage() {
  const s = useApi<J>("/api/quality");
  return (
    <Async state={s}>
      {(d) => (
        <div className="grid grid-cols-12 gap-4">
          <Card className="col-span-12 md:col-span-4" title="Invalid emails" sub="Format / MX failed">
            <BigNum value={d.invalid_emails.length} />
            <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
              <Stat label="Unchecked" value={n0(d.unchecked_emails)} />
              <Stat label="Status" value={d.invalid_emails.length ? "review" : "clean"} tone={d.invalid_emails.length ? "var(--bad)" : "var(--ok)"} />
            </div>
          </Card>
          <Card className="col-span-12 md:col-span-4" title="Failed crawls" sub="Site unreachable or blocked">
            <BigNum value={d.failed_crawls.length} />
            <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
              <Stat label="Never crawled" value={n0(d.never_crawled.length)} tone="var(--s3)" />
              <Stat label="Failure rate" value={d.total ? `${((100 * d.failed_crawls.length) / d.total).toFixed(1)}%` : "-"} tone="var(--bad)" />
            </div>
          </Card>
          <Card className="col-span-12 md:col-span-4" title="Stale leads" sub="Last crawl 30+ days ago">
            <BigNum value={d.stale.length} />
            <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
              <Stat label="Total leads" value={n0(d.total)} />
              <Stat label="Fresh" value={d.total ? `${Math.round((100 * (d.total - d.stale.length)) / d.total)}%` : "-"} tone="var(--ok)" />
            </div>
          </Card>
          <Card className="col-span-12" title="Missing data" sub="Share of all leads lacking each field · %">
            <HPillBars labelW={110} valueW={92} unit="%" max={100} ticks={[0, 25, 50, 75, 100]} track={16} gap={14}
              rows={d.missing.map((x: J) => ({ name: x.name, value: x.pct, display: `${x.pct}% · ${n0(x.value)}`, color: x.pct >= 50 ? "var(--hi)" : x.pct >= 30 ? "var(--s4)" : "var(--s5)" }))} />
          </Card>
          <Card className="col-span-12 xl:col-span-6" title="Invalid or undeliverable emails" sub="Format or MX check failed">
            <DataTable columns={invalidCols} data={d.invalid_emails} pageSize={8} emptyTitle="No invalid emails" emptyBody="Every checked email passed format and MX validation." />
          </Card>
          <Card className="col-span-12 xl:col-span-6" title="Failed crawls" sub="Website reader errors">
            <DataTable columns={failedCols} data={d.failed_crawls} pageSize={8} emptyTitle="No failed crawls" />
          </Card>
          <Card className="col-span-12 xl:col-span-6" title="Never crawled" sub="No website visit yet">
            <DataTable columns={plainCols} data={d.never_crawled} pageSize={8} emptyTitle="Every lead has been crawled" />
          </Card>
          <Card className="col-span-12 xl:col-span-6" title="Stale leads" sub="Last crawl more than 30 days ago">
            <DataTable columns={staleCols} data={d.stale} pageSize={8} emptyTitle="Nothing is stale" />
          </Card>
        </div>
      )}
    </Async>
  );
}
