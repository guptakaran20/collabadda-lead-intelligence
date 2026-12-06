"use client";
import { motion } from "motion/react";
import { EASE, useIntro } from "./motion";

export type KV = { name: string; value: number };

const pad = (n: number) => String(n).padStart(2, "0");
export const GRAD_V = "linear-gradient(to bottom, var(--bar-top), var(--bar-bot))";
export const GLOW = "0 0 14px -3px color-mix(in srgb, var(--accent) var(--glow-a), transparent)";

/** Dense column of thin pill bars (gradient + glow), tiny mono axis labels at the ends. */
export function PillColumns({ data, height = 84, unit = "" }: { data: KV[]; height?: number; unit?: string }) {
  const { delay, ready, reduced } = useIntro();
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <div>
      <div className="flex items-end justify-between gap-[5px]" style={{ height }}>
        {data.map((d, i) => {
          const zero = !d.value;
          return (
            <motion.div
              key={d.name + i} title={`${d.name}: ${d.value.toLocaleString()}${unit}`}
              className="bar-hover min-w-[3px] flex-1 rounded-full"
              style={{
                maxWidth: 9, transformOrigin: "bottom",
                height: zero ? 6 : `${Math.max(8, (100 * d.value) / max)}%`,
                background: zero ? "var(--track)" : GRAD_V,
                boxShadow: zero ? undefined : GLOW,
              }}
              initial={reduced ? false : { scaleY: 0, opacity: 0 }}
              animate={ready ? { scaleY: 1, opacity: 1 } : undefined}
              transition={{ delay: delay + 0.15 + i * 0.032, duration: 0.7, ease: EASE }}
            />
          );
        })}
      </div>
      <div className="num mt-2 flex justify-between text-[10px] text-mute">
        <span>01</span>
        <span>{pad(data.length)}</span>
      </div>
    </div>
  );
}

export type LegendItem = { label: string; value: React.ReactNode; color?: string };

export function LegendRow({ items }: { items: LegendItem[] }) {
  return (
    <div className="flex flex-wrap gap-x-8 gap-y-3">
      {items.map((it) => (
        <div key={it.label}>
          <div className="mono-label flex items-center gap-1.5">
            <span className="h-1.5 w-1.5 rounded-full" style={{ background: it.color ?? "var(--accent)" }} />
            {it.label}
          </div>
          <div className="big-num mt-1.5 text-[26px]">{it.value}</div>
        </div>
      ))}
    </div>
  );
}

/** Columns on a baseline: short pill bars, mono value labels above, highlighted bars brighter with a label chip. */
export function Columns({ data, highlight, height = 170, legend, fmt = (v) => pad(v) }: {
  data: KV[]; highlight?: (d: KV, i: number) => boolean; height?: number; legend?: LegendItem[];
  fmt?: (v: number) => string;
}) {
  const { delay, ready, reduced } = useIntro();
  const max = Math.max(1, ...data.map((d) => d.value));
  const plot = height - 26;
  return (
    <div>
      {legend && <div className="mb-6"><LegendRow items={legend} /></div>}
      <div className="flex items-end gap-2 border-b border-hair" style={{ height }}>
        {data.map((d, i) => {
          const hi = highlight?.(d, i) ?? false;
          const h = d.value ? Math.max(10, (plot * d.value) / max) : 4;
          return (
            <div key={d.name + i} className="group flex h-full min-w-0 flex-1 flex-col items-center justify-end" title={`${d.name}: ${d.value.toLocaleString()}`}>
              <motion.span
                className={`num mb-1.5 rounded-full px-1.5 py-px text-[10px] ${hi ? "font-medium" : "text-mute"}`}
                style={hi ? { background: "var(--fg)", color: "var(--bg)" } : undefined}
                initial={reduced ? false : { opacity: 0, y: 4 }}
                animate={ready ? { opacity: 1, y: 0 } : undefined}
                transition={{ delay: delay + 0.35 + i * 0.04, duration: 0.4, ease: EASE }}
              >
                {fmt(d.value)}
              </motion.span>
              <motion.div
                className="bar-hover w-[58%] max-w-[26px] rounded-full"
                style={{
                  height: h, transformOrigin: "bottom",
                  background: hi ? GRAD_V
                    : "linear-gradient(to bottom, color-mix(in srgb, var(--accent) 42%, var(--card)), color-mix(in srgb, var(--accent) 18%, var(--card)))",
                  boxShadow: hi ? GLOW : undefined,
                }}
                initial={reduced ? false : { scaleY: 0 }}
                animate={ready ? { scaleY: 1 } : undefined}
                transition={{ delay: delay + 0.15 + i * 0.04, duration: 0.7, ease: EASE }}
              />
            </div>
          );
        })}
      </div>
      <div className="mt-2 flex gap-2">
        {data.map((d, i) => (
          <div key={d.name + i} className="mono-label min-w-0 flex-1 truncate text-center !text-[9.5px] !tracking-[0.06em]" title={d.name}>{d.name}</div>
        ))}
      </div>
    </div>
  );
}
