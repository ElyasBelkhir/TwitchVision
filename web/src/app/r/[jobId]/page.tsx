"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { Loader2 } from "lucide-react";
import {
  claimGuestJob,
  fetchGuestJobResult,
  GuestJobResultResponse,
  hasAccount,
  loadSession,
} from "@/lib/api";
import { GuestResultView } from "@/components/GuestResultView";

export default function GuestResultPage() {
  const params = useParams<{ jobId: string }>();
  const jobId = params?.jobId;
  const [data, setData] = useState<GuestJobResultResponse | null>(null);
  const [error, setError] = useState("");
  const [guestToken, setGuestToken] = useState<string | null>(null);

  function loadResult(tok: string | null) {
    if (!jobId) return;
    fetchGuestJobResult(jobId, tok)
      .then(setData)
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Could not load job result")
      );
  }

  useEffect(() => {
    if (!jobId) return;
    const tok =
      typeof window !== "undefined" ? localStorage.getItem(`tv_guest_token:${jobId}`) : null;
    setGuestToken(tok);
    // Someone who has signed in since making these clips takes ownership of them
    loadSession()
      .then((user) => (tok && hasAccount(user) ? claimGuestJob(jobId, tok) : null))
      .catch(() => {})
      .finally(() => loadResult(tok));
  }, [jobId]);

  // Poll every 2.5s while queued or running
  useEffect(() => {
    if (!data || data.status === "completed" || data.status === "failed") return;
    const timer = window.setInterval(() => {
      loadResult(guestToken);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [data?.status, guestToken, jobId]);

  if (error) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-bg px-6 text-center text-text">
        <p className="text-sm text-red-400">{error}</p>
        <Link
          href="/"
          className="mt-4 inline-flex h-10 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg"
        >
          Back to Home
        </Link>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-bg text-text">
        <Loader2 className="h-6 w-6 animate-spin text-accent" />
      </div>
    );
  }

  return (
    <GuestResultView data={data} />
  );
}
