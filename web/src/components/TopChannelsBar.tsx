"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Flame,
  Loader2,
  PlayCircle,
  Search,
  Star,
  Users,
  Video,
  X,
  Youtube,
} from "lucide-react";
import {
  ChannelCategory,
  fetchFeaturedYouTube,
  searchChannels,
  searchYouTubeVideos,
  StreamerSearchResult,
  TopChannel,
  YouTubeSearchResult,
  YouTubeShow,
} from "@/lib/api";

interface TopChannelsBarProps {
  channels: TopChannel[];
  loading: boolean;
  activeCategory: ChannelCategory;
  onCategoryChange: (cat: ChannelCategory) => void;
  onSelectChannel: (channel: TopChannel) => void;
  onSelectVod: (vodId: string, isLive?: boolean) => void;
}

const TWITCH_CATEGORIES: { id: ChannelCategory; label: string }[] = [
  { id: "all", label: "Trending" },
  { id: "irl", label: "IRL & Drama" },
  { id: "gaming", label: "Gaming & Esports" },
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
  const isYouTubeMode = activeCategory === "youtube";

  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchResults, setSearchResults] = useState<StreamerSearchResult[]>([]);
  const [ytResults, setYtResults] = useState<YouTubeSearchResult[]>([]);
  const [ytShows, setYtShows] = useState<YouTubeShow[]>([]);
  const [expandedStreamer, setExpandedStreamer] = useState<string | null>(null);
  const [pinned, setPinned] = useState<TopChannel[]>([]);

  const stripRef = useRef<HTMLDivElement>(null);
  const [isHovered, setIsHovered] = useState(false);

  useEffect(() => {
    try {
      const raw = localStorage.getItem(PINNED_KEY);
      if (raw) setPinned(JSON.parse(raw));
    } catch {
      // ignore
    }
    fetchFeaturedYouTube()
      .then(setYtShows)
      .catch(() => setYtShows([]));
  }, []);

  // Auto-scroll carousel smoothly until user hovers over it (keeps manual horizontal scroll)
  useEffect(() => {
    const el = stripRef.current;
    if (!el || isHovered || loading) return;
    const timer = window.setInterval(() => {
      if (!stripRef.current) return;
      const node = stripRef.current;
      const maxScroll = node.scrollWidth - node.clientWidth;
      if (maxScroll <= 4) return;
      if (node.scrollLeft >= maxScroll - 2) {
        node.scrollLeft = 0;
      } else {
        node.scrollLeft += 1;
      }
    }, 30);
    return () => window.clearInterval(timer);
  }, [isHovered, loading, activeCategory, channels.length, ytShows.length]);

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setSearchResults([]);
      setYtResults([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    const timer = setTimeout(() => {
      if (isYouTubeMode) {
        searchYouTubeVideos(trimmed)
          .then(setYtResults)
          .catch(() => setYtResults([]))
          .finally(() => setSearching(false));
      } else {
        searchChannels(trimmed)
          .then((res) => {
            setSearchResults(res);
            // Auto-expand first live or matching streamer so VODs are immediately visible
            if (res.length > 0) {
              setExpandedStreamer(res[0].login);
            }
          })
          .catch(() => setSearchResults([]))
          .finally(() => setSearching(false));
      }
    }, 350);
    return () => clearTimeout(timer);
  }, [query, isYouTubeMode]);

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

  const twitchOnlyChannels = [
    ...pinned,
    ...channels.filter((c) => !pinned.some((p) => p.login === c.login)),
  ].filter((c) => (c.category || "irl") !== "podcast");

  const visibleTwitchChannels =
    activeCategory === "all"
      ? twitchOnlyChannels
      : twitchOnlyChannels.filter((c) => (c.category || "irl") === activeCategory);

  return (
    <div className="space-y-3 rounded-[18px] border border-border-subtle bg-surface p-4 sm:p-5">
      {/* Header + Platform/Category Tabs + Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="mr-1 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
            <Flame className="h-3.5 w-3.5 text-cyan-400" />
            <span>Discover</span>
          </div>

          {/* Twitch Section Tabs */}
          <div className="flex flex-wrap items-center gap-1.5">
            {TWITCH_CATEGORIES.map((cat) => {
              const active = activeCategory === cat.id;
              return (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => {
                    onCategoryChange(cat.id);
                    setQuery("");
                  }}
                  className={`h-9 rounded-[10px] px-3 text-xs font-semibold transition ${
                    active
                      ? "bg-accent text-bg"
                      : "border border-border-strong bg-surface-sunken text-text-secondary hover:border-accent/50 hover:text-text"
                  }`}
                >
                  {cat.label}
                </button>
              );
            })}
          </div>

          <span className="hidden h-4 w-px bg-zinc-800 sm:inline-block" />

          {/* Separate YouTube Section Tab */}
          <button
            type="button"
            onClick={() => {
              onCategoryChange("youtube");
              setQuery("");
            }}
            className={`inline-flex h-9 items-center gap-1.5 rounded-[10px] px-3 text-xs font-semibold transition ${
              isYouTubeMode
                ? "bg-accent text-bg"
                : "border border-border-strong bg-surface-sunken text-text-secondary hover:border-accent/50 hover:text-text"
            }`}
          >
            <Youtube className="h-3.5 w-3.5" />
            <span>YouTube · Podcasts & Longform</span>
          </button>
        </div>

        {/* Platform-Aware Search Box */}
        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-zinc-500" />
          <input
            type="text"
            placeholder={
              isYouTubeMode
                ? "Search YouTube podcasts & videos..."
                : "Search any Twitch streamer or VOD..."
            }
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setExpandedStreamer(null);
            }}
            className="h-11 w-full rounded-[12px] border border-border-strong bg-surface-sunken py-2 pl-8 pr-8 text-xs text-text placeholder-text-muted focus:border-accent focus:outline-none"
          />
          {searching ? (
            <Loader2 className="absolute right-2.5 top-2.5 h-3.5 w-3.5 animate-spin text-cyan-400" />
          ) : query ? (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setSearchResults([]);
                setYtResults([]);
                setExpandedStreamer(null);
              }}
              className="absolute right-2.5 top-2.5 text-zinc-500 hover:text-white"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          ) : null}

          {/* Twitch Search Results Dropdown */}
          {!isYouTubeMode && query.trim().length >= 2 && (searchResults.length > 0 || !searching) && (
            <div className="absolute right-0 z-30 mt-1.5 w-full min-w-[320px] rounded-xl border border-zinc-800 bg-zinc-950 p-2 shadow-2xl">
              {searchResults.length === 0 && !searching ? (
                <div className="px-2 py-3 text-center text-xs text-zinc-500">
                  No streamers with live stream or recent VODs found.
                </div>
              ) : (
                <div className="max-h-80 space-y-1.5 overflow-y-auto">
                  {searchResults.map((s) => {
                    const isPinned = pinned.some((p) => p.login === s.login);
                    const isExpanded = expandedStreamer === s.login;
                    return (
                      <div
                        key={s.login}
                        className="rounded-lg border border-zinc-900 bg-zinc-900/50 p-2"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            onClick={() => setExpandedStreamer(isExpanded ? null : s.login)}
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
                                  ? `${s.viewer_count.toLocaleString()} viewers · ${s.recent_vods.length} VODs`
                                  : `${s.recent_vods.length} recent VODs`}
                              </div>
                            </div>
                          </button>

                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => setExpandedStreamer(isExpanded ? null : s.login)}
                              className="rounded p-1 text-zinc-400 hover:text-white"
                              title="Show live & VOD options"
                            >
                              {isExpanded ? (
                                <ChevronUp className="h-3.5 w-3.5" />
                              ) : (
                                <ChevronDown className="h-3.5 w-3.5" />
                              )}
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
                                  <Video className="h-3 w-3 shrink-0 text-cyan-400" />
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

          {/* YouTube Search Results Dropdown */}
          {isYouTubeMode && query.trim().length >= 2 && (ytResults.length > 0 || !searching) && (
            <div className="absolute right-0 z-30 mt-1.5 w-full min-w-[340px] rounded-xl border border-zinc-800 bg-zinc-950 p-2 shadow-2xl">
              {ytResults.length === 0 && !searching ? (
                <div className="px-2 py-3 text-center text-xs text-zinc-500">
                  No YouTube videos found for &ldquo;{query.trim()}&rdquo;.
                </div>
              ) : (
                <div className="max-h-80 space-y-1.5 overflow-y-auto">
                  {ytResults.map((v) => (
                    <button
                      key={v.id}
                      type="button"
                      onClick={() => {
                        onSelectVod(v.url, false);
                        setQuery("");
                      }}
                      className="flex w-full items-center gap-2.5 rounded-lg border border-zinc-900 bg-zinc-900/50 p-2 text-left transition hover:border-red-500/50 hover:bg-zinc-900"
                    >
                      {v.thumbnail ? (
                        <img
                          src={v.thumbnail}
                          alt={v.title}
                          className="h-10 w-16 shrink-0 rounded object-cover"
                        />
                      ) : (
                        <div className="flex h-10 w-16 shrink-0 items-center justify-center rounded bg-zinc-800">
                          <PlayCircle className="h-4 w-4 text-red-400" />
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-xs font-semibold text-white">{v.title}</div>
                        <div className="mt-0.5 flex items-center gap-2 text-[10px] text-zinc-400">
                          <span className="truncate">{v.channel}</span>
                          {v.duration_seconds > 0 && (
                            <span className="shrink-0 font-mono text-zinc-500">
                              {fmtHours(v.duration_seconds)}
                            </span>
                          )}
                        </div>
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Auto-Scrolling Carousel (Pauses on Hover, Keeps Manual Horizontal Scroll) */}
      {isYouTubeMode ? (
        <div
          ref={stripRef}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
          className="flex gap-2.5 overflow-x-auto pb-1"
        >
          {ytShows.map((show) => (
            <button
              key={show.id}
              type="button"
              onClick={() => setQuery(show.query)}
              className="group flex shrink-0 items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-left transition hover:border-red-500/70 hover:bg-zinc-900"
            >
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-red-500/15 text-red-400">
                <Youtube className="h-4 w-4" />
              </div>
              <div className="min-w-[140px] max-w-[190px]">
                <div className="truncate text-sm font-semibold text-white group-hover:text-red-300">
                  {show.channel}
                </div>
                <div className="mt-0.5 truncate text-[11px] text-zinc-400">
                  {show.description}
                </div>
              </div>
            </button>
          ))}
        </div>
      ) : loading ? (
        <div className="flex gap-3 overflow-x-auto pb-1">
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className="h-16 w-48 shrink-0 animate-pulse rounded-xl border border-zinc-800 bg-zinc-900/60"
            />
          ))}
        </div>
      ) : visibleTwitchChannels.length === 0 ? null : (
        <div
          ref={stripRef}
          onMouseEnter={() => setIsHovered(true)}
          onMouseLeave={() => setIsHovered(false)}
          className="flex gap-2.5 overflow-x-auto pb-1"
        >
          {visibleTwitchChannels.map((ch) => (
            <button
              key={ch.login}
              type="button"
              onClick={() => onSelectChannel(ch)}
              className="group flex shrink-0 items-center gap-3 rounded-xl border border-zinc-800 bg-zinc-900/70 px-3 py-2 text-left transition hover:border-cyan-500/70 hover:bg-zinc-900"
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
                  <span className="truncate text-sm font-semibold text-white group-hover:text-cyan-300">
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
