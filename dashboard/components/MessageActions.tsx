"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Mail, MessageCircle, Send } from "lucide-react";
import { send } from "@/lib/api";

type Rtype = "lead" | "person" | "creator";

/** "Message" button: opens (or creates) the WhatsApp / email conversation with this brand, person or creator
 *  in the Inbox. Nothing is sent from here. */
export function MessageButton({ type, id, compact = false }: { type: Rtype; id: number; compact?: boolean }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState("");
  async function go(channel: "whatsapp" | "email") {
    setErr("");
    try {
      const t = await send("/api/messaging/conversations", "POST", { recipient_type: type, recipient_id: id, channel });
      router.push(`/inbox?conv=${t.conversation.id}`);
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <span className="relative inline-flex flex-col items-start">
      <button className={`btn ${compact ? "!h-8 !px-3 !text-[12px]" : ""}`} onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <MessageCircle size={13} /> Message
      </button>
      {open && (
        <span className="card absolute left-0 top-full z-20 mt-1.5 flex w-44 flex-col gap-0.5 !rounded-[14px] p-1.5">
          <button className="flex h-8 items-center gap-2 rounded-[10px] px-2.5 text-[12.5px] hover:bg-surface-2" onClick={() => go("whatsapp")}><MessageCircle size={13} /> WhatsApp</button>
          <button className="flex h-8 items-center gap-2 rounded-[10px] px-2.5 text-[12.5px] hover:bg-surface-2" onClick={() => go("email")}><Mail size={13} /> Email</button>
        </span>
      )}
      {err && <span className="mt-1 max-w-[260px] text-[11px] text-bad">{err}</span>}
    </span>
  );
}

/** Puts an already-written text (e.g. an AI outreach draft) into the Approve & send queue as a DRAFT. */
export function QueueDraft({ type, id, text, subject }: { type: Rtype; id: number; text: string; subject?: string }) {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  async function queue(channel: "whatsapp" | "email") {
    setMsg(null);
    try {
      await send("/api/messaging/drafts", "POST", { recipient_type: type, recipient_id: id, channel, body: text, subject });
      setMsg({ ok: true, text: `Queued as a ${channel === "email" ? "email" : "WhatsApp"} draft — approve it in Approve & send.` });
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap gap-1.5">
        <button className="btn !h-8 !text-[12px]" disabled={!text.trim()} onClick={() => queue("whatsapp")}><Send size={12} /> Queue WhatsApp</button>
        <button className="btn !h-8 !text-[12px]" disabled={!text.trim()} onClick={() => queue("email")}><Mail size={12} /> Queue email</button>
      </div>
      {msg && <p className={`text-[11px] ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
    </div>
  );
}
