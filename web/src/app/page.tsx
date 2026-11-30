"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Coins,
  Loader2,
  Search,
  Sparkles,
  Wand2,
  Zap,
} from "lucide-react";
import {
  AIMode,
  createJob,
  fetchJob,
  fetchMe,
  getStoredToken,
  JobResponse,
  previewVod,
  PromptPreset,
  ScanMode,
  UserProfile,
  VodPreviewResponse,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";
import { HypeTimeline } from "@/components/HypeTimeline";

const PRESETS: { id: PromptPreset; label: string; desc: string }[] = [
  { id: "funniest", label: "Funniest Moments", desc: "Comedic timing, fails & laughs" },
  { id: "hype_plays", label: "Hype & Clutches", desc: "Insane skill & peak reactions" },
  { id: "rage_fails", label: "Rage & Salt", desc: "Desk slams & instant karma" },
  { id: "stories_takes", label: "Stories & Hot Takes", desc: "Memorable quotes & rants" },
];

export default function StudioPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [vodUrl, setVodUrl] = useState("");
  const [preset, setPreset] = useState<PromptPreset>("funniest");
  const [customPrompt, setCustomPrompt] = useState("");
  const [aiMode, setAiMode] = useState<AIMode>("standard");
  const [scanMode, setScanMode] = useState<ScanMode>("preset_hype");
  const [maxClips, setMaxClips] = useState(3);
  const [enableCaptions, setEnableCaptions] = useState(true);
  const [lookbackMinutes, setLookbackMinutes] = useState<number | null>(null);

  const [preview, setPreview] = useState<VodPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [job, setJob] = useState<JobResponse | null>(null);
  const [jobLoading, setJobLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setAuthChecked(true);
      return;
    }
    fetchMe()
      .then((u) => setUser(u))
      .catch(() => setUser(null))
      .finally(() => setAuthChecked(true));
  }, []);

  // Poll active job status until terminal state
  useEffect(() => {
    if (!job || job.status === "completed" || job.status === "failed") return;
    const timer = setInterval(async () => {
      try {
        const updated = await fetchJob(job.id);
        setJob(updated);
        if (updated.status === "completed" || updated.status === "failed") {
          fetchMe().then(setUser).catch(() => {});
        }
      } catch {
        // ignore transient poll error
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [job]);

  async function handlePreview(e: React.FormEvent) {
    e.preventDefault();
    if (!vodUrl.trim()) return;
    setPreviewLoading(true);
    setError("");
    setJob(null);
    try {
      const effectiveScan: ScanMode = customPrompt.trim() ? "deep_freeform" : scanMode;
      const data = await previewVod({
        vod_url: vodUrl.trim(),
        scan_mode: effectiveScan,
        ai_mode: aiMode,
        max_clips: maxClips,
        lookback_minutes: lookbackMinutes,
      });
      setPreview(data);
      if (data.is_live && !lookbackMinutes) {
        setLookbackMinutes(30);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to preview VOD");
    } finally {
      setPreviewLoading(false);
    }
  }

  async function handleGenerate() {
    if (!vodUrl.trim()) return;
    setJobLoading(true);
    setError("");
    try {
      const effectiveScan: ScanMode = customPrompt.trim() ? "deep_freeform" : scanMode;
      const created = await createJob({
        vod_url: vodUrl.trim(),
        vod_duration_seconds: preview?.duration_seconds || 3600,
        preset: customPrompt.trim() && preset === "funniest" ? "custom" : preset,
        custom_prompt: customPrompt.trim(),
        ai_mode: aiMode,
        scan_mode: effectiveScan,
        max_clips: maxClips,
        enable_captions: enableCaptions,
        lookback_minutes: lookbackMinutes,
      });
      setJob(created);
      fetchMe().then(setUser).catch(() => {});
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start job");
    } finally {
      setJobLoading(false);
    }
  }

  const estimatedCredits = preview
    ? preview.estimated_credits
    : (customPrompt.trim() || scanMode === "deep_freeform" ? 2 : 1) * 2 +
      (aiMode === "pro" ? 2 : 0) +
      maxClips * 2;

  return (
    <div className="min-h-screen bg-zinc-950">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-5xl px-4 py-8">
        <div className="mb-8 text-center">
          <h1 className="text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
            Turn Long Twitch VODs into Viral Shorts
          </h1>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-zinc-400">
            Free chat hype scan first. Only spend credits when you generate 1080p vertical clips with facecam split-screen and burned captions.
          </p>
        </div>

        {!authChecked ? null : !user ? (
          <AuthGate onSuccess={(u) => setUser(u)} />
        ) : (
          <div className="space-y-6">
            {/* Step 1: VOD URL + Free Scan */}
            <form
              onSubmit={handlePreview}
              className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5"
            >
              <label className="mb-2 block text-xs font-semibold uppercase tracking-wider text-zinc-400">
                1. Paste Twitch VOD URL or Live Channel URL
              </label>
              <div className="flex flex-col gap-3 sm:flex-row">
                <input
                  type="text"
                  required
                  placeholder="https://www.twitch.tv/videos/2943572196 or https://www.twitch.tv/tarik"
                  value={vodUrl}
                  onChange={(e) => setVodUrl(e.target.value)}
                  className="flex-1 rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-3 text-sm text-white placeholder-zinc-500 focus:border-violet-500 focus:outline-none"
                />
                <select
                  value={lookbackMinutes ?? ""}
                  onChange={(e) =>
                    setLookbackMinutes(e.target.value ? Number(e.target.value) : null)
                  }
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-3 text-sm text-white"
                  title="Scan window"
                >
                  <option value="">Full VOD</option>
                  <option value={30}>Last 30 Mins (Live)</option>
                  <option value={60}>Last 60 Mins (Live)</option>
                </select>
                <button
                  type="submit"
                  disabled={previewLoading}
                  className="flex items-center justify-center gap-2 rounded-xl border border-zinc-700 bg-zinc-800 px-5 py-3 text-sm font-semibold text-white transition hover:bg-zinc-700 disabled:opacity-50"
                >
                  {previewLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Search className="h-4 w-4 text-violet-400" />
                  )}
                  <span>Free Hype Scan</span>
                </button>
              </div>
              {preview && (
                <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-zinc-300">
                  {preview.is_live && (
                    <span className="flex items-center gap-1 rounded bg-red-500/20 px-2 py-0.5 font-bold uppercase text-red-400">
                      <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-red-400" />
                      LIVE
                    </span>
                  )}
                  <span className="font-semibold text-white">{preview.title}</span>
                  {preview.channel && (
                    <span className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-300">
                      @{preview.channel}
                    </span>
                  )}
                  {preview.has_cached_transcript && (
                    <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                      Transcript Cached (2-credit re-prompt!)
                    </span>
                  )}
                </div>
              )}
            </form>

            {preview && (
              <HypeTimeline
                durationSeconds={preview.duration_seconds}
                moments={preview.hype_moments}
              />
            )}

            {/* Step 2: Prompt Presets + Freeform + Options */}
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5 space-y-5">
              <div>
                <label className="mb-2 block text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  2. What clips should the AI look for?
                </label>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  {PRESETS.map((p) => {
                    const active = preset === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setPreset(p.id)}
                        className={`rounded-xl border p-3 text-left transition ${
                          active
                            ? "border-violet-500 bg-violet-500/15 text-white"
                            : "border-zinc-800 bg-zinc-950/70 text-zinc-300 hover:border-zinc-700"
                        }`}
                      >
                        <div className="text-sm font-semibold">{p.label}</div>
                        <div className="mt-0.5 text-xs text-zinc-400">{p.desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  <Wand2 className="h-3.5 w-3.5 text-violet-400" />
                  <span>Optional Custom Freeform Prompt</span>
                </label>
                <input
                  type="text"
                  placeholder='e.g. "Find moments where he talks about Valorant tournaments or laughs uncontrollably"'
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-violet-500 focus:outline-none"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label className="mb-1 block text-xs font-medium text-zinc-400">AI Judge Tier</label>
                  <select
                    value={aiMode}
                    onChange={(e) => setAiMode(e.target.value as AIMode)}
                    className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="standard">Standard (Flash-Lite)</option>
                    <option value="pro">Pro Judge (+2 credits)</option>
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-zinc-400">Max Clips</label>
                  <select
                    value={maxClips}
                    onChange={(e) => setMaxClips(Number(e.target.value))}
                    className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                  >
                    <option value={1}>1 Clip</option>
                    <option value={3}>3 Clips</option>
                    <option value={5}>5 Clips</option>
                  </select>
                </div>

                <div className="flex items-end">
                  <label className="flex w-full cursor-pointer items-center justify-between rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm">
                    <span className="text-zinc-200">Burned Captions</span>
                    <input
                      type="checkbox"
                      checked={enableCaptions}
                      onChange={(e) => setEnableCaptions(e.target.checked)}
                      className="h-4 w-4 accent-violet-500"
                    />
                  </label>
                </div>
              </div>

              {error && (
                <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
                  {error}
                </div>
              )}

              <div className="flex flex-col items-center justify-between gap-3 border-t border-zinc-800 pt-4 sm:flex-row">
                <div className="flex items-center gap-2 text-sm text-zinc-300">
                  <Coins className="h-4 w-4 text-violet-400" />
                  <span>
                    Estimated Cost:{" "}
                    <strong className="text-white">{estimatedCredits} credits</strong>
                  </span>
                  <span className="text-xs text-zinc-500">(unused clips auto-refunded)</span>
                </div>

                <button
                  type="button"
                  onClick={handleGenerate}
                  disabled={jobLoading || !vodUrl.trim()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-violet-500 disabled:opacity-50 sm:w-auto"
                >
                  {jobLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Zap className="h-4 w-4" />
                  )}
                  <span>Generate Clips</span>
                </button>
              </div>
            </div>

            {/* Active Job Progress Card */}
            {job && (
              <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    {job.status === "completed" ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    ) : (
                      <Loader2 className="h-5 w-5 animate-spin text-violet-400" />
                    )}
                    <span className="font-semibold text-white capitalize">
                      Job {job.status}: {job.stage}
                    </span>
                  </div>
                  <span className="text-xs text-zinc-400">
                    Reserved: {job.credits_reserved} credits
                  </span>
                </div>

                <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className="h-full bg-violet-500 transition-all"
                    style={{ width: `${job.progress_percent}%` }}
                  />
                </div>

                {job.status === "completed" && (
                  <div className="mt-4 flex justify-end">
                    <Link
                      href={`/clips?job_id=${job.id}`}
                      className="flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500"
                    >
                      <Sparkles className="h-4 w-4" />
                      <span>View Generated Clips</span>
                    </Link>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
