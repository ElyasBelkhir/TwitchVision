"use client";

import { useEffect, useState } from "react";
import { Flame, Loader2, Search, Star, Users, Video, X } from "lucide-react";
import {
  ChannelCategory,
  searchChannels,
  StreamerSearchResult,
  TopChannel,
} from "@/lib/api";

interface TopChannelsBarProps {
  channels: TopChannel[];
  loading: boolean;
  activeCategory: ChannelCategory;
  onCategoryChange: (cat: ChannelCategory) => void;
  onSelectChannel: (channel: TopChannel) => void;
  onSelectVod: (vodId: string, isLive?: boolean) => void;
}

const CATEGORIES: { id: ChannelCategory; label: string }[] = [
  { id: "all", label: "Trending" },
  { id: "irl", label: "IRL & Drama" },
  { id: "gaming", label: "Gaming & Esports" },
  { id: "podcast", label: "Podcasts & Longform" },
];

const PINNED_KEY = "tv_pinned_channels";

function fmtHours(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

export function TopChannelsBar({
  channels,
  loading,
  activeCategory,
  onCategoryChange,
  onSelectChannel,
  onSelectVod,
}: TopChannelsBarProps) {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchResults, setSearchResults] = useState<StreamerSearchResult[]>([]);
  const [expandedStreamer, setExpandedStreamer] = useState<StreamerSearchResult | null>(null);
  const [pinned, setPinned] = useState<TopChannel[]>([]);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(PINNED_KEY);
      if (raw) setPinned(JSON.parse(raw));
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setSearchResults([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    const timer = setTimeout(() => {
      searchChannels(trimmed)
        .then(setSearchResults)
        .catch(() => setSearchResults([]))
        .finally(() => setSearching(false));
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  function togglePin(ch: TopChannel) {
    setPinned((prev) => {
      const exists = prev.some((p) => p.login === ch.login);
      const next = exists ? prev.filter((p) => p.login !== ch.login) : [ch, ...prev].slice(0, 8);
      try {
        localStorage.setItem(PINNED_KEY, JSON.stringify(next));
      } catch {
        // ignore
      }
      return next;
    });
  }

  function toTopChannel(s: StreamerSearchResult): TopChannel {
    const firstVod = s.recent_vods[0];
    return {
      login: s.login,
      display_name: s.display_name,
      avatar_url: s.avatar_url,
      category: "irl",
      is_live: s.is_live,
      viewer_count: s.viewer_count,
      latest_vod_id: firstVod?.id || null,
      latest_vod_title: s.stream_title || firstVod?.title || "",
      latest_vod_duration: firstVod?.duration_seconds || 0,
    };
  }

  const combinedChannels = [
    ...pinned,
    ...channels.filter((c) => !pinned.some((p) => p.login === c.login)),
  ];

  const visibleChannels =
    activeCategory === "all"
      ? combinedChannels
      : combinedChannels.filter((c) => (c.category || "irl") === activeCategory);

  return (
    <div className="space-y-3">
      {/* Header + Category Tabs + Streamer Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
            <Flame className="h-3.5 w-3.5 text-violet-400" />
            <span>Discover</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {CATEGORIES.map((cat) => {
              const active = activeCategory === cat.id;
              return (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => onCategoryChange(cat.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                    active
                      ? "bg-violet-600 text-white"
                      : "border border-zinc-800 bg-zinc-900/70 text-zinc-300 hover:border-zinc-700 hover:text-white"
                  }`}
                >
                  {cat.label}
                </button>
              );
            })}
          </div>
        </div>

        {/* Streamer Search Box */}
        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            placeholder="Search any Twitch streamer..."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setExpandedStreamer(null);
            }}
            className="w-full rounded-xl border border-zinc-800 bg-zinc-950 py-2 pl-8 pr-8 text-xs text-white placeholder-zinc-500 focus:border-violet-500 focus:outline-none"
          />
          {searching ? (
            <Loader2 className="absolute right-2.5 top-2.5 h-3.5 w-3.5 animate-spin text-violet-400" />
          ) : query ? (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setSearchResults([]);
                setExpandedStreamer(null);
              }}
              className="absolute right-2.5 top-2.5 text-zinc-500 hover:text-white"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}

          {/* Search Results Dropdown */}
          {query.trim().length >= 2 && (searchResults.length > 0 || !searching) && (
            <div className="absolute right-0 z-30 mt-1.5 w-full min-w-[300px] rounded-xl border border-zinc-800 bg-zinc-950 p-2 shadow-2xl">
              {searchResults.length === 0 && !searching ? (
                <div className="px-2 py-3 text-center text-xs text-zinc-500">
                  No streamers with live stream or recent VODs found.
                </div>
              ) : (
                <div className="max-h-80 space-y-1 overflow-y-auto">
                  {searchResults.map((s) => {
                    const isPinned = pinned.some((p) => p.login === s.login);
                    const isExpanded = expandedStreamer?.login === s.login;
                    return (
                      <div
                        key={s.login}
                        className="rounded-lg border border-zinc-900 bg-zinc-900/50 p-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => setExpandedStreamer(isExpanded ? null : s)}
                            className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                          >
                            {s.avatar_url ? (
                              <img
                                src={s.avatar_url}
                                alt={s.display_name}
                                className="h-8 w-8 shrink-0 rounded-full object-cover"
                              />
                            ) : (
                              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-zinc-800 text-xs font-bold text-zinc-300">
                                {s.display_name.slice(0, 2).toUpperCase()}
                              </div>
                            )}
                            <div className="min-w-0">
                              <div className="flex items-center gap-1.5">
                                <span className="truncate text-xs font-semibold text-white">
                                  {s.display_name}
                                </span>
                                {s.is_live && (
                                  <span className="rounded bg-red-500/20 px-1 py-0.5 text-[9px] font-bold text-red-400">
                                    LIVE
                                  </span>
                                )}
                              </div>
                              <div className="truncate text-[10px] text-zinc-400">
                                {s.is_live
                                  ? `${s.viewer_count.toLocaleString()} viewers · ${s.game_name || "Live"}`
                                  : `${s.recent_vods.length} recent VODs`}
                              </div>
                            </div>
                          </button>

                          <button
                            type="button"
                            onClick={() => togglePin(toTopChannel(s))}
                            className={`rounded p-1 transition ${
                              isPinned
                                ? "text-amber-400"
                                : "text-zinc-500 hover:text-zinc-200"
                            }`}
                            title={isPinned ? "Unpin streamer" : "Pin to hotbar"}
                          >
                            <Star className={`h-3.5 w-3.5 ${isPinned ? "fill-amber-400" : ""}`} />
                          </button>
                        </div>

                        {isExpanded && (
                          <div className="mt-2 space-y-1 border-t border-zinc-800 pt-2">
                            {s.is_live && (
                              <button
                                type="button"
                                onClick={() => {
                                  onSelectVod(`https://www.twitch.tv/${s.login}`, true);
                                  setQuery("");
                                  setExpandedStreamer(null);
                                }}
                                className="flex w-full items-center justify-between rounded-md bg-red-500/15 px-2 py-1.5 text-[11px] font-semibold text-red-300 hover:bg-red-500/25"
                              >
                                <span>Clip Live Stream (Last 30m)</span>
                                <span>LIVE</span>
                              </button>
                            )}
                            {s.recent_vods.map((v) => (
                              <button
                                key={v.id}
                                type="button"
                                onClick={() => {
                                  onSelectVod(`https://www.twitch.tv/videos/${v.id}`, false);
                                  setQuery("");
                                  setExpandedStreamer(null);
                                }}
                                className="flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-[11px] text-zinc-300 hover:bg-zinc-800"
                              >
                                <span className="flex min-w-0 items-center gap-1.5">
                                  <Video className="h-3 w-3 shrink-0 text-violet-400" />
                                  <span className="truncate">{v.title}</span>
                                </span>
                                <span className="shrink-0 text-[10px] text-zinc-500">
                                  {fmtHours(v.duration_seconds)}
                                </span>
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Hotbar Strip */}
      {loading ? (
        <div className="flex gap-3 overflow-x-auto pb-1">
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className="h-16 w-48 shrink-0 animate-pulse rounded-xl border border-zinc-800 bg-zinc-900/60"
            />
          ))}
        </div>
      ) : visibleChannels.length === 0 ? null : (
        <div className="flex gap-2.5 overflow-x-auto pb-1">
          {visibleChannels.map((ch) => (
            <button
              key={ch.login}
              type="button"
              onClick={() => onSelectChannel(ch)}
              className="group flex shrink-0 items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-left transition hover:border-violet-500/70 hover:bg-zinc-900"
            >
              {ch.avatar_url ? (
                <img
                  src={ch.avatar_url}
                  alt={ch.display_name}
                  className="h-9 w-9 rounded-full border border-zinc-700 object-cover"
                />
              ) : (
                <div className="flex h-9 w-9 items-center justify-center rounded-full bg-zinc-800 text-xs font-bold text-zinc-300">
                  {ch.display_name.slice(0, 2).toUpperCase()}
                </div>
              )}

              <div className="min-w-[115px] max-w-[165px]">
                <div className="flex items-center gap-1.5">
                  <span className="truncate text-sm font-semibold text-white group-hover:text-violet-300">
                    {ch.display_name}
                  </span>
                  {ch.is_live && (
                    <span className="rounded bg-red-500/20 px-1.5 py-0.5 text-[9px] font-bold uppercase text-red-400">
                      LIVE
                    </span>
                  )}
                </div>
                <div className="mt-0.5 flex items-center gap-1.5 text-[11px] text-zinc-400">
                  {ch.is_live ? (
                    <>
                      <Users className="h-3 w-3 text-red-400" />
                      <span>{ch.viewer_count.toLocaleString()}</span>
                    </>
                  ) : (
                    <span>Latest VOD · {fmtHours(ch.latest_vod_duration)}</span>
                  )}
                </div>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
