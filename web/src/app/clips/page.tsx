"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  ExternalLink,
  Loader2,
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
  rerenderClip,
  sendClipFeedback,
  sendClipToDiscord,
  updateClipHookTitle,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { JobActivity } from "@/components/JobActivity";
import { TrimStudioModal } from "@/components/TrimStudioModal";

type SortOption = "score" | "newest" | "duration";

function fmtPreset(p: string): string {
  return p
    .split("_")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
    .join(" ");
}

function fmtTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`
    : `${m}:${String(rem).padStart(2, "0")}`;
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
  }, []);

  const activeJobs = jobs.filter((j) => j.status === "queued" || j.status === "running");

  // While something is running, poll; when a run ends, pull in its clips
  useEffect(() => {
    if (activeJobs.length === 0) return;
    const timer = window.setTimeout(async () => {
      try {
        const next = await fetchRecentJobs(25);
        const stillActive = next.filter((j) => j.status === "queued" || j.status === "running");
        if (activeJobs.some((j) => !stillActive.some((n) => n.id === j.id))) {
          setClips(await fetchClips());
        }
        setJobs(next);
      } catch {
        setJobs((prev) => [...prev]); // temporary network error: try again
      }
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [jobs]);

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
      // ignore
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

  async function handleApplyLayout(mode: LayoutMode) {
    if (!activeClip) return;
    setRerenderingLayout(true);
    setStatusMsg("");
    try {
      await rerenderClip(activeClip.id, {
        start_time: activeClip.start_time,
        end_time: activeClip.end_time,
        hook_caption: hookTitleDraft.trim() || activeClip.hook_caption,
        caption_style: activeClip.caption_style || "bold_yellow",
        show_hook_banner: false,
        layout_mode: mode,
      });
      setStatusMsg(
        `Re-rendering clip in "${mode === "cam_game" ? "Cam + game" : mode === "game_only" ? "Game only" : "Cam only"}" layout — refresh in ~20s.`
      );
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Layout re-render failed");
    } finally {
      setRerenderingLayout(false);
    }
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
      setStatusMsg("Sent clip to Discord!");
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
    setStatusMsg(`Copied hook title & started MP4 download for ${labels[platform]}.`);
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

  async function handleShareClip(clip: ClipItem) {
    const title = hookTitleDraft.trim() || clip.hook_caption || `Clip #${clip.rank}`;
    if (navigator.share) {
      try {
        await navigator.share({ title, url: clip.video_url });
        return;
      } catch {
        // fallback to clipboard
      }
    }
    navigator.clipboard?.writeText(clip.video_url).catch(() => {});
    setStatusMsg("Copied clip video link to clipboard.");
  }

  function handleExportApproved() {
    const approved = filteredClips.filter((c) => c.user_feedback === 1);
    const targets = approved.length > 0 ? approved : activeClip ? [activeClip] : [];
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

        {!loading && !loadError && (
          <JobActivity
            jobs={jobs}
            focusJobId={jobFilter}
            onChanged={() => fetchRecentJobs(25).then(setJobs).catch(() => {})}
          />
        )}

        {loading ? (
          <p className="mt-8 text-sm text-text-muted">Loading clips...</p>
        ) : loadError ? (
          <div className="mt-8 rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-300">
            {loadError}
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
                    key={activeClip.id}
                    src={activeClip.video_url}
                    poster={activeClip.thumbnail_url || undefined}
                    controls
                    className="h-full w-full object-contain"
                  />
                  <div className="pointer-events-none absolute left-3 top-3 rounded-md bg-black/70 px-2 py-0.5 font-mono text-[11px] text-text-primary">
                    {fmtTime(activeClip.start_time)} / {activeClip.duration_seconds.toFixed(0)}s
                  </div>
                </div>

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
                  {activeClip.proof_of_humor && (
                    <p className="mt-2 text-xs leading-relaxed text-text-muted">
                      {activeClip.proof_of_humor}
                    </p>
                  )}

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

                {/* Trim Bar + Visual Trim Studio trigger */}
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="text-[13px] font-medium text-text-secondary">Trim</span>
                    <button
                      type="button"
                      onClick={() => {
                        setStatusMsg("");
                        setEditingClip(activeClip);
                      }}
                      title="Open Visual Trim Studio"
                      className="inline-flex items-center gap-1 text-xs font-semibold text-hype hover:underline"
                    >
                      <Scissors className="h-3.5 w-3.5" />
                      <span>Edit ±15s</span>
                    </button>
                  </div>
                  <div className="rounded-[10px] border border-border-subtle bg-surface-sunken p-2.5">
                    <div className="h-3 w-full overflow-hidden rounded bg-border-subtle">
                      <div className="mx-auto h-full w-3/4 border-x-2 border-hype bg-hype-tint" />
                    </div>
                    <div className="mt-1.5 flex justify-between font-mono text-[11px] text-text-muted">
                      <span>{fmtTime(activeClip.start_time)}</span>
                      <span className="text-text-secondary">
                        {activeClip.duration_seconds.toFixed(0)}s
                      </span>
                      <span>{fmtTime(activeClip.end_time)}</span>
                    </div>
                  </div>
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
                      disabled={rerenderingLayout}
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
                      Send to
                    </span>
                    <button
                      type="button"
                      onClick={() => handleShareClip(activeClip)}
                      className="inline-flex items-center gap-1 text-[11px] text-text-muted hover:text-text-primary"
                    >
                      <Share2 className="h-3 w-3" />
                      <span>Copy Link</span>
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
                          Pick TikTok, Instagram or YouTube. Your title is copied, ready to paste.
                        </p>
                      </div>
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("youtube", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                        >
                          <span>YouTube Shorts</span>
                          <ExternalLink className="h-3 w-3 opacity-70" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("tiktok", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                        >
                          <span>TikTok</span>
                          <ExternalLink className="h-3 w-3 opacity-70" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleSendToPlatform("instagram", activeClip)}
                          className="inline-flex h-10 items-center justify-center gap-1 rounded-[10px] border border-border-strong text-xs font-medium text-text-secondary hover:text-text-primary"
                        >
                          <span>Instagram Reels</span>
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

                  <button
                    type="button"
                    onClick={() => setShowDiscord(!showDiscord)}
                    className="mt-2 inline-flex h-9 w-full items-center justify-center gap-1.5 rounded-[10px] border border-border-subtle text-xs text-text-muted hover:border-border-strong hover:text-text-primary"
                  >
                    <Send className="h-3.5 w-3.5" />
                    <span>Send to Discord Webhook</span>
                  </button>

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
      </main>

      {editingClip && (
        <TrimStudioModal
          clip={editingClip}
          onClose={() => setEditingClip(null)}
          onQueued={() => {
            setStatusMsg("Re-render queued on Modal! Refresh in ~20s to view updated clip.");
          }}
        />
      )}
    </div>
  );
}
