"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useApi, type J } from "@/lib/api";
import { Card, Empty, Pill, Skeleton, type Tone } from "@/components/ui";

// ---- tiny date helpers (local time, no library)
const pad = (n: number) => String(n).padStart(2, "0");
const iso = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const addDays = (d: Date, n: number) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const monthStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), 1);
/** Monday-first weekday index 0..6 */
const dow = (d: Date) => (d.getDay() + 6) % 7;
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

const KIND: Record<string, { label: string; color: string; tone: Tone }> = {
  content_due: { label: "Content due", color: "var(--s1)", tone: "violet" },
  campaign_start: { label: "Campaign start", color: "var(--ok)", tone: "ok" },
  campaign_end: { label: "Campaign end", color: "var(--s2)", tone: "pink" },
  brand_followup: { label: "Brand follow-up", color: "var(--warn)", tone: "gold" },
};
const chipColor = (e: J) => (e.overdue ? "var(--bad)" : KIND[e.kind]?.color ?? "var(--mute)");

function Chip({ e }: { e: J }) {
  const c = chipColor(e);
  return (
    <Link href={e.href} title={`${KIND[e.kind]?.label ?? e.kind}${e.overdue ? " (overdue)" : ""}: ${e.title}`}
      className="block truncate rounded-[6px] px-1.5 py-[2px] text-[10.5px] leading-tight hover:brightness-125"
      style={{ color: c, background: `color-mix(in srgb, ${c} 15%, transparent)`, border: `1px solid color-mix(in srgb, ${c} 25%, transparent)` }}>
      {e.title}
    </Link>
  );
}

export default function CalendarPage() {
  const today = useMemo(() => new Date(), []);
  const [cursor, setCursor] = useState(() => monthStart(new Date()));
  const first = addDays(cursor, -dow(cursor));
  const weeks = Math.ceil((dow(cursor) + new Date(cursor.getFullYear(), cursor.getMonth() + 1, 0).getDate()) / 7);
  const gridEnd = addDays(first, weeks * 7 - 1);
  // The agenda needs the current week even when browsing another month, so fetch a range covering both.
  const weekStart = addDays(today, -dow(today));
  const weekEnd = addDays(weekStart, 6);
  const from = iso(first < weekStart ? first : weekStart);
  const to = iso(gridEnd > weekEnd ? gridEnd : weekEnd);
  const api = useApi<J>(`/api/agency/calendar?start=${from}&end=${to}`);
  const events: J[] = api.data?.events ?? [];
  const byDay = useMemo(() => {
    const m: Record<string, J[]> = {};
    for (const e of events) (m[e.date] ||= []).push(e);
    return m;
  }, [events]);
  const todayIso = iso(today);
  const agenda = events.filter((e) => e.date >= iso(weekStart) && e.date <= iso(weekEnd));
  const overdue = events.filter((e) => e.overdue).length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="disp text-[26px]">Calendar</h1>
          <p className="mt-1.5 text-[13px] text-mute">Content deadlines, campaign dates and brand follow-ups{overdue ? ` · ${overdue} overdue in view` : ""}</p>
        </div>
        <div className="flex items-center gap-2">
          <button className="icon-btn sm" aria-label="Previous month" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1))}><ChevronLeft size={14} /></button>
          <div className="num w-[150px] text-center text-[14px]">{MONTHS[cursor.getMonth()]} {cursor.getFullYear()}</div>
          <button className="icon-btn sm" aria-label="Next month" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1))}><ChevronRight size={14} /></button>
          <button className="btn !h-8" onClick={() => setCursor(monthStart(new Date()))}>Today</button>
        </div>
      </div>

      <div className="flex flex-wrap gap-2">
        {Object.entries(KIND).map(([k, v]) => <Pill key={k} tone={v.tone} dot>{v.label}</Pill>)}
        <Pill tone="bad" dot>Overdue</Pill>
      </div>
      {api.error && <Empty title="Could not load the calendar" body={api.error} />}

      <div className="grid gap-4 xl:grid-cols-[1fr_320px]">
        <Card pad="p-3" menu={false}>
          <div className="grid grid-cols-7 gap-px text-center">
            {DAYS.map((d) => <div key={d} className="mono-label py-1.5">{d}</div>)}
          </div>
          {!api.data && !api.error ? <Skeleton h={420} /> : (
            <div className="grid grid-cols-7 gap-px overflow-hidden rounded-[12px] border border-hair bg-[var(--line)]">
              {Array.from({ length: weeks * 7 }).map((_, i) => {
                const d = addDays(first, i);
                const key = iso(d);
                const list = byDay[key] ?? [];
                const inMonth = d.getMonth() === cursor.getMonth();
                return (
                  <div key={key} className={`min-h-[92px] bg-[var(--card)] p-1.5 ${inMonth ? "" : "opacity-45"}`}>
                    <div className={`num mb-1 text-[11px] ${key === todayIso ? "inline-flex h-5 w-5 items-center justify-center rounded-full bg-[var(--accent)] text-white" : "text-mute"}`}>{d.getDate()}</div>
                    <div className="space-y-1">
                      {list.slice(0, 3).map((e, j) => <Chip key={j} e={e} />)}
                      {list.length > 3 && <div className="text-[10px] text-mute">+{list.length - 3} more</div>}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <Card title="This week" sub={`${iso(weekStart)} to ${iso(weekEnd)}`} menu={false}>
          {!agenda.length ? <p className="text-[13px] text-mute">Nothing scheduled this week.</p> : (
            <ul className="space-y-2.5">
              {agenda.map((e, i) => (
                <li key={i}>
                  <Link href={e.href} className="group flex items-start gap-3">
                    <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full" style={{ background: chipColor(e) }} />
                    <span className="min-w-0">
                      <span className="block text-[13px] group-hover:text-violet-hi">{e.title}</span>
                      <span className="num block text-[11px] text-mute">{e.date} · {KIND[e.kind]?.label ?? e.kind}{e.overdue ? " · overdue" : ""}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
