"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  ExternalLink,
  Loader2,
  RotateCcw,
  Save,
  Scissors,
  Send,
  Share2,
} from "lucide-react";
import {
  ClipItem,
  fetchClipFile,
  fetchClips,
  fetchRecentJobs,
  LayoutMode,
  loadSession,
  RecentJob,
  RerenderPayload,
  rerenderClip,
  sendClipFeedback,
  sendClipToDiscord,
  updateClipHookTitle,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { JobActivity } from "@/components/JobActivity";
import { TrimStudioModal } from "@/components/TrimStudioModal";
import { BackupPanel } from "@/components/BackupPanel";
import { PeakBar } from "@/components/PeakBar";
import { ScorePanel } from "@/components/ScorePanel";
import { fmtTime } from "@/lib/time";

type SortOption = "score" | "newest" | "duration";

function fmtPreset(p: string): string {
  return p
    .split("_")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
    .join(" ");
}

/** New clip data, keeping the old media links where the video didn't change so playback goes on. */
function keepPlaying(prev: ClipItem[], next: ClipItem[]): ClipItem[] {
  return next.map((c) => {
    const old = prev.find((p) => p.id === c.id);
    if (!old || old.version !== c.version) return c;
    return {
      ...c,
      video_url: old.video_url,
      download_url: old.download_url,
      thumbnail_url: old.thumbnail_url,
    };
  });
}

export default function ClipsPage() {
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [jobs, setJobs] = useState<RecentJob[]>([]);
  const [jobFilter, setJobFilter] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");

  const [vodFilter, setVodFilter] = useState<string>("all");
  const [streamerFilter, setStreamerFilter] = useState<string>("all");
  const [presetFilter, setPresetFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<SortOption>("score");
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null);
  const [editingClip, setEditingClip] = useState<ClipItem | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedTranscriptId, setExpandedTranscriptId] = useState<string | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("cam_game");
  const [videoFailed, setVideoFailed] = useState(false);
  const [reloadCount, setReloadCount] = useState(0);
  const [connectionLost, setConnectionLost] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [rerenderingLayout, setRerenderingLayout] = useState(false);

  const [hookTitleDraft, setHookTitleDraft] = useState("");
  const [savingHookTitle, setSavingHookTitle] = useState(false);

  const [showDiscord, setShowDiscord] = useState(false);
  const [discordUrl, setDiscordUrl] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  const [canShareFiles, setCanShareFiles] = useState(false);
  const [preparingShare, setPreparingShare] = useState(false);
  const [shareFile, setShareFile] = useState<{ url: string; file: File } | null>(null);

  // Phones can hand the video file to TikTok, Instagram or YouTube through the share menu
  useEffect(() => {
    const probe = new File([], "clip.mp4", { type: "video/mp4" });
    setCanShareFiles(
      window.matchMedia("(pointer: coarse)").matches &&
        !!navigator.canShare?.({ files: [probe] })
    );
  }, []);

  useEffect(() => {
    try {
      const savedHook = localStorage.getItem("tv_discord_webhook");
      if (savedHook) setDiscordUrl(savedHook);
    } catch {
      // ignore
    }
    setJobFilter(new URLSearchParams(window.location.search).get("job_id"));
    load();
  }, []);

  function load() {
    setLoading(true);
    setLoadError("");
    loadSession()
      .then(async (u) => {
        if (!u) return;
        const [jobList, clipList] = await Promise.all([fetchRecentJobs(25), fetchClips()]);
        setJobs(jobList);
        setClips(clipList);
      })
      .catch((err) =>
        setLoadError(err instanceof Error ? err.message : "Could not load your clips")
      )
      .finally(() => setLoading(false));
  }

  const activeJobs = jobs.filter((j) => j.status === "queued" || j.status === "running");

  // While something is running, poll; when a run ends, pull in its clips
  useEffect(() => {
    if (activeJobs.length === 0) return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await fetchRecentJobs(25);
        const stillActive = next.filter((j) => j.status === "queued" || j.status === "running");
        if (activeJobs.some((j) => !stillActive.some((n) => n.id === j.id))) {
          const fresh = await fetchClips();
          setClips((prev) => keepPlaying(prev, fresh));
        }
        setJobs(next);
        setConnectionLost(false);
      } catch {
        setConnectionLost(true);
        setJobs((prev) => [...prev]); // temporary network error: try again
      }
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [jobs]);

  const rendering = clips.some((c) => c.render?.status === "rendering");

  // While a clip is being re-made, check until it's done or has failed
  useEffect(() => {
    if (!rendering) return;
    const timer = window.setTimeout(async () => {
      try {
        const fresh = await fetchClips();
        setClips((prev) => keepPlaying(prev, fresh));
        setConnectionLost(false);
      } catch {
        setConnectionLost(true);
        setClips((prev) => [...prev]); // try again
      }
    }, 4000);
    return () => window.clearTimeout(timer);
  }, [clips, rendering]);

  async function reloadVideo() {
    setStatusMsg("");
    try {
      // Fresh links: the old ones stop working after a while
      setClips(await fetchClips());
      setVideoFailed(false);
      setReloadCount((n) => n + 1);
    } catch {
      setStatusMsg("Couldn't reload the video. Check your connection and try again.");
    }
  }

  function showAllClips() {
    setJobFilter(null);
    window.history.replaceState(null, "", "/clips");
  }

  const vodOptions = useMemo(() => {
    const unique = new Set<string>();
    for (const c of clips) {
      if (c.vod_id) unique.add(c.vod_id);
    }
    return Array.from(unique);
  }, [clips]);

  const streamerOptions = useMemo(() => {
    const unique = new Set<string>();
    for (const c of clips) {
      if (c.streamer) unique.add(c.streamer);
    }
    return Array.from(unique).sort();
  }, [clips]);

  const presetOptions = useMemo(() => {
    const unique = new Set<string>();
    for (const c of clips) {
      if (c.preset) unique.add(c.preset);
    }
    return Array.from(unique).sort();
  }, [clips]);

  const filteredClips = useMemo(() => {
    const base = clips.filter((c) => {
      if (jobFilter && c.job_id !== jobFilter) return false;
      if (vodFilter !== "all" && c.vod_id !== vodFilter) return false;
      if (streamerFilter !== "all" && (c.streamer || "") !== streamerFilter) return false;
      if (presetFilter !== "all" && (c.preset || "") !== presetFilter) return false;
      return true;
    });
    if (sortBy === "newest") return base;
    return [...base].sort((a, b) => {
      if (sortBy === "score") return b.overall_score - a.overall_score;
      return b.duration_seconds - a.duration_seconds;
    });
  }, [clips, jobFilter, vodFilter, streamerFilter, presetFilter, sortBy]);

  const activeClip = useMemo(() => {
    if (filteredClips.length === 0) return null;
    return filteredClips.find((c) => c.id === selectedClipId) || filteredClips[0];
  }, [filteredClips, selectedClipId]);

  useEffect(() => {
    if (activeClip) {
      setHookTitleDraft(activeClip.hook_caption || `Clip #${activeClip.rank}`);
    }
  }, [activeClip?.id, activeClip?.hook_caption, activeClip?.rank]);

  useEffect(() => {
    setVideoFailed(false);
  }, [activeClip?.id, activeClip?.version]);

  useEffect(() => {
    setLayoutMode(activeClip?.layout_mode ?? "cam_game");
  }, [activeClip?.id, activeClip?.layout_mode]);

  const isRendering = activeClip?.render?.status === "rendering";

  const shareReady = !!activeClip && shareFile?.url === activeClip.video_url;

  const filteredApproved = filteredClips.filter((c) => c.user_feedback === 1).length;
  const approvedCount = clips.filter((c) => c.user_feedback === 1).length;
  const skippedCount = clips.filter((c) => c.user_feedback === -1).length;
  const pendingCount = Math.max(0, clips.length - approvedCount - skippedCount);

  async function handleFeedback(clipId: string, rating: 1 | -1) {
    try {
      await sendClipFeedback(clipId, rating);
      setClips((prev) =>
        prev.map((c) => (c.id === clipId ? { ...c, user_feedback: rating } : c))
      );
      const curIdx = filteredClips.findIndex((c) => c.id === clipId);
      if (curIdx >= 0 && curIdx + 1 < filteredClips.length) {
        setSelectedClipId(filteredClips[curIdx + 1].id);
      }
    } catch {
      setStatusMsg("Couldn't save that. Check your connection and try again.");
    }
  }

  function handleCopyCaption(clip: ClipItem) {
    const text = hookTitleDraft.trim() || clip.hook_caption || `Clip #${clip.rank}`;
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedId(clip.id);
    setTimeout(() => setCopiedId((prev) => (prev === clip.id ? null : prev)), 2000);
  }

  async function handleSaveHookTitle() {
    if (!activeClip || !hookTitleDraft.trim()) return;
    setSavingHookTitle(true);
    setStatusMsg("");
    try {
      const updated = await updateClipHookTitle(activeClip.id, hookTitleDraft.trim());
      setClips((prev) =>
        prev.map((c) =>
          c.id === activeClip.id ? { ...c, hook_caption: updated.hook_caption } : c
        )
      );
      setStatusMsg("Hook title saved.");
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save hook title");
    } finally {
      setSavingHookTitle(false);
    }
  }

  /** Show the re-render as running straight away; polling takes it from there. */
  function markRendering(clipId: string, request: RerenderPayload) {
    setClips((prev) =>
      prev.map((c) => (c.id === clipId ? { ...c, render: { status: "rendering", request } } : c))
    );
  }

  async function startRerender(clipId: string, request: RerenderPayload) {
    setRerenderingLayout(true);
    setStatusMsg("");
    try {
      await rerenderClip(clipId, request);
      markRendering(clipId, request);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Re-render failed");
      // The server records a re-render that couldn't start
      const fresh = await fetchClips().catch(() => null);
      if (fresh) setClips((prev) => keepPlaying(prev, fresh));
    } finally {
      setRerenderingLayout(false);
    }
  }

  function handleApplyLayout(mode: LayoutMode) {
    if (!activeClip) return;
    startRerender(activeClip.id, {
      start_time: activeClip.start_time,
      end_time: activeClip.end_time,
      hook_caption: hookTitleDraft.trim() || activeClip.hook_caption,
      caption_style: activeClip.caption_style || "bold_yellow",
      show_hook_banner: false,
      layout_mode: mode,
    });
  }

  async function handleDiscordSend(clipId: string) {
    if (!discordUrl.trim()) return;
    setStatusMsg("");
    try {
      try {
        localStorage.setItem("tv_discord_webhook", discordUrl.trim());
      } catch {
        // ignore
      }
      await sendClipToDiscord(clipId, discordUrl.trim());
      setStatusMsg("Sent the title, score and video link to Discord.");
      setShowDiscord(false);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Discord send failed");
    }
  }

  function handleSendToPlatform(platform: "youtube" | "tiktok" | "instagram", clip: ClipItem) {
    const title = hookTitleDraft.trim() || clip.hook_caption || `Clip #${clip.rank}`;
    navigator.clipboard?.writeText(title).catch(() => {});

    // Trigger MP4 download so it's ready to drag into the creator studio
    const a = document.createElement("a");
    a.href = clip.download_url || clip.video_url;
    a.download = `clip_${clip.rank}.mp4`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);

    const urls = {
      youtube: "https://www.youtube.com/upload",
      tiktok: "https://www.tiktok.com/creator-center/upload",
      instagram: "https://www.instagram.com/",
    };
    const labels = {
      youtube: "YouTube Shorts",
      tiktok: "TikTok",
      instagram: "Instagram Reels",
    };
    window.open(urls[platform], "_blank", "noopener,noreferrer");
    setStatusMsg(
      `Your title is copied and the MP4 is downloading. Upload it on ${labels[platform]} to post it.`
    );
  }

  async function handlePostFromPhone(clip: ClipItem) {
    const title = hookTitleDraft.trim() || clip.hook_caption || `Clip #${clip.rank}`;
    navigator.clipboard?.writeText(title).catch(() => {});
    setStatusMsg("");

    let file = shareFile?.url === clip.video_url ? shareFile.file : null;
    if (!file) {
      setPreparingShare(true);
      try {
        file = await fetchClipFile(clip);
        setShareFile({ url: clip.video_url, file });
      } catch {
        setStatusMsg("Couldn't load the clip. Try again, or use Download MP4.");
        return;
      } finally {
        setPreparingShare(false);
      }
    }

    try {
      // File only: some apps drop out of the menu when text comes with it
      await navigator.share({ files: [file] });
    } catch (err) {
      const name = err instanceof DOMException ? err.name : "";
      // AbortError: they closed the menu. NotAllowedError: the tap expired while the
      // clip loaded, so the button now asks for a second tap.
      if (name !== "AbortError" && name !== "NotAllowedError") {
        setStatusMsg("Couldn't open the share menu. Use Download MP4 instead.");
      }
    }
  }

  function linkLifetime(clip: ClipItem): string {
    const minutes = Math.round((clip.link_expires_seconds ?? 3600) / 60);
    if (minutes < 120) return `${minutes} minutes`;
    const hours = Math.round(minutes / 60);
    return hours < 48 ? `${hours} hours` : `${Math.round(hours / 24)} days`;
  }

  async function handleCopyLink(clip: ClipItem) {
    try {
      await navigator.clipboard.writeText(clip.video_url);
      setStatusMsg(`Video link copied. It works for ${linkLifetime(clip)}.`);
    } catch {
      setStatusMsg("Couldn't copy the link. Use Download MP4 instead.");
    }
  }

  function downloadClips(targets: ClipItem[]) {
    if (targets.length === 0) return;
    targets.forEach((clip, idx) => {
      setTimeout(() => {
        const a = document.createElement("a");
        a.href = clip.download_url || clip.video_url;
        a.download = `${clip.streamer || clip.vod_id}_clip_${clip.rank}.mp4`;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }, idx * 250);
    });
    setStatusMsg(`Downloading ${targets.length} clip${targets.length === 1 ? "" : "s"}...`);
  }

  function handleExportApproved() {
    const approved = filteredClips.filter((c) => c.user_feedback === 1);
    downloadClips(approved.length > 0 ? approved : activeClip ? [activeClip] : []);
  }

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar />

      {/* Top Header matching 3 · Review & export.png */}
      <header className="border-b border-border-subtle bg-bg-sidebar px-6 py-4">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div>
              <h1 className="font-display text-lg font-bold text-text-primary">
                My clips
              </h1>
              {clips.length > 0 && (
                <p className="font-mono text-xs text-text-muted">
                  {approvedCount} approved · {skippedCount} skipped · {pendingCount} to review
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {clips.length > 0 && !jobFilter && (
              <>
                {streamerOptions.length > 1 && (
                  <select
                    value={streamerFilter}
                    onChange={(e) => setStreamerFilter(e.target.value)}
                    className="h-10 rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-secondary"
                  >
                    <option value="all">All Streamers</option>
                    {streamerOptions.map((st) => (
                      <option key={st} value={st}>
                        @{st}
                      </option>
                    ))}
                  </select>
                )}
                {presetOptions.length > 1 && (
                  <select
                    value={presetFilter}
                    onChange={(e) => setPresetFilter(e.target.value)}
                    className="h-10 rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-secondary"
                  >
                    <option value="all">All Presets</option>
                    {presetOptions.map((pr) => (
                      <option key={pr} value={pr}>
                        {fmtPreset(pr)}
                      </option>
                    ))}
                  </select>
                )}
                <select
                  value={vodFilter}
                  onChange={(e) => setVodFilter(e.target.value)}
                  className="h-10 rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-secondary"
                >
                  <option value="all">All Sources ({clips.length})</option>
                  {vodOptions.map((vod) => (
                    <option key={vod} value={vod}>
                      Source: {vod}
                    </option>
                  ))}
                </select>
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as SortOption)}
                  className="h-10 rounded-[10px] border border-border-strong bg-surface-sunken px-3 text-xs text-text-secondary"
                >
                  <option value="score">Sort: Highest Score</option>
                  <option value="newest">Sort: Newest First</option>
                  <option value="duration">Sort: Longest Duration</option>
                </select>
              </>
            )}

            {jobFilter && clips.some((c) => c.job_id !== jobFilter) && (
              <button
                type="button"
                onClick={showAllClips}
                className="inline-flex h-10 items-center rounded-[10px] border border-border-strong px-3.5 text-xs font-medium text-text-primary transition hover:bg-surface"
              >
                Show all clips
              </button>
            )}
            {filteredClips.length > 0 && (
              <button
                type="button"
                onClick={handleExportApproved}
                className="inline-flex h-10 items-center gap-2 rounded-[10px] bg-hype px-4 text-xs font-semibold text-bg transition hover:opacity-90"
              >
                <Download className="h-3.5 w-3.5" />
                <span>
                  Download {filteredApproved > 0 ? `${filteredApproved} approved` : "clip"}
                </span>
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1360px] px-6 py-6">
        {statusMsg && (
          <div className="mb-5 rounded-[12px] border border-hype/40 bg-hype-tint px-4 py-2.5 text-xs text-hype">
            {statusMsg}
          </div>
        )}

        {connectionLost && (
          <p role="status" className="mb-4 text-xs text-text-secondary">
            Connection lost. Trying again...
          </p>
        )}

        {!loading && !loadError && (
          <JobActivity
            jobs={jobs}
            focusJobId={jobFilter}
            onChanged={() => fetchRecentJobs(25).then(setJobs).catch(() => {})}
          />
        )}

        {loading ? (
          <p role="status" className="mt-8 flex items-center gap-2 text-sm text-text-muted">
            <Loader2 className="h-4 w-4 animate-spin text-accent" />
            Loading your clips...
          </p>
        ) : loadError ? (
          <div className="mt-8 rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            <p>{loadError}</p>
            <button
              type="button"
              onClick={load}
              className="mt-3 inline-flex h-11 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg"
            >
              Try again
            </button>
          </div>
        ) : filteredClips.length === 0 ? (
          activeJobs.length > 0 ? null : (
            <div className="mt-8 rounded-[18px] border border-border-subtle bg-surface p-10 text-center">
              <p className="text-sm text-text-secondary">
                {clips.length > 0 ? "No clips here." : "Clips you make will show up here."}
              </p>
              {clips.length > 0 && jobFilter ? (
                <button
                  type="button"
                  onClick={showAllClips}
                  className="mt-4 inline-flex h-11 items-center rounded-[10px] border border-border-strong px-5 text-sm font-semibold text-text-primary"
                >
                  Show all clips
                </button>
              ) : (
                <Link
                  href="/app"
                  className="mt-4 inline-flex h-11 items-center rounded-[10px] bg-hype px-5 text-sm font-semibold text-bg"
                >
                  Make clips
                </Link>
              )}
            </div>
          )
        ) : (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[290px_1fr_340px]">
            {/* Left Column: QUEUE */}
            <div className="space-y-2.5">
              <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-text-muted">
                QUEUE ({filteredClips.length})
              </div>
              <div className="max-h-[680px] space-y-2 overflow-y-auto pr-1">
                {filteredClips.map((clip, idx) => {
                  const isActive = activeClip?.id === clip.id;
                  const statusLabel = isActive
                    ? "Reviewing"
                    : clip.user_feedback === 1
                      ? "Approved"
                      : clip.user_feedback === -1
                        ? "Skipped"
                        : "Pending";
                  const statusStyle = isActive
                    ? "bg-hype text-bg"
                    : clip.user_feedback === 1
                      ? "bg-emerald-500/20 text-emerald-300"
                      : clip.user_feedback === -1
                        ? "bg-border-subtle text-text-muted"
                        : "bg-hype-tint text-hype";

                  return (
                    <button
                      key={clip.id}
                      type="button"
                      onClick={() => setSelectedClipId(clip.id)}
                      className={`flex w-full items-center justify-between gap-3 rounded-[14px] border p-3 text-left transition ${
                        isActive
                          ? "border-hype bg-hype-tint"
                          : "border-border-subtle bg-surface hover:border-border-strong"
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="font-mono text-xs text-text-primary">
                          #{String(idx + 1).padStart(2, "0")} · {fmtTime(clip.start_time)}
                        </div>
                        <div className="mt-0.5 truncate text-xs font-semibold text-text-primary">
                          {clip.hook_caption || `Clip #${clip.rank}`}
                        </div>
                        <div className="mt-0.5 font-mono text-[11px] text-text-muted">
                          Score {Math.round(clip.overall_score * 10)} · {clip.duration_seconds.toFixed(0)}s
                        </div>
                      </div>
                      <span
                        className={`shrink-0 rounded-[8px] px-2 py-0.5 text-[11px] font-semibold ${statusStyle}`}
                      >
                        {statusLabel}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Center Column: 9:16 Vertical Preview + Skip / Approve */}
            {activeClip && (
              <div className="flex flex-col items-center">
                <div className="relative aspect-[9/16] w-full max-w-[330px] overflow-hidden rounded-[22px] border border-border-subtle bg-black">
                  <video
                    ref={videoRef}
                    key={`${activeClip.id}:${activeClip.version ?? ""}:${reloadCount}`}
                    src={activeClip.video_url}
                    poster={activeClip.thumbnail_url || undefined}
                    onError={() => setVideoFailed(true)}
                    controls
                    className="h-full w-full object-contain"
                  />
                  {isRendering && (
                    <div
                      role="status"
                      className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-bg/80 px-6 text-center"
                    >
                      <Loader2 className="h-6 w-6 animate-spin text-accent" />
                      <p className="text-sm font-semibold text-text">Re-making your clip</p>
                      <p className="text-xs text-text-secondary">
                        This can take a few minutes. You can leave and come back.
                      </p>
                    </div>
                  )}
                  {videoFailed && !isRendering && (
                    <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-bg px-6 text-center">
                      <p className="text-sm text-text-secondary">The video didn&apos;t load.</p>
                      <button
                        type="button"
                        onClick={reloadVideo}
                        className="inline-flex h-11 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg"
                      >
                        Reload video
                      </button>
                    </div>
                  )}
                  <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-black/70 px-2 py-0.5 font-mono text-[11px] text-text-primary">
                    {fmtTime(activeClip.start_time)} / {activeClip.duration_seconds.toFixed(0)}s
                  </div>
                </div>

                {activeClip.render?.status === "failed" && (
                  <div
                    role="alert"
                    className="mt-3 w-full max-w-[330px] rounded-[12px] border border-red-500/40 bg-red-500/10 p-3"
                  >
                    <p className="text-xs text-text">
                      Your changes weren&apos;t applied. {activeClip.render.error}
                    </p>
                    <button
                      type="button"
                      onClick={() => startRerender(activeClip.id, activeClip.render!.request)}
                      disabled={rerenderingLayout}
                      className="mt-2 inline-flex h-11 items-center gap-1.5 rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg disabled:opacity-60"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Try again
                    </button>
                  </div>
                )}

                <PeakBar clip={activeClip} videoRef={videoRef} />

                <div className="mt-4 flex w-full max-w-[330px] gap-3">
                  <button
                    type="button"
                    onClick={() => handleFeedback(activeClip.id, -1)}
                    className="h-11 flex-1 rounded-[12px] border border-border-strong text-sm font-medium text-text-primary transition hover:bg-surface"
                  >
                    Skip
                  </button>
                  <button
                    type="button"
                    onClick={() => handleFeedback(activeClip.id, 1)}
                    className="h-11 flex-[1.5] rounded-[12px] bg-hype text-sm font-semibold text-bg transition hover:opacity-90"
                  >
                    Approve clip
                  </button>
                </div>
              </div>
            )}

            {/* Right Column: Inspector & Send To Panel */}
            {activeClip && (
              <div className="space-y-5 rounded-[18px] border border-border-subtle bg-surface p-5">
                <ScorePanel clip={activeClip} />

                {/* Editable Hook Title */}
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="text-[13px] font-medium text-text-secondary">
                      Hook Title
                    </span>
                    <button
                      type="button"
                      onClick={() => handleCopyCaption(activeClip)}
                      className="inline-flex items-center gap-1 text-[11px] text-text-muted hover:text-text-primary"
                      title="Copy hook caption"
                    >
                      {copiedId === activeClip.id ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-400" />
                          <span>Copied</span>
                        </>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" />
                          <span>Copy</span>
                        </>
                      )}
                    </button>
                  </div>
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={hookTitleDraft}
                      onChange={(e) => setHookTitleDraft(e.target.value)}
                      placeholder={`Clip #${activeClip.rank}`}
                      className="min-w-0 flex-1 rounded-[10px] border border-border-strong bg-surface-sunken px-3 py-2 text-sm font-medium text-text-primary focus:border-hype focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={handleSaveHookTitle}
                      disabled={
                        savingHookTitle ||
                        !hookTitleDraft.trim() ||
                        hookTitleDraft.trim() === (activeClip.hook_caption || "")
                      }
                      className="inline-flex items-center gap-1 rounded-[10px] border border-border-strong px-3 text-xs font-semibold text-text-primary transition hover:border-hype hover:text-hype disabled:opacity-40"
                      title="Save hook title"
                    >
                      {savingHookTitle ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Save className="h-3.5 w-3.5" />
                      )}
                      <span>Save</span>
                    </button>
                  </div>
                  {activeClip.transcription && (
                    <div className="mt-2">
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedTranscriptId(
                            expandedTranscriptId === activeClip.id ? null : activeClip.id
                          )
                        }
                        className="flex items-center gap-1 text-xs font-medium text-hype hover:underline"
                      >
                        {expandedTranscriptId === activeClip.id ? (
                          <ChevronUp className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronDown className="h-3.5 w-3.5" />
                        )}
                        <span>
                          {expandedTranscriptId === activeClip.id
                            ? "Hide Transcript"
                            : "Show Transcript"}
                        </span>
                      </button>
                      {expandedTranscriptId === activeClip.id && (
                        <p className="mt-2 rounded-[10px] border border-border-subtle bg-surface-sunken p-2.5 text-xs leading-relaxed text-text-secondary">
                          {activeClip.transcription}
                        </p>
                      )}
                    </div>
                  )}
                </div>

                {/* Timing and captions */}
                <div>
                  <span className="mb-1.5 block text-[13px] font-medium text-text-secondary">
                    Timing and captions
                  </span>
                  <p className="font-mono text-[11px] text-text-muted">
                    {fmtTime(activeClip.start_time)} to {fmtTime(activeClip.end_time)} ·{" "}
                    {activeClip.duration_seconds.toFixed(0)}s
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setStatusMsg("");
                      setEditingClip(activeClip);
                    }}
                    disabled={isRendering}
                    title="Open Visual Trim Studio"
                    className="mt-2 inline-flex h-11 w-full items-center justify-center gap-2 rounded-[10px] border border-border-strong text-xs font-semibold text-text hover:border-accent disabled:opacity-50"
                  >
                    <Scissors className="h-3.5 w-3.5" />
                    <span>Edit timing and captions</span>
                  </button>
                </div>

                {/* Layout Segmented Control */}
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="text-[13px] font-medium text-text-secondary">
                      Layout
                    </span>
                    <button
                      type="button"
                      onClick={() => handleApplyLayout(layoutMode)}
                      disabled={rerenderingLayout || isRendering}
                      className="inline-flex items-center gap-1 text-xs font-semibold text-hype hover:underline disabled:opacity-50"
                    >
                      {rerenderingLayout && <Loader2 className="h-3 w-3 animate-spin" />}
                      <span>Apply layout</span>
                    </button>
                  </div>
                  <div className="grid grid-cols-3 rounded-[10px] bg-surface-sunken p-1 text-xs">
                    {[
                      { id: "cam_game" as LayoutMode, label: "Cam + game" },
                      { id: "game_only" as LayoutMode, label: "Game only" },
                      { id: "cam_only" as LayoutMode, label: "Cam only" },
                    ].map((opt) => (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => setLayoutMode(opt.id)}
                        className={`h-8 rounded-[8px] font-medium transition ${
                          layoutMode === opt.id
                            ? "bg-surface-selected text-text-primary"
                            : "text-text-muted hover:text-text-secondary"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Send to 2x2 Grid */}
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-[13px] font-medium text-text-secondary">
                      Share
                    </span>
                    <button
                      type="button"
                      onClick={() => handleCopyLink(activeClip)}
                      className="inline-flex items-center gap-1 text-[11px] text-text-muted hover:text-text-primary"
                    >
                      <Share2 className="h-3 w-3" />
                      <span>Copy video link</span>
                    </button>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    {canShareFiles ? (
                      <div className="col-span-2">
                        <button
                          type="button"
                          onClick={() => handlePostFromPhone(activeClip)}
                          disabled={preparingShare}
                          className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-[10px] bg-hype text-sm font-semibold text-bg disabled:opacity-60"
                        >
                          {preparingShare ? (
                            <Loader2 className="h-4 w-4 animate-spin" />
                          ) : (
                            <Share2 className="h-4 w-4" />
                          )}
                          <span>
                            {preparingShare
                              ? "Getting your clip ready..."
                              : shareReady
                                ? "Ready. Tap to pick an app"
                                : "Post clip"}
                          </span>
                        </button>
                        <p className="mt-1.5 text-xs text-text-muted">
                          Sends the video file to the app you pick. Your title is copied, ready to
                          paste. You publish it there.
                        </p>
                      </div>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("youtube", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                        >
                          <span>Open YouTube</span>
                          <ExternalLink className="h-3 w-3 opacity-70" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("tiktok", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                        >
                          <span>Open TikTok</span>
                          <ExternalLink className="h-3 w-3 opacity-70" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("instagram", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-border-strong text-xs font-medium text-text-secondary hover:text-text-primary"
                        >
                          <span>Open Instagram</span>
                          <ExternalLink className="h-3 w-3 opacity-70" />
                        </button>
                      </>
                    )}
                    <a
                      href={activeClip.download_url || activeClip.video_url}
                      download
                      className={`${canShareFiles ? "col-span-2 " : ""}inline-flex h-10 items-center justify-center gap-1.5 rounded-[10px] border border-border-strong text-xs font-medium text-text-primary hover:bg-surface-sunken`}
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>Download MP4</span>
                    </a>
                  </div>
                  {!canShareFiles && (
                    <p className="mt-2 text-[11px] leading-relaxed text-text-muted">
                      The site buttons download the MP4, copy your title and open the site. Nothing
                      is posted for you.
                    </p>
                  )}

                  <button
                    type="button"
                    onClick={() => setShowDiscord(!showDiscord)}
                    className="mt-2 inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-[10px] border border-border-subtle text-xs text-text-muted hover:border-border-strong hover:text-text-primary"
                  >
                    <Send className="h-3.5 w-3.5" />
                    <span>Send to Discord</span>
                  </button>

                  {showDiscord && (
                    <p className="mt-2 text-[11px] leading-relaxed text-text-muted">
                      Posts the title, score, description, thumbnail and a video link to your
                      channel. The video file isn&apos;t uploaded, and the link works for{" "}
                      {linkLifetime(activeClip)}.
                    </p>
                  )}

                  {showDiscord && (
                    <div className="mt-2 flex gap-1.5 rounded-[10px] border border-border-subtle bg-surface-sunken p-2 text-xs">
                      <input
                        type="url"
                        placeholder="https://discord.com/api/webhooks/..."
                        value={discordUrl}
                        onChange={(e) => setDiscordUrl(e.target.value)}
                        className="flex-1 rounded border border-border-strong bg-bg px-2 py-1 text-text-primary"
                      />
                      <button
                        type="button"
                        onClick={() => handleDiscordSend(activeClip.id)}
                        className="rounded-[8px] bg-hype px-3 py-1 font-semibold text-bg"
                      >
                        Send
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {!loading && !loadError && (
          <BackupPanel clipCount={clips.length} onDownloadAll={() => downloadClips(clips)} />
        )}
      </main>

      {editingClip && (
        <TrimStudioModal
          clip={editingClip}
          onClose={() => setEditingClip(null)}
          onQueued={(request) => {
            markRendering(editingClip.id, request);
            setEditingClip(null);
          }}
        />
      )}
    </div>
  );
}
