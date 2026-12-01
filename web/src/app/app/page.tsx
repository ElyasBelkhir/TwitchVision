"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowRight,
  Bookmark,
  CheckCircle2,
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
  cancelJob,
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

const PRESETS: { id: PromptPreset; label: string }[] = [
  { id: "funniest", label: "Funniest moments" },
  { id: "hype_plays", label: "Hype & clutches" },
  { id: "rage_fails", label: "Rage & salt" },
  { id: "stories_takes", label: "Stories & hot takes" },
];

const CLIP_LENGTHS: { id: ClipLengthRange; label: string }[] = [
  { id: "15-30", label: "15–30s" },
  { id: "30-60", label: "30–60s" },
  { id: "60-90", label: "60–90s" },
];

const PIPELINE_STAGES = [
  { id: "ingest", label: "Ingest" },
  { id: "hype", label: "Hype Scan" },
  { id: "transcribe", label: "Transcribe" },
  { id: "verify", label: "AI Ranker" },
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
  const [showCustomInput, setShowCustomInput] = useState(false);
  const [aiMode, setAiMode] = useState<AIMode>("standard");
  const [scanMode] = useState<ScanMode>("preset_hype");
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
    if (typeof window !== "undefined") {
      const prefill = new URLSearchParams(window.location.search).get("url");
      if (prefill) setVodUrl(prefill);
    }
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
    } else if (cat === "youtube") {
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
    <div className="min-h-screen bg-bg lg:pl-[228px]">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-5xl px-6 py-8 sm:px-10">
        {/* Hero matching 1 · Import VOD.png */}
        <div className="mb-8 max-w-2xl">
          <div className="mb-2 font-mono text-xs font-medium uppercase tracking-wider text-hype">
            New clip job
          </div>
          <h1 className="font-display text-3xl font-extrabold leading-[1.05] tracking-[-0.02em] text-text-primary sm:text-5xl">
            Find the moments your chat lost it.
          </h1>
          <p className="mt-3 text-sm leading-relaxed text-text-muted sm:text-base">
            Paste a Twitch or YouTube URL. We read chat velocity, emote spikes, and stream audio, then hand you ranked clips ready for Shorts, TikTok, and Reels.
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
            {/* Discovery Hotbar + Search + Categories (Top of Studio) */}
            <TopChannelsBar
              channels={channels}
              loading={channelsLoading}
              activeCategory={activeCategory}
              onCategoryChange={handleCategoryChange}
              onSelectChannel={handleSelectChannel}
              onSelectVod={handleSelectVodUrl}
            />

            {/* Primary Import & Config Card */}
            <form
              onSubmit={handlePreview}
              className="rounded-[18px] border border-border-subtle bg-surface p-5 sm:p-6 space-y-5"
            >
              <div>
                <label className="mb-2 block text-[13px] font-medium text-text-secondary">
                  VOD or video link
                </label>
                <div className="flex flex-col gap-3 sm:flex-row">
                  <input
                    type="text"
                    required
                    placeholder="https://www.twitch.tv/tarik or youtube.com/watch?v=..."
                    value={vodUrl}
                    onChange={(e) => setVodUrl(e.target.value)}
                    className="h-11 flex-1 rounded-[12px] border border-border-strong bg-surface-sunken px-4 font-mono text-sm text-text-primary placeholder-text-muted focus:border-hype focus:outline-none"
                  />
                  <select
                    value={lookbackMinutes ?? ""}
                    onChange={(e) =>
                      setLookbackMinutes(e.target.value ? Number(e.target.value) : null)
                    }
                    className="h-11 rounded-[12px] border border-border-strong bg-surface-sunken px-3 text-sm text-text-primary"
                    title="Scan window"
                  >
                    <option value="">Full Video / VOD</option>
                    <option value={30}>Last 30 Mins (Live)</option>
                    <option value={60}>Last 60 Mins (Live)</option>
                  </select>
                  <button
                    type="submit"
                    disabled={previewLoading}
                    className="inline-flex h-11 items-center justify-center gap-2 rounded-[12px] bg-hype px-5 text-sm font-semibold text-bg transition hover:opacity-90 disabled:opacity-50"
                  >
                    {previewLoading ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Search className="h-4 w-4" />
                    )}
                    <span>Scan Hype Spikes</span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>

                {preview && (
                  <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-text-secondary">
                    {preview.is_live && (
                      <span className="flex items-center gap-1 rounded-full bg-red-500/20 px-2 py-0.5 font-mono font-bold uppercase text-red-400">
                        <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-red-400" />
                        LIVE
                      </span>
                    )}
                    <span className="font-semibold text-white">{preview.title}</span>
                    {preview.channel && (
                      <span className="rounded bg-surface-sunken px-2 py-0.5 font-mono text-text-muted">
                        @{preview.channel}
                      </span>
                    )}
                    {preview.has_cached_transcript && (
                      <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                        Transcript Cached (2-credit re-prompt)
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Hype signals + Clip length + AI Tier + Captions */}
              <div className="grid gap-5 border-t border-border-subtle pt-5 lg:grid-cols-[1.4fr_1fr]">
                <div className="space-y-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[13px] font-medium text-text-secondary">
                      Hype signals
                    </span>
                    {customPrompt.trim() && (
                      <span className="rounded-full border border-hype/40 bg-hype-tint px-2.5 py-0.5 text-[11px] font-medium text-hype">
                        Using custom prompt below
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap gap-2">
                    {PRESETS.map((p) => {
                      const active = !customPrompt.trim() && preset === p.id;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => setPreset(p.id)}
                          className={`h-9 rounded-full border px-3.5 text-xs font-medium transition ${
                            active
                              ? "border-hype bg-hype-tint text-hype"
                              : "border-border-strong text-text-secondary hover:text-text-primary"
                          }`}
                        >
                          {p.label}
                        </button>
                      );
                    })}
                    <button
                      type="button"
                      onClick={() => setShowCustomInput(!showCustomInput)}
                      className={`inline-flex h-9 items-center gap-1 rounded-full border px-3.5 text-xs font-medium transition ${
                        showCustomInput || customPrompt.trim()
                          ? "border-hype bg-hype-tint text-hype"
                          : "border-border-strong text-text-muted hover:text-text-primary"
                      }`}
                    >
                      <Plus className="h-3.5 w-3.5" />
                      <span>Keywords</span>
                    </button>
                  </div>

                  {(showCustomInput || customPrompt.trim() || recipes.length > 0) && (
                    <div className="space-y-2 pt-1">
                      {recipes.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="flex items-center gap-1 text-[11px] text-text-muted">
                            <Bookmark className="h-3 w-3" />
                            Recipes:
                          </span>
                          {recipes.map((r) => (
                            <div
                              key={r.id}
                              className="flex items-center gap-1 rounded-full border border-border-subtle bg-surface-sunken px-2.5 py-0.5 text-[11px] text-text-secondary"
                            >
                              <button
                                type="button"
                                onClick={() => {
                                  setCustomPrompt(r.prompt);
                                  setTargetDurationRange(r.length);
                                  setShowCustomInput(true);
                                }}
                                className="hover:text-hype"
                              >
                                {r.label}
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteRecipe(r.id)}
                                className="text-text-muted hover:text-red-400"
                                title="Remove recipe"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}

                      <div className="flex items-center gap-2">
                        <div className="relative flex-1">
                          <Wand2 className="pointer-events-none absolute left-3 top-3 h-3.5 w-3.5 text-hype" />
                          <input
                            type="text"
                            placeholder='e.g. "Find moments where he talks about Valorant tournaments or laughs uncontrollably"'
                            value={customPrompt}
                            onChange={(e) => setCustomPrompt(e.target.value)}
                            className="h-10 w-full rounded-[10px] border border-border-strong bg-surface-sunken pl-9 pr-3 text-xs text-text-primary placeholder-text-muted focus:border-hype focus:outline-none"
                          />
                        </div>
                        {customPrompt.trim() && (
                          <button
                            type="button"
                            onClick={handleSaveRecipe}
                            className="inline-flex h-10 items-center gap-1 rounded-[10px] border border-hype/40 bg-hype-tint px-3 text-xs font-semibold text-hype hover:opacity-90"
                          >
                            <Plus className="h-3.5 w-3.5" />
                            <span>Save Recipe</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                      Clip length
                    </label>
                    <div className="grid grid-cols-3 rounded-[10px] bg-surface-sunken p-1">
                      {CLIP_LENGTHS.map((len) => {
                        const active = targetDurationRange === len.id;
                        return (
                          <button
                            key={len.id}
                            type="button"
                            onClick={() => setTargetDurationRange(len.id)}
                            className={`h-9 rounded-[8px] font-mono text-xs font-medium transition ${
                              active
                                ? "bg-surface-selected text-text-primary"
                                : "text-text-muted hover:text-text-secondary"
                            }`}
                          >
                            {len.label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                      Clip Quality AI
                    </label>
                    <select
                      value={aiMode}
                      onChange={(e) => setAiMode(e.target.value as AIMode)}
                      className="h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-primary"
                    >
                      <option value="standard">Fast &amp; Balanced</option>
                      <option value="pro">Best Quality AI (+2 credits)</option>
                    </select>
                  </div>

                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                      Max Clips
                    </label>
                    <select
                      value={maxClips}
                      onChange={(e) => setMaxClips(Number(e.target.value))}
                      className="h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-primary"
                    >
                      <option value={1}>1 Clip</option>
                      <option value={3}>3 Clips</option>
                      <option value={5}>5 Clips</option>
                    </select>
                  </div>

                  <div className="flex items-end">
                    <label className="flex h-11 w-full cursor-pointer items-center justify-between rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs">
                      <span className="text-text-secondary">Burned Captions</span>
                      <input
                        type="checkbox"
                        checked={enableCaptions}
                        onChange={(e) => setEnableCaptions(e.target.checked)}
                        className="h-4 w-4 accent-hype"
                      />
                    </label>
                  </div>
                </div>
              </div>

              {error && (
                <div className="rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
                  {error}
                </div>
              )}

              <div className="flex flex-col items-center justify-between gap-3 border-t border-border-subtle pt-4 sm:flex-row">
                <div className="flex items-center gap-2 text-sm text-text-secondary">
                  <Coins className="h-4 w-4 text-hype" />
                  <span>
                    Estimated Cost:{" "}
                    <strong className="font-mono text-text-primary">
                      {estimatedCredits} credits
                    </strong>
                  </span>
                  <span className="text-xs text-text-muted">(unused clips auto-refunded)</span>
                </div>

                <button
                  type="button"
                  onClick={handleGenerate}
                  disabled={jobLoading || !vodUrl.trim()}
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-[12px] border border-hype/50 bg-hype-tint px-6 text-sm font-semibold text-hype transition hover:bg-hype hover:text-bg disabled:opacity-50 sm:w-auto"
                >
                  {jobLoading ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Zap className="h-4 w-4" />
                  )}
                  <span>Generate Clips</span>
                </button>
              </div>
            </form>

            {/* Live Hype Timeline Preview */}
            {preview && (
              <HypeTimeline
                durationSeconds={preview.duration_seconds}
                moments={preview.hype_moments}
                vodId={preview.vod_id}
                title={preview.title}
                channel={preview.channel || "Twitch"}
                isLive={preview.is_live}
              />
            )}

            {/* Active Job Progress Card with 5-Stage Stepper */}
            {job && (
              <div className="rounded-[18px] border border-border-subtle bg-surface p-5">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    {job.status === "completed" ? (
                      <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                    ) : job.status === "failed" ? (
                      <AlertCircle className="h-5 w-5 text-red-400" />
                    ) : (
                      <Loader2 className="h-5 w-5 animate-spin text-hype" />
                    )}
                    <span className="font-semibold capitalize text-text-primary">
                      Job {job.status}: {job.stage}
                    </span>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="font-mono text-xs text-text-muted">
                      Reserved: {job.credits_reserved} credits ({job.progress_percent}%)
                    </span>
                    {(job.status === "queued" || job.status === "running") && (
                      <button
                        type="button"
                        onClick={async () => {
                          try {
                            const updated = await cancelJob(job.id);
                            setJob(updated);
                            localStorage.removeItem(ACTIVE_JOB_KEY);
                            fetchMe().then(setUser).catch(() => {});
                          } catch (err) {
                            setError(err instanceof Error ? err.message : "Failed to force stop job");
                          }
                        }}
                        className="rounded-[8px] border border-red-500/40 bg-red-500/10 px-2.5 py-1 text-xs font-semibold text-red-300 transition hover:bg-red-500/20"
                      >
                        Force Stop
                      </button>
                    )}
                  </div>
                </div>

                <div className="mt-4 grid grid-cols-5 gap-2">
                  {PIPELINE_STAGES.map((st, idx) => {
                    const isDone = activeStageIdx > idx || job.status === "completed";
                    const isActive =
                      activeStageIdx === idx &&
                      job.status !== "completed" &&
                      job.status !== "failed";
                    return (
                      <div key={st.id} className="space-y-1.5">
                        <div
                          className={`h-1.5 w-full rounded-full transition-all ${
                            isDone
                              ? "bg-emerald-500"
                              : isActive
                                ? "animate-pulse bg-hype"
                                : "bg-border-subtle"
                          }`}
                        />
                        <div
                          className={`text-[11px] font-medium ${
                            isDone
                              ? "text-emerald-400"
                              : isActive
                                ? "text-hype"
                                : "text-text-muted"
                          }`}
                        >
                          {st.label}
                        </div>
                      </div>
                    );
                  })}
                </div>

                {job.status === "failed" && job.error_message && (
                  <div className="mt-3 rounded-[10px] border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                    {job.error_message}
                  </div>
                )}

                {job.status === "completed" && (
                  <div className="mt-4 flex justify-end">
                    <Link
                      href={`/clips?job_id=${job.id}`}
                      className="inline-flex h-10 items-center gap-1.5 rounded-[10px] bg-hype px-4 text-sm font-semibold text-bg hover:opacity-90"
                    >
                      <Sparkles className="h-4 w-4" />
                      <span>View Generated Clips</span>
                    </Link>
                  </div>
                )}
              </div>
            )}

            {/* Recent Jobs matching 1 · Import VOD.png */}
            {recentJobs.length > 0 && (
              <div className="rounded-[18px] border border-border-subtle bg-surface p-5">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-sm font-semibold text-text-primary">Recent jobs</span>
                  <Link href="/clips" className="text-xs font-medium text-hype hover:underline">
                    View all
                  </Link>
                </div>
                <div className="space-y-2">
                  {recentJobs.map((rj) => (
                    <div
                      key={rj.id}
                      className="flex flex-wrap items-center justify-between gap-3 rounded-[12px] border border-border-subtle bg-surface-sunken px-4 py-3 text-xs"
                    >
                      <div className="flex items-center gap-3">
                        <span className="font-mono text-text-muted">{rj.vod_id}</span>
                        <span className="font-medium text-text-primary capitalize">
                          {rj.preset.replace("_", " ")}
                        </span>
                        <span className="font-mono text-text-muted">
                          {rj.stage} · {rj.progress_percent}%
                        </span>
                      </div>

                      {rj.status === "completed" ? (
                        <Link
                          href={`/clips?job_id=${rj.id}`}
                          className="inline-flex items-center gap-1 rounded-[8px] bg-hype px-3 py-1 font-semibold text-bg hover:opacity-90"
                        >
                          <span>View Clips</span>
                          <ExternalLink className="h-3 w-3" />
                        </Link>
                      ) : rj.status === "failed" ? (
                        <span className="rounded-[8px] border border-red-500/30 bg-red-500/10 px-2.5 py-1 font-medium text-red-300">
                          Failed
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            setJob(rj);
                            localStorage.setItem(ACTIVE_JOB_KEY, rj.id);
                          }}
                          className="rounded-[8px] border border-border-strong px-2.5 py-1 font-medium text-hype hover:bg-surface"
                        >
                          Track Progress
                        </button>
                      )}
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
