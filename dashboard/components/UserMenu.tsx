"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ChevronDown, KeyRound, LogOut, Users } from "lucide-react";
import { send, useMe } from "@/lib/api";
import { Avatar } from "./crm";

/** Name / role chip with a small menu (team page, log out). Renders nothing in open mode (no accounts yet) or when
 *  logged out. Mount it in the Shell sidebar or top bar. */
export function UserMenu() {
  const me = useMe();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, [open]);
  const u = me.data?.user;
  if (!me.data?.auth_enabled || !u) return null;

  async function logout() {
    try { await send("/api/auth/logout", "POST"); } catch { /* already signed out */ }
    window.location.href = "/login";
  }
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open}
        className="flex h-10 w-full items-center gap-2.5 rounded-[12px] border border-hair bg-surface px-2.5 text-left transition-colors hover:border-hair-2">
        <Avatar name={u.name} size={26} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[12.5px] font-medium leading-tight">{u.name}</span>
          <span className="mono-label block !text-[9.5px]">{u.role}</span>
        </span>
        <ChevronDown size={13} className={`text-mute transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div role="menu" className="card absolute bottom-full left-0 z-50 mb-2 w-full min-w-[190px] space-y-0.5 !rounded-[14px] p-1.5 shadow-2xl">
          <div className="truncate px-2.5 py-1.5 text-[11.5px] text-mute">{u.email}</div>
          <Link role="menuitem" href="/team" onClick={() => setOpen(false)} className="flex h-8 items-center gap-2 rounded-[9px] px-2.5 text-[12.5px] text-mute hover:bg-surface-2 hover:text-fg">
            {u.role === "admin" ? <Users size={13} /> : <KeyRound size={13} />} {u.role === "admin" ? "Team & password" : "Change password"}
          </Link>
          <button role="menuitem" onClick={logout} className="flex h-8 w-full items-center gap-2 rounded-[9px] px-2.5 text-[12.5px] text-mute hover:bg-surface-2 hover:text-fg">
            <LogOut size={13} /> Log out
          </button>
        </div>
      )}
    </div>
  );
}
