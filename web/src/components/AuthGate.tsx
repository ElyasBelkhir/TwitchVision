"use client";

import { useState } from "react";
import { requestSignInLink } from "@/lib/api";

interface AuthGateProps {
  title?: string;
  description?: string;
}

export function AuthGate({
  title = "Sign in",
  description = "Keep your clips on every device. Clips you already made here come with you.",
}: AuthGateProps) {
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setLoading(true);
    setError("");
    try {
      await requestSignInLink(email.trim());
      setSentTo(email.trim());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send the link");
    } finally {
      setLoading(false);
    }
  }

  if (sentTo) {
    return (
      <div className="mx-auto mt-10 max-w-md rounded-[18px] border border-border bg-surface p-6">
        <h2 className="font-display text-xl font-bold text-text">Check your email</h2>
        <p className="mt-1.5 break-words text-sm text-text-muted">
          We sent a sign-in link to {sentTo}. Open it in this browser to keep the clips you made
          here. It works once and expires in 15 minutes.
        </p>
        <button
          type="button"
          onClick={() => setSentTo("")}
          className="mt-4 h-11 text-sm font-medium text-accent hover:underline"
        >
          Use a different email
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto mt-10 max-w-md rounded-[18px] border border-border bg-surface p-6">
      <h2 className="font-display text-xl font-bold text-text">{title}</h2>
      <p className="mt-1.5 text-sm text-text-muted">{description}</p>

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
          {loading ? "Sending..." : "Email me a sign-in link"}
        </button>
      </form>
    </div>
  );
}
