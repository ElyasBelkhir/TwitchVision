"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Clapperboard, Coins, Film, Radio, Sparkles, LogOut } from "lucide-react";
import { UserProfile, setStoredToken } from "@/lib/api";

interface NavbarProps {
  user: UserProfile | null;
  onSignOut: () => void;
}

export function Navbar({ user, onSignOut }: NavbarProps) {
  const pathname = usePathname();

  const navItems = [
    { href: "/", label: "Studio", icon: Sparkles },
    { href: "/clips", label: "Clips", icon: Film },
    { href: "/watchlist", label: "Auto-Clip", icon: Radio },
    { href: "/billing", label: "Credits & Plans", icon: Coins },
  ];

  return (
    <header className="sticky top-0 z-40 border-b border-zinc-800 bg-zinc-950/90 backdrop-blur">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
        <Link href="/" className="flex items-center gap-2 font-bold tracking-tight text-white">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-600">
            <Clapperboard className="h-4 w-4 text-white" />
          </span>
          <span>TwitchVision</span>
          <span className="rounded bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-violet-300">
            Beta
          </span>
        </Link>

        <nav className="flex items-center gap-1 sm:gap-2">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  active
                    ? "bg-zinc-800 text-white"
                    : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-4 w-4" />
                <span className="hidden sm:inline">{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="flex items-center gap-3">
          {user ? (
            <>
              <Link
                href="/billing"
                className="flex items-center gap-1.5 rounded-full border border-violet-500/30 bg-violet-500/10 px-3 py-1 text-xs font-semibold text-violet-200"
              >
                <Coins className="h-3.5 w-3.5 text-violet-400" />
                <span>{user.credit_balance} credits</span>
              </Link>
              <button
                onClick={() => {
                  setStoredToken(null);
                  onSignOut();
                }}
                title="Sign out"
                className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </>
          ) : (
            <span className="text-xs text-zinc-400">10 Free Starter Credits</span>
          )}
        </div>
      </div>
    </header>
  );
}
