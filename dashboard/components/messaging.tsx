"use client";
import { useEffect, type ReactNode } from "react";
import { Check, CheckCheck, Clock, Mail, MessageCircle, RotateCcw, TriangleAlert } from "lucide-react";
import type { ApiState, J } from "@/lib/api";
import { Async, Card, Empty, Pill, type Tone } from "./ui";

/** 404 from the API means the running backend predates the messaging endpoints. */
export function MsgAsync<T>({ state, children, skeleton }: { state: ApiState<T>; children: (d: T) => ReactNode; skeleton?: ReactNode }) {
  if (state.error?.startsWith("404"))
    return (
      <Empty icon={<RotateCcw size={18} />} title="Restart the backend to enable messaging"
        body="The running backend does not have the messaging API yet. Restart it (python -m leadagent serve), then reload this page." />
    );
  return <Async state={state} skeleton={skeleton}>{children}</Async>;
}

export function ChannelIcon({ channel, size = 14 }: { channel: string; size?: number }) {
  return channel === "email"
    ? <Mail size={size} className="text-[var(--s3)]" aria-label="Email" />
    : <MessageCircle size={size} className="text-[var(--s5)]" aria-label="WhatsApp" />;
}

export const STATUS_TONE: Record<string, Tone> = {
  draft: "gold", approved: "violet", sending: "violet", sent: "sky", delivered: "sky", read: "ok", received: "mute",
  failed: "bad", blocked: "bad", rejected: "mute", not_configured: "gold",
};

export function MsgStatus({ status }: { status: string }) {
  return <Pill dot tone={STATUS_TONE[status] ?? "mute"}>{status.replace("_", " ")}</Pill>;
}

/** Delivery ticks for an outgoing message: one = sent, two = delivered, blue-ish two = read. */
export function Ticks({ status }: { status: string }) {
  if (status === "read") return <CheckCheck size={13} className="text-[var(--s6)]" aria-label="read" />;
  if (status === "delivered") return <CheckCheck size={13} className="text-mute" aria-label="delivered" />;
  if (status === "sent") return <Check size={13} className="text-mute" aria-label="sent" />;
  if (status === "failed") return <TriangleAlert size={13} className="text-bad" aria-label="failed" />;
  return <Clock size={12} className="text-dim" aria-label={status} />;
}

export function fmtTime(ts?: string | null) {
  if (!ts) return "";
  const d = new Date(ts);
  if (isNaN(+d)) return "";
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }) + " " + d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
}

/** Re-run a loader every `ms` while the tab is visible (inbox polling). */
export function usePoll(fn: (() => void) | undefined, ms: number) {
  useEffect(() => {
    if (!fn) return;
    const t = setInterval(() => { if (document.visibilityState === "visible") fn(); }, ms);
    return () => clearInterval(t);
  }, [fn, ms]);
}

function Bar({ used, cap }: { used: number; cap: number }) {
  const pct = Math.min(100, Math.round((100 * used) / Math.max(1, cap)));
  return (
    <div className="h-[5px] w-full overflow-hidden rounded-full bg-track">
      <div className="h-full rounded-full transition-[width] duration-500" style={{ width: `${pct}%`, background: pct >= 100 ? "var(--warn)" : "linear-gradient(90deg, var(--bar-bot), var(--bar-top))" }} />
    </div>
  );
}

function ChannelRow({ label, icon, ch, extra }: { label: string; icon: ReactNode; ch: J; extra?: ReactNode }) {
  return (
    <div className="inset space-y-2 px-3.5 py-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-[13px] font-medium">{icon}{label}</span>
        {ch.configured ? <Pill tone="ok" dot>configured</Pill> : <Pill tone="gold" dot>dry run</Pill>}
      </div>
      <Bar used={ch.sent_today} cap={ch.cap} />
      <div className="num flex justify-between text-[11px] text-mute"><span>{ch.sent_today} sent today</span><span>cap {ch.cap}/day</span></div>
      {!ch.configured && <p className="text-[11.5px] leading-relaxed text-mute">Messages are not sent yet. Set <span className="num text-fg">{ch.missing.join(", ")}</span> in .env and restart.</p>}
      {extra}
    </div>
  );
}

/** Which channels are configured, today's counters vs caps, and the ramp-up / pricing notes. No secrets involved. */
export function SetupCard({ st, className = "" }: { st: J; className?: string }) {
  const wa = st.whatsapp, em = st.email;
  return (
    <Card className={className} title="Channels" sub="Setup and today's caps" menu={false}>
      <div className="space-y-2.5">
        <ChannelRow label="WhatsApp" icon={<ChannelIcon channel="whatsapp" />} ch={wa} extra={(
          <div className="flex flex-wrap gap-1.5 text-[11px]">
            <Pill tone={wa.webhook_ready ? "ok" : "gold"}>{wa.webhook_ready ? "webhook secrets set" : `webhook: set ${wa.webhook_missing.join(", ")}`}</Pill>
            <Pill tone={wa.templates ? "violet" : "mute"}>{wa.templates_approved}/{wa.templates} templates approved</Pill>
          </div>
        )} />
        <ChannelRow label="Email" icon={<ChannelIcon channel="email" />} ch={em}
          extra={em.from ? <p className="num truncate text-[11px] text-mute">from {em.from}</p> : null} />
      </div>
      {Object.keys(st.whatsapp_by_category || {}).length > 0 && (
        <div className="mt-3 border-t border-hair pt-3">
          <div className="mono-label mb-1.5">WhatsApp sends by category (billable estimate)</div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
            {Object.entries(st.whatsapp_by_category as Record<string, J>).map(([k, v]) => (
              <span key={k}><span className="text-mute">{k}</span> <span className="num">{v.today}</span><span className="text-dim"> today · </span><span className="num">{v.last_30_days}</span><span className="text-dim"> / 30d</span></span>
            ))}
          </div>
        </div>
      )}
      <p className="mt-3 text-[11px] leading-relaxed text-dim">{st.ramp_note} {st.pricing_note}</p>
    </Card>
  );
}
