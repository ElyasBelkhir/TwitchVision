"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BarChart2,
  Coins,
  Film,
  LogOut,
  PlusSquare,
  Radio,
} from "lucide-react";
import { UserProfile, setStoredToken } from "@/lib/api";

interface NavbarProps {
  user: UserProfile | null;
  onSignOut: () => void;
}

export function Navbar({ user, onSignOut }: NavbarProps) {
  const pathname = usePathname();

  const navItems = [
    { href: "/app", label: "New clip job", shortLabel: "New job", icon: PlusSquare },
    { href: "/timeline", label: "Jobs & activity", shortLabel: "Jobs", icon: Activity },
    { href: "/clips", label: "Clips & exports", shortLabel: "Clips", icon: Film },
    { href: "/watchlist", label: "Connected channels", shortLabel: "Channels", icon: Radio },
    { href: "/billing", label: "Credits & plans", shortLabel: "Credits", icon: Coins },
  ];

  const creditPct = user ? Math.min(100, Math.max(8, (user.credit_balance / 50) * 100)) : 20;

  return (
    <>
      {/* Mobile Top Bar */}
      <header className="sticky top-0 z-40 flex items-center justify-between border-b border-border bg-bg-raised px-4 py-3 lg:hidden">
        <Link href="/" className="flex items-center gap-2 font-display text-sm font-bold text-text">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent text-bg">
            <BarChart2 className="h-4 w-4" />
          </span>
          <span>TwitchVision</span>
        </Link>
        {user ? (
          <Link
            href="/billing"
            className="rounded-full border border-border-strong bg-surface px-3 py-1 font-mono text-xs text-accent-hover"
          >
            {user.credit_balance} credits
          </Link>
        ) : (
          <Link
            href="/app"
            className="rounded-[10px] bg-accent px-3 py-1.5 text-xs font-semibold text-bg"
          >
            Sign in
          </Link>
        )}
      </header>

      {/* Mobile Bottom Tab Bar with all 5 destinations */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-50 grid grid-cols-5 border-t border-border bg-bg-raised pb-safe lg:hidden"
      >
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex min-h-[54px] flex-col items-center justify-center gap-1 px-1 py-2 text-[11px] font-medium transition ${
                active ? "text-accent" : "text-text-muted hover:text-text"
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{item.shortLabel}</span>
            </Link>
          );
        })}
      </nav>

      {/* Desktop Left Sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-40 lg:flex lg:w-[228px] lg:flex-col lg:justify-between lg:border-r lg:border-border lg:bg-bg-raised lg:p-4">
        <div>
          <Link href="/" className="mb-6 flex items-center gap-2.5 px-2 py-1">
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-bg">
              <BarChart2 className="h-4 w-4 stroke-[2.5]" />
            </span>
            <span className="font-display text-base font-bold tracking-tight text-text">
              TwitchVision
            </span>
          </Link>

          <nav className="space-y-1">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex h-11 items-center gap-2.5 rounded-[12px] px-3 text-sm font-medium transition ${
                    active
                      ? "bg-accent font-semibold text-bg"
                      : "text-text-secondary hover:bg-surface hover:text-text"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <span>{item.label}</span>
                </Link>
              );
            })}
          </nav>
        </div>

        {/* Bottom Credits / Account Card */}
        <div className="rounded-[14px] border border-border bg-surface-sunken p-3.5">
          {user ? (
            <>
              <div className="flex items-center justify-between text-xs text-text-muted">
                <span>Credits available</span>
                <button
                  type="button"
                  onClick={() => {
                    setStoredToken(null);
                    onSignOut();
                  }}
                  title="Sign out"
                  className="rounded p-1 text-text-muted hover:bg-surface hover:text-text"
                >
                  <LogOut className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-track">
                <div
                  className="h-full rounded-full bg-accent"
                  style={{ width: `${creditPct}%` }}
                />
              </div>
              <div className="mt-2 flex items-center justify-between font-mono text-xs">
                <span className="text-text">{user.credit_balance} credits</span>
                <Link href="/billing" className="text-accent hover:underline">
                  Top up
                </Link>
              </div>
            </>
          ) : (
            <div className="space-y-1 text-xs text-text-muted">
              <div className="font-medium text-text-secondary">Starter plan</div>
              <div className="font-mono">10 free credits on sign-in</div>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
