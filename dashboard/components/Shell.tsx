"use client";
import { Suspense, useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  ArrowLeft, AtSign, Ban, Bot, Camera, ChevronRight, ChevronsUpDown, Copy, Download, Contact, Globe2, GitBranch, LayoutDashboard,
  ListChecks, Moon, Play, Plus, Search, Send, ShieldCheck, Sparkles, Star, Sun, Users, X,
} from "lucide-react";
import { Chip } from "./ui";

type Nav = { href: string; label: string; title: string; icon: typeof Bot; color?: string; group: string };
const NAV: Nav[] = [
  { href: "/", label: "Overview", title: "Lead overview", icon: LayoutDashboard, group: "main" },
  { href: "/agents", label: "Agents", title: "Agents control center", icon: Bot, group: "main" },
  { href: "/leads", label: "Leads", title: "All leads", icon: Users, group: "main" },
  { href: "/people", label: "People", title: "People", icon: Contact, color: "var(--s1)", group: "Prospecting" },
  { href: "/lists", label: "Lists", title: "Lists", icon: ListChecks, color: "var(--s5)", group: "Prospecting" },
  { href: "/linkedin-data", label: "LinkedIn data", title: "LinkedIn profile data", icon: Contact, color: "var(--s6)", group: "Prospecting" },
  { href: "/linkedin", label: "LinkedIn queue", title: "LinkedIn queue", icon: Send, color: "var(--s6)", group: "Prospecting" },
  { href: "/dnc", label: "Do-not-contact", title: "Do-not-contact", icon: Ban, color: "var(--bad)", group: "Prospecting" },
  { href: "/instagram", label: "Instagram", title: "Instagram", icon: Camera, color: "var(--s2)", group: "Data" },
  { href: "/socials", label: "LinkedIn & Socials", title: "LinkedIn & socials", icon: AtSign, color: "var(--s6)", group: "Data" },
  { href: "/geography", label: "Industries & Geography", title: "Industries & geography", icon: Globe2, color: "var(--s3)", group: "Data" },
  { href: "/pipeline", label: "Sources & Pipeline", title: "Sources & pipeline", icon: GitBranch, color: "var(--s5)", group: "Data" },
  { href: "/quality", label: "Data quality", title: "Data quality", icon: ShieldCheck, color: "var(--s1)", group: "Health" },
  { href: "/duplicates", label: "Duplicates", title: "Duplicates", icon: Copy, color: "var(--s4)", group: "Health" },
];

const isOn = (href: string, p: string) => (href === "/" ? p === "/" : p === href || p.startsWith(href + "/"));

function useTheme() {
  const [theme, setTheme] = useState<"dark" | "light">("dark");
  useEffect(() => {
    setTheme(document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark");
  }, []);
  const toggle = () => {
    const next = theme === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch { /* private mode */ }
    setTheme(next);
  };
  return { theme, toggle };
}

function PipelineStatus() {
  const [total, setTotal] = useState<number | null>(null);
  const [running, setRunning] = useState<string[]>([]);
  useEffect(() => {
    let dead = false;
    const load = async () => {
      try {
        const [l, a] = await Promise.all([
          fetch("/api/leads?page_size=1").then((r) => (r.ok ? r.json() : null)),
          fetch("/api/agents").then((r) => (r.ok ? r.json() : null)),
        ]);
        if (dead) return;
        if (l) setTotal(l.total);
        if (a) setRunning(a.agents.filter((x: { status: string }) => x.status === "running").map((x: { title: string }) => x.title));
      } catch { /* backend down: keep last values */ }
    };
    load();
    const t = setInterval(load, 15000);
    return () => { dead = true; clearInterval(t); };
  }, []);
  return (
    <div className="promo-card relative overflow-hidden rounded-[18px] p-4 text-white">
      <div className="num text-[10px] uppercase tracking-[0.14em] text-white/70">Pipeline status</div>
      <div className="mt-2 flex items-baseline gap-2">
        <span className="text-[34px] font-light leading-none tracking-[-0.04em]">{total == null ? "--" : total.toLocaleString()}</span>
        <span className="num text-[10px] uppercase tracking-[0.12em] text-white/70">Leads</span>
      </div>
      <div className="mt-2 flex items-center gap-1.5 text-[12px] text-white/85">
        <span className={`h-1.5 w-1.5 rounded-full ${running.length ? "pulse bg-[#86efac]" : "bg-white/60"}`} />
        {running.length ? `${running.length} agent${running.length > 1 ? "s" : ""} running` : "All agents idle"}
      </div>
      <Link href="/agents" className="btn btn-white mt-3.5 !h-8 w-full !text-[12.5px]">
        <Play size={12} fill="currentColor" /> Run pipeline
      </Link>
    </div>
  );
}

function Sidebar() {
  const pathname = usePathname();
  const { theme, toggle } = useTheme();
  const groups = ["main", "Prospecting", "Data", "Health"];
  return (
    <aside className="sticky top-0 hidden h-screen w-[248px] shrink-0 flex-col px-3 py-4 md:flex">
      <div className="flex items-center gap-2.5 rounded-[14px] px-2 py-1.5">
        <span className="flex h-9 w-9 items-center justify-center rounded-[11px] text-white"
          style={{ background: "linear-gradient(140deg, #e9a8f4 0%, #8b7cf6 50%, #5b3fd6 100%)", boxShadow: "0 6px 18px -6px rgba(139,124,246,.8), inset 0 1px 0 rgba(255,255,255,.35)" }}>
          <Sparkles size={16} />
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-1 text-[14px] font-medium leading-tight">CollabAdda <ChevronsUpDown size={12} className="text-mute" /></div>
          <div className="text-[11.5px] text-mute">Lead Intelligence</div>
        </div>
        <Link href="/agents" className="icon-btn sm" aria-label="Run agents" title="Run agents"><Plus size={14} /></Link>
      </div>

      <nav className="scroll-thin mt-5 flex flex-1 flex-col overflow-y-auto">
        {groups.map((g) => (
          <div key={g} className={g === "main" ? "" : "mt-5"}>
            {g !== "main" && <div className="mono-label mb-1.5 px-3 !text-[10px]">{g}</div>}
            <div className="flex flex-col gap-0.5">
              {NAV.filter((n) => n.group === g).map((n) => {
                const on = isOn(n.href, pathname);
                const Icon = n.icon;
                return (
                  <Link key={n.href} href={n.href}
                    className={`flex h-9 items-center gap-2.5 rounded-[11px] px-3 text-[13px] transition-colors ${on ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>
                    {n.color ? <Chip color={n.color} size={20}><Icon size={11} strokeWidth={2.2} /></Chip> : <Icon size={16} strokeWidth={1.6} />}
                    <span className="truncate">{n.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="mt-4 space-y-2">
        <PipelineStatus />
        <button onClick={toggle} className="flex h-9 w-full items-center gap-2.5 rounded-[11px] px-3 text-[13px] text-mute transition-colors hover:bg-surface hover:text-fg"
          aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
          {theme === "dark" ? <Sun size={15} strokeWidth={1.6} /> : <Moon size={15} strokeWidth={1.6} />}
          {theme === "dark" ? "Light theme" : "Dark theme"}
          <span className="num ml-auto rounded-full bg-surface-2 px-1.5 py-0.5 text-[9.5px] uppercase tracking-[0.1em]">{theme}</span>
        </button>
      </div>
    </aside>
  );
}

function TopBar() {
  const pathname = usePathname();
  const router = useRouter();
  const sp = useSearchParams();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [starred, setStarred] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const v = pathname === "/leads" ? sp.get("q") || "" : "";
    setQ(v);
    setOpen(!!v);
  }, [pathname, sp]);
  useEffect(() => { if (open) input.current?.focus(); }, [open]);
  const detail = /^\/leads\/[^/]+$/.test(pathname);
  const cur = NAV.find((n) => isOn(n.href, pathname));
  const title = detail ? "Lead detail" : cur?.title ?? "Lead";
  const exportQs = pathname === "/leads" ? sp.toString() : "";
  const crumbColor = cur?.color ?? "var(--s1)";
  const CrumbIcon = cur?.icon ?? LayoutDashboard;
  return (
    <header className="flex flex-wrap items-center gap-4 px-7 pb-2 pt-6">
      <div className="flex min-w-0 items-center gap-3.5">
        <button className="icon-btn" onClick={() => (pathname === "/" ? undefined : router.back())} aria-label="Back" disabled={pathname === "/"}>
          {pathname === "/" ? <X size={15} /> : <ArrowLeft size={15} />}
        </button>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[12px] text-mute">
            <Chip color={crumbColor} size={16}><CrumbIcon size={9} strokeWidth={2.4} /></Chip>
            <span>{cur?.group === "main" || !cur ? "Lead Intelligence" : cur.group}</span>
            <ChevronRight size={12} />
            <span className="text-fg/80">{detail ? `Lead #${pathname.split("/").pop()}` : cur?.label ?? "Leads"}</span>
          </div>
          <h1 className="mt-1 flex items-center gap-2 text-[22px] font-medium tracking-[-0.02em]">
            {title}
            <button onClick={() => setStarred((s) => !s)} aria-label="Star page" className="text-mute transition-colors hover:text-[var(--s3)]">
              <Star size={15} strokeWidth={1.8} fill={starred ? "var(--s3)" : "none"} color={starred ? "var(--s3)" : "currentColor"} />
            </button>
          </h1>
        </div>
      </div>
      <div className="ml-auto flex items-center gap-2">
        <form
          className="flex items-center"
          onSubmit={(e) => {
            e.preventDefault();
            router.push(q.trim() ? `/leads?q=${encodeURIComponent(q.trim())}` : "/leads");
          }}
        >
          {open ? (
            <div className="relative">
              <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-mute" />
              <input ref={input} className="field w-64 !pl-8" placeholder="Search leads, domains, bios" value={q}
                onChange={(e) => setQ(e.target.value)} onBlur={() => !q && setOpen(false)} aria-label="Search leads" />
            </div>
          ) : (
            <button type="button" className="icon-btn" onClick={() => setOpen(true)} aria-label="Search leads" title="Search leads">
              <Search size={15} />
            </button>
          )}
        </form>
        <a className="icon-btn" href={`/api/export.csv${exportQs ? `?${exportQs}` : ""}`} download aria-label="Export CSV" title="Export CSV">
          <Download size={15} />
        </a>
        <Link href="/agents" className="btn btn-primary !h-[34px]">
          <Plus size={14} /> Run agents
        </Link>
      </div>
    </header>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <div className="min-w-0 flex-1 py-2 pr-2 md:pl-0 max-md:pl-2">
        <div className="min-h-[calc(100vh-16px)] rounded-[24px] border border-hair bg-frame/75 shadow-[inset_0_1px_0_var(--hl)]">
          <Suspense fallback={<div className="h-[84px]" />}>
            <TopBar />
          </Suspense>
          <main className="mx-auto max-w-[1480px] px-7 pb-10 pt-4">{children}</main>
        </div>
      </div>
    </div>
  );
}
