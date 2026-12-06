"use client";
import Link from "next/link";
import { useRef, type ReactNode } from "react";
import { motion, useReducedMotion } from "motion/react";
import { Inbox, MoreHorizontal, TriangleAlert } from "lucide-react";
import type { ApiState } from "@/lib/api";
import { PLATFORMS } from "@/lib/format";
import { CountUp, EASE, IntroProvider, useEntryDelay } from "./viz/motion";

/** The card pattern: title + mono sublabel top-left, round "..." button top-right, content below.
 *  Enters with fade + blur + rise, staggered by on-screen position; hands its timing to charts inside. */
export function Card({ title, sub, right, children, className = "", menu = true, pad = "p-[22px]" }: {
  title?: ReactNode; sub?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; menu?: boolean; pad?: string;
}) {
  const ref = useRef<HTMLElement>(null);
  const delay = useEntryDelay(ref);
  const reduced = !!useReducedMotion();
  return (
    <motion.section
      ref={ref}
      className={`card ${pad} ${className}`}
      initial={reduced ? false : { opacity: 0, y: 8, filter: "blur(8px)" }}
      animate={delay == null ? undefined : { opacity: 1, y: 0, filter: "blur(0px)" }}
      transition={{ duration: 0.65, delay: delay ?? 0, ease: EASE }}
    >
      <IntroProvider value={{ delay: (delay ?? 0) + 0.25, ready: reduced || delay != null, reduced }}>
        {(title || right || sub) && (
          <header className="mb-5 flex items-start justify-between gap-4">
            <div className="min-w-0">
              {title && <h2 className="text-[14.5px] font-medium tracking-[-0.01em] text-fg">{title}</h2>}
              {sub && <p className="mono-label mt-1.5">{sub}</p>}
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {right}
              {menu && (
                <span className="icon-btn sm" aria-hidden title={typeof title === "string" ? title : undefined}>
                  <MoreHorizontal size={14} />
                </span>
              )}
            </div>
          </header>
        )}
        {children}
      </IntroProvider>
    </motion.section>
  );
}

/** Big light number in the card pattern. Numbers count up; strings render as-is. */
export function BigNum({ value, suffix, decimals = 0, size = 52 }: { value: number | string; suffix?: ReactNode; decimals?: number; size?: number }) {
  return (
    <div className="big-num flex items-baseline" style={{ fontSize: size }}>
      {typeof value === "number" ? <CountUp value={value} format={(v) => v.toLocaleString("en-US", { maximumFractionDigits: decimals, minimumFractionDigits: decimals })} /> : value}
      {suffix != null && <span className="ml-1 text-mute" style={{ fontSize: "0.42em", letterSpacing: 0 }}>{suffix}</span>}
    </div>
  );
}

/** KPI card: title, sublabel, big number, optional foot line and chart. */
export function Kpi({ label, value, sub, suffix, decimals, children, className = "" }: {
  label: string; value: number | string; sub?: ReactNode; suffix?: ReactNode; decimals?: number; accent?: boolean;
  children?: ReactNode; className?: string;
}) {
  return (
    <Card title={label} sub={sub} className={className}>
      <BigNum value={value} suffix={suffix} decimals={decimals} size={46} />
      {children && <div className="mt-5">{children}</div>}
    </Card>
  );
}

export function Skeleton({ h = 16, className = "" }: { h?: number; className?: string }) {
  return <div className={`animate-pulse rounded-[14px] bg-surface ${className}`} style={{ height: h }} />;
}

export function PageSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true">
      <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} h={190} className="!rounded-[20px] border border-hair" />)}
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton h={320} className="!rounded-[20px] border border-hair" />
        <Skeleton h={320} className="!rounded-[20px] border border-hair" />
      </div>
    </div>
  );
}

export function Empty({ title, body, icon }: { title: string; body?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-[16px] border border-dashed border-hair-2 px-6 py-10 text-center">
      <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-surface-2 text-mute">{icon ?? <Inbox size={18} />}</div>
      <div className="text-sm font-medium">{title}</div>
      {body && <div className="mt-1.5 max-w-md text-xs leading-relaxed text-mute">{body}</div>}
    </div>
  );
}

export function Async<T>({ state, children, skeleton }: {
  state: ApiState<T>; children: (d: T) => ReactNode; skeleton?: ReactNode;
}) {
  if (state.error)
    return (
      <Empty icon={<TriangleAlert size={18} className="text-bad" />} title="Could not load data"
        body={<>{state.error}. Is the backend running and is <span className="num">API_URL</span> correct?</>} />
    );
  if (!state.data) return <>{skeleton ?? <PageSkeleton />}</>;
  return <>{children(state.data)}</>;
}

export type Tone = "mute" | "violet" | "gold" | "bad" | "ok" | "pink" | "sky";
const TONE: Record<Tone, string> = {
  mute: "var(--mute)", violet: "var(--accent-2)", gold: "var(--warn)", bad: "var(--bad)", ok: "var(--ok)",
  pink: "var(--s2)", sky: "var(--s6)",
};

export function Pill({ children, tone = "mute", dot }: { children: ReactNode; tone?: Tone; dot?: boolean }) {
  const c = TONE[tone];
  return (
    <span className="num inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-[3px] text-[10.5px] leading-none"
      style={{ color: tone === "mute" ? "var(--mute)" : c, background: `color-mix(in srgb, ${c} ${tone === "mute" ? 10 : 14}%, transparent)`, border: `1px solid color-mix(in srgb, ${c} 22%, transparent)` }}>
      {dot && <span className="h-1.5 w-1.5 rounded-full" style={{ background: c }} />}
      {children}
    </span>
  );
}

export function StatusPill({ status }: { status?: string | null }) {
  const s = status || "new";
  return <Pill dot tone={s === "failed" ? "bad" : s === "enriched" ? "violet" : s === "crawled" ? "sky" : "mute"}>{s}</Pill>;
}

export function ScoreBar({ score }: { score: number }) {
  const hi = score >= 60;
  return (
    <div className="flex items-center gap-2.5">
      <div className="h-[6px] w-16 overflow-hidden rounded-full bg-track">
        <div className="h-full rounded-full" style={{
          width: `${Math.min(100, score)}%`,
          background: hi ? "linear-gradient(90deg, var(--bar-bot), var(--bar-top))" : "color-mix(in srgb, var(--accent) 45%, var(--track))",
        }} />
      </div>
      <span className={`num w-7 text-right text-xs ${hi ? "text-fg" : "text-mute"}`}>{score}</span>
    </div>
  );
}

export function SocialChips({ socials }: { socials: Record<string, string> }) {
  return (
    <div className="flex gap-1">
      {PLATFORMS.map(([k, label]) => {
        const on = k in (socials || {});
        return (
          <span key={k} title={on ? `${k}: ${socials[k]}` : `no ${k}`}
            className={`num rounded-full px-1.5 py-0.5 text-[9.5px] ${on ? "text-violet-hi" : "text-dim"}`}
            style={on ? { background: "color-mix(in srgb, var(--accent) 16%, transparent)" } : undefined}>
            {label}
          </span>
        );
      })}
    </div>
  );
}

export function LeadLink({ id, name, domain }: { id: number; name?: string | null; domain?: string | null }) {
  return (
    <Link href={`/leads/${id}`} className="group">
      <div className="font-medium group-hover:text-violet-hi">{name || domain}</div>
      {name && domain && <div className="num text-[11px] text-mute">{domain}</div>}
    </Link>
  );
}

/** Small round coloured icon chip used in the sidebar and breadcrumbs. */
export function Chip({ color, children, size = 20 }: { color: string; children: ReactNode; size?: number }) {
  return (
    <span className="inline-flex shrink-0 items-center justify-center rounded-[6px] text-white"
      style={{ width: size, height: size, background: `linear-gradient(140deg, color-mix(in srgb, ${color} 75%, white), ${color})`, boxShadow: `0 2px 8px -2px color-mix(in srgb, ${color} 60%, transparent)` }}>
      {children}
    </span>
  );
}

/** Stat line inside a card: mono label + value. */
export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="min-w-0">
      <div className="mono-label truncate">{label}</div>
      <div className="num mt-1 text-[15px]" style={tone ? { color: tone } : undefined}>{value}</div>
    </div>
  );
}
