"use client";

import { useEffect, useState } from "react";
import { Plus, Radio, Trash2 } from "lucide-react";
import {
  addWatchChannel,
  AIMode,
  fetchWatchlist,
  hasAccount,
  loadSession,
  PromptPreset,
  removeWatchChannel,
  UserProfile,
  WatchItem,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";

export default function WatchlistPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [items, setItems] = useState<WatchItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [channel, setChannel] = useState("");
  const [preset, setPreset] = useState<PromptPreset>("funniest");
  const [aiMode, setAiMode] = useState<AIMode>("standard");
  const [maxClips, setMaxClips] = useState(3);
  const [discordWebhook, setDiscordWebhook] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    loadSession()
      .then(async (u) => {
        setUser(u);
        if (hasAccount(u)) setItems(await fetchWatchlist());
      })
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Could not load your channels")
      )
      .finally(() => setLoading(false));
  }, []);

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault();
    if (!channel.trim()) return;
    setError("");
    try {
      await addWatchChannel({
        channel: channel.trim(),
        preset,
        ai_mode: aiMode,
        max_clips_per_stream: maxClips,
        discord_webhook_url: discordWebhook.trim() || undefined,
      });
      setChannel("");
      setDiscordWebhook("");
      const updated = await fetchWatchlist();
      setItems(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add channel");
    }
  }

  async function handleRemove(id: string) {
    await removeWatchChannel(id);
    setItems((prev) => prev.filter((x) => x.id !== id));
  }

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="mx-auto max-w-4xl px-4 py-8 space-y-6">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Radio className="h-5 w-5 text-red-400" />
            <span>Channels</span>
          </h1>
          <p className="mt-1 text-sm text-zinc-400">
            Add a Twitch channel and we make clips each time it goes live. Clips show up in My clips, and in Discord if you add a webhook.
          </p>
        </div>

        {loading ? null : !hasAccount(user) ? (
          <AuthGate
            title="Sign in to add a channel"
            description="Automatic clips run while you're away, so they need an account. Making clips from a link doesn't."
            onSuccess={(u) => {
              setUser(u);
              fetchWatchlist().then(setItems).catch(() => {});
            }}
          />
        ) : (
          <>
            <form
              onSubmit={handleAdd}
              className="rounded-2xl border border-zinc-800 bg-zinc-900/70 p-5 space-y-4"
            >
              <div className="grid gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  required
                  placeholder="Twitch channel (e.g. tarik or twitch.tv/tarik)"
                  value={channel}
                  onChange={(e) => setChannel(e.target.value)}
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3.5 py-2.5 text-sm text-white"
                />
                <input
                  type="url"
                  placeholder="Optional Discord webhook URL"
                  value={discordWebhook}
                  onChange={(e) => setDiscordWebhook(e.target.value)}
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3.5 py-2.5 text-sm text-white"
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <select
                  value={preset}
                  onChange={(e) => setPreset(e.target.value as PromptPreset)}
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                >
                  <option value="funniest">Funniest Moments</option>
                  <option value="hype_plays">Hype & Clutches</option>
                  <option value="rage_fails">Rage & Salt</option>
                  <option value="stories_takes">Stories & Takes</option>
                </select>
                <select
                  value={aiMode}
                  onChange={(e) => setAiMode(e.target.value as AIMode)}
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                >
                  <option value="standard">Standard AI</option>
                  <option value="pro">Pro Judge</option>
                </select>
                <select
                  value={maxClips}
                  onChange={(e) => setMaxClips(Number(e.target.value))}
                  className="rounded-xl border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-white"
                >
                  <option value={2}>Max 2 clips/stream</option>
                  <option value={3}>Max 3 clips/stream</option>
                  <option value={5}>Max 5 clips/stream</option>
                </select>
              </div>

              {error && <p className="text-xs text-red-400">{error}</p>}

              <button
                type="submit"
                className="flex items-center gap-2 rounded-xl bg-cyan-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500"
              >
                <Plus className="h-4 w-4" />
                <span>Add channel</span>
              </button>
            </form>

            <div className="space-y-3">
              {items.map((w) => (
                <div
                  key={w.id}
                  className="flex items-center justify-between rounded-2xl border border-zinc-800 bg-zinc-900/60 px-5 py-4"
                >
                  <div>
                    <div className="font-semibold text-white">@{w.channel_login}</div>
                    <div className="text-xs text-zinc-400">
                      Preset: {w.preset} · Max {w.max_clips_per_stream} clips · {w.cooldown_minutes}m cooldown
                    </div>
                  </div>
                  <button
                    onClick={() => handleRemove(w.id)}
                    className="rounded-lg p-2 text-zinc-400 hover:bg-zinc-800 hover:text-red-400"
                    title="Remove"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          </>
        )}
      </main>
    </div>
  );
}
