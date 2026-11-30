"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Bookmark,
  CheckCircle2,
  Clock,
  Coins,
  ExternalLink,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import {
  AIMode,
  ChannelCategory,
  ClipLengthRange,
  createJob,
  fetchJob,
  fetchMe,
  fetchRecentJobs,
  fetchTopChannels,
  getStoredToken,
  JobResponse,
  previewVod,
  PromptPreset,
  ScanMode,
  TopChannel,
  UserProfile,
  VodPreviewResponse,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";
import { HypeTimeline } from "@/components/HypeTimeline";
import { TopChannelsBar } from "@/components/TopChannelsBar";

const ACTIVE_JOB_KEY = "tv_active_job_id";
const RECIPES_KEY = "tv_saved_recipes";

interface ClipRecipe {
  id: string;
  label: string;
  prompt: string;
  length: ClipLengthRange;
}

const DEFAULT_RECIPES: ClipRecipe[] = [
  {
    id: "drama_lore",
    label: "Drama & Friend Lore",
    prompt: "Drama, arguments, blackball list mentions, or roasting friends",
    length: "30-60",
  },
  {
    id: "clutches_rage",
    label: "1vX Clutches & Rage",
    prompt: "Insane gameplay clutches, instant karma fails, or loud desk slams",
    length: "15-30",
  },
];

const PRESETS: { id: PromptPreset; label: string; desc: string }[] = [
  { id: "funniest", label: "Funniest Moments", desc: "Comedic timing, fails & laughs" },
  { id: "hype_plays", label: "Hype & Clutches", desc: "Insane skill & peak reactions" },
  { id: "rage_fails", label: "Rage & Salt", desc: "Desk slams & instant karma" },
  { id: "stories_takes", label: "Stories & Hot Takes", desc: "Memorable quotes & rants" },
];

const PIPELINE_STAGES = [
  { id: "ingest", label: "Ingest" },
  { id: "hype", label: "Hype Scan" },
  { id: "transcribe", label: "Transcribe" },
  { id: "verify", label: "AI Judge" },
  { id: "render", label: "1080p Render" },
];

function getStageIndex(stage: string, status: string): number {
  if (status === "completed") return PIPELINE_STAGES.length;
  const s = (stage || "").toLowerCase();
  if (s.includes("render") || s.includes("upload")) return 4;
  if (s.includes("verif") || s.includes("rank") || s.includes("judge")) return 3;
  if (s.includes("transcrib") || s.includes("whisper")) return 2;
  if (s.includes("hype") || s.includes("chat")) return 1;
  return 0;
}

export default function StudioPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authChecked, setAuthChecked] = useState(false);

  const [channels, setChannels] = useState<TopChannel[]>([]);
  const [channelsLoading, setChannelsLoading] = useState(true);
  const [activeCategory, setActiveCategory] = useState<ChannelCategory>("all");
  const [recipes, setRecipes] = useState<ClipRecipe[]>(DEFAULT_RECIPES);
  const [recentJobs, setRecentJobs] = useState<
    (JobResponse & { preset: string; created_at: string })[]
  >([]);

  const [vodUrl, setVodUrl] = useState("");
  const [preset, setPreset] = useState<PromptPreset>("funniest");
  const [customPrompt, setCustomPrompt] = useState("");
  const [aiMode, setAiMode] = useState<AIMode>("standard");
  const [scanMode, setScanMode] = useState<ScanMode>("preset_hype");
  const [maxClips, setMaxClips] = useState(3);
  const [targetDurationRange, setTargetDurationRange] = useState<ClipLengthRange>("30-60");
  const [enableCaptions, setEnableCaptions] = useState(true);
  const [lookbackMinutes, setLookbackMinutes] = useState<number | null>(null);

  const [preview, setPreview] = useState<VodPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [job, setJob] = useState<JobResponse | null>(null);
  const [jobLoading, setJobLoading] = useState(false);
  const [error, setError] = useState("");

  function loadDashboardData() {
    setChannelsLoading(true);
    fetchTopChannels()
      .then(setChannels)
      .catch(() => {})
      .finally(() => setChannelsLoading(false));

    try {
      const rawRecipes = localStorage.getItem(RECIPES_KEY);
      if (rawRecipes) {
        const parsed = JSON.parse(rawRecipes);
        if (Array.isArray(parsed) && parsed.length > 0) setRecipes(parsed);
      }
    } catch {
      // ignore
    }

    fetchRecentJobs(5)
      .then(setRecentJobs)
      .catch(() => {});

    const savedJobId =
      typeof window !== "undefined" ? localStorage.getItem(ACTIVE_JOB_KEY) : null;
    if (savedJobId) {
      fetchJob(savedJobId)
        .then((j) => {
          setJob(j);
          if (j.status === "completed" || j.status === "failed") {
            localStorage.removeItem(ACTIVE_JOB_KEY);
          }
        })
        .catch(() => {
          localStorage.removeItem(ACTIVE_JOB_KEY);
        });
    }
  }

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setAuthChecked(true);
      setChannelsLoading(false);
      return;
    }
    fetchMe()
      .then((u) => {
        setUser(u);
        loadDashboardData();
      })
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
          localStorage.removeItem(ACTIVE_JOB_KEY);
          fetchMe().then(setUser).catch(() => {});
          fetchRecentJobs(5).then(setRecentJobs).catch(() => {});
        }
      } catch {
        // ignore transient poll error
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [job]);

  async function runPreview(targetUrl: string, targetLookback: number | null) {
    if (!targetUrl.trim()) return;
    setPreviewLoading(true);
    setError("");
    setJob(null);
    try {
      const effectiveScan: ScanMode = customPrompt.trim() ? "deep_freeform" : scanMode;
      const data = await previewVod({
        vod_url: targetUrl.trim(),
        scan_mode: effectiveScan,
        ai_mode: aiMode,
        max_clips: maxClips,
        lookback_minutes: targetLookback,
      });
      setPreview(data);
      if (data.is_live && !targetLookback) {
        setLookbackMinutes(30);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to preview VOD");
    } finally {
      setPreviewLoading(false);
    }
  }

  async function handlePreview(e: React.FormEvent) {
    e.preventDefault();
    await runPreview(vodUrl, lookbackMinutes);
  }

  function handleSelectChannel(ch: TopChannel) {
    const targetUrl = ch.is_live
      ? `https://www.twitch.tv/${ch.login}`
      : ch.latest_vod_id
        ? `https://www.twitch.tv/videos/${ch.latest_vod_id}`
        : `https://www.twitch.tv/${ch.login}`;
    const lb = ch.is_live ? 30 : null;
    setVodUrl(targetUrl);
    setLookbackMinutes(lb);
    runPreview(targetUrl, lb);
  }

  function handleSelectVodUrl(url: string, isLive = false) {
    const lb = isLive ? 30 : null;
    setVodUrl(url);
    setLookbackMinutes(lb);
    runPreview(url, lb);
  }

  function handleCategoryChange(cat: ChannelCategory) {
    setActiveCategory(cat);
    if (cat === "gaming") {
      setPreset("hype_plays");
      setTargetDurationRange("15-30");
    } else if (cat === "irl") {
      setPreset("stories_takes");
      setTargetDurationRange("30-60");
    } else if (cat === "podcast") {
      setPreset("stories_takes");
      setTargetDurationRange("60-90");
    }
  }

  function handleSaveRecipe() {
    const trimmed = customPrompt.trim();
    if (!trimmed) return;
    const next: ClipRecipe[] = [
      {
        id: `rec_${Date.now()}`,
        label: trimmed.slice(0, 26) + (trimmed.length > 26 ? "…" : ""),
        prompt: trimmed,
        length: targetDurationRange,
      },
      ...recipes,
    ].slice(0, 6);
    setRecipes(next);
    try {
      localStorage.setItem(RECIPES_KEY, JSON.stringify(next));
    } catch {
      // ignore
    }
  }

  function handleDeleteRecipe(id: string) {
    const next = recipes.filter((r) => r.id !== id);
    setRecipes(next);
    try {
      localStorage.setItem(RECIPES_KEY, JSON.stringify(next));
    } catch {
      // ignore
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
        preset: customPrompt.trim() ? "custom" : preset,
        custom_prompt: customPrompt.trim(),
        ai_mode: aiMode,
        scan_mode: effectiveScan,
        max_clips: maxClips,
        enable_captions: enableCaptions,
        lookback_minutes: lookbackMinutes,
        target_duration_range: targetDurationRange,
      });
      setJob(created);
      localStorage.setItem(ACTIVE_JOB_KEY, created.id);
      fetchMe().then(setUser).catch(() => {});
      fetchRecentJobs(5).then(setRecentJobs).catch(() => {});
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

  const activeStageIdx = job ? getStageIndex(job.stage, job.status) : 0;

  return (
    <div className="min-h-screen bg-zinc-950">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-5xl px-4 py-8">
        <div className="mb-8 text-center">
          <h1 className="text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
            Turn Long Streams & Videos into Viral Shorts
          </h1>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-zinc-400">
            Free hype scan first. Only spend credits when you generate 1080p vertical clips with smart facecam framing and burned captions.
          </p>
        </div>

        {!authChecked ? null : !user ? (
          <AuthGate
            onSuccess={(u) => {
              setUser(u);
              loadDashboardData();
            }}
          />
        ) : (
          <div className="space-y-6">
            {/* Top Twitch Channels + Search + Categories */}
            <TopChannelsBar
              channels={channels}
              loading={channelsLoading}
              activeCategory={activeCategory}
              onCategoryChange={handleCategoryChange}
              onSelectChannel={handleSelectChannel}
              onSelectVod={handleSelectVodUrl}
            />

            {/* Step 1: VOD URL + Free Scan */}
            <form
              onSubmit={handlePreview}
              className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5"
            >
              <label className="mb-2 block text-xs font-semibold uppercase tracking-wider text-zinc-400">
                1. Paste YouTube Video, Twitch VOD, or Live Stream URL
              </label>
              <div className="flex flex-col gap-3 sm:flex-row">
                <input
                  type="text"
                  required
                  placeholder="https://www.twitch.tv/tarik or youtube.com/watch?v=..."
                  value={vodUrl}
                  onChange={(e) => setVodUrl(e.target.value)}
                  className="flex-1 rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-3 text-sm text-white placeholder-zinc-500 focus:border-cyan-500 focus:outline-none"
                />
                <select
                  value={lookbackMinutes ?? ""}
                  onChange={(e) =>
                    setLookbackMinutes(e.target.value ? Number(e.target.value) : null)
                  }
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-3 text-sm text-white"
                  title="Scan window"
                >
                  <option value="">Full Video / VOD</option>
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
                    <Search className="h-4 w-4 text-cyan-400" />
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
                title={preview.title}
                channel={preview.channel || "Twitch"}
                isLive={preview.is_live}
              />
            )}

            {/* Step 2: Prompt Presets + Freeform + Options */}
            <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5 space-y-5">
              <div>
                <label className="mb-2 flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  <span>2. What clips should the AI look for?</span>
                  {customPrompt.trim() && (
                    <span className="rounded bg-cyan-500/20 px-2 py-0.5 text-[10px] font-semibold normal-case text-cyan-300">
                      Using custom prompt below
                    </span>
                  )}
                </label>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                  {PRESETS.map((p) => {
                    const active = !customPrompt.trim() && preset === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => setPreset(p.id)}
                        className={`rounded-xl border p-3 text-left transition ${
                          active
                            ? "border-cyan-500 bg-cyan-500/15 text-white"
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
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                  <label className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                    <Wand2 className="h-3.5 w-3.5 text-cyan-400" />
                    <span>Optional Custom Freeform Prompt</span>
                  </label>
                  {customPrompt.trim() && (
                    <button
                      type="button"
                      onClick={handleSaveRecipe}
                      className="flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 text-[11px] font-semibold text-cyan-300 hover:bg-cyan-500/20"
                    >
                      <Plus className="h-3 w-3" />
                      <span>Save Recipe</span>
                    </button>
                  )}
                </div>

                {recipes.length > 0 && (
                  <div className="mb-2 flex flex-wrap items-center gap-1.5">
                    <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
                      <Bookmark className="h-3 w-3" />
                      Recipes:
                    </span>
                    {recipes.map((r) => (
                      <div
                        key={r.id}
                        className="flex items-center gap-1 rounded-full border border-zinc-800 bg-zinc-950 px-2.5 py-0.5 text-[11px] text-zinc-300"
                      >
                        <button
                          type="button"
                          onClick={() => {
                            setCustomPrompt(r.prompt);
                            setTargetDurationRange(r.length);
                          }}
                          className="hover:text-cyan-300"
                        >
                          {r.label}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteRecipe(r.id)}
                          className="text-zinc-500 hover:text-red-400"
                          title="Remove recipe"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <input
                  type="text"
                  placeholder='e.g. "Find moments where he talks about Valorant tournaments or laughs uncontrollably"'
                  value={customPrompt}
                  onChange={(e) => setCustomPrompt(e.target.value)}
                  className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-4 py-2.5 text-sm text-white placeholder-zinc-500 focus:border-cyan-500 focus:outline-none"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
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

                <div>
                  <label className="mb-1 block text-xs font-medium text-zinc-400">Clip Length</label>
                  <select
                    value={targetDurationRange}
                    onChange={(e) => setTargetDurationRange(e.target.value as ClipLengthRange)}
                    className="w-full rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                  >
                    <option value="15-30">15–30s (Punchy)</option>
                    <option value="30-60">30–60s (Balanced)</option>
                    <option value="60-90">60–90s (Story / Podcast)</option>
                  </select>
                </div>

                <div className="flex items-end">
                  <label className="flex w-full cursor-pointer items-center justify-between rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm">
                    <span className="text-zinc-200">Burned Captions</span>
                    <input
                      type="checkbox"
                      checked={enableCaptions}
                      onChange={(e) => setEnableCaptions(e.target.checked)}
                      className="h-4 w-4 accent-cyan-500"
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
                  <Coins className="h-4 w-4 text-cyan-400" />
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
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-cyan-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50 sm:w-auto"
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

            {/* Active Job Progress Card with 5-Stage Stepper */}
            {job && (
              <div className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    {job.status === "completed" ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    ) : job.status === "failed" ? (
                      <AlertCircle className="h-5 w-5 text-red-400" />
                    ) : (
                      <Loader2 className="h-5 w-5 animate-spin text-cyan-400" />
                    )}
                    <span className="font-semibold text-white capitalize">
                      Job {job.status}: {job.stage}
                    </span>
                  </div>
                  <span className="text-xs text-zinc-400">
                    Reserved: {job.credits_reserved} credits ({job.progress_percent}%)
                  </span>
                </div>

                {/* 5-Stage Stepper */}
                <div className="mt-4 grid grid-cols-5 gap-2">
                  {PIPELINE_STAGES.map((st, idx) => {
                    const isDone = activeStageIdx > idx || job.status === "completed";
                    const isActive = activeStageIdx === idx && job.status !== "completed" && job.status !== "failed";
                    return (
                      <div key={st.id} className="space-y-1.5">
                        <div
                          className={`h-1.5 w-full rounded-full transition-all ${
                            isDone
                              ? "bg-emerald-500"
                              : isActive
                                ? "animate-pulse bg-cyan-500"
                                : "bg-zinc-800"
                          }`}
                        />
                        <div
                          className={`text-[11px] font-medium ${
                            isDone
                              ? "text-emerald-400"
                              : isActive
                                ? "text-cyan-300"
                                : "text-zinc-500"
                          }`}
                        >
                          {st.label}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {job.status === "failed" && job.error_message && (
                  <div className="mt-3 rounded-xl border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                    {job.error_message}
                  </div>
                )}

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

            {/* Recent Jobs Strip */}
            {recentJobs.length > 0 && (
              <div className="rounded-2xl border border-zinc-800 bg-zinc-900/50 p-5">
                <div className="mb-3 flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                  <Clock className="h-3.5 w-3.5 text-cyan-400" />
                  <span>Recent Jobs</span>
                </div>
                <div className="divide-y divide-zinc-800/70">
                  {recentJobs.map((rj) => (
                    <div
                      key={rj.id}
                      className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
                    >
                      <div className="flex items-center gap-2.5">
                        <span
                          className={`rounded px-2 py-0.5 font-semibold capitalize ${
                            rj.status === "completed"
                              ? "bg-emerald-500/15 text-emerald-300"
                              : rj.status === "failed"
                                ? "bg-red-500/15 text-red-300"
                                : "bg-cyan-500/15 text-cyan-300"
                          }`}
                        >
                          {rj.status}
                        </span>
                        <span className="font-medium text-zinc-200">{rj.preset}</span>
                        <span className="text-zinc-500">{rj.stage}</span>
                      </div>
                      <div className="flex items-center gap-3">
                        <span className="text-zinc-400">{rj.progress_percent}%</span>
                        {rj.status === "completed" ? (
                          <Link
                            href={`/clips?job_id=${rj.id}`}
                            className="flex items-center gap-1 font-semibold text-cyan-400 hover:text-cyan-300"
                          >
                            <span>View Clips</span>
                            <ExternalLink className="h-3 w-3" />
                          </Link>
                        ) : rj.status !== "failed" ? (
                          <button
                            type="button"
                            onClick={() => {
                              setJob(rj);
                              localStorage.setItem(ACTIVE_JOB_KEY, rj.id);
                            }}
                            className="font-semibold text-cyan-400 hover:text-cyan-300"
                          >
                            Track Progress
                          </button>
                        ) : null}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
