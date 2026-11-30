"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Scissors,
  Send,
  Share2,
} from "lucide-react";
import {
  ClipItem,
  fetchClips,
  fetchMe,
  getStoredToken,
  sendClipFeedback,
  sendClipToDiscord,
  UserProfile,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";
import { TrimStudioModal } from "@/components/TrimStudioModal";

type SortOption = "score" | "newest" | "duration";
type LayoutMode = "cam_game" | "game_only" | "cam_only";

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
  const [user, setUser] = useState<UserProfile | null>(null);
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [vodFilter, setVodFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<SortOption>("score");
  const [selectedClipId, setSelectedClipId] = useState<string | null>(null);
  const [editingClip, setEditingClip] = useState<ClipItem | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedTranscriptId, setExpandedTranscriptId] = useState<string | null>(null);
  const [layoutMode, setLayoutMode] = useState<LayoutMode>("cam_game");

  const [showDiscord, setShowDiscord] = useState(false);
  const [discordUrl, setDiscordUrl] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setLoading(false);
      return;
    }
    Promise.all([fetchMe(), fetchClips()])
      .then(([u, list]) => {
        setUser(u);
        setClips(list);
      })
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  const vodOptions = useMemo(() => {
    const unique = new Set<string>();
    for (const c of clips) {
      if (c.vod_id) unique.add(c.vod_id);
    }
    return Array.from(unique);
  }, [clips]);

  const filteredClips = useMemo(() => {
    const base =
      vodFilter === "all" ? clips : clips.filter((c) => c.vod_id === vodFilter);
    if (sortBy === "newest") return base;
    return [...base].sort((a, b) => {
      if (sortBy === "score") return b.overall_score - a.overall_score;
      return b.duration_seconds - a.duration_seconds;
    });
  }, [clips, vodFilter, sortBy]);

  const activeClip = useMemo(() => {
    if (filteredClips.length === 0) return null;
    return filteredClips.find((c) => c.id === selectedClipId) || filteredClips[0];
  }, [filteredClips, selectedClipId]);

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
    const text = clip.hook_caption || `Clip #${clip.rank}`;
    navigator.clipboard?.writeText(text).catch(() => {});
    setCopiedId(clip.id);
    setTimeout(() => setCopiedId((prev) => (prev === clip.id ? null : prev)), 2000);
  }

  async function handleDiscordSend(clipId: string) {
    if (!discordUrl.trim()) return;
    setStatusMsg("");
    try {
      await sendClipToDiscord(clipId, discordUrl.trim());
      setStatusMsg("Sent clip to Discord!");
      setShowDiscord(false);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Discord send failed");
    }
  }

  function handleStubExport(platform: string) {
    setStatusMsg(
      `${platform} direct export coming soon — use Download MP4 or Discord webhook meanwhile.`
    );
  }

  return (
    <div className="min-h-screen bg-bg lg:pl-[228px]">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      {/* Top Header matching 3 · Review & export.png */}
      <header className="border-b border-border-subtle bg-bg-sidebar px-6 py-4">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Link
              href="/"
              className="flex h-10 w-10 items-center justify-center rounded-[10px] border border-border-strong text-text-secondary hover:text-text-primary"
              title="Back to Studio"
            >
              <ArrowLeft className="h-4 w-4" />
            </Link>
            <div>
              <h1 className="font-display text-lg font-bold text-text-primary">
                Review clips
              </h1>
              <p className="font-mono text-xs text-text-muted">
                {approvedCount} approved · {skippedCount} skipped · {pendingCount} to review
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {clips.length > 0 && (
              <>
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

            <button
              type="button"
              onClick={() => handleStubExport(`Batch (${approvedCount} approved)`)}
              className="inline-flex h-10 items-center gap-2 rounded-[10px] bg-hype px-4 text-xs font-semibold text-bg transition hover:opacity-90"
            >
              <Share2 className="h-3.5 w-3.5" />
              <span>Export {approvedCount} approved</span>
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1360px] px-6 py-6">
        {statusMsg && (
          <div className="mb-5 rounded-[12px] border border-hype/40 bg-hype-tint px-4 py-2.5 text-xs text-hype">
            {statusMsg}
          </div>
        )}

        {loading ? (
          <p className="mt-8 text-sm text-text-muted">Loading clips...</p>
        ) : !user ? (
          <AuthGate
            onSuccess={(u) => {
              setUser(u);
              fetchClips().then(setClips).catch(() => {});
            }}
          />
        ) : clips.length === 0 ? (
          <div className="mt-8 rounded-[18px] border border-border-subtle bg-surface p-10 text-center text-sm text-text-muted">
            No clips generated yet. Head to the Studio to clip your first video or stream!
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-[290px_1fr_340px]">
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
                {/* Title / Hook Caption */}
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
                  <div className="rounded-[10px] border border-border-strong bg-surface-sunken px-3 py-2.5 text-sm font-medium text-text-primary">
                    {activeClip.hook_caption || `Clip #${activeClip.rank}`}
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
                  <div className="mb-1.5 text-[13px] font-medium text-text-secondary">
                    Layout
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
                        onClick={() => {
                          setLayoutMode(opt.id);
                          if (opt.id !== "cam_game") {
                            setStatusMsg(
                              `${opt.label} layout preset coming soon — current render uses Cam + game.`
                            );
                          }
                        }}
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
                  <div className="mb-2 text-[13px] font-medium text-text-secondary">
                    Send to
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => handleStubExport("YouTube Shorts")}
                      className="h-10 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                    >
                      YouTube Shorts
                    </button>
                    <button
                      type="button"
                      onClick={() => handleStubExport("TikTok")}
                      className="h-10 rounded-[10px] border border-hype/40 bg-hype-tint text-xs font-medium text-text-primary hover:border-hype"
                    >
                      TikTok
                    </button>
                    <button
                      type="button"
                      onClick={() => handleStubExport("Instagram Reels")}
                      className="h-10 rounded-[10px] border border-border-strong text-xs font-medium text-text-secondary hover:text-text-primary"
                    >
                      Instagram Reels
                    </button>
                    <a
                      href={activeClip.video_url}
                      download
                      className="inline-flex h-10 items-center justify-center gap-1.5 rounded-[10px] border border-border-strong text-xs font-medium text-text-primary hover:bg-surface-sunken"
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
            fetchMe().then(setUser).catch(() => {});
          }}
        />
      )}
    </div>
  );
}
