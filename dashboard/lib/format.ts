export const n0 = (v: number | null | undefined) => (v == null ? "-" : v.toLocaleString("en-US"));
export const compact = (v: number | null | undefined) =>
  v == null ? "-" : Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v);
export const pct = (v: number | null | undefined) => (v == null ? "-" : `${v}%`);
export const cap = (s: string | null | undefined) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "-");
export const date = (s: string | null | undefined) => (s ? s.slice(0, 16).replace("T", " ") : "-");
export const PLATFORMS: [string, string][] = [
  ["instagram", "IG"], ["linkedin", "LI"], ["facebook", "FB"], ["youtube", "YT"], ["x", "X"], ["whatsapp", "WA"],
];

/** Only http(s) URLs may become links (scraped data can contain javascript: / data: URLs). */
export const safeUrl = (u: unknown): string | undefined => {
  if (typeof u !== "string") return undefined;
  try {
    const p = new URL(u.trim());
    return p.protocol === "http:" || p.protocol === "https:" ? p.href : undefined;
  } catch {
    return undefined;
  }
};

/** ₹ with Indian digit grouping: 1250000 -> ₹12,50,000. Compact form for big tiles: ₹12.5L / ₹1.2Cr. */
export const inr = (v: number | null | undefined) =>
  v == null ? "-" : `₹${Math.round(v).toLocaleString("en-IN")}`;
export const inrShort = (v: number | null | undefined) => {
  if (v == null) return "-";
  const a = Math.abs(v);
  if (a >= 1e7) return `₹${(v / 1e7).toFixed(a >= 1e8 ? 0 : 1)}Cr`;
  if (a >= 1e5) return `₹${(v / 1e5).toFixed(a >= 1e6 ? 0 : 1)}L`;
  if (a >= 1e3) return `₹${(v / 1e3).toFixed(0)}K`;
  return `₹${Math.round(v)}`;
};
/** "in 3 days" / "2 days ago" / "today" for ISO dates. */
export const relDay = (s: string | null | undefined) => {
  if (!s) return "";
  const d = new Date(s.length <= 10 ? `${s}T00:00:00` : s);
  if (Number.isNaN(d.getTime())) return "";
  const days = Math.round((d.setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return "yesterday";
  return days > 0 ? `in ${days} days` : `${-days} days ago`;
};
