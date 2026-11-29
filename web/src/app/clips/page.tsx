"use client";

import { useEffect, useState } from "react";
import { Download, ThumbsDown, ThumbsUp } from "lucide-react";
import {
  ClipItem,
  fetchClips,
  fetchMe,
  getStoredToken,
  sendClipFeedback,
  UserProfile,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";

export default function ClipsPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [loading, setLoading] = useState(true);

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

  return (
    <div className="min-h-screen bg-zinc-950">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-6xl px-4 py-8">
        <h1 className="text-2xl font-bold text-white">Your Generated Clips</h1>
        <p className="mt-1 text-sm text-zinc-400">
          Vertical 1080x1920 renders with AI scorecards and proof-of-humor reasoning.
        </p>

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
            No clips generated yet. Head to the Studio to clip your first Twitch VOD!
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

                  <div className="mt-4 flex items-center justify-between border-t border-zinc-800 pt-3">
                    <div className="flex gap-1.5">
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
                    </div>

                    <a
                      href={clip.video_url}
                      download
                      className="flex items-center gap-1.5 rounded-lg bg-zinc-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-zinc-700"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>Download MP4</span>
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
