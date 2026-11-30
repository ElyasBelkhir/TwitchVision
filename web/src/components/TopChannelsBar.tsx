"use client";

import { Flame, Users } from "lucide-react";
import { TopChannel } from "@/lib/api";

interface TopChannelsBarProps {
  channels: TopChannel[];
  loading: boolean;
  onSelect: (channel: TopChannel) => void;
}

function fmtHours(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

export function TopChannelsBar({ channels, loading, onSelect }: TopChannelsBarProps) {
  if (loading) {
    return (
      <div className="flex gap-3 overflow-x-auto pb-1">
        {Array.from({ length: 5 }).map((_, i) => (
          <div
            key={i}
            className="h-16 w-48 shrink-0 animate-pulse rounded-xl border border-zinc-800 bg-zinc-900/60"
          />
        ))}
      </div>
    );
  }

  if (channels.length === 0) return null;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
        <Flame className="h-3.5 w-3.5 text-violet-400" />
        <span>1-Click Top Twitch Channels</span>
      </div>
      <div className="flex gap-2.5 overflow-x-auto pb-1">
        {channels.map((ch) => (
          <button
            key={ch.login}
            type="button"
            onClick={() => onSelect(ch)}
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
    </div>
  );
}
