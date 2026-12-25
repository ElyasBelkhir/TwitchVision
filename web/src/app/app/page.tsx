"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Bookmark, ChevronDown, Loader2, Plus, Wand2, X } from "lucide-react";
import {
  AIMode,
  ChannelCategory,
  ClipLengthRange,
  ensureSession,
  fetchTopChannels,
  loadSession,
  previewVod,
  PromptPreset,
  startClipJob,
  TopChannel,
  UserProfile,
  VodPreviewResponse,
} from "@/lib/api";
import { HypeTimeline } from "@/components/HypeTimeline";
import { Navbar } from "@/components/Navbar";
import { TopChannelsBar } from "@/components/TopChannelsBar";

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

export default function CreatePage() {
  const router = useRouter();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [channels, setChannels] = useState<TopChannel[]>([]);
  const [channelsLoading, setChannelsLoading] = useState(true);
  const [activeCategory, setActiveCategory] = useState<ChannelCategory>("all");

  const [vodUrl, setVodUrl] = useState("");
  const [showOptions, setShowOptions] = useState(false);
  const [preset, setPreset] = useState<PromptPreset>("funniest");
  const [customPrompt, setCustomPrompt] = useState("");
  const [recipes, setRecipes] = useState<ClipRecipe[]>(DEFAULT_RECIPES);
  const [aiMode, setAiMode] = useState<AIMode>("standard");
  const [maxClips, setMaxClips] = useState(3);
  const [targetDurationRange, setTargetDurationRange] = useState<ClipLengthRange>("30-60");
  const [enableCaptions, setEnableCaptions] = useState(true);
  const [lookbackMinutes, setLookbackMinutes] = useState<number | null>(null);

  const [preview, setPreview] = useState<VodPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  const isPaid = user?.tier === "creator" || user?.tier === "pro";

  useEffect(() => {
    const prefill = new URLSearchParams(window.location.search).get("url");
    if (prefill) setVodUrl(prefill);
    try {
      const saved = JSON.parse(localStorage.getItem(RECIPES_KEY) || "[]");
      if (Array.isArray(saved) && saved.length > 0) setRecipes(saved);
    } catch {
      // ignore
    }
    loadSession().then(setUser).catch(() => {});
    fetchTopChannels()
      .then(setChannels)
      .catch(() => {})
      .finally(() => setChannelsLoading(false));
  }, []);

  function selectVideo(url: string, isLive = false) {
    setVodUrl(url);
    setLookbackMinutes(isLive ? 30 : null);
    setPreview(null);
    setError("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function handleSelectChannel(ch: TopChannel) {
    const url =
      !ch.is_live && ch.latest_vod_id
        ? `https://www.twitch.tv/videos/${ch.latest_vod_id}`
        : `https://www.twitch.tv/${ch.login}`;
    selectVideo(url, ch.is_live);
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

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!vodUrl.trim()) return;
    setSubmitting(true);
    setError("");
    try {
      const job = await startClipJob(vodUrl, {
        preset,
        custom_prompt: customPrompt,
        ai_mode: aiMode,
        max_clips: maxClips,
        enable_captions: enableCaptions,
        lookback_minutes: lookbackMinutes,
        target_duration_range: targetDurationRange,
      });
      router.push(`/clips?job_id=${job.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong. Please try again.");
      setSubmitting(false);
    }
  }

  async function handlePreview() {
    if (!vodUrl.trim()) return;
    setPreviewLoading(true);
    setError("");
    try {
      setUser(await ensureSession());
      setPreview(
        await previewVod({
          vod_url: vodUrl.trim(),
          scan_mode: customPrompt.trim() ? "deep_freeform" : "preset_hype",
          ai_mode: aiMode,
          max_clips: maxClips,
          lookback_minutes: lookbackMinutes,
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the timeline");
    } finally {
      setPreviewLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-4xl space-y-6 px-4 py-8 sm:px-8 sm:py-12">
        <div>
          <h1 className="font-display text-[clamp(26px,3.6vw,40px)] font-bold leading-tight tracking-[-0.02em] text-text">
            Paste a link, get clips
          </h1>
          <p className="mt-2 text-sm text-text-muted sm:text-base">
            Works with Twitch VODs, live channels and YouTube videos.
          </p>
        </div>

        <form
          onSubmit={handleSubmit}
          className="rounded-[18px] border border-border-subtle bg-surface p-4 sm:p-6"
        >
          <div className="flex flex-col gap-3 sm:flex-row">
            <input
              type="text"
              required
              aria-label="Video link"
              placeholder="Paste a Twitch or YouTube link"
              value={vodUrl}
              onChange={(e) => {
                setVodUrl(e.target.value);
                setPreview(null);
              }}
              className="h-12 w-full min-w-0 shrink-0 rounded-[12px] border border-border-strong bg-surface-sunken px-4 font-mono text-sm text-text placeholder-text-muted focus:border-accent focus:outline-none sm:w-auto sm:flex-1"
            />
            <button
              type="submit"
              disabled={submitting || !vodUrl.trim()}
              className="inline-flex h-12 items-center justify-center gap-2 rounded-[12px] bg-accent px-6 text-sm font-semibold text-bg transition hover:bg-accent-hover disabled:opacity-50"
            >
              {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>{submitting ? "Starting..." : "Find my clips"}</span>
            </button>
          </div>

          {error && (
            <div className="mt-3 rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
              {error}
            </div>
          )}

          <button
            type="button"
            aria-expanded={showOptions}
            onClick={() => setShowOptions(!showOptions)}
            className="mt-2 inline-flex h-11 items-center gap-1.5 text-sm font-medium text-text-muted transition hover:text-text"
          >
            <ChevronDown className={`h-4 w-4 transition ${showOptions ? "rotate-180" : ""}`} />
            Options
          </button>

          {showOptions && (
            <div className="mt-2 grid gap-5 border-t border-border-subtle pt-5 lg:grid-cols-2">
                <div className="space-y-3">
                  <span className="block text-[13px] font-medium text-text-secondary">
                    What to look for
                  </span>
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
                  </div>
                  <div className="space-y-2 pt-1">
                      {recipes.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="flex items-center gap-1 text-[11px] text-text-muted">
                            <Bookmark className="h-3 w-3" />
                            Saved searches:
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
                                }}
                                className="hover:text-hype"
                              >
                                {r.label}
                              </button>
                              <button
                                type="button"
                                onClick={() => handleDeleteRecipe(r.id)}
                                className="text-text-muted hover:text-red-400"
                                title="Remove saved search"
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
                            <span>Save</span>
                          </button>
                        )}
                      </div>
                  </div>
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

                  {isPaid && (
                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                      Quality
                    </label>
                    <select
                      value={aiMode}
                      onChange={(e) => setAiMode(e.target.value as AIMode)}
                      className="h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-primary"
                    >
                      <option value="standard">Standard</option>
                      <option value="pro">Best (+2 credits)</option>
                    </select>
                  </div>
                  )}

                  <div>
                    <label className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                      Number of clips
                    </label>
                    <select
                      value={maxClips}
                      onChange={(e) => setMaxClips(Number(e.target.value))}
                      className="h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-primary"
                    >
                      <option value={1}>1 Clip</option>
                      <option value={3}>3 Clips</option>
                      {isPaid && <option value={5}>5 Clips</option>}
                    </select>
                  </div>

                  <div className="flex items-end">
                    <label className="flex h-11 w-full cursor-pointer items-center justify-between rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs">
                      <span className="text-text-secondary">Captions</span>
                      <input
                        type="checkbox"
                        checked={enableCaptions}
                        onChange={(e) => setEnableCaptions(e.target.checked)}
                        className="h-4 w-4 accent-hype"
                      />
                    </label>
                  </div>
                </div>

              <div className="flex flex-wrap items-end justify-between gap-3 lg:col-span-2">
                <div>
                  <label
                    htmlFor="scan-window"
                    className="mb-1.5 block text-[13px] font-medium text-text-secondary"
                  >
                    How much to scan
                  </label>
                  <select
                    id="scan-window"
                    value={lookbackMinutes ?? ""}
                    onChange={(e) =>
                      setLookbackMinutes(e.target.value ? Number(e.target.value) : null)
                    }
                    className="h-11 rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text"
                  >
                    <option value="">Whole video (live: last 30 min)</option>
                    <option value={30}>Last 30 minutes</option>
                    <option value={60}>Last 60 minutes</option>
                  </select>
                </div>
                <button
                  type="button"
                  onClick={handlePreview}
                  disabled={previewLoading || !vodUrl.trim()}
                  className="inline-flex h-11 items-center gap-2 rounded-[10px] border border-border-strong px-4 text-xs font-semibold text-text transition hover:bg-surface-sunken disabled:opacity-50"
                >
                  {previewLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Preview hype timeline
                </button>
              </div>
            </div>
          )}
        </form>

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

        <section>
          <h2 className="mb-3 text-sm font-semibold text-text-secondary">Or pick a stream</h2>
          <TopChannelsBar
            channels={channels}
            loading={channelsLoading}
            activeCategory={activeCategory}
            onCategoryChange={handleCategoryChange}
            onSelectChannel={handleSelectChannel}
            onSelectVod={selectVideo}
          />
        </section>
      </main>
    </div>
  );
}
