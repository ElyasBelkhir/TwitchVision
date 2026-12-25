"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart2,
  Film,
  PlusSquare,
} from "lucide-react";

export function Navbar() {
  const pathname = usePathname();

  const navItems = [
    { href: "/app", label: "Create", icon: PlusSquare },
    { href: "/clips", label: "My clips", icon: Film },
  ];

  return (
    <>
      {/* Mobile Top Bar */}
      <header className="sticky top-0 z-40 flex items-center justify-between border-b border-border bg-bg-raised px-4 py-3 lg:hidden">
        <Link href="/app" className="flex items-center gap-2 font-display text-sm font-bold text-text">
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent text-bg">
            <BarChart2 className="h-4 w-4" />
          </span>
          <span>TwitchVision</span>
        </Link>
      </header>

      {/* Mobile Bottom Tab Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed inset-x-0 bottom-0 z-50 grid grid-cols-2 border-t border-border bg-bg-raised pb-safe lg:hidden"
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
              <span className="truncate">{item.label}</span>
            </Link>
          );
        })}
      </nav>

      {/* Desktop Left Sidebar */}
      <aside className="hidden lg:fixed lg:inset-y-0 lg:left-0 lg:z-40 lg:flex lg:w-[228px] lg:flex-col lg:justify-between lg:border-r lg:border-border lg:bg-bg-raised lg:p-4">
        <div>
          <Link href="/app" className="mb-6 flex items-center gap-2.5 px-2 py-1">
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

        <p className="rounded-[14px] border border-border bg-surface-sunken p-3.5 text-xs text-text-muted">
          Your clips are saved in this browser.
        </p>
      </aside>
    </>
  );
}
