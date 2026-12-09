/** Indian digit grouping: 1250000 -> ₹12,50,000 */
export const inr = (v: number | null | undefined) => (v == null ? "-" : `₹${Math.round(v).toLocaleString("en-IN")}`);

export const STAGES = ["new", "contacted", "replied", "meeting", "proposal_sent", "negotiation", "won", "lost", "not_interested"] as const;
export type Stage = (typeof STAGES)[number];

export const STAGE_LABEL: Record<string, string> = {
  new: "New", contacted: "Contacted", replied: "Replied", meeting: "Meeting", proposal_sent: "Proposal sent",
  negotiation: "Negotiation", won: "Won", lost: "Lost", not_interested: "Not interested",
};

export const STAGE_TONE: Record<string, "mute" | "sky" | "violet" | "gold" | "pink" | "ok" | "bad"> = {
  new: "mute", contacted: "sky", replied: "violet", meeting: "pink", proposal_sent: "gold", negotiation: "gold",
  won: "ok", lost: "bad", not_interested: "mute",
};

export const initials = (name?: string | null) => {
  const p = (name || "").trim().split(/\s+/).filter(Boolean);
  return ((p[0]?.[0] || "") + (p.length > 1 ? p[p.length - 1][0] : "")).toUpperCase() || "?";
};

/** Short "5 Dec, 14:32" in the viewer's timezone. */
export const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }) : "-";

/** "5 Dec" for a date or datetime string (date-only strings are not shifted by timezone). */
export const dueDay = (s?: string | null) => {
  if (!s) return "";
  const d = new Date(s.length === 10 ? `${s}T00:00:00` : s);
  return isNaN(d.getTime()) ? s : d.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
};

export const isOverdue = (at?: string | null, stage?: string | null) =>
  !!at && !["won", "lost", "not_interested"].includes(stage || "") && at.slice(0, 10) < new Date().toLocaleDateString("en-CA");
