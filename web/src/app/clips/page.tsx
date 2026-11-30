"use client";

import { useEffect, useState } from "react";
import { Download, Scissors, Send, ThumbsDown, ThumbsUp } from "lucide-react";
import {
  CaptionStyle,
  ClipItem,
  fetchClips,
  fetchMe,
  getStoredToken,
  rerenderClip,
  sendClipFeedback,
  sendClipToDiscord,
  UserProfile,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";

export default function ClipsPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [trimStart, setTrimStart] = useState(0);
  const [trimEnd, setTrimEnd] = useState(30);
  const [hookCaption, setHookCaption] = useState("");
  const [captionStyle, setCaptionStyle] = useState<CaptionStyle>("bold_yellow");
  const [showHookBanner, setShowHookBanner] = useState(false);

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

  function openEditor(clip: ClipItem) {
    setEditingId(editingId === clip.id ? null : clip.id);
    setTrimStart(Math.round(clip.start_time * 10) / 10);
    setTrimEnd(Math.round(clip.end_time * 10) / 10);
    setHookCaption(clip.hook_caption || "");
    setCaptionStyle(clip.caption_style || "bold_yellow");
    setShowHookBanner(false);
    setStatusMsg("");
  }

  async function handleRerender(clipId: string) {
    setStatusMsg("");
    try {
      await rerenderClip(clipId, {
        start_time: trimStart,
        end_time: trimEnd,
        hook_caption: hookCaption,
        caption_style: captionStyle,
        show_hook_banner: showHookBanner,
      });
      setStatusMsg("Re-render queued on Modal! Refresh in ~20s to view updated clip.");
      setEditingId(null);
      fetchMe().then(setUser).catch(() => {});
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Re-render failed");
    }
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
              Vertical 1080x1920 renders with AI scorecards, trim & caption editor, and Discord export.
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
          <div className="mt-6 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            {clips.map((clip) => (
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

                    <h3 className="mt-2 font-semibold text-white">
                      {clip.hook_caption || `Clip #${clip.rank}`}
                    </h3>
                    {clip.proof_of_humor && (
                      <p className="mt-1 text-xs text-zinc-400">{clip.proof_of_humor}</p>
                    )}
                  </div>

                  {editingId === clip.id && (
                    <div className="mt-3 space-y-2 rounded-xl border border-zinc-800 bg-zinc-950 p-3 text-xs">
                      <div className="grid grid-cols-2 gap-2">
                        <label className="text-zinc-400">
                          Start (s)
                          <input
                            type="number"
                            step="0.5"
                            value={trimStart}
                            onChange={(e) => setTrimStart(Number(e.target.value))}
                            className="mt-1 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-white"
                          />
                        </label>
                        <label className="text-zinc-400">
                          End (s)
                          <input
                            type="number"
                            step="0.5"
                            value={trimEnd}
                            onChange={(e) => setTrimEnd(Number(e.target.value))}
                            className="mt-1 w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-white"
                          />
                        </label>
                      </div>
                      <input
                        type="text"
                        placeholder="Hook caption"
                        value={hookCaption}
                        onChange={(e) => setHookCaption(e.target.value)}
                        className="w-full rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-white"
                      />
                      <div className="flex items-center justify-between gap-2">
                        <select
                          value={captionStyle}
                          onChange={(e) => setCaptionStyle(e.target.value as CaptionStyle)}
                          className="rounded border border-zinc-700 bg-zinc-900 px-2 py-1 text-white"
                        >
                          <option value="bold_yellow">Bold Yellow Pop</option>
                          <option value="clean_white">Clean White</option>
                          <option value="none">No Captions</option>
                        </select>
                        <label className="flex items-center gap-1 text-zinc-300">
                          <input
                            type="checkbox"
                            checked={showHookBanner}
                            onChange={(e) => setShowHookBanner(e.target.checked)}
                          />
                          3s Banner
                        </label>
                      </div>
                      <button
                        onClick={() => handleRerender(clip.id)}
                        className="w-full rounded-lg bg-violet-600 py-1.5 font-semibold text-white hover:bg-violet-500"
                      >
                        Re-Render (1 credit)
                      </button>
                    </div>
                  )}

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
                        onClick={() => openEditor(clip)}
                        className="rounded-lg p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                        title="Trim & Caption Style"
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
            ))}
          </div>
        )}
      </main>
    </div>
  );
}
