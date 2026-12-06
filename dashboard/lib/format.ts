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
