"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Scissors,
  Send,
  SlidersHorizontal,
  ThumbsDown,
  ThumbsUp,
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

export default function ClipsPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [vodFilter, setVodFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<SortOption>("score");
  const [editingClip, setEditingClip] = useState<ClipItem | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [expandedTranscriptId, setExpandedTranscriptId] = useState<string | null>(null);

  const [discordClipId, setDiscordClipId] = useState<string | null>(null);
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

  async function handleFeedback(clipId: string, rating: 1 | -1) {
    try {
      await sendClipFeedback(clipId, rating);
      setClips((prev) =>
        prev.map((c) => (c.id === clipId ? { ...c, user_feedback: rating } : c))
      );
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
      setDiscordClipId(null);
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Discord send failed");
    }
  }

  return (
    <div className="min-h-screen bg-zinc-950">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-6xl px-4 py-8">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h1 className="text-2xl font-bold text-white">Your Generated Clips</h1>
            <p className="mt-1 text-sm text-zinc-400">
              Vertical 1080x1920 renders with AI scorecards, visual trim studio, and Discord export.
            </p>
          </div>
          {statusMsg && (
            <div className="rounded-xl border border-violet-500/40 bg-violet-500/10 px-4 py-2 text-xs text-violet-200">
              {statusMsg}
            </div>
          )}
        </div>

        {loading ? (
          <p className="mt-8 text-sm text-zinc-400">Loading clips...</p>
        ) : !user ? (
          <AuthGate
            onSuccess={(u) => {
              setUser(u);
              fetchClips().then(setClips).catch(() => {});
            }}
          />
        ) : clips.length === 0 ? (
          <div className="mt-8 rounded-2xl border border-zinc-800 bg-zinc-900/50 p-8 text-center text-sm text-zinc-400">
            No clips generated yet. Head to the Studio to clip your first VOD or live stream!
          </div>
        ) : (
          <>
            {/* Filter & Sort Bar */}
            <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-zinc-800 bg-zinc-900/60 px-4 py-3 text-xs">
              <div className="flex flex-wrap items-center gap-3">
                <span className="flex items-center gap-1.5 font-semibold text-zinc-300">
                  <SlidersHorizontal className="h-3.5 w-3.5 text-violet-400" />
                  Filter & Sort
                </span>
                <select
                  value={vodFilter}
                  onChange={(e) => setVodFilter(e.target.value)}
                  className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-200"
                >
                  <option value="all">All VODs ({clips.length})</option>
                  {vodOptions.map((vod) => (
                    <option key={vod} value={vod}>
                      VOD: {vod}
                    </option>
                  ))}
                </select>
                <select
                  value={sortBy}
                  onChange={(e) => setSortBy(e.target.value as SortOption)}
                  className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-1.5 text-zinc-200"
                >
                  <option value="score">Sort: Highest Score</option>
                  <option value="newest">Sort: Newest First</option>
                  <option value="duration">Sort: Longest Duration</option>
                </select>
              </div>
              <span className="text-zinc-400">
                Showing <strong className="text-white">{filteredClips.length}</strong> of{" "}
                {clips.length} clips
              </span>
            </div>

            <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {filteredClips.map((clip) => {
                const isExpanded = expandedTranscriptId === clip.id;
                return (
                  <div
                    key={clip.id}
                    className="flex flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-900/70"
                  >
                    <div className="aspect-[9/16] w-full bg-black">
                      <video
                        src={clip.video_url}
                        poster={clip.thumbnail_url || undefined}
                        controls
                        className="h-full w-full object-contain"
                      />
                    </div>

                    <div className="flex flex-1 flex-col justify-between p-4">
                      <div>
                        <div className="flex items-center justify-between text-xs">
                          <span className="rounded bg-violet-500/20 px-2 py-0.5 font-semibold text-violet-300">
                            Score {clip.overall_score.toFixed(1)}/10
                          </span>
                          <span className="text-zinc-400">
                            Conf {clip.confidence.toFixed(0)}% · {clip.duration_seconds.toFixed(0)}s
                          </span>
                        </div>

                        <div className="mt-2 flex items-start justify-between gap-2">
                          <h3 className="font-semibold text-white">
                            {clip.hook_caption || `Clip #${clip.rank}`}
                          </h3>
                          <button
                            type="button"
                            onClick={() => handleCopyCaption(clip)}
                            className="shrink-0 rounded-md p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            title="Copy hook caption"
                          >
                            {copiedId === clip.id ? (
                              <Check className="h-3.5 w-3.5 text-emerald-400" />
                            ) : (
                              <Copy className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </div>

                        {clip.proof_of_humor && (
                          <p className="mt-1 text-xs text-zinc-400">{clip.proof_of_humor}</p>
                        )}

                        {clip.transcription && (
                          <div className="mt-2">
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedTranscriptId(isExpanded ? null : clip.id)
                              }
                              className="flex items-center gap-1 text-[11px] font-medium text-violet-400 hover:text-violet-300"
                            >
                              {isExpanded ? (
                                <ChevronUp className="h-3 w-3" />
                              ) : (
                                <ChevronDown className="h-3 w-3" />
                              )}
                              <span>{isExpanded ? "Hide Transcript" : "Show Transcript"}</span>
                            </button>
                            {isExpanded && (
                              <p className="mt-1.5 rounded-lg border border-zinc-800 bg-zinc-950 p-2 text-[11px] leading-relaxed text-zinc-300">
                                {clip.transcription}
                              </p>
                            )}
                          </div>
                        )}
                      </div>

                      {discordClipId === clip.id && (
                        <div className="mt-3 flex gap-1.5 rounded-xl border border-zinc-800 bg-zinc-950 p-2 text-xs">
                          <input
                            type="url"
                            placeholder="https://discord.com/api/webhooks/..."
                            value={discordUrl}
                            onChange={(e) => setDiscordUrl(e.target.value)}
                            className="flex-1 rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-white"
                          />
                          <button
                            onClick={() => handleDiscordSend(clip.id)}
                            className="rounded-lg bg-indigo-600 px-2.5 py-1 font-semibold text-white hover:bg-indigo-500"
                          >
                            Send
                          </button>
                        </div>
                      )}

                      <div className="mt-4 flex items-center justify-between border-t border-zinc-800 pt-3">
                        <div className="flex gap-1">
                          <button
                            onClick={() => handleFeedback(clip.id, 1)}
                            className={`rounded-lg p-1.5 transition ${
                              clip.user_feedback === 1
                                ? "bg-emerald-500/20 text-emerald-400"
                                : "text-zinc-400 hover:bg-zinc-800"
                            }`}
                            title="Good clip"
                          >
                            <ThumbsUp className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => handleFeedback(clip.id, -1)}
                            className={`rounded-lg p-1.5 transition ${
                              clip.user_feedback === -1
                                ? "bg-red-500/20 text-red-400"
                                : "text-zinc-400 hover:bg-zinc-800"
                            }`}
                            title="Bad clip"
                          >
                            <ThumbsDown className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() => {
                              setStatusMsg("");
                              setEditingClip(clip);
                            }}
                            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            title="Open Visual Trim Studio"
                          >
                            <Scissors className="h-4 w-4" />
                          </button>
                          <button
                            onClick={() =>
                              setDiscordClipId(discordClipId === clip.id ? null : clip.id)
                            }
                            className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            title="Send to Discord"
                          >
                            <Send className="h-4 w-4" />
                          </button>
                        </div>

                        <a
                          href={clip.video_url}
                          download
                          className="flex items-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-zinc-700"
                        >
                          <Download className="h-3.5 w-3.5" />
                          <span>MP4</span>
                        </a>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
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
