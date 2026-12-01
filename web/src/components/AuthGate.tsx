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
    <div className="mx-auto mt-10 max-w-md rounded-[18px] border border-border bg-surface p-6">
      <div className="mb-3 flex items-center gap-2 font-mono text-xs uppercase tracking-[0.08em] text-accent">
        <Sparkles className="h-4 w-4" />
        <span>Get Started Free</span>
      </div>
      <h2 className="font-display text-xl font-bold text-text">Sign in to TwitchVision</h2>
      <p className="mt-1.5 text-sm text-text-muted">
        Start with <span className="font-semibold text-accent-hover">10 free credits</span>. Paste any YouTube video, Twitch VOD, or live stream and find viral clips in minutes.
      </p>

      <form onSubmit={handleSubmit} className="mt-5 space-y-3">
        <input
          type="email"
          required
          placeholder="you@example.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="h-11 w-full rounded-[12px] border border-border-strong bg-surface-sunken px-3.5 text-sm text-text placeholder-text-muted focus:border-accent focus:outline-none"
        />
        {error && <p className="text-xs text-red-400">{error}</p>}
        <button
          type="submit"
          disabled={loading}
          className="h-11 w-full rounded-[12px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover disabled:opacity-50"
        >
          {loading ? "Signing in..." : "Continue with Email"}
        </button>
      </form>
    </div>
  );
}
