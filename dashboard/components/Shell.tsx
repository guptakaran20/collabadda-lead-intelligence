"use client";
import { Suspense, ViewTransition, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import {
  ArrowLeft, AtSign, Ban, BarChart3, Bot, Camera, ChevronRight, ChevronsUpDown, Copy, Download, Contact, Globe2, GitBranch,
  Inbox, KanbanSquare, LayoutDashboard, ListChecks, Megaphone, Menu, Moon, Play, Plus, Repeat, Search, Send, ShieldCheck,
  Sparkles, Star, Sun, UserCog, Users, X,
  CalendarDays, Wallet,
} from "lucide-react";
import { Chip } from "./ui";
import { CommandPalette } from "./CommandPalette";
import { UserMenu } from "./UserMenu";

type Nav = { href: string; label: string; title: string; icon: typeof Bot; color?: string; group: string; badge?: string };
// Grouped by the agency's day: sell to brands -> run campaigns with creators -> talk to both -> data and admin.
const NAV: Nav[] = [
  { href: "/", label: "Today", title: "Today", icon: LayoutDashboard, group: "main" },
  { href: "/inbox", label: "Inbox", title: "Inbox", icon: Inbox, group: "main", badge: "unread" },
  { href: "/crm", label: "Brand pipeline", title: "Brand pipeline", icon: KanbanSquare, color: "var(--s1)", group: "Brands", badge: "overdue" },
  { href: "/leads", label: "Brand leads", title: "Brand leads", icon: Users, color: "var(--s1)", group: "Brands" },
  { href: "/people", label: "Decision makers", title: "Decision makers", icon: Contact, color: "var(--s1)", group: "Brands" },
  { href: "/lists", label: "Lists", title: "Lists", icon: ListChecks, color: "var(--s5)", group: "Brands" },
  { href: "/creators", label: "Creators", title: "Creators", icon: Sparkles, color: "var(--s2)", group: "Creators & campaigns" },
  { href: "/campaigns", label: "Campaigns", title: "Campaigns", icon: Megaphone, color: "var(--s2)", group: "Creators & campaigns" },
  { href: "/instagram", label: "Instagram", title: "Instagram", icon: Camera, color: "var(--s2)", group: "Creators & campaigns" },
  { href: "/calendar", label: "Content calendar", title: "Content calendar", icon: CalendarDays, color: "var(--s2)", group: "Creators & campaigns" },
  { href: "/payouts", label: "Creator payouts", title: "Creator payouts", icon: Wallet, color: "var(--s2)", group: "Creators & campaigns" },
  { href: "/outbox", label: "Approve & send", title: "Approve & send", icon: Send, color: "var(--s6)", group: "Outreach", badge: "drafts" },
  { href: "/sequences", label: "Follow-up sequences", title: "Follow-up sequences", icon: Repeat, color: "var(--s6)", group: "Outreach" },
  { href: "/linkedin", label: "LinkedIn queue", title: "LinkedIn queue", icon: Send, color: "var(--s6)", group: "Outreach", badge: "li" },
  { href: "/linkedin-data", label: "LinkedIn data", title: "LinkedIn profile data", icon: Contact, color: "var(--s6)", group: "Outreach" },
  { href: "/dnc", label: "Do-not-contact", title: "Do-not-contact", icon: Ban, color: "var(--bad)", group: "Outreach" },
  { href: "/insights", label: "Lead insights", title: "Lead insights", icon: BarChart3, color: "var(--s3)", group: "Data" },
  { href: "/socials", label: "LinkedIn & Socials", title: "LinkedIn & socials", icon: AtSign, color: "var(--s6)", group: "Data" },
  { href: "/geography", label: "Industries & Geography", title: "Industries & geography", icon: Globe2, color: "var(--s3)", group: "Data" },
  { href: "/pipeline", label: "Sources & Pipeline", title: "Sources & pipeline", icon: GitBranch, color: "var(--s5)", group: "Data" },
  { href: "/quality", label: "Data quality", title: "Data quality", icon: ShieldCheck, color: "var(--s1)", group: "Data" },
  { href: "/duplicates", label: "Duplicates", title: "Duplicates", icon: Copy, color: "var(--s4)", group: "Data" },
  { href: "/agents", label: "Agents", title: "Agents control center", icon: Bot, group: "Admin" },
  { href: "/team", label: "Team", title: "Team", icon: UserCog, group: "Admin" },
];
const GROUPS = ["main", "Brands", "Creators & campaigns", "Outreach", "Data", "Admin"];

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
    <Link href="/agents" className="promo-card relative flex items-center gap-3 overflow-hidden rounded-[16px] px-3.5 py-3 text-white" title="Open agents to run the pipeline">
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-1.5">
          <span className="text-[22px] font-light leading-none tracking-[-0.03em]">{total == null ? "--" : total.toLocaleString()}</span>
          <span className="num text-[9.5px] uppercase tracking-[0.12em] text-white/70">brand leads</span>
        </div>
        <div className="mt-1.5 flex items-center gap-1.5 text-[11.5px] text-white/85">
          <span className={`h-1.5 w-1.5 rounded-full ${running.length ? "pulse bg-[#86efac]" : "bg-white/60"}`} />
          {running.length ? `${running.length} agent${running.length > 1 ? "s" : ""} running` : "All agents idle"}
        </div>
      </div>
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-white text-[#1b1530]"><Play size={12} fill="currentColor" /></span>
    </Link>
  );
}

/** Small counters next to nav items (unread replies, drafts to approve, overdue deals). Polls /api/home. */
function useBadges() {
  const [b, setB] = useState<Record<string, number>>({});
  useEffect(() => {
    let dead = false;
    const load = () => fetch("/api/home").then((r) => (r.ok ? r.json() : null)).then((d) => {
      if (!d || dead) return;
      setB({ unread: d.messaging?.unread ?? 0, drafts: d.messaging?.drafts ?? 0, overdue: d.crm?.overdue?.length ?? 0,
             li: (d.linkedin?.follow_ups_due ?? 0) });
    }).catch(() => { /* backend down */ });
    load();
    const t = setInterval(load, 30000);
    return () => { dead = true; clearInterval(t); };
  }, []);
  return b;
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const badges = useBadges();
  return (
    <nav className="scroll-thin mt-5 flex flex-1 flex-col overflow-y-auto pr-1">
      {GROUPS.map((g) => (
        <div key={g} className={g === "main" ? "" : "mt-5"}>
          {g !== "main" && <div className="mono-label mb-1.5 px-3 !text-[10px]">{g}</div>}
          <div className="flex flex-col gap-0.5">
            {NAV.filter((n) => n.group === g).map((n) => {
              const on = isOn(n.href, pathname);
              const Icon = n.icon;
              const count = n.badge ? badges[n.badge] ?? 0 : 0;
              return (
                <Link key={n.href} href={n.href} onClick={onNavigate} aria-current={on ? "page" : undefined}
                  className={`relative flex h-9 items-center gap-2.5 rounded-[11px] px-3 text-[13px] transition-colors ${on ? "bg-surface-2 text-fg shadow-[inset_0_0_0_1px_var(--line)]" : "text-mute hover:bg-surface hover:text-fg"}`}>
                  {on && <span className="absolute left-0 top-1/2 h-4 w-[3px] -translate-y-1/2 rounded-full bg-[var(--accent)]" />}
                  {n.color ? <Chip color={n.color} size={20}><Icon size={11} strokeWidth={2.2} /></Chip> : <Icon size={16} strokeWidth={1.6} />}
                  <span className="truncate">{n.label}</span>
                  {count > 0 && <span className="num ml-auto rounded-full bg-[var(--accent)] px-1.5 py-[1px] text-[10px] text-[var(--on-accent)]">{count > 99 ? "99+" : count}</span>}
                </Link>
              );
            })}
          </div>
        </div>
      ))}
    </nav>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 rounded-[14px] px-2 py-1.5">
      <span className="flex h-9 w-9 items-center justify-center rounded-[11px] text-white"
        style={{ background: "linear-gradient(140deg, #e9a8f4 0%, #8b7cf6 50%, #5b3fd6 100%)", boxShadow: "0 6px 18px -6px rgba(139,124,246,.8), inset 0 1px 0 rgba(255,255,255,.35)" }}>
        <Sparkles size={16} />
      </span>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1 text-[14px] font-medium leading-tight">CollabAdda <ChevronsUpDown size={12} className="text-mute" /></div>
        <div className="text-[11.5px] text-mute">Influencer agency OS</div>
      </div>
    </div>
  );
}

function Sidebar() {
  const { theme, toggle } = useTheme();
  return (
    <aside className="sticky top-0 hidden h-screen w-[248px] shrink-0 flex-col px-3 py-4 md:flex">
      <Brand />
      <NavList />

      <div className="mt-4 space-y-2">
        <PipelineStatus />
        <UserMenu />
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

function TopBar({ onPalette, onMenu }: { onPalette: () => void; onMenu: () => void }) {
  const pathname = usePathname();
  const router = useRouter();
  const sp = useSearchParams();
  const [starred, setStarred] = useState(false);
  const detail = /^\/leads\/[^/]+$/.test(pathname);
  const campaignDetail = /^\/campaigns\/[^/]+$/.test(pathname);
  const cur = NAV.find((n) => isOn(n.href, pathname));
  const title = detail ? "Brand detail" : campaignDetail ? "Campaign" : cur?.title ?? "CollabAdda";
  const exportQs = pathname === "/leads" ? sp.toString() : "";
  const crumbColor = cur?.color ?? "var(--s1)";
  const CrumbIcon = cur?.icon ?? LayoutDashboard;
  const home = pathname === "/";
  return (
    <header className="flex flex-wrap items-center gap-4 px-4 pb-2 pt-5 md:px-7 md:pt-6">
      <div className="flex min-w-0 items-center gap-3.5">
        <button className="icon-btn md:!hidden" onClick={onMenu} aria-label="Open menu"><Menu size={15} /></button>
        <button className="icon-btn max-md:!hidden" onClick={() => (home ? undefined : router.back())} aria-label="Back" disabled={home}>
          {home ? <X size={15} /> : <ArrowLeft size={15} />}
        </button>
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 text-[12px] text-mute">
            <Chip color={crumbColor} size={16}><CrumbIcon size={9} strokeWidth={2.4} /></Chip>
            <span>{cur?.group === "main" || !cur ? "CollabAdda" : cur.group}</span>
            <ChevronRight size={12} />
            <span className="text-fg/80">{detail ? `Brand #${pathname.split("/").pop()}` : campaignDetail ? `Campaign #${pathname.split("/").pop()}` : cur?.label ?? "Page"}</span>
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
        <button onClick={onPalette} className="field flex w-[260px] items-center gap-2 text-left text-mute max-lg:w-auto max-lg:!px-2.5" aria-label="Search (Ctrl+K)">
          <Search size={14} />
          <span className="flex-1 truncate max-lg:hidden">Search anything…</span>
          <kbd className="kbd max-lg:hidden">Ctrl K</kbd>
        </button>
        {pathname === "/leads" && (
          <a className="icon-btn" href={`/api/export.csv${exportQs ? `?${exportQs}` : ""}`} download aria-label="Export CSV" title="Export CSV">
            <Download size={15} />
          </a>
        )}
        <Link href="/agents" className="btn btn-primary !h-[34px] max-sm:!hidden">
          <Plus size={14} /> Run agents
        </Link>
      </div>
    </header>
  );
}

function MobileNav({ open, onClose }: { open: boolean; onClose: () => void }) {
  const pathname = usePathname();
  useEffect(() => { onClose(); }, [pathname]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
      <div className="absolute inset-0 bg-black/55 backdrop-blur-[2px]" onClick={onClose} />
      <div className="absolute inset-y-0 left-0 flex w-[280px] flex-col border-r border-hair bg-frame px-3 py-4">
        <div className="flex items-center"><div className="flex-1"><Brand /></div>
          <button className="icon-btn sm" onClick={onClose} aria-label="Close menu"><X size={14} /></button></div>
        <NavList onNavigate={onClose} />
      </div>
    </div>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [palette, setPalette] = useState(false);
  const [menu, setMenu] = useState(false);
  const bare = pathname === "/login";
  if (bare) return <main className="min-h-screen">{children}</main>;
  return (
    <div className="flex min-h-screen">
      <Sidebar />
      <MobileNav open={menu} onClose={() => setMenu(false)} />
      <CommandPalette nav={NAV.map((n) => ({ href: n.href, label: n.label, group: n.group === "main" ? "Home" : n.group }))}
        open={palette} setOpen={setPalette} />
      <div className="min-w-0 flex-1 py-2 pr-2 md:pl-0 max-md:pl-2">
        <div className="min-h-[calc(100vh-16px)] rounded-[24px] border border-hair bg-frame/75 shadow-[inset_0_1px_0_var(--hl)]">
          <Suspense fallback={<div className="h-[84px]" />}>
            <TopBar onPalette={() => setPalette(true)} onMenu={() => setMenu(true)} />
          </Suspense>
          <ViewTransition key={pathname} enter="page-in" exit="page-out" default="none">
            <main className="mx-auto max-w-[1480px] px-4 pb-10 pt-4 md:px-7">{children}</main>
          </ViewTransition>
        </div>
      </div>
    </div>
  );
}
