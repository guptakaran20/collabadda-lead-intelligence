"use client";
import { useState } from "react";
import { Compass, Search } from "lucide-react";
import { send, type J } from "@/lib/api";
import { n0, safeUrl } from "@/lib/format";
import { NICHES, avatarColor, cnum, initials } from "@/lib/creators";
import { Pill } from "@/components/ui";
import { Dialog, Field } from "@/components/creators/Dialog";

const LANGS: [string, string][] = [["", "Any"], ["hi", "Hindi"], ["en", "English"], ["ta", "Tamil"], ["te", "Telugu"], ["bn", "Bengali"], ["mr", "Marathi"], ["gu", "Gujarati"], ["kn", "Kannada"], ["ml", "Malayalam"], ["pa", "Punjabi"]];

export function Discover({ onClose, onAdded }: { onClose: () => void; onAdded: (message: string) => void }) {
  const [query, setQuery] = useState("");
  const [niche, setNiche] = useState("");
  const [minSubs, setMinSubs] = useState("");
  const [language, setLanguage] = useState("");
  const [results, setResults] = useState<J[] | null>(null);
  const [units, setUnits] = useState<J | null>(null);
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function search() {
    if (!query.trim()) { setErr("Enter what kind of creators to look for."); return; }
    setBusy(true); setErr(null); setSel(new Set());
    try {
      const d = await send("/api/creators/discover/youtube", "POST", {
        query: query.trim(), region: "IN", language: language || undefined,
        min_subscribers: Number(minSubs.replace(/[^0-9]/g, "")) || 0, max_results: 50,
      });
      setResults(d.candidates ?? []); setUnits(d);
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  }
  async function add() {
    const chosen = (results ?? []).filter((c) => sel.has(c.channel_id));
    if (!chosen.length) return;
    setBusy(true); setErr(null);
    try {
      const d = await send("/api/creators/discover/add", "POST", { candidates: chosen, niche: niche || undefined });
      onAdded(`Added ${d.added} creator${d.added === 1 ? "" : "s"} from YouTube${d.skipped ? `, ${d.skipped} skipped` : ""}`);
      onClose();
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  }
  const toggle = (id: string) => setSel((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const selectable = (results ?? []).filter((c) => c.existing_creator_id == null);

  return (
    <Dialog title="Discover creators" sub="YouTube Data API (official). A search costs about 101 quota units." onClose={onClose} width={760}>
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Search" className="sm:col-span-2">
            <input className="field !max-w-none" placeholder="skincare reviews" value={query} autoFocus
              onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Enter" && !busy && search()} />
          </Field>
          <Field label="Niche to tag">
            <select className="field !max-w-none" value={niche} onChange={(e) => setNiche(e.target.value)}>
              <option value="">None</option>{NICHES.map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </Field>
          <Field label="Language">
            <select className="field !max-w-none" value={language} onChange={(e) => setLanguage(e.target.value)}>
              {LANGS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </Field>
          <Field label="Min subscribers">
            <input className="field !max-w-none" inputMode="numeric" placeholder="10000" value={minSubs} onChange={(e) => setMinSubs(e.target.value)} />
          </Field>
          <div className="flex items-end">
            <button className="btn btn-gold w-full justify-center" disabled={busy} onClick={search}><Search size={13} /> {busy && !results ? "Searching" : "Search"}</button>
          </div>
        </div>

        {units && <p className="num text-[11.5px] text-mute">Used {n0(units.units_spent)} units · {n0(units.units_remaining)} left today (cap {n0(units.units_cap)})</p>}
        {err && <p className="text-xs text-bad">{err}</p>}

        {results && (
          results.length === 0 ? <p className="py-6 text-center text-sm text-mute">No channels found. Try a different query or lower the minimum.</p> : (
            <>
              <div className="flex items-center justify-between text-[11.5px] text-mute">
                <span>{results.length} channels · {sel.size} selected</span>
                <button className="hover:text-fg" onClick={() => setSel(sel.size === selectable.length ? new Set() : new Set(selectable.map((c) => c.channel_id)))}>
                  {sel.size === selectable.length && selectable.length ? "Clear" : "Select all new"}
                </button>
              </div>
              <ul className="max-h-[42vh] space-y-1 overflow-y-auto scroll-thin">
                {results.map((c) => {
                  const dup = c.existing_creator_id != null;
                  const img = safeUrl(c.thumbnail);
                  return (
                    <li key={c.channel_id}>
                      <label className={`flex items-center gap-3 rounded-[12px] px-2 py-2 ${dup ? "opacity-60" : "cursor-pointer hover:bg-surface-2"}`}>
                        <input type="checkbox" disabled={dup} checked={sel.has(c.channel_id)} onChange={() => toggle(c.channel_id)} />
                        {img ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={img} alt="" className="h-9 w-9 shrink-0 rounded-full object-cover" referrerPolicy="no-referrer" />
                        ) : (
                          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[11.5px] font-medium text-white" style={{ background: avatarColor(c.title) }}>{initials(c.title)}</span>
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-sm font-medium">{c.title}{dup && <span className="ml-2"><Pill tone="mute">already in database</Pill></span>}</div>
                          <div className="truncate text-[11.5px] text-mute">{c.handle || c.channel_id}</div>
                        </div>
                        <div className="num shrink-0 text-right text-[12px]">
                          <div>{c.subscribers == null ? "hidden" : cnum(c.subscribers)} <span className="text-mute">subs</span></div>
                          <div className="text-mute">{cnum(c.avg_views)} avg views</div>
                        </div>
                      </label>
                    </li>
                  );
                })}
              </ul>
              <div className="flex justify-end gap-2">
                <button className="btn" onClick={onClose}>Cancel</button>
                <button className="btn btn-gold" disabled={busy || !sel.size} onClick={add}><Compass size={13} /> Add selected{sel.size ? ` (${sel.size})` : ""}</button>
              </div>
            </>
          )
        )}
      </div>
    </Dialog>
  );
}
