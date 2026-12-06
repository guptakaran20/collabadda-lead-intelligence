"use client";
import { useApi, type J } from "@/lib/api";
import { Async, BigNum, Card, Empty, Kpi, LeadLink, Pill, Stat } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { DotGauge } from "@/components/viz/DotGauge";
import { Columns } from "@/components/viz/PillColumns";
import { SegDonut } from "@/components/viz/SegDonut";
import { compact, n0 } from "@/lib/format";

const cols = [
  { header: "Profile", accessorKey: "username", cell: ({ row }: J) => (
    <div><div className="num text-fg">@{row.original.username}</div><div className="text-[11px] text-mute">{row.original.full_name}</div></div>
  ) },
  { header: "Lead", accessorKey: "lead_name", cell: ({ row }: J) => row.original.lead_id ? <LeadLink id={row.original.lead_id} name={row.original.lead_name} domain={row.original.domain} /> : "-" },
  { header: "Followers", accessorKey: "followers", cell: ({ getValue }: J) => <span className="num">{n0(getValue())}</span> },
  { header: "Following", accessorKey: "following", cell: ({ getValue }: J) => <span className="num text-mute">{compact(getValue())}</span> },
  { header: "Posts", accessorKey: "media_count", cell: ({ getValue }: J) => <span className="num text-mute">{compact(getValue())}</span> },
  { header: "Type", accessorKey: "is_business", cell: ({ getValue }: J) => getValue() ? <Pill tone="pink" dot>business</Pill> : <Pill>personal</Pill> },
  { header: "Bio", accessorKey: "biography", enableSorting: false, cell: ({ getValue }: J) => <span className="line-clamp-2 max-w-sm text-xs text-mute">{getValue() || "-"}</span> },
];

export default function InstagramPage() {
  const s = useApi<J>("/api/instagram");
  return (
    <Async state={s}>
      {(d) => {
        const checkedPct = d.known_handles ? Math.min(100, Math.round((100 * d.total) / d.known_handles)) : 0;
        return (
          <div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Handles known" sub="Found on sites / Wikidata">
              <BigNum value={d.known_handles} />
              <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                <Stat label="Pending" value={n0(d.pending)} tone="var(--s3)" />
                <Stat label="Checked" value={n0(d.total)} />
              </div>
            </Card>
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Profiles checked" sub="Handles → Graph API lookup">
              <DotGauge value={checkedPct} label="Checked" size={160} />
            </Card>
            <Card className="col-span-12 md:col-span-6 xl:col-span-3" title="Business accounts" sub={d.total ? `${Math.round((100 * d.business) / d.total)}% of checked` : "Of checked profiles"}>
              <BigNum value={d.business} />
              <div className="mt-5 grid grid-cols-2 gap-3 border-t border-hair pt-3">
                <Stat label="Not business" value={n0(d.not_business)} />
                <Stat label="Other / failed" value={n0(d.other)} />
              </div>
            </Card>
            <Kpi className="col-span-12 md:col-span-6 xl:col-span-3" label="Bio has contact" value={d.with_bio_contact} sub="Email / DM / phone hints" />
            {d.total === 0 ? (
              <Card className="col-span-12" title="Instagram enrichment" sub="Graph API · not run yet">
                <Empty title="No Instagram profiles checked yet"
                  body={<>The backend knows {n0(d.known_handles)} Instagram handles but has not looked any up. Set <span className="num text-fg">IG_USER_ID</span> and <span className="num text-fg">IG_ACCESS_TOKEN</span> and run the Instagram agent to fetch followers, bios and business status.</>} />
              </Card>
            ) : (
              <>
                <Card className="col-span-12 lg:col-span-5" title="Business vs not business" sub="Account type split">
                  <SegDonut data={[{ name: "Business", value: d.business }, { name: "Not business", value: d.not_business }, { name: "Other / failed", value: d.other }]}
                    label="Profiles" colors={["var(--s2)", "var(--s1)", "var(--dim)"]} />
                </Card>
                <Card className="col-span-12 lg:col-span-7" title="Follower buckets" sub="Profiles per follower range · biggest highlighted">
                  <Columns data={d.hist.map((x: J) => ({ name: x.bucket, value: x.value }))} highlight={(_, i) => i >= d.hist.length - 2} height={220} />
                </Card>
                <Card className="col-span-12" title="Top profiles by followers" sub="Graph API data">
                  <DataTable columns={cols} data={d.profiles} pageSize={15} />
                </Card>
              </>
            )}
          </div>
        );
      }}
    </Async>
  );
}
