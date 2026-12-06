"use client";
import { motion } from "motion/react";
import { CountUp, EASE, useIntro } from "./motion";

/** Radial dotted gauge: dots on a 270° arc; active dots light up one by one (pink -> violet) with glow. */
export function DotGauge({
  value, max = 100, label = "Converted", size = 200, dots = 40, suffix = "%", decimals = 0, scale = ["0", "100"],
}: {
  value: number; max?: number; label?: string; size?: number; dots?: number; suffix?: string; decimals?: number;
  scale?: [string, string] | null;
}) {
  const { delay, ready, reduced } = useIntro();
  const frac = Math.max(0, Math.min(1, max ? value / max : 0));
  const active = Math.round(frac * dots);
  const cx = size / 2;
  const r = size / 2 - 10;
  const cy = size / 2;
  const spacing = (r * 1.5 * Math.PI) / (dots - 1);
  const dr = Math.max(1.6, spacing * 0.3);
  const pts = Array.from({ length: dots }, (_, i) => {
    const a = ((135 + (270 * i) / (dots - 1)) * Math.PI) / 180;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  });
  const h = cy + r * 0.7071 + (scale ? 26 : 10);
  const fmt = (v: number) => v.toFixed(decimals);
  return (
    <div className="relative mx-auto" style={{ width: size, height: h }}>
      <svg width={size} height={h} viewBox={`0 0 ${size} ${h}`} aria-hidden>
        {pts.map(([x, y], i) => (
          <circle key={`b${i}`} cx={x} cy={y} r={dr * 0.82} fill="var(--track)" />
        ))}
        <g style={{ filter: "drop-shadow(0 0 4px color-mix(in srgb, var(--gauge-a) var(--glow-a), transparent))" }}>
          {pts.slice(0, active).map(([x, y], i) => {
            const t = active > 1 ? i / (active - 1) : 1;
            return (
              <motion.circle
                key={`a${i}`} cx={x} cy={y} r={dr}
                fill={`color-mix(in oklab, var(--gauge-b) ${Math.round(t * 100)}%, var(--gauge-a))`}
                style={{ transformBox: "fill-box", transformOrigin: "center" }}
                initial={reduced ? false : { opacity: 0, scale: 0.2 }}
                animate={ready ? { opacity: 1, scale: 1 } : undefined}
                transition={{ delay: delay + 0.1 + i * 0.026, duration: 0.35, ease: EASE }}
              />
            );
          })}
        </g>
        {scale && (
          <>
            <text x={pts[0][0] + 2} y={pts[0][1] + 20} textAnchor="middle" className="num" fontSize="10" fill="var(--mute)">{scale[0]}</text>
            <text x={pts[dots - 1][0] - 2} y={pts[dots - 1][1] + 20} textAnchor="middle" className="num" fontSize="10" fill="var(--mute)">{scale[1]}</text>
          </>
        )}
      </svg>
      <div className="absolute inset-x-0 flex flex-col items-center" style={{ top: cy - size * 0.16 }}>
        <div className="big-num" style={{ fontSize: Math.round(size * 0.22) }}>
          <CountUp value={value} format={fmt} extraDelay={0.1} duration={1.1} />
          <span className="text-mute" style={{ fontSize: "0.5em", marginLeft: 2 }}>{suffix}</span>
        </div>
        <div className="mono-label mt-2">{label}</div>
      </div>
    </div>
  );
}
