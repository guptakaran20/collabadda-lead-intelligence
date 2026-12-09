"use client";
import { initials, STAGE_LABEL, STAGE_TONE } from "@/lib/crm";
import { Pill } from "./ui";

const HUES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"];
const hueFor = (s: string) => HUES[[...s].reduce((a, c) => a + c.charCodeAt(0), 0) % HUES.length];

/** Round initials chip for a team member. */
export function Avatar({ name, size = 24, title }: { name?: string | null; size?: number; title?: string }) {
  if (!name) {
    return (
      <span title="Unassigned" className="num inline-flex shrink-0 items-center justify-center rounded-full border border-dashed border-hair-2 text-dim"
        style={{ width: size, height: size, fontSize: size * 0.4 }}>?</span>
    );
  }
  const c = hueFor(name);
  return (
    <span title={title ?? name} className="num inline-flex shrink-0 items-center justify-center rounded-full text-white"
      style={{ width: size, height: size, fontSize: size * 0.4, background: `linear-gradient(140deg, color-mix(in srgb, ${c} 70%, white), ${c})` }}>
      {initials(name)}
    </span>
  );
}

export function StagePill({ stage }: { stage?: string | null }) {
  const s = stage || "new";
  return <Pill dot tone={STAGE_TONE[s] ?? "mute"}>{STAGE_LABEL[s] ?? s}</Pill>;
}
