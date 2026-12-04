"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  LayoutDashboard,
  CalendarDays,
  History,
  Bot,
  Settings,
  Menu,
  X,
  Circle,
  LineChart,
  ChevronDown,
  Compass,
  Trophy,
  Users,
  FlaskConical,
  Brain,
  Gauge,
  PiggyBank,
  Cpu,
} from "lucide-react";
import SearchBar from "@/components/SearchBar";

type NavItem = { href: string; label: string; icon: typeof LayoutDashboard; related: string[]; exact?: boolean };

// Existing URLs are kept; only grouping and labels change.
const NAV_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: "Fútbol",
    items: [
      { href: "/", label: "Hoy", icon: LayoutDashboard, related: ["/signals"] },
      { href: "/matches", label: "Partidos", icon: CalendarDays, related: ["/selecciones"] },
      { href: "/explorer", label: "Explorador estadístico", icon: Compass, related: [] },
      { href: "/competitions", label: "Competiciones", icon: Trophy, related: [] },
      { href: "/teams", label: "Equipos", icon: Users, related: [] },
      { href: "/history", label: "Histórico", icon: History, related: ["/prediction-history"] },
    ],
  },
  {
    title: "Inteligencia artificial",
    items: [
      { href: "/opportunity-performance/strategies", label: "Laboratorio de estrategias", icon: FlaskConical, related: [] },
      { href: "/capital-lab", label: "Laboratorio de capital", icon: PiggyBank, related: [] },
      { href: "/bot-center", label: "Centro de Bots", icon: Cpu, related: [] },
    ],
  },
];

const MORE_ITEMS: NavItem[] = [
  { href: "/technical", label: "Administración técnica", icon: Gauge,
    related: ["/model", "/opportunity-performance/learning", "/top-signals"] },
  { href: "/ai-analyst", label: "Analista IA", icon: Bot, related: [] },
  { href: "/settings", label: "Configuración", icon: Settings, related: [] },
];

function isActive(pathname: string, href: string): boolean {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function ConnectionStatus({online}: {online: boolean | null}) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-surface-border bg-surface-alt/60 px-3 py-2.5 text-xs">
      <Circle
        className={
          "h-2 w-2 shrink-0 " +
          (online === null
            ? "fill-slate-500 text-slate-500"
            : online
              ? "fill-edge-positive text-edge-positive"
              : "fill-red-500 text-red-500")
        }
      />
      <span className="text-slate-400">
        {online === null ? "Comprobando conexión…" : online ? "Backend conectado" : "Sin conexión con el backend"}
      </span>
    </div>
  );
}

function SidebarContent({ online, onNavigate }: { online: boolean | null; onNavigate?: () => void }) {
  const pathname = usePathname();

  function navLink(item: NavItem) {
    const active = item.exact ? pathname === item.href : [item.href, ...item.related].some((href) => isActive(pathname, href));
    const Icon = item.icon;
    return (
      <Link
        key={item.href}
        href={item.href}
        onClick={onNavigate}
        aria-current={active ? "page" : undefined}
        className={
          "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors " +
          (active
            ? "bg-accent/15 text-slate-100 shadow-[inset_2px_0_0_0_theme(colors.accent.DEFAULT)]"
            : "text-slate-400 hover:bg-surface-alt/60 hover:text-slate-200")
        }
      >
        <Icon className={"h-4 w-4 shrink-0 " + (active ? "text-accent" : "text-slate-500")} />
        {item.label}
      </Link>
    );
  }

  return (
    <div className="flex h-full flex-col gap-6 overflow-y-auto px-4 py-6">
      <Link href="/" onClick={onNavigate} className="flex items-center gap-2.5 px-1">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent/15 text-accent">
          <LineChart className="h-5 w-5" />
        </span>
        <span className="text-sm font-bold leading-tight tracking-tight text-slate-100">
          ELPELOTAZO
          <br />
          <span className="text-[11px] font-medium tracking-wide text-slate-400">Football intelligence</span>
        </span>
      </Link>

      <div className="px-1">
        <SearchBar />
      </div>

      <nav aria-label="Navegación principal" className="flex flex-col gap-1">
        {NAV_GROUPS.map(group => (
          <div key={group.title} className="mb-2 flex flex-col gap-0.5">
            <p className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{group.title}</p>
            {group.items.map(navLink)}
          </div>
        ))}
        <details className="mt-2 border-t border-surface-border pt-2" open={MORE_ITEMS.some((item) => isActive(pathname, item.href)) || undefined}>
          <summary className="flex cursor-pointer list-none items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium text-slate-400 hover:text-slate-200">
            <ChevronDown className="h-4 w-4" />
            Más
          </summary>
          <div className="mt-1 pl-3">{MORE_ITEMS.map(navLink)}</div>
        </details>
      </nav>

      <div className="mt-auto">
        <ConnectionStatus online={online} />
      </div>
    </div>
  );
}

const MOBILE_ITEMS = [
  {...NAV_GROUPS[0].items[0], label: "Hoy"},
  {...NAV_GROUPS[1].items[0], label: "Estrategias"},
  {...NAV_GROUPS[1].items[1], label: "Capital Lab"},
  {...NAV_GROUPS[1].items[2], label: "Bots"},
];

export default function Sidebar() {
  const drawer = useRef<HTMLDialogElement>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [online, setOnline] = useState<boolean | null>(null);
  const pathname = usePathname();
  const router = useRouter();
  const previous = useRef<boolean | null>(null);
  const close = () => drawer.current?.close();

  useEffect(() => { drawer.current?.close(); }, [pathname]);

  useEffect(() => {
    let active = true;
    let pending: AbortController | undefined;
    function report(connected: boolean) {
      if (!active) return;
      if (previous.current === false && connected) router.refresh();
      previous.current = connected;
      setOnline(connected);
    }
    function check() {
      if (!navigator.onLine) { pending?.abort(); report(false); return; }
      if (pending) return;
      const controller = new AbortController();
      pending = controller;
      fetch("/api/connection", {cache: "no-store", signal: controller.signal, redirect: "error"})
        .then(async response => report(response.ok && (await response.json()).connected === true))
        .catch(() => { if (!controller.signal.aborted) report(false); })
        .finally(() => { pending = undefined; });
    }
    check();
    const interval = window.setInterval(() => { if (!document.hidden) check(); }, 30_000);
    window.addEventListener("online", check);
    window.addEventListener("offline", check);
    document.addEventListener("visibilitychange", check);
    const desktop = window.matchMedia("(min-width: 1024px)");
    const closeOnDesktop = () => { if (desktop.matches) drawer.current?.close(); };
    desktop.addEventListener("change", closeOnDesktop);
    return () => {
      active = false;
      pending?.abort();
      window.clearInterval(interval);
      window.removeEventListener("online", check);
      window.removeEventListener("offline", check);
      document.removeEventListener("visibilitychange", check);
      desktop.removeEventListener("change", closeOnDesktop);
    };
  }, [router]);

  function open() {
    if (!drawer.current?.open) {
      drawer.current?.showModal();
      setMobileOpen(true);
    }
  }

  return (
    <>
      <header className="mobile-header">
        <Link href="/" prefetch={false} className="flex items-center gap-2 text-sm font-bold text-slate-100">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent/15 text-accent">
            <LineChart className="h-4 w-4" aria-hidden/>
          </span>
          ElPelotazo
        </Link>
        <button type="button" onClick={open} aria-label="Abrir menú" aria-controls="mobile-menu" aria-expanded={mobileOpen}>
          <Menu className="h-5 w-5" aria-hidden/>
        </button>
      </header>

      <aside className="hidden w-64 shrink-0 border-r border-surface-border bg-surface-raised lg:fixed lg:inset-y-0 lg:left-0 lg:block">
        <SidebarContent online={online} />
      </aside>

      {online === false && <p className="connection-warning" role="status">
        Sin conexión con ElPelotazo. Los datos visibles pueden estar desactualizados.
      </p>}

      <dialog ref={drawer} id="mobile-menu" className="mobile-drawer" aria-label="Menú de ElPelotazo"
        onClose={() => setMobileOpen(false)} onClick={event => { if (event.target === event.currentTarget) close(); }}>
        {mobileOpen && <div className="mobile-drawer-panel">
          <div className="flex justify-end px-3 pt-2">
            <button type="button" onClick={close} aria-label="Cerrar menú"><X className="h-5 w-5" aria-hidden/></button>
          </div>
          <SidebarContent online={online} onNavigate={close}/>
        </div>}
      </dialog>

      <nav className="mobile-navigation" aria-label="Navegación móvil">
        {MOBILE_ITEMS.map(({href, label, icon: Icon, related}) => (
          <Link key={href} href={href} prefetch={false}
            aria-current={[href, ...related].some(path => isActive(pathname, path)) ? "page" : undefined}>
            <Icon aria-hidden/><span>{label}</span>
          </Link>
        ))}
        <button type="button" onClick={open} aria-controls="mobile-menu" aria-expanded={mobileOpen} className={
          MOBILE_ITEMS.some(item => [item.href, ...item.related].some(path => isActive(pathname, path))) ? "" : "active"
        }>
          <Menu aria-hidden/><span>Más</span>
        </button>
      </nav>
    </>
  );
}
