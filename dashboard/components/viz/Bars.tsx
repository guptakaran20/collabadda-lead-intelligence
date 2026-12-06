"use client";
import { motion } from "motion/react";
import { EASE, useIntro } from "./motion";
import { GLOW } from "./PillColumns";

export type Seg = { value: number; color: string; label?: string };
export type TrackRow = { name: string; value: number; segments?: Seg[]; short?: string };

const HGRAD = "linear-gradient(90deg, var(--bar-bot), var(--bar-top))";
const hiGlow = "0 0 16px -2px color-mix(in srgb, var(--hi) var(--glow-a), transparent)";

/** Vertical track bars: full-height dark rails with coloured pill segments stacked from the bottom.
 *  The best column gets the coral highlight pill. */
export function TrackBars({ data, height = 210, highlightBest = true, max: maxIn }: {
  data: TrackRow[]; height?: number; highlightBest?: boolean; max?: number;
}) {
  const { delay, ready, reduced } = useIntro();
  const max = maxIn ?? Math.max(1, ...data.map((d) => d.value));
  const best = highlightBest ? data.reduce((b, d, i) => (d.value > data[b].value ? i : b), 0) : -1;
  const inner = height - 6;
  return (
    <div>
      <div className="flex gap-2.5">
        {data.map((d, i) => {
          const segs: Seg[] = d.segments ?? [{ value: d.value, color: i === best ? "var(--hi)" : "var(--s1)" }];
          return (
            <div key={d.name + i} className="flex min-w-0 flex-1 flex-col items-center" title={`${d.name}: ${d.value.toLocaleString()}`}>
              <span className={`num mb-2 text-[10.5px] ${i === best ? "text-fg" : "text-mute"}`}>{String(d.value).padStart(2, "0")}</span>
              <div className="flex w-full max-w-[34px] flex-col-reverse gap-[3px] rounded-full bg-track p-[3px]" style={{ height }}>
                {segs.filter((s) => s.value > 0).map((s, j) => {
                  const h = Math.max(8, ((inner - 3 * segs.length) * s.value) / max);
                  const hot = !d.segments && i === best;
                  return (
                    <motion.div
                      key={j} className="bar-hover w-full shrink-0 rounded-full"
                      style={{ height: h, background: hot ? "linear-gradient(to bottom, color-mix(in srgb, var(--hi) 70%, white), var(--hi))" : s.color, boxShadow: hot ? hiGlow : !d.segments ? GLOW : undefined, transformOrigin: "bottom" }}
                      initial={reduced ? false : { scaleY: 0, opacity: 0 }}
                      animate={ready ? { scaleY: 1, opacity: 1 } : undefined}
                      transition={{ delay: delay + 0.15 + i * 0.05 + j * 0.09, duration: 0.6, ease: EASE }}
                      title={s.label ? `${s.label}: ${s.value}` : undefined}
                    />
                  );
                })}
              </div>
              <span className="mono-label mt-2 w-full truncate text-center !text-[9.5px]">{d.short ?? d.name.slice(0, 3)}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export type HRow = { name: string; value: number; segments?: Seg[]; display?: string; color?: string };

/** Horizontal stacked pill bars: dark track per row, pill segments laid left to right, mono labels, x ticks. */
export function HPillBars({ rows, max: maxIn, unit = "", ticks, labelW = 130, valueW = 52, track = 14, gap = 12, glowFirst = true }: {
  rows: HRow[]; max?: number; unit?: string; ticks?: number[]; labelW?: number; valueW?: number; track?: number; gap?: number; glowFirst?: boolean;
}) {
  const { delay, ready, reduced } = useIntro();
  const max = maxIn ?? Math.max(1, ...rows.map((r) => r.value));
  const cols = `${labelW}px 1fr ${valueW}px`;
  return (
    <div>
      <div className="flex flex-col" style={{ gap }}>
        {rows.map((r, i) => {
          const segs: Seg[] = r.segments ?? [{ value: r.value, color: r.color ?? HGRAD }];
          return (
            <div key={r.name + i} className="grid items-center gap-3" style={{ gridTemplateColumns: cols }}>
              <span className="mono-label truncate !text-[10.5px] !tracking-[0.07em]" title={r.name}>{r.name}</span>
              <div className="relative rounded-full bg-track" style={{ height: track }}>
                <motion.div
                  className="absolute inset-y-0 left-0 flex gap-[3px]"
                  style={{ width: `${Math.min(100, (100 * r.value) / max)}%`, transformOrigin: "left" }}
                  initial={reduced ? false : { scaleX: 0, opacity: 0 }}
                  animate={ready ? { scaleX: 1, opacity: 1 } : undefined}
                  transition={{ delay: delay + 0.12 + i * 0.06, duration: 0.8, ease: EASE }}
                >
                  {segs.filter((s) => s.value > 0).map((s, j) => (
                    <div key={j} className="bar-hover h-full min-w-[6px] rounded-full"
                      title={s.label ? `${s.label}: ${s.value.toLocaleString()}` : undefined}
                      style={{ flexGrow: s.value, flexBasis: 0, background: s.color, boxShadow: glowFirst && j === 0 && !r.segments ? GLOW : undefined }} />
                  ))}
                </motion.div>
              </div>
              <span className="num text-right text-[12px] text-fg">{r.display ?? `${r.value.toLocaleString()}${unit}`}</span>
            </div>
          );
        })}
      </div>
      {ticks && (
        <div className="mt-3 grid gap-3" style={{ gridTemplateColumns: cols }}>
          <span />
          <div className="num relative h-3 text-[10px] text-mute">
            {ticks.map((t) => (
              <span key={t} className="absolute -translate-x-1/2 first:translate-x-0 last:-translate-x-full" style={{ left: `${(100 * t) / max}%` }}>
                {t}{unit}
              </span>
            ))}
          </div>
          <span />
        </div>
      )}
    </div>
  );
}

export function SegLegend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1.5">
      {items.map((it) => (
        <span key={it.label} className="mono-label flex items-center gap-1.5">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: it.color }} />{it.label}
        </span>
      ))}
    </div>
  );
}
