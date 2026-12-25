"use client";

import { useEffect, useState } from "react";
import { Check, Coins } from "lucide-react";
import {
  fetchLedger,
  hasAccount,
  LedgerEntry,
  loadSession,
  startCheckout,
  UserProfile,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";

const PLANS = [
  {
    key: "creator_monthly",
    name: "Creator",
    price: "$15/mo",
    credits: "150 credits / mo",
    features: ["Up to 6h videos & VODs", "1080p watermark-free", "Facecam split-screen", "14-day storage"],
  },
  {
    key: "pro_monthly",
    name: "Pro Clipper",
    price: "$39/mo",
    credits: "500 credits / mo",
    features: ["Up to 12h videos & VODs", "Best Quality AI Clipping", "Priority queue", "30-day storage"],
  },
];

const TOPUPS = [
  { key: "topup_80", label: "80 Credits Pack", price: "$9" },
  { key: "topup_250", label: "250 Credits Pack", price: "$25" },
];

export default function BillingPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [entries, setEntries] = useState<LedgerEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [askSignIn, setAskSignIn] = useState(false);

  useEffect(() => {
    loadSession()
      .then(async (u) => {
        setUser(u);
        if (hasAccount(u)) setEntries((await fetchLedger()).entries);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load your plan"))
      .finally(() => setLoading(false));
  }, []);

  async function handleBuy(productKey: string) {
    setError("");
    if (!hasAccount(user)) {
      setAskSignIn(true);
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    try {
      const { checkout_url } = await startCheckout(productKey);
      window.location.href = checkout_url;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Checkout unavailable");
    }
  }

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-5xl px-4 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-bold text-white">Plans</h1>
          <p className="mt-1 text-sm text-zinc-400">
            Monthly plans include feature unlocks + recurring credits. Add non-expiring top-up packs anytime.
          </p>
        </div>

        {askSignIn && !hasAccount(user) && (
          <AuthGate
            title="Sign in to buy a plan"
            onSuccess={(u) => {
              setUser(u);
              setAskSignIn(false);
              fetchLedger().then((l) => setEntries(l.entries)).catch(() => {});
            }}
          />
        )}

        {loading ? null : (
          <>
            {error && (
              <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
                {error}
              </div>
            )}

            <div className="grid gap-5 md:grid-cols-2">
              {PLANS.map((plan) => (
                <div
                  key={plan.key}
                  className="flex flex-col justify-between rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6"
                >
                  <div>
                    <div className="flex items-baseline justify-between">
                      <h2 className="text-xl font-bold text-white">{plan.name}</h2>
                      <span className="text-2xl font-extrabold text-cyan-400">{plan.price}</span>
                    </div>
                    <p className="mt-1 text-sm font-medium text-zinc-300">{plan.credits}</p>
                    <ul className="mt-4 space-y-2 text-sm text-zinc-400">
                      {plan.features.map((f) => (
                        <li key={f} className="flex items-center gap-2">
                          <Check className="h-4 w-4 text-emerald-400" />
                          <span>{f}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                  <button
                    onClick={() => handleBuy(plan.key)}
                    className="mt-6 w-full rounded-xl bg-cyan-600 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500"
                  >
                    Subscribe to {plan.name}
                  </button>
                </div>
              ))}
            </div>

            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6">
              <h3 className="flex items-center gap-2 text-base font-bold text-white">
                <Coins className="h-4 w-4 text-cyan-400" />
                <span>Pay-As-You-Go Credit Top-Ups</span>
              </h3>
              <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {TOPUPS.map((t) => (
                  <button
                    key={t.key}
                    onClick={() => handleBuy(t.key)}
                    className="flex items-center justify-between rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-3 text-sm font-semibold text-white hover:border-cyan-500"
                  >
                    <span>{t.label}</span>
                    <span className="text-cyan-300">{t.price}</span>
                  </button>
                ))}
              </div>
            </div>

            {hasAccount(user) && (
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6">
              <h3 className="text-base font-bold text-white">Credit history</h3>
              <div className="mt-4 space-y-2">
                {entries.map((e) => (
                  <div
                    key={e.id}
                    className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-950/60 px-4 py-2.5 text-sm"
                  >
                    <div>
                      <div className="font-medium text-white">{e.description || e.entry_type}</div>
                      <div className="text-xs text-zinc-500">
                        {new Date(e.created_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="text-right">
                      <span
                        className={`font-mono font-semibold ${
                          e.delta >= 0 ? "text-emerald-400" : "text-amber-300"
                        }`}
                      >
                        {e.delta >= 0 ? `+${e.delta}` : e.delta}
                      </span>
                      <div className="text-xs text-zinc-500">Bal: {e.balance_after}</div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
