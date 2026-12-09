"use client";
import { useState } from "react";
import { safeUrl } from "@/lib/format";
import { Check, ExternalLink, ListPlus, Minus, Sparkles } from "lucide-react";
import { useApi, type J } from "@/lib/api";
import { Async, Card, Empty, Pill, Skeleton, StatusPill } from "./ui";
import { DotGauge } from "./viz/DotGauge";
import { CrmPanel } from "./CrmPanel";
import { MessageButton } from "./MessageActions";
import { AddToListDialog, DncPill, EmailBadge, LiIcon, SeniorityPill, statusGroup } from "./prospect";
import { date, n0 } from "@/lib/format";

const badgeTone = (b: string): "ok" | "bad" | "mute" =>
  b === "valid" || b === "mx_ok" ? "ok" : b === "invalid" || b === "no_mx" ? "bad" : "mute";
const badgeLabel: Record<string, string> = { valid: "valid", invalid: "invalid", mx_ok: "MX ok", no_mx: "no MX", unchecked: "unchecked" };

function Src({ url }: { url?: string | null }) {
  if (!url) return <span className="text-dim">-</span>;
  return (
    <a href={safeUrl(url)} target="_blank" rel="noopener noreferrer" className="num inline-flex max-w-[280px] items-center gap-1 truncate text-[11px] text-mute hover:text-violet-hi">
      <ExternalLink size={10} className="shrink-0" /> <span className="truncate">{url.replace(/^https?:\/\//, "")}</span>
    </a>
  );
}

const ROLE_TONE: Record<string, "ok" | "violet" | "sky" | "mute"> = { partnerships: "ok", collab: "ok", marketing: "violet", hello: "sky", info: "sky", contact: "sky", personal: "violet" };

function CompanyProfileCard({ d }: { d: J }) {
  const f = d.firmographics;
  const rows: [string, React.ReactNode][] = [
    ["Founded", f.founded_year ?? "-"],
    ["Employees", f.employees ? n0(f.employees) : "-"],
    ["HQ", f.hq_city || d.lead.city || "-"],
    ["Platform", f.platform ? <Pill tone="violet">{f.platform}</Pill> : "-"],
    ["Ecommerce", f.has_ecommerce == null ? "-" : f.has_ecommerce ? <Pill tone="ok" dot>sells online</Pill> : <Pill tone="mute">no store found</Pill>],
  ];
  const empty = !f.founded_year && !f.employees && !f.hq_city && !f.platform && !f.tech.length && !f.linkedin_company_url;
  return (
    <Card className="col-span-12 @3xl:col-span-5" title="Company profile" sub="Firmographics & tech stack">
      {empty ? <Empty title="No company data yet" body="Run the Company profile agent to add founding year, size, HQ and tech stack." /> : (
        <>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3.5">
            {rows.map(([k, v]) => (
              <div key={k} className="min-w-0"><dt className="mono-label">{k}</dt><dd className="num mt-1 text-[13.5px]">{v}</dd></div>
            ))}
          </dl>
          <div className="mt-4 border-t border-hair pt-3.5">
            <div className="mono-label mb-2">Tech stack</div>
            {f.tech.length ? <div className="flex flex-wrap gap-1.5">{f.tech.map((t: string) => <Pill key={t} tone="sky">{t}</Pill>)}</div> : <span className="text-xs text-mute">None detected</span>}
          </div>
          {f.linkedin_company_url && (
            <a href={safeUrl(f.linkedin_company_url)} target="_blank" rel="noopener noreferrer" className="btn mt-4 !h-8"><LiIcon size={12} /> Company on LinkedIn <ExternalLink size={11} /></a>
          )}
        </>
      )}
    </Card>
  );
}

function BestContactsCard({ d }: { d: J }) {
  const rows: J[] = d.best_contacts;
  return (
    <Card className="col-span-12 @3xl:col-span-7" title="Best contacts" sub="Ranked by who is most likely to handle collabs">
      {!rows.length ? <Empty title="No usable emails" /> : (
        <ol className="space-y-2">
          {rows.slice(0, 8).map((c, i) => (
            <li key={c.id} className="inset flex flex-wrap items-center gap-2.5 px-3.5 py-2.5">
              <span className="num w-5 text-[11px] text-dim">{i + 1}</span>
              <span className="num text-[13px] text-fg">{c.value}</span>
              <Pill tone={ROLE_TONE[c.role] ?? "mute"}>{c.role_label}</Pill>
              {c.smtp_status === "valid" && <Pill tone="ok" dot>verified</Pill>}
              {c.mx_ok === 0 && <Pill tone="bad">no MX</Pill>}
              {c.suppressed && <DncPill />}
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

function DecisionMakersCard({ d }: { d: J }) {
  const rows: J[] = d.people;
  return (
    <Card className="col-span-12" title="Decision makers" sub={`${rows.length} people found · founders and marketing leads`}>
      {!rows.length ? <Empty title="No decision makers found" body="Run the Decision makers agent to look for founders and marketing heads on this brand's own pages." /> : (
        <div className="grid gap-2.5 @3xl:grid-cols-2">
          {rows.map((p) => (
            <div key={p.id} className="inset flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3.5 py-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2"><span className="text-[13.5px] font-medium">{p.name}</span><SeniorityPill v={p.seniority} />{p.suppressed && <DncPill />}</div>
                <div className="mt-0.5 truncate text-[12px] text-mute" title={p.title || ""}>{p.title || "-"}</div>
                {p.email ? (
                  <div className="mt-1.5 flex flex-wrap items-center gap-2">
                    <span className="num text-[12px]">{p.email}</span>
                    <EmailBadge group={statusGroup(p.email_status)} confidence={p.email_confidence} />
                  </div>
                ) : <div className="num mt-1.5 text-[11px] text-dim">no email</div>}
              </div>
              {p.linkedin_url && (
                <a href={safeUrl(p.linkedin_url)} target="_blank" rel="noopener noreferrer" className="icon-btn sm" aria-label={`${p.name} on LinkedIn`} title="Open LinkedIn profile"><LiIcon size={12} /></a>
              )}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function ScoreCard({ d }: { d: J }) {
  const l = d.lead;
  const rows: J[] | undefined = d.score_breakdown;
  const ai = !!(d.ai.ai_summary || d.ai.ai_category);
  return (
    <Card className="col-span-12 @3xl:col-span-5" title="Lead score" sub={ai ? "Rules + AI fit" : "Free rule-based"} right={<Pill tone="ok" dot>active</Pill>}>
      <DotGauge value={l.score ?? 0} suffix="" label="Score" size={180} />
      {!rows ? (
        <p className="mt-4 text-center text-xs text-mute">Restart the backend to see which rules this lead meets.</p>
      ) : (
        <ul className="mt-4 space-y-1.5">
          {rows.map((r) => (
            <li key={r.rule} className="inset flex h-9 items-center gap-2.5 !rounded-full px-3 text-[12.5px]">
              <span className={`flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-full ${r.met ? "text-white" : "text-dim"}`}
                style={{ background: r.met ? "linear-gradient(140deg, var(--bar-top), var(--bar-bot))" : "var(--track)" }}>
                {r.met ? <Check size={11} strokeWidth={3} /> : <Minus size={11} />}
              </span>
              <span className={`min-w-0 flex-1 truncate ${r.met ? "" : "text-mute"}`}>{r.rule}</span>
              <span className={`num text-[11.5px] ${r.met ? "text-violet-hi" : "text-dim"}`}>+{r.points}<span className="text-dim">/{r.max}</span></span>
            </li>
          ))}
          <li className="flex items-center justify-between px-3 pt-2">
            <span className="mono-label">Rule total</span>
            <span className="num text-[13px]">{d.rule_score}{ai && d.rule_score !== l.score ? <span className="text-mute"> · blended with AI → {l.score}</span> : null}</span>
          </li>
        </ul>
      )}
      {!d.ai_enabled && (
        <p className="mt-3 flex items-start gap-2 px-1 text-[11.5px] text-mute">
          <Sparkles size={12} className="mt-0.5 shrink-0" /><span>AI summaries: off — add <span className="num text-fg">ANTHROPIC_API_KEY</span> to enable (optional).</span>
        </p>
      )}
    </Card>
  );
}

export function LeadDetailView({ id }: { id: number | string }) {
  const s = useApi<J>(`/api/leads/${id}`);
  const [addList, setAddList] = useState(false);
  const [added, setAdded] = useState("");
  return (
    <Async state={s} skeleton={<div className="space-y-4"><Skeleton h={120} /><Skeleton h={300} /><Skeleton h={200} /></div>}>
      {(d) => {
        const l = d.lead;
        const emails = d.contacts.filter((c: J) => c.type === "email");
        const phones = d.contacts.filter((c: J) => c.type === "phone");
        const other = d.contacts.filter((c: J) => c.type !== "email" && c.type !== "phone");
        return (
          <div className="@container"><div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12" title={undefined}>
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <div className="mono-label">{[l.industry, l.city, l.country].filter(Boolean).join(" · ") || "No location"}</div>
                  <h2 className="mt-2 text-[30px] font-medium leading-tight tracking-[-0.02em]">{l.name || l.domain}</h2>
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] text-mute">
                    {l.website && <a className="num inline-flex items-center gap-1 text-violet-hi hover:underline" href={safeUrl(l.website)} target="_blank" rel="noopener noreferrer">{l.domain} <ExternalLink size={11} /></a>}
                    <span className="num">first seen {date(l.first_seen)}</span>
                    <span className="num">last crawled {date(l.last_crawled_at)}</span>
                  </div>
                  {added && <p className="num mt-2 text-xs text-ok">{added}</p>}
                  {l.description && <p className="mt-3 max-w-3xl text-[13px] leading-relaxed text-mute">{l.description}</p>}
                </div>
                <div className="flex items-start gap-2">
                  {l.suppressed && <DncPill />}
                  {!l.suppressed && <MessageButton type="lead" id={l.id} compact />}
                  <button className="btn !h-8" onClick={() => setAddList(true)}><ListPlus size={13} /> Add to list</button>
                  <StatusPill status={l.status} />
                  <div className="text-right">
                    <div className="big-num text-[48px]">{l.score}</div>
                    <div className="mono-label">score</div>
                  </div>
                </div>
              </div>
            </Card>

            {addList && <AddToListDialog ids={[l.id]} kind="companies" onClose={() => setAddList(false)} onDone={(t) => { setAddList(false); setAdded(t); }} />}

            <CrmPanel leadId={l.id} />

            <ScoreCard d={d} />

            <div className="col-span-12 grid grid-cols-1 content-start gap-4 @3xl:col-span-7">
              <Card title="Emails" sub={`${emails.length} found · validated`}>
                {!emails.length ? <Empty title="No emails found" /> : (
                  <ul className="space-y-2">
                    {emails.map((c: J) => (
                      <li key={c.id} className="inset px-3.5 py-2.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="num text-[13px] text-fg">{c.value}</span>
                          {c.badges.map((b: string) => <Pill key={b} tone={badgeTone(b)}>{badgeLabel[b]}</Pill>)}
                          <Pill tone="violet">{c.email_type}</Pill>
                          {c.suppressed && <DncPill />}
                        </div>
                        <Src url={c.source_url} />
                      </li>
                    ))}
                  </ul>
                )}
              </Card>
              <div className="grid gap-4 @xl:grid-cols-2">
                <Card title="Phones" sub={`${phones.length} found`}>
                  {!phones.length ? <Empty title="No phone numbers" /> : (
                    <ul className="space-y-2">
                      {phones.concat(other).map((c: J) => (
                        <li key={c.id}>
                          <div className="num text-[13px]">{c.value}</div>
                          <Src url={c.source_url} />
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
                <Card title="Socials" sub={`${d.socials.length} profiles`}>
                  {!d.socials.length ? <Empty title="No social profiles" /> : (
                    <ul className="space-y-2">
                      {d.socials.map((x: J) => (
                        <li key={x.id} className="flex items-center gap-3 text-[13px]">
                          <span className="w-[74px]"><Pill tone="violet">{x.platform}</Pill></span>
                          {x.url ? <a href={safeUrl(x.url)} target="_blank" rel="noopener noreferrer" className="num truncate text-xs hover:text-violet-hi">{x.handle}</a> : <span className="num truncate text-xs">{x.handle}</span>}
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
              </div>
            </div>

            {d.firmographics && <CompanyProfileCard d={d} />}
            {d.best_contacts && <BestContactsCard d={d} />}
            {d.people && <DecisionMakersCard d={d} />}
            {!d.firmographics && (
              <Card className="col-span-12" title="Company profile & decision makers" sub="Needs the updated backend">
                <Empty title="Restart the backend to see company profile, decision makers and best contacts" />
              </Card>
            )}

            <Card className="col-span-12 @xl:col-span-6 @5xl:col-span-4" title="Instagram profile" sub="Graph API">
              {!d.instagram.length ? (
                <Empty title="Not checked yet" body="Instagram data appears here once a token is configured and the Instagram agent has run." />
              ) : d.instagram.map((p: J) => (
                <div key={p.id} className="space-y-2 text-[13px]">
                  <div className="flex items-center gap-2 font-medium">@{p.username} {p.is_business ? <Pill tone="pink">business</Pill> : null}</div>
                  <div className="grid grid-cols-3 gap-2">
                    {[["Followers", p.followers], ["Following", p.following], ["Posts", p.media_count]].map(([k, v]) => (
                      <div key={k as string} className="inset px-3 py-2"><div className="mono-label">{k}</div><div className="num mt-0.5">{n0(v as number)}</div></div>
                    ))}
                  </div>
                  {p.biography && <p className="text-mute">{p.biography}</p>}
                </div>
              ))}
            </Card>

            <Card className="col-span-12 @xl:col-span-6 @5xl:col-span-4" title="AI summary & pitch" sub="Why this brand, what to offer"
              right={d.ai.ai_fit != null && d.ai.ai_scored_at ? <Pill tone={d.ai.ai_fit >= 70 ? "ok" : d.ai.ai_fit >= 40 ? "gold" : "mute"} dot>fit {d.ai.ai_fit}</Pill> : undefined}>
              {!(d.ai.ai_summary || d.ai.ai_category || d.ai.ai_reason || d.ai.ai_pitch) ? (
                <Empty icon={<Sparkles size={18} />} title="No AI fields yet" body="The free rule-based score above is always computed. Summaries and a suggested pitch appear once the AI scoring has run." />
              ) : (
                <dl className="space-y-3 text-[13px]">
                  {d.ai.ai_pitch && (
                    <div className="inset px-3.5 py-3"><dt className="mono-label">Suggested pitch</dt><dd className="mt-1.5 leading-relaxed">{d.ai.ai_pitch}</dd></div>
                  )}
                  {[["Summary", d.ai.ai_summary], ["Category", d.ai.ai_category], ["Reason", d.ai.ai_reason]].map(([k, v]) => v ? (
                    <div key={k as string}><dt className="mono-label">{k}</dt><dd className="mt-1">{v}</dd></div>
                  ) : null)}
                </dl>
              )}
            </Card>

            <Card className="col-span-12 @5xl:col-span-4" title="Sources" sub="Where this lead came from">
              {!d.sources.length ? <Empty title="No sources" /> : (
                <ul className="space-y-2 text-[13px]">
                  {d.sources.map((x: J) => (
                    <li key={x.id} className="flex items-center gap-3">
                      <Pill tone="sky" dot>{x.source_name || "unknown"}</Pill>
                      <span className="num truncate text-xs text-mute">{x.source_ref}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card className="col-span-12" title="Crawl log" sub="Pages fetched by the website reader">
              {!d.crawl_log.length ? <Empty title="Never crawled" /> : (
                <ul className="space-y-2 text-[13px]">
                  {d.crawl_log.map((x: J) => (
                    <li key={x.id} className="flex flex-wrap items-center gap-3">
                      <Pill tone={x.error || (x.status_code && x.status_code >= 400) ? "bad" : "ok"} dot>{x.status_code ?? "ERR"}</Pill>
                      <Src url={x.url} />
                      <span className="num text-[11px] text-dim">{date(x.fetched_at)}</span>
                      {x.error && <span className="w-full text-xs text-bad">{x.error}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div></div>
        );
      }}
    </Async>
  );
}
