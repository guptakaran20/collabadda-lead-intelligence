"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { LogIn, ShieldCheck, Sparkles } from "lucide-react";
import { send, useMe } from "@/lib/api";

/** Only same-site relative paths may be used as the post-login destination. */
const safeNext = (n: string | null) => (n && n.startsWith("/") && !n.startsWith("//") && !n.startsWith("/login") ? n : "/");

function LoginInner() {
  const sp = useSearchParams();
  const me = useMe();
  const next = safeNext(sp.get("next"));
  const setup = !!me.data?.setup_needed;
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (me.data?.user) window.location.replace(next);
  }, [me.data, next]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      await send(setup ? "/api/auth/setup" : "/api/auth/login", "POST", setup ? { name, email, password } : { email, password });
      window.location.replace(next); // full load so the shell and every page start fresh as this user
    } catch (e2) {
      setErr((e2 as Error).message);
      setPassword("");
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center overflow-y-auto px-4 py-10" style={{ background: "var(--page-glow), var(--bg)" }}>
      <form onSubmit={submit} className="card w-full max-w-[400px] space-y-4 p-7" style={{ animation: "fadeUp .5s cubic-bezier(.22,1,.36,1) both" }}>
        <style>{`@keyframes fadeUp{from{opacity:0;transform:translateY(8px);filter:blur(6px)}to{opacity:1;transform:none;filter:blur(0)}}`}</style>
        <div className="flex items-center gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-[12px] text-white"
            style={{ background: "linear-gradient(140deg, #e9a8f4 0%, #8b7cf6 50%, #5b3fd6 100%)", boxShadow: "0 6px 18px -6px rgba(139,124,246,.8), inset 0 1px 0 rgba(255,255,255,.35)" }}>
            <Sparkles size={17} />
          </span>
          <div>
            <div className="text-[15px] font-medium leading-tight">CollabAdda</div>
            <div className="mono-label mt-0.5">Lead Intelligence</div>
          </div>
        </div>
        <div>
          <h1 className="text-[22px] font-medium tracking-[-0.02em]">{setup ? "Create the admin account" : "Sign in"}</h1>
          <p className="mt-1 text-[12.5px] leading-relaxed text-mute">
            {setup ? "No accounts exist yet, so the tool is open. Create the first admin to turn logins on for the whole team."
              : "Use the email and password your admin gave you."}
          </p>
        </div>
        {me.error && <p className="text-xs text-bad">Could not reach the backend: {me.error}</p>}
        {setup && <input className="field w-full" placeholder="Your name" autoComplete="name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />}
        <input className="field w-full" type="email" placeholder="Email" autoComplete="username" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
        <input className="field w-full" type="password" placeholder={setup ? "Password (10+ characters)" : "Password"} autoComplete={setup ? "new-password" : "current-password"}
          required minLength={setup ? 10 : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
        {err && <p className="text-xs text-bad" role="alert">{err}</p>}
        <button className="btn btn-primary w-full" disabled={busy || !me.data || !email || !password}>
          {setup ? <ShieldCheck size={14} /> : <LogIn size={14} />} {busy ? "Please wait..." : setup ? "Create admin & sign in" : "Sign in"}
        </button>
      </form>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginInner />
    </Suspense>
  );
}
