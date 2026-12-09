// Shared helpers for the creators + campaigns pages (kept separate from lib/format.ts on purpose).

/** INR with Indian digit grouping: 1250000 -> ₹12,50,000 */
export const inr = (v: number | null | undefined) => (v == null ? "-" : "₹" + Math.round(v).toLocaleString("en-IN"));

/** 1234567 -> 1.2M, 85400 -> 85.4K */
export const cnum = (v: number | null | undefined) =>
  v == null ? "-" : Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v);

export const money = (v: number | null | undefined, d = 2) =>
  v == null ? "-" : "₹" + v.toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: 0 });

export const TIERS = ["nano", "micro", "mid", "macro", "mega"] as const;
export const TIER_RANGE: Record<string, string> = { nano: "<10K", micro: "10K-100K", mid: "100K-500K", macro: "500K-1M", mega: "1M+" };
/** Typical engagement-rate band (% of followers) per tier. Mirrors ER_NORMS in leadagent/creators.py. */
export const ER_NORMS: Record<string, [number, number]> = { nano: [4, 8], micro: [2.5, 5], mid: [1.5, 3.5], macro: [1, 2.5], mega: [0.5, 2] };

/** Colour of an ER value against its tier norm: red = far below, amber = below / suspiciously high, green = in range. */
export function erColor(er: number | null | undefined, tier: string | null | undefined): string | undefined {
  if (er == null || !tier || !ER_NORMS[tier]) return undefined;
  const [lo, hi] = ER_NORMS[tier];
  if (er < lo * 0.4 || er > hi * 2.5) return "var(--bad)";
  if (er < lo || er > hi * 1.6) return "var(--warn)";
  return "var(--ok)";
}

export const NICHES = ["beauty", "fashion", "food", "tech", "fitness", "finance", "travel", "parenting", "gaming", "comedy", "lifestyle"];

export const FLAG_LABEL: Record<string, string> = {
  low_engagement: "ER far below tier norm",
  engagement_unusually_high: "ER unusually high",
  views_far_below_followers: "Views far below followers",
  views_far_above_followers: "Views far above followers",
  no_contact: "No contact",
  no_rates: "No rates",
  no_stats: "Stats not fetched",
  stale_stats: "Stats older than 90 days",
};
/** Flags that hint at fake followers / bought engagement (shown red); the rest are housekeeping (shown amber). */
export const FLAG_SERIOUS = new Set(["low_engagement", "engagement_unusually_high", "views_far_below_followers", "views_far_above_followers"]);

export const STAGES = ["shortlisted", "contacted", "negotiating", "confirmed", "content_submitted", "approved", "live", "paid", "dropped"] as const;
export const STAGE_LABEL: Record<string, string> = {
  shortlisted: "Shortlisted", contacted: "Contacted", negotiating: "Negotiating", confirmed: "Confirmed",
  content_submitted: "Content in", approved: "Approved", live: "Live", paid: "Paid", dropped: "Dropped",
};
export const STAGE_COLOR: Record<string, string> = {
  shortlisted: "var(--mute)", contacted: "var(--s6)", negotiating: "var(--s3)", confirmed: "var(--s1)", content_submitted: "var(--s2)",
  approved: "var(--s4)", live: "var(--s5)", paid: "var(--ok)", dropped: "var(--bad)",
};
export const COMMITTED = new Set(["confirmed", "content_submitted", "approved", "live", "paid"]);
export const OBJECTIVES = ["awareness", "engagement", "conversions", "ugc"] as const;
export const CAMPAIGN_STATUSES = ["draft", "planning", "outreach", "live", "completed", "cancelled"] as const;
export const STATUS_TONE: Record<string, "mute" | "violet" | "gold" | "bad" | "ok" | "pink" | "sky"> = {
  draft: "mute", planning: "sky", outreach: "violet", live: "ok", completed: "pink", cancelled: "bad",
};

export const initials = (name: string | null | undefined) =>
  (name || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]?.toUpperCase()).join("") || "?";

/** Stable accent for an avatar from the name. */
export function avatarColor(name: string | null | undefined) {
  const cols = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"];
  let h = 0;
  for (const ch of name || "") h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return cols[h % cols.length];
}

export function igUrl(handle: string | null | undefined) {
  return handle ? `https://www.instagram.com/${handle}/` : undefined;
}
export function ytUrl(c: { youtube_handle?: string | null; youtube_channel_id?: string | null }) {
  if (c.youtube_handle) return `https://www.youtube.com/${c.youtube_handle.startsWith("@") ? c.youtube_handle : "@" + c.youtube_handle}`;
  if (c.youtube_channel_id) return `https://www.youtube.com/channel/${c.youtube_channel_id}`;
  return undefined;
}

