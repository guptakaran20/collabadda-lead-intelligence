"use client";
import Link from "next/link";
import type { ReactNode } from "react";
import {
  ArrowUpRight, BadgeCheck, CalendarClock, Clapperboard, Flame, Inbox, Megaphone, MessageSquareText, Plus, Send, Sparkles,
  UserPlus, Users,
} from "lucide-react";
import { useApi, type J } from "@/lib/api";
import { Async, BigNum, Card, Chip, Empty, Pill } from "@/components/ui";
import { compact, inrShort, n0, relDay } from "@/lib/format";

const STAGE_LABEL: Record<string, string> = {
  new: "New", contacted: "Contacted", replied: "Replied", meeting: "Meeting", proposal_sent: "Proposal",
  negotiation: "Negotiation", won: "Won", lost: "Lost", not_interested: "Not interested",
};
const STAGE_ORDER = ["contacted", "replied", "meeting", "proposal_sent", "negotiation", "won"];
const CAMPAIGN_TONE: Record<string, "violet" | "ok" | "gold" | "mute"> = { live: "ok", outreach: "violet", planning: "gold" };

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function Action({ href, icon, color, title, sub, count }: { href: string; icon: ReactNode; color: string; title: string; sub: string; count: number }) {
  return (
    <Link href={href} className="group flex items-center gap-3 rounded-[14px] px-3 py-2.5 transition-colors hover:bg-surface-2">
      <Chip color={color} size={30}>{icon}</Chip>
      <div className="min-w-0 flex-1">
        <div className="text-[13.5px] text-fg">{title}</div>
        <div className="truncate text-[11.5px] text-mute">{sub}</div>
      </div>
      <span className={`num rounded-full px-2.5 py-1 text-[12px] ${count ? "bg-[color-mix(in_srgb,var(--accent)_18%,transparent)] text-fg" : "text-dim"}`}>{count}</span>
      <ArrowUpRight size={14} className="text-dim transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-fg" />
    </Link>
  );
}

function Tile({ label, value, sub, href, tone }: { label: string; value: ReactNode; sub?: ReactNode; href?: string; tone?: string }) {
  const body = (
    <div className="card h-full p-[18px] transition-transform duration-200 hover:-translate-y-0.5">
      <div className="mono-label !text-[9.5px]">{label}</div>
      <div className="mt-3 big-num text-[34px]" style={tone ? { color: tone } : undefined}>{value}</div>
      {sub && <div className="mt-2 text-[11.5px] text-mute">{sub}</div>}
    </div>
  );
  return href ? <Link href={href} className="block h-full">{body}</Link> : body;
}

function SetUp({ title, body, href, cta }: { title: string; body: string; href: string; cta: string }) {
  return (
    <div className="flex flex-col items-start gap-3 py-6">
      <p className="text-[13px] text-fg">{title}</p>
      <p className="max-w-[46ch] text-[12px] leading-relaxed text-mute">{body}</p>
      <Link href={href} className="btn !h-8 !text-[12.5px]"><Plus size={13} /> {cta}</Link>
    </div>
  );
}

export default function Today() {
  const s = useApi<J>("/api/home");
  return (
    <Async state={s}>
      {(d) => {
        const crm = d.crm, cam = d.campaigns, msg = d.messaging, cr = d.creators, li = d.linkedin;
        const todo = [
          msg && { href: "/outbox", icon: <Send size={14} />, color: "var(--s1)", title: "Approve messages", sub: "Drafts waiting for a human OK before sending", count: msg.drafts },
          msg && { href: "/inbox", icon: <Inbox size={14} />, color: "var(--s6)", title: "Reply to brands & creators", sub: "Unread WhatsApp / email replies", count: msg.unread },
          crm && { href: "/crm", icon: <CalendarClock size={14} />, color: "var(--warn)", title: "Overdue follow-ups", sub: "Deals whose next action date has passed", count: crm.overdue.length },
          cam && cam.content_due && { href: "/campaigns", icon: <Clapperboard size={14} />, color: "var(--s2)", title: "Creator content due", sub: "Confirmed creators with a content deadline", count: cam.content_due.length },
          li && { href: "/linkedin", icon: <UserPlus size={14} />, color: "var(--s6)", title: "LinkedIn follow-ups", sub: "Connection requests sent, follow-up due", count: li.follow_ups_due },
          li && { href: "/linkedin", icon: <Users size={14} />, color: "var(--s5)", title: "LinkedIn queue", sub: "Connection notes ready to send by hand", count: li.todo },
        ].filter(Boolean) as { href: string; icon: ReactNode; color: string; title: string; sub: string; count: number }[];
        const totalTodo = todo.reduce((a, t) => a + (t.count || 0), 0);
        const stages = crm ? STAGE_ORDER.map((k) => ({ k, n: crm.stages.find((x: J) => x.stage === k)?.n ?? 0 })) : [];
        const maxStage = Math.max(1, ...stages.map((x) => x.n));

        return (
          <div className="space-y-4">
            <section className="flex flex-wrap items-end justify-between gap-4 px-1 pb-1">
              <div>
                <p className="mono-label">{new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" })}</p>
                <h2 className="mt-2 text-[28px] font-light tracking-[-0.03em]">{greeting()}.{" "}
                  <span className="text-mute">{totalTodo ? `${totalTodo} things need you today.` : "Nothing urgent — go find new brands."}</span>
                </h2>
              </div>
              <div className="flex flex-wrap gap-2">
                <Link href="/campaigns" className="btn btn-gold"><Megaphone size={14} /> New campaign</Link>
                <Link href="/creators" className="btn"><Sparkles size={14} /> Find creators</Link>
                <Link href="/crm" className="btn"><BadgeCheck size={14} /> Brand pipeline</Link>
              </div>
            </section>

            <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
              <Tile label="Pipeline value" value={crm ? inrShort(crm.pipeline_value) : "-"} sub={crm ? `${n0(crm.open_deals)} open deals` : "CRM not set up"} href="/crm" />
              <Tile label="Won this month" value={crm ? n0(crm.won_month) : "-"} sub={crm ? inrShort(crm.won_value_month) : ""} href="/crm" tone="var(--ok)" />
              <Tile label="Active campaigns" value={cam ? n0(cam.active) : "-"} sub={cam ? `${n0(cam.live)} live · ${inrShort(cam.budget_active)}` : "No campaigns yet"} href="/campaigns" />
              <Tile label="Creators" value={cr ? compact(cr.total) : "-"} sub={cr ? `${n0(cr.active)} active` : "Import your roster"} href="/creators" />
              <Tile label="Brand leads" value={compact(d.leads.total)} sub={`${n0(d.leads.hot)} hot · +${n0(d.leads.new_7d)} this week`} href="/leads" />
              <Tile label="Replies (7 days)" value={msg ? n0(msg.replies_7d) : "-"} sub={msg ? `${n0(msg.sent_7d)} sent` : "Messaging not set up"} href="/inbox" />
            </div>

            <div className="grid grid-cols-12 gap-4">
              <Card className="col-span-12 lg:col-span-5" title="Needs you today" sub="Click to jump straight in" menu={false}
                right={totalTodo ? <Pill tone="violet" dot>{totalTodo} open</Pill> : <Pill tone="ok" dot>all clear</Pill>}>
                {todo.length ? <div className="-mx-3 space-y-0.5">{todo.map((t) => <Action key={t.title} {...t} />)}</div>
                  : <Empty title="Nothing to do yet" body="Set up messaging and the CRM to see your daily to-do list here." />}
              </Card>

              <Card className="col-span-12 lg:col-span-7" title="Brand pipeline" sub="Deals by stage" menu={false}
                right={<Link href="/crm" className="btn !h-7 !px-3 !text-[12px]">Open board <ArrowUpRight size={12} /></Link>}>
                {crm ? (
                  <div className="space-y-2.5">
                    {stages.map(({ k, n }) => (
                      <Link key={k} href="/crm" className="group grid grid-cols-[110px_1fr_40px] items-center gap-3">
                        <span className="text-[12.5px] text-mute group-hover:text-fg">{STAGE_LABEL[k]}</span>
                        <span className="h-[10px] overflow-hidden rounded-full bg-track">
                          <span className="block h-full rounded-full transition-[width] duration-700"
                            style={{ width: `${(100 * n) / maxStage}%`, background: k === "won" ? "var(--ok)" : "linear-gradient(90deg, var(--bar-bot), var(--bar-top))" }} />
                        </span>
                        <span className="num text-right text-[12px]">{n}</span>
                      </Link>
                    ))}
                    {crm.overdue.length > 0 && (
                      <div className="mt-4 border-t border-hair pt-3">
                        <div className="mono-label mb-2 !text-[9.5px]">Overdue next actions</div>
                        {crm.overdue.slice(0, 4).map((o: J) => (
                          <Link key={o.id} href={`/leads/${o.id}`} className="flex items-center justify-between gap-3 py-1 text-[12.5px] hover:text-fg">
                            <span className="truncate"><span className="text-fg">{o.name || o.domain}</span> <span className="text-mute">· {o.next_action || STAGE_LABEL[o.crm_stage]}</span></span>
                            <span className="num shrink-0 text-[11px] text-bad">{relDay(o.next_action_at)}</span>
                          </Link>
                        ))}
                      </div>
                    )}
                  </div>
                ) : <SetUp title="Track every brand deal" body="Move brands from first contact to signed campaign, with owners, deal values and follow-up dates." href="/crm" cta="Open CRM" />}
              </Card>

              <Card className="col-span-12 lg:col-span-7" title="Campaigns in flight" sub="Planning, outreach and live" menu={false}
                right={<Link href="/campaigns" className="btn !h-7 !px-3 !text-[12px]">All campaigns <ArrowUpRight size={12} /></Link>}>
                {cam && cam.list.length ? (
                  <div className="divide-y divide-[var(--line)]">
                    {cam.list.map((c: J) => (
                      <Link key={c.id} href={`/campaigns/${c.id}`} className="flex items-center gap-3 py-2.5 hover:text-fg">
                        <Chip color="var(--s2)" size={28}><Megaphone size={13} /></Chip>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13.5px] text-fg">{c.name}</div>
                          <div className="num text-[11px] text-mute">{c.start_date || "?"} → {c.end_date || "?"}</div>
                        </div>
                        <span className="num text-[12px] text-mute">{inrShort(c.budget)}</span>
                        <Pill tone={CAMPAIGN_TONE[c.status] ?? "mute"} dot>{c.status}</Pill>
                      </Link>
                    ))}
                  </div>
                ) : <SetUp title="No campaigns running" body="Create a campaign for a brand, shortlist creators by niche, ER and rate, and track content to payment." href="/campaigns" cta="New campaign" />}
              </Card>

              <Card className="col-span-12 lg:col-span-5" title="Hot brands" sub="Already running influencer programs" menu={false}
                right={<Link href="/leads?hot=1" className="btn !h-7 !px-3 !text-[12px]">All hot <ArrowUpRight size={12} /></Link>}>
                {d.hot_leads.length ? (
                  <div className="space-y-1">
                    {d.hot_leads.map((l: J) => (
                      <Link key={l.id} href={`/leads/${l.id}`} className="flex items-center gap-3 rounded-[12px] px-2 py-2 hover:bg-surface-2">
                        <Chip color="var(--s4)" size={26}><Flame size={12} /></Chip>
                        <div className="min-w-0 flex-1">
                          <div className="truncate text-[13px] text-fg">{l.name || l.domain}</div>
                          <div className="truncate text-[11px] text-mute">{l.industry || l.domain}</div>
                        </div>
                        <span className="num text-[12px]">{l.score}</span>
                      </Link>
                    ))}
                  </div>
                ) : <Empty icon={<MessageSquareText size={18} />} title="No hot brands yet" body="Brands using Shopify Collabs, Wishlink, Winkl and similar tools, or with /collab pages, show up here after the website reader runs." />}
              </Card>
            </div>

            <Card title="Lead database" sub="Discovery health at a glance" menu={false}
              right={<Link href="/insights" className="btn !h-7 !px-3 !text-[12px]">Full insights <ArrowUpRight size={12} /></Link>}>
              <div className="grid grid-cols-2 gap-6 md:grid-cols-4">
                <div><div className="mono-label !text-[9.5px]">Brands</div><BigNum value={d.leads.total} size={38} /></div>
                <div><div className="mono-label !text-[9.5px]">With email</div><BigNum value={d.leads.with_email} size={38} /></div>
                <div><div className="mono-label !text-[9.5px]">Decision makers</div><BigNum value={d.leads.people} size={38} /></div>
                <div><div className="mono-label !text-[9.5px]">Hot brands</div><BigNum value={d.leads.hot} size={38} /></div>
              </div>
            </Card>
          </div>
        );
      }}
    </Async>
  );
}
