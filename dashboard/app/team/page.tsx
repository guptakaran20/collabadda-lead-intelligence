"use client";
import { useState } from "react";
import { Check, Copy, KeyRound, Plus, RefreshCw, UserCheck, UserX } from "lucide-react";
import { send, useApi, useMe, type J } from "@/lib/api";
import { Avatar } from "@/components/crm";
import { Card, Empty, Pill } from "@/components/ui";
import { DataTable } from "@/components/DataTable";
import { when } from "@/lib/crm";

type Msg = { ok: boolean; text: string } | null;

/** 14 random characters, no look-alikes. */
function tempPassword() {
  const chars = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const buf = new Uint32Array(14);
  crypto.getRandomValues(buf);
  return Array.from(buf, (n) => chars[n % chars.length]).join("");
}

function CopyBtn({ text }: { text: string }) {
  const [ok, setOk] = useState(false);
  return (
    <button type="button" className="btn !h-7 !px-3 !text-[12px]" onClick={async () => {
      try { await navigator.clipboard.writeText(text); setOk(true); setTimeout(() => setOk(false), 1500); } catch { /* clipboard blocked */ }
    }}>{ok ? <Check size={12} /> : <Copy size={12} />} {ok ? "Copied" : "Copy"}</button>
  );
}

function PasswordCard() {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setMsg(null);
    try {
      await send("/api/auth/password", "POST", { current_password: cur, new_password: next });
      setCur(""); setNext("");
      setMsg({ ok: true, text: "Password changed. Other devices were signed out." });
    } catch (err) { setMsg({ ok: false, text: (err as Error).message }); }
    setBusy(false);
  }
  return (
    <Card className="col-span-12 xl:col-span-4" title="Change my password" sub="At least 10 characters">
      <form onSubmit={save} className="space-y-3">
        <input className="field w-full" type="password" placeholder="Current password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
        <input className="field w-full" type="password" placeholder="New password" autoComplete="new-password" minLength={10} value={next} onChange={(e) => setNext(e.target.value)} />
        <button className="btn btn-primary" disabled={busy || !cur || next.length < 10}><KeyRound size={13} /> {busy ? "Saving..." : "Change password"}</button>
        {msg && <p className={`text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
      </form>
    </Card>
  );
}

function AdminTeam({ meId }: { meId: number }) {
  const list = useApi<J>("/api/auth/users");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("member");
  const [pw, setPw] = useState(() => tempPassword());
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [shown, setShown] = useState<{ who: string; pw: string } | null>(null);

  async function act(fn: () => Promise<J>, ok?: (r: J) => void) {
    setMsg(null);
    try { const r = await fn(); ok?.(r); list.reload?.(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    await act(() => send("/api/auth/users", "POST", { name, email, role, password: pw }), (r) => {
      setShown({ who: r.user.name, pw }); setName(""); setEmail(""); setRole("member"); setPw(tempPassword());
    });
    setBusy(false);
  }
  const reset = (u: J) => { const p = tempPassword(); return act(() => send(`/api/auth/users/${u.id}`, "PATCH", { password: p }), () => setShown({ who: u.name, pw: p })); };

  const columns = [
    { id: "user", header: "Member", cell: ({ row }: J) => (
      <div className="flex items-center gap-2.5">
        <Avatar name={row.original.name} size={28} />
        <div><div className="font-medium">{row.original.name}{row.original.id === meId && <span className="num ml-1.5 text-[10px] text-mute">you</span>}</div>
          <div className="num text-[11px] text-mute">{row.original.email}</div></div>
      </div>
    ) },
    { id: "role", header: "Role", cell: ({ row }: J) => (
      <select className="field !h-8" value={row.original.role} disabled={row.original.id === meId} aria-label={`Role for ${row.original.name}`}
        onChange={(e) => act(() => send(`/api/auth/users/${row.original.id}`, "PATCH", { role: e.target.value }))}>
        <option value="member">member</option><option value="admin">admin</option>
      </select>
    ) },
    { id: "status", header: "Status", cell: ({ row }: J) => row.original.active ? <Pill tone="ok" dot>active</Pill> : <Pill tone="mute" dot>deactivated</Pill> },
    { id: "last", header: "Last login", cell: ({ row }: J) => <span className="num text-xs text-mute">{row.original.last_login_at ? when(row.original.last_login_at) : "never"}</span> },
    { id: "actions", header: "", enableSorting: false, cell: ({ row }: J) => {
      const u = row.original;
      return (
        <div className="flex gap-1.5">
          <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => reset(u)} title="Sets a new temporary password and signs them out"><RefreshCw size={12} /> Reset password</button>
          {u.id !== meId && (u.active
            ? <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => act(() => send(`/api/auth/users/${u.id}`, "DELETE"))}><UserX size={12} /> Deactivate</button>
            : <button className="btn !h-7 !px-3 !text-[12px]" onClick={() => act(() => send(`/api/auth/users/${u.id}`, "PATCH", { active: true }))}><UserCheck size={12} /> Reactivate</button>)}
        </div>
      );
    } },
  ];

  return (
    <>
      <Card className="col-span-12 xl:col-span-8" title="Team" sub={`${list.data?.users?.length ?? 0} accounts`}>
        {shown && (
          <div className="inset mb-4 flex flex-wrap items-center gap-3 px-3.5 py-3 text-[12.5px]">
            <span>Temporary password for <b>{shown.who}</b>:</span>
            <span className="num rounded-full bg-surface-2 px-2.5 py-1">{shown.pw}</span>
            <CopyBtn text={shown.pw} />
            <span className="text-mute">Shown once. Ask them to change it after signing in.</span>
          </div>
        )}
        {list.error ? <Empty title="Could not load the team" body={list.error} /> : <DataTable columns={columns} data={list.data?.users || []} emptyTitle="No users yet" />}
        {msg && <p className={`mt-3 text-xs ${msg.ok ? "text-ok" : "text-bad"}`}>{msg.text}</p>}
      </Card>
      <Card className="col-span-12" title="Add a team member" sub="They sign in with this email and temporary password">
        <form onSubmit={create} className="flex flex-wrap items-center gap-2.5">
          <input className="field w-48" placeholder="Name" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
          <input className="field w-60" type="email" placeholder="Email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          <select className="field" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role">
            <option value="member">member</option><option value="admin">admin</option>
          </select>
          <input className="field num w-52" value={pw} onChange={(e) => setPw(e.target.value)} aria-label="Temporary password" />
          <button type="button" className="icon-btn" title="Generate another" aria-label="Generate another password" onClick={() => setPw(tempPassword())}><RefreshCw size={14} /></button>
          <button className="btn btn-primary" disabled={busy || !email || pw.length < 10}><Plus size={14} /> Create user</button>
        </form>
      </Card>
    </>
  );
}

export default function TeamPage() {
  const me = useMe();
  const u = me.data?.user;
  return (
    <div className="grid grid-cols-12 gap-4">
      {me.data && !me.data.auth_enabled && (
        <Card className="col-span-12" title="Logins are off" sub="Open localhost mode">
          <Empty title="No accounts exist yet" body={<>Anyone who can open this page can use the tool. <a className="text-violet-hi underline" href="/login">Create the first admin</a> to turn team logins on.</>} />
        </Card>
      )}
      {u && <PasswordCard />}
      {u?.role === "admin" && <AdminTeam meId={u.id} />}
      {u && u.role !== "admin" && (
        <Card className="col-span-12 xl:col-span-8" title="Team" sub="Admins only"><Empty title="Only admins can manage accounts" body="Ask an admin to add people or reset a password." /></Card>
      )}
    </div>
  );
}
