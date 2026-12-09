"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { RefreshCw, Save, Trash2, X } from "lucide-react";
import { send, useApi, type J } from "@/lib/api";
import { safeUrl } from "@/lib/format";
import { FLAG_LABEL, FLAG_SERIOUS, STAGE_LABEL, avatarColor, cnum, erColor, igUrl, initials, inr, money, ytUrl } from "@/lib/creators";
import { Pill } from "@/components/ui";
import { Field } from "./Dialog";
import { MessageButton } from "@/components/MessageActions";

const TEXT = ["name", "instagram_handle", "youtube_handle", "youtube_channel_id", "niche", "city", "languages", "email", "phone", "tags", "source_url"] as const;
const NUM = ["followers_ig", "followers_yt", "avg_views", "avg_likes", "avg_comments", "engagement_rate", "rate_reel", "rate_story", "rate_post", "rate_video"] as const;
const LABEL: Record<string, string> = {
  name: "Name", instagram_handle: "Instagram handle", youtube_handle: "YouTube @handle", youtube_channel_id: "YouTube channel ID", niche: "Niche (comma separated)",
  city: "City", languages: "Languages", email: "Email", phone: "Phone", tags: "Tags", source_url: "Source URL",
  followers_ig: "IG followers", followers_yt: "YT subscribers", avg_views: "Avg views", avg_likes: "Avg likes", avg_comments: "Avg comments",
  engagement_rate: "ER %", rate_reel: "Reel rate ₹", rate_story: "Story rate ₹", rate_post: "Post rate ₹", rate_video: "Video rate ₹",
};

function toForm(c: J | null) {
  const f: Record<string, string> = {};
  for (const k of [...TEXT, ...NUM]) f[k] = c?.[k] == null ? "" : String(c[k]);
  f.primary_platform = c?.primary_platform || "instagram";
  f.gender = c?.gender || "";
  f.status = c?.status || "prospect";
  f.notes = c?.notes || "";
  f.whatsapp_opt_in = c?.whatsapp_opt_in ? "1" : "";
  return f;
}

/** Right-hand drawer: view + edit one creator, or create a new one (creator === null). */
export function CreatorDrawer({ id, onClose, onChanged }: { id: number | "new"; onClose: () => void; onChanged: (msg?: string) => void }) {
  const detail = useApi<J>(id === "new" ? null : `/api/creators/${id}`);
  const [f, setF] = useState<Record<string, string>>(toForm(null));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const c: J | null = id === "new" ? null : detail.data;
  useEffect(() => { if (detail.data) setF(toForm(detail.data)); }, [detail.data]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v }));

  function body() {
    const b: J = {};
    for (const k of TEXT) b[k] = f[k].trim() || null;
    for (const k of NUM) b[k] = f[k].trim() === "" ? null : Number(f[k]);
    b.primary_platform = f.primary_platform; b.gender = f.gender || null; b.status = f.status; b.notes = f.notes.trim() || null;
    b.whatsapp_opt_in = !!f.whatsapp_opt_in;
    if (id !== "new") { delete b.name; if (f.name.trim()) b.name = f.name.trim(); }
    return b;
  }
  async function save() {
    setBusy(true); setMsg(null);
    try {
      if (id === "new") await send("/api/creators", "POST", body());
      else await send(`/api/creators/${id}`, "PATCH", body());
      onChanged(id === "new" ? "Creator added" : "Saved");
      if (id === "new") onClose(); else { setMsg({ ok: true, text: "Saved" }); detail.reload?.(); }
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function refresh() {
    setBusy(true); setMsg(null);
    try {
      const r = await send("/api/creators/refresh", "POST", { ids: [id] });
      if (!r.configured) setMsg({ ok: false, text: r.message });
      else if (r.stopped) setMsg({ ok: false, text: r.stopped });
      else if (r.updated) { setMsg({ ok: true, text: "Stats updated from the official API" }); detail.reload?.(); onChanged(); }
      else setMsg({ ok: false, text: r.results?.[0]?.message || r.note || "Nothing to refresh (add a handle first)" });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  }
  async function del() {
    if (!window.confirm("Delete this creator and remove them from all campaigns?")) return;
    try { await send(`/api/creators/${id}`, "DELETE"); onChanged("Creator deleted"); onClose(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }

  const input = (k: string, extra: J = {}) => (
    <Field key={k} label={LABEL[k]}>
      <input className="field !max-w-none" value={f[k]} onChange={(e) => set(k, e.target.value)} {...extra} />
    </Field>
  );
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-[2px]" onClick={onClose}>
      <aside className="scroll-thin h-full w-full max-w-[520px] overflow-y-auto border-l border-hair-2 bg-frame p-6" onClick={(e) => e.stopPropagation()}>
        <div className="mb-5 flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[13px] font-medium text-white"
              style={{ background: `linear-gradient(140deg, color-mix(in srgb, ${avatarColor(f.name)} 70%, white), ${avatarColor(f.name)})` }}>{initials(f.name || "New")}</span>
            <div className="min-w-0">
              <h2 className="truncate text-[16px] font-medium">{id === "new" ? "New creator" : c?.name || "Creator"}</h2>
              {c && <p className="mono-label mt-1">{c.tier ? `${c.tier} tier · ` : ""}{cnum(c.followers)} followers{c.stats_updated_at ? ` · stats ${c.stats_updated_at.slice(0, 10)}` : ""}</p>}
            </div>
          </div>
          <button className="icon-btn sm" onClick={onClose} aria-label="Close"><X size={13} /></button>
        </div>

        {c && (
          <>
            <div className="mb-4 grid grid-cols-3 gap-3 rounded-[16px] border border-hair bg-surface-2 p-4">
              <div><div className="mono-label">ER</div><div className="num mt-1 text-[15px]" style={{ color: erColor(c.engagement_rate, c.tier) }}>{c.engagement_rate == null ? "-" : `${c.engagement_rate}%`}</div></div>
              <div><div className="mono-label">Avg views</div><div className="num mt-1 text-[15px]">{cnum(c.avg_views)}</div></div>
              <div><div className="mono-label">CPV est.</div><div className="num mt-1 text-[15px]">{c.cpv_estimate == null ? "-" : money(c.cpv_estimate, 2)}</div></div>
            </div>
            <div className="mb-4 flex flex-wrap items-center gap-2 text-[12px]">
              {typeof id === "number" && <MessageButton type="creator" id={id} compact />}
              {safeUrl(igUrl(c.instagram_handle)) && <a className="underline" target="_blank" rel="noopener noreferrer" href={safeUrl(igUrl(c.instagram_handle))}>@{c.instagram_handle}</a>}
              {safeUrl(ytUrl(c)) && <a className="underline" target="_blank" rel="noopener noreferrer" href={safeUrl(ytUrl(c))}>YouTube</a>}
              {c.quality_flags?.map((fl: string) => <Pill key={fl} tone={FLAG_SERIOUS.has(fl) ? "bad" : "gold"}>{FLAG_LABEL[fl] || fl}</Pill>)}
            </div>
            {c.campaigns?.length > 0 && (
              <div className="mb-4 space-y-1.5">
                <div className="eyebrow">Campaigns</div>
                {c.campaigns.map((x: J) => (
                  <Link key={x.campaign_id} href={`/campaigns/${x.campaign_id}`} className="inset flex items-center justify-between !rounded-[12px] px-3 py-2 text-[12.5px] hover:border-hair-2">
                    <span className="truncate">{x.name}</span>
                    <span className="num text-mute">{STAGE_LABEL[x.stage] || x.stage}{x.agreed_fee ? ` · ${inr(x.agreed_fee)}` : ""}</span>
                  </Link>
                ))}
              </div>
            )}
          </>
        )}

        <div className="grid grid-cols-2 gap-3">
          {input("name", { className: "field !max-w-none" })}
          <Field label="Primary platform">
            <select className="field !max-w-none" value={f.primary_platform} onChange={(e) => set("primary_platform", e.target.value)}>
              <option value="instagram">Instagram</option><option value="youtube">YouTube</option><option value="other">Other</option>
            </select>
          </Field>
          {["instagram_handle", "youtube_handle", "youtube_channel_id", "followers_ig", "followers_yt", "avg_views", "avg_likes", "avg_comments", "engagement_rate"].map((k) => input(k, NUM.includes(k as never) ? { inputMode: "decimal" } : {}))}
          {["niche", "city", "languages"].map((k) => input(k))}
          <Field label="Gender">
            <select className="field !max-w-none" value={f.gender} onChange={(e) => set("gender", e.target.value)}>
              <option value="">-</option><option value="female">Female</option><option value="male">Male</option><option value="other">Other</option>
            </select>
          </Field>
          {["email", "phone"].map((k) => input(k))}
          <label className="flex items-center gap-2 self-end pb-2 text-[12.5px]">
            <input type="checkbox" checked={!!f.whatsapp_opt_in} onChange={(e) => set("whatsapp_opt_in", e.target.checked ? "1" : "")} /> WhatsApp opt-in
          </label>
          {["rate_reel", "rate_story", "rate_post", "rate_video"].map((k) => input(k, { inputMode: "numeric" }))}
          <Field label="Status">
            <select className="field !max-w-none" value={f.status} onChange={(e) => set("status", e.target.value)}>
              <option value="prospect">Prospect</option><option value="active">Active</option><option value="blacklisted">Blacklisted</option>
            </select>
          </Field>
          {input("tags")}
          {input("source_url")}
          <Field label="Notes" className="col-span-2">
            <textarea className="field !max-w-none h-20 py-2" value={f.notes} onChange={(e) => set("notes", e.target.value)} />
          </Field>
        </div>

        {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
        <div className="mt-5 flex flex-wrap gap-2">
          <button className="btn btn-gold" disabled={busy || !f.name.trim() && !f.instagram_handle.trim() && !f.youtube_handle.trim()} onClick={save}><Save size={13} /> {id === "new" ? "Add creator" : "Save"}</button>
          {id !== "new" && <button className="btn" disabled={busy} onClick={refresh}><RefreshCw size={13} /> Refresh stats</button>}
          {id !== "new" && <button className="btn" onClick={del}><Trash2 size={13} /> Delete</button>}
        </div>
      </aside>
    </div>
  );
}
