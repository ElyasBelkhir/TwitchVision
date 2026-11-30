"use client";

import { useState } from "react";
import { Sparkles } from "lucide-react";
import { loginByEmail, UserProfile } from "@/lib/api";

interface AuthGateProps {
  onSuccess: (user: UserProfile) => void;
}

export function AuthGate({ onSuccess }: AuthGateProps) {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setLoading(true);
    setError("");
    try {
      const u = await loginByEmail(email.trim());
      onSuccess(u);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to sign in");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto mt-14 max-w-md rounded-2xl border border-zinc-800 bg-zinc-900/70 p-6 shadow-xl">
      <div className="mb-4 flex items-center gap-2 text-cyan-400">
        <Sparkles className="h-5 w-5" />
        <span className="text-xs font-semibold uppercase tracking-wider">Get Started Free</span>
      </div>
      <h2 className="text-xl font-bold text-white">Sign in to TwitchVision</h2>
      <p className="mt-1 text-sm text-zinc-400">
        Start with <span className="font-semibold text-cyan-300">10 free credits</span>. Paste any YouTube video, Twitch VOD, or live stream and find viral clips in minutes.
      </p>

      <form onSubmit={handleSubmit} className="mt-5 space-y-3">
        <input
          type="email"
          required
          placeholder="you@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-3.5 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-cyan-500 focus:outline-none"
        />
        {error && <p className="text-xs text-red-400">{error}</p>}
        <button
          type="submit"
          disabled={loading}
          className="w-full rounded-xl bg-cyan-600 py-2.5 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50"
        >
          {loading ? "Signing in..." : "Continue with Email"}
        </button>
      </form>
    </div>
  );
}
