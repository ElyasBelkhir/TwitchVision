"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ArrowRight, BarChart2, Lock, Play } from "lucide-react";
import {
  claimGuestJob,
  GuestJobResultResponse,
  loginByEmail,
} from "@/lib/api";

interface GuestResultViewProps {
  data: GuestJobResultResponse;
  isSample?: boolean;
  guestToken?: string | null;
  onClaimed?: () => void;
}

function fmtHMS(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export function GuestResultView({
  data,
  isSample = false,
  guestToken,
  onClaimed,
}: GuestResultViewProps) {
  const [email, setEmail] = useState("");
  const [signingIn, setSigningIn] = useState(false);
  const [authError, setAuthError] = useState("");
  const [playingId, setPlayingId] = useState<string | null>(null);

  const safeDur = Math.max(data.duration_seconds || 1, 1);
  const bars = useMemo(() => {
    const count = 64;
    const step = safeDur / count;
    const moments = data.hype_moments || [];
    const clips = data.clips || [];
    return Array.from({ length: count }, (_, i) => {
      const t = (i + 0.5) * step;
      let isSpike = false;
      let h = 16 + ((i * 7) % 18);

      for (const m of moments) {
        if (t >= m.start_time - step * 1.5 && t <= m.end_time + step * 1.5) {
          isSpike = true;
          h = Math.max(h, Math.min(100, Math.round((m.composite_score || 0.75) * 100)));
        }
      }
      if (!moments.length) {
        for (const c of clips) {
          if (t >= c.start_time - step * 1.5 && t <= c.end_time + step * 1.5) {
            isSpike = true;
            h = Math.max(h, Math.min(100, Math.round((c.overall_score || 8) * 10)));
          }
        }
      }
      return { h, isSpike };
    });
  }, [data.hype_moments, data.clips, safeDur]);

  const totalCount = data.clips.length || data.hype_moments.length;

  async function handleEmailSignIn(e: React.FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setSigningIn(true);
    setAuthError("");
    try {
      await loginByEmail(email.trim());
      await claimGuestJob(data.id, guestToken);
      onClaimed?.();
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setSigningIn(false);
    }
  }

  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Top Bar */}
      <header className="border-b border-border bg-bg-raised px-5 py-3.5 sm:px-8">
        <div className="mx-auto flex max-w-[1200px] items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-bg">
              <BarChart2 className="h-4 w-4 stroke-[2.5]" />
            </span>
            <span className="font-display text-base font-bold tracking-tight text-text">
              TwitchVision
            </span>
          </Link>

          <div className="flex items-center gap-3">
            {isSample ? (
              <Link
                href="/app"
                className="inline-flex h-10 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg transition hover:bg-accent-hover"
              >
                Make my clips
              </Link>
            ) : !data.is_owner ? (
              <>
                <span className="hidden text-xs text-text-muted sm:inline">
                  Previewing as guest
                </span>
                <a
                  href="#export-gate"
                  className="inline-flex h-10 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg transition hover:bg-accent-hover"
                >
                  Sign in to export
                </a>
              </>
            ) : (
              <Link
                href="/clips"
                className="inline-flex h-10 items-center gap-1.5 rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg transition hover:bg-accent-hover"
              >
                <span>Open in Review &amp; Export</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1200px] px-5 py-8 sm:px-8">
        <div className="grid gap-8 lg:grid-cols-[1fr_340px]">
          {/* Left Column: Summary, Timeline, and 9:16 Clip Cards */}
          <div className="space-y-6">
            <div>
              <div className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-accent">
                {data.status === "completed" ? "ANALYSIS COMPLETE" : `RUNNING · ${data.stage}`}
              </div>
              <h1 className="mt-2 font-display text-[clamp(24px,3.2vw,36px)] font-bold leading-tight tracking-tight text-text">
                {data.status === "completed"
                  ? `We found ${totalCount} hype moments in ${data.vod_title}`
                  : `Scanning ${data.vod_title}...`}
              </h1>
              <p className="mt-1.5 font-mono text-xs text-text-muted">
                {data.channel} · {fmtHMS(safeDur)} · chat + audio
              </p>
            </div>

            {data.status !== "completed" ? (
              <div className="rounded-[18px] border border-border bg-surface p-6">
                <div className="flex items-center justify-between text-sm">
                  <span className="font-medium capitalize text-text">
                    {data.status}: {data.stage}
                  </span>
                  <span className="font-mono text-xs text-accent">{data.progress_percent}%</span>
                </div>
                <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-track">
                  <div
                    className="h-full rounded-full bg-accent transition-all duration-500"
                    style={{ width: `${Math.max(5, data.progress_percent)}%` }}
                  />
                </div>
                {data.error_message && (
                  <p className="mt-3 text-xs text-red-400">{data.error_message}</p>
                )}
              </div>
            ) : (
              <>
                {/* Hype Timeline Bar Strip */}
                <div className="rounded-[16px] border border-border bg-surface p-4 sm:p-5">
                  <div className="flex h-24 items-end gap-[2px] border-b border-border pb-2.5">
                    {bars.map((b, i) => (
                      <div
                        key={i}
                        className={`flex-1 rounded-t-[2px] ${
                          b.isSpike ? "bg-accent" : "bg-bar-idle"
                        }`}
                        style={{ height: `${b.h}%` }}
                      />
                    ))}
                  </div>
                  <div className="mt-2 flex justify-between font-mono text-[11px] text-text-muted">
                    <span>0:00:00</span>
                    <span>{fmtHMS(safeDur / 2)}</span>
                    <span>{fmtHMS(safeDur)}</span>
                  </div>
                </div>

                {/* 3-Column 9:16 Clip Grid */}
                <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
                  {data.clips.map((clip) => {
                    const rankLabel = String(clip.rank).padStart(2, "0");
                    const score100 = Math.min(
                      100,
                      Math.max(1, Math.round(clip.overall_score <= 10 ? clip.overall_score * 10 : clip.overall_score))
                    );
                    const isPlaying = playingId === clip.id && clip.video_url;

                    return (
                      <div key={clip.id} className="space-y-2">
                        <div className="relative aspect-[9/16] overflow-hidden rounded-[16px] border border-border bg-surface">
                          {/* Rank Badge */}
                          <span
                            className={`absolute left-3 top-3 z-20 rounded-[6px] px-2 py-0.5 font-display text-[11px] font-bold ${
                              clip.locked
                                ? "bg-surface-selected text-text-muted"
                                : "bg-accent text-bg"
                            }`}
                          >
                            {rankLabel}
                          </span>

                          {clip.locked ? (
                            <div
                              className="absolute inset-0 z-10 flex flex-col items-center justify-center p-4 text-center"
                              style={{ backgroundColor: "rgba(11, 13, 16, 0.78)" }}
                            >
                              <Lock className="h-5 w-5 text-text-muted" />
                              <span className="mt-2 text-xs font-medium text-text-secondary">
                                Sign in to see all {totalCount}
                              </span>
                            </div>
                          ) : isPlaying ? (
                            <video
                              src={clip.video_url || undefined}
                              controls
                              autoPlay
                              playsInline
                              className="h-full w-full object-cover"
                            />
                          ) : (
                            <button
                              type="button"
                              disabled={!clip.video_url}
                              onClick={() => clip.video_url && setPlayingId(clip.id)}
                              className="group relative flex h-full w-full items-center justify-center bg-surface-sunken"
                            >
                              {clip.thumbnail_url && (
                                <img
                                  src={clip.thumbnail_url}
                                  alt={clip.hook_caption || `Clip ${rankLabel}`}
                                  className="absolute inset-0 h-full w-full object-cover opacity-80 transition group-hover:opacity-100"
                                />
                              )}
                              {clip.video_url ? (
                                <span className="relative z-10 flex h-12 w-12 items-center justify-center rounded-full bg-surface-selected/90 text-text transition group-hover:bg-accent group-hover:text-bg">
                                  <Play className="ml-0.5 h-4 w-4 fill-current" />
                                </span>
                              ) : (
                                <span className="relative z-10 px-4 text-center text-sm font-semibold text-text-secondary">
                                  {clip.hook_caption}
                                </span>
                              )}
                            </button>
                          )}
                        </div>

                        <div className="space-y-0.5 px-0.5">
                          <div className="truncate text-xs font-medium text-text">
                            {clip.reason || clip.hook_caption || "Chat & audio spike"}
                          </div>
                          <div className="font-mono text-[11px] text-text-muted">
                            {fmtHMS(clip.start_time)} · score {score100}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>

          {/* Right Column: Export / Sign-In Gate */}
          <aside id="export-gate" className="lg:sticky lg:top-6 lg:self-start">
            {isSample ? (
              <div className="space-y-4 rounded-[18px] border border-border bg-surface p-6">
                <h2 className="font-display text-lg font-bold text-text">Try it on your stream</h2>
                <p className="text-sm text-text-muted">
                  This is an example of a finished result. Paste your own link to get clips you can
                  watch and download. No account needed.
                </p>
                <Link
                  href="/app"
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-[12px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover"
                >
                  <span>Make my clips</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            ) : data.is_owner ? (
              <div className="rounded-[18px] border border-border bg-surface p-6 space-y-4">
                <h2 className="font-display text-lg font-bold text-text">
                  All {totalCount} clips unlocked
                </h2>
                <p className="text-sm text-text-muted">
                  This analysis is attached to your account. Trim, switch layouts, edit hook titles, or export to Shorts, TikTok, and Discord.
                </p>
                <Link
                  href="/clips"
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-[12px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover"
                >
                  <span>Open in Review &amp; Export</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
            ) : (
              <div className="rounded-[18px] border border-border bg-surface p-6">
                <h2 className="font-display text-lg font-bold text-text">
                  Export these clips free
                </h2>
                <p className="mt-2 text-xs leading-relaxed text-text-muted">
                  Sign in to unlock all {totalCount} clips, captions and vertical exports. You get 10 free credits, no card needed.
                </p>

                <form onSubmit={handleEmailSignIn} className="mt-5 space-y-3">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-text-secondary">
                      Email
                    </label>
                    <input
                      type="email"
                      required
                      placeholder="you@example.com"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3.5 text-sm text-text placeholder-text-muted focus:border-accent focus:outline-none"
                    />
                  </div>
                  {authError && <p className="text-xs text-red-400">{authError}</p>}
                  <button
                    type="submit"
                    disabled={signingIn}
                    className="h-11 w-full rounded-[10px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover disabled:opacity-50"
                  >
                    {signingIn ? "Signing in..." : "Continue with email"}
                  </button>
                </form>

                <p className="mt-4 text-[11px] leading-relaxed text-text-muted">
                  Your analysis is saved for 24 hours and attached to your account when you sign in.
                </p>
              </div>
            )}
          </aside>
        </div>
      </main>
    </div>
  );
}
