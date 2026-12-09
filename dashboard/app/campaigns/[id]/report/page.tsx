"use client";
import { use } from "react";
import Link from "next/link";
import { ArrowLeft, Printer } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, XAxis, YAxis, LabelList } from "recharts";
import { useApi, type J } from "@/lib/api";
import { cnum, inr, money } from "@/lib/creators";

// Light, print-ready client report. Colours are fixed (not theme tokens) so it reads the same on screen and on paper.
const INK = "#16131c", MUTE = "#6b6677", LINE = "#e4e1ea", ACCENT = "#6d4aff";

const PRINT_CSS = `
@media print {
  aside, header, nav, .no-print { display: none !important; }
  html, body, main { background: #fff !important; color: #000 !important; }
  .report-sheet { box-shadow: none !important; border: 0 !important; padding: 0 !important; max-width: none !important; margin: 0 !important; }
  .report-sheet * { color: #000 !important; }
  .report-sheet table { page-break-inside: auto; }
  .report-sheet tr { page-break-inside: avoid; }
  @page { margin: 14mm; }
}
`;

const fmtDate = (s?: string | null) => (s ? new Date(s + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "");

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[10px] p-3.5" style={{ border: `1px solid ${LINE}`, background: "#faf9fc" }}>
      <div style={{ color: MUTE, fontSize: 11, textTransform: "uppercase", letterSpacing: "0.06em" }}>{label}</div>
      <div style={{ fontSize: 24, fontWeight: 600, marginTop: 4 }}>{value}</div>
    </div>
  );
}

export default function ReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const cid = Number(id);
  const camp = useApi<J>(`/api/campaigns/${cid}`);
  const rep = useApi<J>(`/api/campaigns/${cid}/report`);
  const err = camp.error || rep.error;
  const c: J | null = camp.data;
  const r: J | null = rep.data;

  const rows: J[] = (r?.creators ?? []).filter((x: J) => x.stage !== "dropped" && x.stage !== "shortlisted" && x.stage !== "contacted" && x.stage !== "negotiating");
  const chart = rows.filter((x) => x.views).sort((a, b) => b.views - a.views).map((x) => ({ name: x.name, views: x.views }));
  const posts = rows.filter((x) => x.post_url).length;
  const budget = r?.budget;

  return (
    <div>
      <style>{PRINT_CSS}</style>
      <div className="no-print mb-4 flex flex-wrap items-center justify-between gap-3">
        <Link href={`/campaigns/${cid}`} className="eyebrow inline-flex items-center gap-2 hover:!text-fg"><ArrowLeft size={12} /> Back to campaign</Link>
        <button className="btn btn-gold" onClick={() => window.print()}><Printer size={13} /> Print / Save as PDF</button>
      </div>
      {err && <p className="text-sm text-bad">Could not load the report: {err}</p>}
      {!err && (!c || !r) && <p className="text-sm text-mute">Loading report...</p>}
      {c && r && (
        <article className="report-sheet mx-auto max-w-[900px] rounded-[14px] p-10" style={{ background: "#fff", color: INK, border: `1px solid ${LINE}` }}>
          <div style={{ color: ACCENT, fontSize: 11, letterSpacing: "0.12em", textTransform: "uppercase", fontWeight: 600 }}>Campaign report</div>
          <h1 style={{ fontSize: 30, fontWeight: 600, letterSpacing: "-0.02em", marginTop: 6 }}>{c.name}</h1>
          <div style={{ color: MUTE, fontSize: 14, marginTop: 6 }}>
            {c.brand ? (c.brand.name || c.brand.domain) : "Brand not linked"}
            {c.start_date ? ` · ${fmtDate(c.start_date)}${c.end_date ? ` to ${fmtDate(c.end_date)}` : ""}` : ""}
            {` · Objective: ${c.objective}`}
            {c.platforms ? ` · ${String(c.platforms).replace(/,/g, ", ")}` : ""}
          </div>

          <div className="mt-6 grid grid-cols-2 gap-3 md:grid-cols-3">
            <Tile label="Budget" value={budget != null ? inr(budget) : "-"} />
            <Tile label="Spend" value={inr(r.spend)} />
            <Tile label={budget != null ? "Remaining" : "Budget used"} value={r.budget_remaining != null ? inr(r.budget_remaining) : "-"} />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label="Creators" value={String(r.confirmed_creators)} />
            <Tile label="Posts" value={String(posts)} />
            <Tile label="Views" value={cnum(r.totals.views)} />
            <Tile label="Engagements" value={cnum(r.totals.engagements)} />
            <Tile label="Engagement rate" value={r.er == null ? "-" : `${r.er}%`} />
            <Tile label="Cost per view" value={money(r.cpv, 3)} />
            <Tile label="Cost per engagement" value={money(r.cpe)} />
            <Tile label="Conversions" value={r.totals.conversions ? String(r.totals.conversions) : "-"} />
          </div>

          {chart.length > 0 && (
            <section className="mt-8">
              <h2 style={{ fontSize: 15, fontWeight: 600, marginBottom: 8 }}>Views per creator</h2>
              <div style={{ height: Math.max(160, chart.length * 38 + 30) }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chart} layout="vertical" margin={{ top: 4, right: 48, left: 8, bottom: 0 }}>
                    <CartesianGrid horizontal={false} stroke={LINE} />
                    <XAxis type="number" tick={{ fill: MUTE, fontSize: 11 }} tickLine={false} axisLine={false} tickFormatter={(v: number) => cnum(v)} />
                    <YAxis type="category" dataKey="name" width={110} tick={{ fill: INK, fontSize: 11 }} tickLine={false} axisLine={false} />
                    <Bar dataKey="views" fill={ACCENT} radius={[0, 6, 6, 0]} maxBarSize={22} isAnimationActive={false}>
                      <LabelList dataKey="views" position="right" formatter={(v) => cnum(Number(v))} style={{ fill: INK, fontSize: 11 }} />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
          )}

          <section className="mt-8">
            <h2 style={{ fontSize: 15, fontWeight: 600, marginBottom: 8 }}>Creator performance</h2>
            {!rows.length ? <p style={{ color: MUTE, fontSize: 13 }}>No confirmed creators yet.</p> : (
              <div style={{ overflowX: "auto" }}>
                <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
                  <thead>
                    <tr style={{ textAlign: "left", color: MUTE, fontSize: 11, textTransform: "uppercase", letterSpacing: "0.05em" }}>
                      {["Creator", "Platform", "Post", "Views", "Likes", "Comments", "Eng.", "ER", "CPV"].map((h) => <th key={h} style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{h}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((x) => (
                      <tr key={x.creator_id}>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}><div style={{ fontWeight: 600 }}>{x.name}</div>{x.handle && <div style={{ color: MUTE, fontSize: 11 }}>@{String(x.handle).replace(/^@/, "")}</div>}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}`, textTransform: "capitalize" }}>{x.platform || "-"}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{x.post_url ? <a href={x.post_url} target="_blank" rel="noreferrer" style={{ color: ACCENT, textDecoration: "underline" }}>View post</a> : "-"}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{cnum(x.views)}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{cnum(x.likes)}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{cnum(x.comments)}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{cnum(x.engagements)}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{x.er == null ? "-" : `${x.er}%`}</td>
                        <td style={{ padding: "8px 6px", borderBottom: `1px solid ${LINE}` }}>{money(x.cpv, 3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <footer style={{ color: MUTE, fontSize: 11, marginTop: 28, borderTop: `1px solid ${LINE}`, paddingTop: 10 }}>
            Engagements = likes + comments + shares + saves. ER = engagements / views. CPV and CPE use agreed creator fees. Generated {new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}.
          </footer>
        </article>
      )}
    </div>
  );
}
