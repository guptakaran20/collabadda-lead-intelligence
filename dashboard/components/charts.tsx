"use client";
import { motion } from "motion/react";
import type { J } from "@/lib/api";
import { Empty } from "./ui";
import { EASE, useIntro } from "./viz/motion";

/** Industry x channel heat grid. Accent alpha ramp over the card surface; value printed in each pill cell. */
export function Heatmap({ rows, cols, labelKey = "industry" }: {
  rows: J[]; cols: { key: string; label: string }[]; labelKey?: string;
}) {
  const { delay, ready, reduced } = useIntro();
  if (!rows.length) return <Empty title="No industries yet" />;
  return (
    <div className="scroll-thin overflow-x-auto">
      <div className="grid min-w-[560px] gap-1.5" style={{ gridTemplateColumns: `minmax(150px,1.4fr) 56px repeat(${cols.length}, 1fr)` }}>
        <div />
        <div className="mono-label self-end text-right">Leads</div>
        {cols.map((c) => <div key={c.key} className="mono-label self-end text-center">{c.label}</div>)}
        {rows.map((r, i) => (
          <HeatRow key={r[labelKey]} r={r} cols={cols} labelKey={labelKey} i={i} anim={{ delay, ready, reduced }} />
        ))}
      </div>
      <div className="mt-4 flex items-center gap-2 text-[11px] text-mute">
        <span className="num">0%</span>
        <div className="h-2 w-28 rounded-full" style={{ background: "linear-gradient(90deg, var(--card-2), var(--accent))" }} />
        <span className="num">100%</span>
        <span className="ml-1">of leads in the industry</span>
      </div>
    </div>
  );
}

function HeatRow({ r, cols, labelKey, i, anim }: {
  r: J; cols: { key: string; label: string }[]; labelKey: string; i: number; anim: { delay: number; ready: boolean; reduced: boolean };
}) {
  return (
    <>
      <div className="truncate self-center text-[13px] capitalize" title={r[labelKey]}>{r[labelKey]}</div>
      <div className="num self-center text-right text-xs text-mute">{r.leads}</div>
      {cols.map((c, j) => {
        const v = r[c.key] as number;
        const a = Math.min(1, v / 100);
        return (
          <motion.div key={c.key} title={`${r[labelKey]} - ${c.label}: ${v}%`}
            className="num flex h-9 items-center justify-center rounded-full text-xs"
            style={{
              background: `color-mix(in srgb, var(--accent) ${Math.round(a * 100)}%, var(--card-2))`,
              color: a > 0.5 ? "#fff" : "var(--fg)",
              boxShadow: a > 0.75 ? "0 0 14px -4px color-mix(in srgb, var(--accent) var(--glow-a), transparent)" : undefined,
            }}
            initial={anim.reduced ? false : { opacity: 0, scale: 0.85 }}
            animate={anim.ready ? { opacity: 1, scale: 1 } : undefined}
            transition={{ delay: anim.delay + 0.1 + i * 0.04 + j * 0.03, duration: 0.45, ease: EASE }}>
            {Math.round(v)}%
          </motion.div>
        );
      })}
    </>
  );
}
