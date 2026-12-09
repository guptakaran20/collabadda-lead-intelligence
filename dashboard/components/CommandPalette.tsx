"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { Building2, CornerDownLeft, Megaphone, Search, Sparkles, User } from "lucide-react";

export type PaletteNav = { href: string; label: string; group: string };
type Hit = { kind: string; id: number; title: string; sub: string; href: string };
type Item = { key: string; label: string; sub: string; href: string; kind: string };

const KIND_ICON: Record<string, typeof Search> = { lead: Building2, person: User, creator: Sparkles, campaign: Megaphone };
const KIND_LABEL: Record<string, string> = { lead: "Brand", person: "Person", creator: "Creator", campaign: "Campaign", page: "Go to" };

/** ⌘K / Ctrl+K palette: jump to any page, or search brands, people, creators and campaigns. */
export function CommandPalette({ nav, open, setOpen }: { nav: PaletteNav[]; open: boolean; setOpen: (v: boolean) => void }) {
  const router = useRouter();
  const reduced = !!useReducedMotion();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen(!open); }
      else if (e.key === "/" && !open && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement)) { e.preventDefault(); setOpen(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, setOpen]);

  useEffect(() => {
    if (open) { setQ(""); setHits([]); setSel(0); setTimeout(() => input.current?.focus(), 10); }
  }, [open]);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) { setHits([]); return; }
    const ctl = new AbortController();
    const t = setTimeout(() => {
      fetch(`/api/search?q=${encodeURIComponent(term)}`, { signal: ctl.signal })
        .then((r) => (r.ok ? r.json() : { results: [] }))
        .then((d) => setHits(d.results || []))
        .catch(() => { /* aborted or backend down */ });
    }, 140);
    return () => { clearTimeout(t); ctl.abort(); };
  }, [q]);

  const items: Item[] = useMemo(() => {
    const term = q.trim().toLowerCase();
    const pages = nav.filter((n) => !term || n.label.toLowerCase().includes(term) || n.group.toLowerCase().includes(term))
      .slice(0, term ? 5 : 8)
      .map((n) => ({ key: `p${n.href}`, label: n.label, sub: n.group, href: n.href, kind: "page" }));
    return [...hits.map((h) => ({ key: `${h.kind}${h.id}`, label: h.title || "-", sub: h.sub, href: h.href, kind: h.kind })), ...pages];
  }, [q, hits, nav]);

  useEffect(() => { setSel(0); }, [items.length]);

  const go = (it?: Item) => { if (!it) return; setOpen(false); router.push(it.href); };

  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 px-4 pt-[14vh] backdrop-blur-[3px]"
          initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: reduced ? 0 : 0.16 }}
          onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
          <motion.div role="dialog" aria-modal="true" aria-label="Command palette"
            className="card w-full max-w-[620px] overflow-hidden !rounded-[20px] shadow-[0_30px_80px_-20px_rgba(0,0,0,.7)]"
            initial={reduced ? false : { opacity: 0, y: -8, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reduced ? undefined : { opacity: 0, y: -6, scale: 0.98 }} transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}>
            <div className="flex items-center gap-3 border-b border-hair px-4">
              <Search size={16} className="text-mute" />
              <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search brands, people, creators, campaigns… or jump to a page"
                className="h-14 flex-1 bg-transparent text-[15px] placeholder:text-mute" style={{ outline: "none" }}
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(items.length - 1, s + 1)); }
                  else if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(0, s - 1)); }
                  else if (e.key === "Enter") { e.preventDefault(); go(items[sel]); }
                  else if (e.key === "Escape") setOpen(false);
                }} />
              <kbd className="kbd">esc</kbd>
            </div>
            <ul className="scroll-thin max-h-[52vh] overflow-y-auto p-2" role="listbox">
              {items.length === 0 && <li className="px-3 py-8 text-center text-[13px] text-mute">No matches</li>}
              {items.map((it, i) => {
                const Icon = KIND_ICON[it.kind] ?? CornerDownLeft;
                return (
                  <li key={it.key} role="option" aria-selected={i === sel}>
                    <button onMouseEnter={() => setSel(i)} onClick={() => go(it)}
                      className={`flex w-full items-center gap-3 rounded-[12px] px-3 py-2.5 text-left transition-colors ${i === sel ? "bg-surface-2" : ""}`}>
                      <span className="flex h-7 w-7 items-center justify-center rounded-[9px] bg-track text-mute"><Icon size={13} /></span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13.5px] text-fg">{it.label}</span>
                        {it.sub && <span className="block truncate text-[11.5px] text-mute">{it.sub}</span>}
                      </span>
                      <span className="mono-label !text-[9.5px]">{KIND_LABEL[it.kind] ?? it.kind}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
            <div className="flex items-center gap-4 border-t border-hair px-4 py-2.5 text-[11px] text-mute">
              <span><kbd className="kbd">↑</kbd> <kbd className="kbd">↓</kbd> move</span>
              <span><kbd className="kbd">↵</kbd> open</span>
              <span className="ml-auto"><kbd className="kbd">Ctrl</kbd> <kbd className="kbd">K</kbd> anywhere</span>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
