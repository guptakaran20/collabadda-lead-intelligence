"use client";
import { motion } from "motion/react";
import { CountUp, EASE, useIntro } from "./motion";
import type { KV } from "./PillColumns";

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"];

function arc(cx: number, cy: number, r: number, a0: number, a1: number) {
  const p = (a: number) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  const [x0, y0] = p(a0);
  const [x1, y1] = p(a1);
  return `M ${x0.toFixed(2)} ${y0.toFixed(2)} A ${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${x1.toFixed(2)} ${y1.toFixed(2)}`;
}

/** Top N + "Other", colours assigned by rank. */
export function topRows(data: KV[], n = 5) {
  const sorted = [...data].filter((d) => d.value > 0).sort((a, b) => b.value - a.value);
  const rest = sorted.slice(n).reduce((s, x) => s + x.value, 0);
  const rows = sorted.slice(0, n).map((d, i) => ({ ...d, color: SERIES[i % SERIES.length] }));
  if (!rest) return rows;
  // A real "other" category already in the top rows absorbs the remainder (avoids two "Other" slices).
  const own = rows.find((r) => r.name.trim().toLowerCase() === "other");
  if (own) return rows.map((r) => (r === own ? { ...r, value: r.value + rest } : r));
  return [...rows, { name: "Other", value: rest, color: "var(--dim)" }];
}

/** Segmented donut: thick ring of rounded segments with gaps, tick dots outside, total in the centre. */
export function SegDonut({ data, label = "Total leads", size = 210, topN = 5, legend = true, colors }: {
  data: KV[]; label?: string; size?: number; topN?: number; legend?: boolean; colors?: string[];
}) {
  const { delay, ready, reduced } = useIntro();
  const rows = topRows(data, topN).map((r, i) => (colors?.[i] ? { ...r, color: colors[i] } : r));
  const total = rows.reduce((s, x) => s + x.value, 0);
  const c = size / 2;
  const w = size * 0.085;
  const R = c - w / 2 - 14;
  const cap = w / 2 / R;
  const gap = 0.05;
  let acc = 0;
  const segs = rows.map((r) => {
    const f = total ? r.value / total : 0;
    const a0 = -Math.PI / 2 + acc * 2 * Math.PI;
    const a1 = a0 + f * 2 * Math.PI;
    const s = { ...r, f, start: acc, a0: a0 + gap / 2 + cap, a1: a1 - gap / 2 - cap };
    acc += f;
    return s;
  });
  const ticks = 72;
  return (
    <div>
      <div className="relative mx-auto" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden>
          {Array.from({ length: ticks }, (_, i) => {
            const a = (i / ticks) * 2 * Math.PI;
            return <circle key={i} cx={c + (R + w / 2 + 8) * Math.cos(a)} cy={c + (R + w / 2 + 8) * Math.sin(a)} r={0.9} fill="var(--dim)" opacity={0.7} />;
          })}
          <circle cx={c} cy={c} r={R} fill="none" stroke="var(--track)" strokeWidth={w} opacity={0.35} />
          {segs.map((s, i) => {
            const tiny = s.a1 <= s.a0;
            const mid = (s.a0 + s.a1) / 2;
            const d = tiny ? arc(c, c, R, mid, mid + 0.0001) : arc(c, c, R, s.a0, s.a1);
            return (
              <motion.path
                key={s.name} d={d} fill="none" stroke={s.color} strokeWidth={w} strokeLinecap="round"
                style={{ filter: i === 0 ? "drop-shadow(0 0 6px color-mix(in srgb, var(--s1) var(--glow-a), transparent))" : undefined }}
                initial={reduced ? false : { pathLength: 0, opacity: 0 }}
                animate={ready ? { pathLength: 1, opacity: 1 } : undefined}
                transition={{
                  pathLength: { delay: delay + 0.1 + s.start * 0.9, duration: Math.max(0.12, s.f * 0.9), ease: i === segs.length - 1 ? EASE : "linear" },
                  opacity: { delay: delay + 0.1 + s.start * 0.9, duration: 0.01 },
                }}
              >
                <title>{`${s.name}: ${s.value.toLocaleString()}`}</title>
              </motion.path>
            );
          })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          <div className="big-num" style={{ fontSize: Math.round(size * 0.21) }}><CountUp value={total} /></div>
          <div className="mono-label mt-2">{label}</div>
        </div>
      </div>
      {legend && <DonutLegend rows={rows} total={total} />}
    </div>
  );
}

export function DonutLegend({ rows, total }: { rows: (KV & { color: string })[]; total: number }) {
  return (
    <ul className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-2">
      {rows.map((r) => (
        <li key={r.name} className="inset flex h-9 items-center gap-2.5 !rounded-full px-3.5 text-[12.5px]">
          <span className="h-3.5 w-[3px] shrink-0 rounded-full" style={{ background: r.color }} />
          <span className="min-w-0 flex-1 truncate capitalize" title={r.name}>{r.name}</span>
          <span className="num text-fg">{r.value.toLocaleString()}</span>
          <span className="num w-9 text-right text-[11px] text-mute">{total ? Math.round((100 * r.value) / total) : 0}%</span>
        </li>
      ))}
    </ul>
  );
}
