"use client";

import { Flame } from "lucide-react";
import { HypeMoment } from "@/lib/api";

interface HypeTimelineProps {
  durationSeconds: number;
  moments: HypeMoment[];
}

function fmtTime(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function HypeTimeline({ durationSeconds, moments }: HypeTimelineProps) {
  const safeDur = Math.max(1, durationSeconds);

  return (
    <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Flame className="h-4 w-4 text-amber-400" />
          <h3 className="text-sm font-semibold text-white">
            Chat Hype Timeline ({moments.length} spikes detected)
          </h3>
        </div>
        <span className="text-xs text-zinc-400">VOD Length: {fmtTime(safeDur)}</span>
      </div>

      {/* Visual Spike Bar */}
      <div className="relative h-14 w-full overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950">
        {moments.map((m, idx) => {
          const leftPct = Math.min(98, Math.max(0, (m.peak_time / safeDur) * 100));
          const heightPct = Math.min(100, Math.max(25, m.composite_score * 100));
          return (
            <div
              key={`${m.peak_time}-${idx}`}
              title={`${fmtTime(m.peak_time)} | z=${m.velocity_zscore.toFixed(1)} | ${m.top_emotes.join(", ")}`}
              style={{ left: `${leftPct}%`, height: `${heightPct}%` }}
              className="absolute bottom-0 w-1.5 -translate-x-1/2 rounded-t bg-gradient-to-t from-violet-600 to-amber-400 opacity-85"
            />
          );
        })}
      </div>

      {/* Top Peaks List */}
      <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {moments.slice(0, 6).map((m, i) => (
          <div
            key={i}
            className="flex items-center justify-between rounded-xl border border-zinc-800/80 bg-zinc-950/70 px-3 py-2 text-xs"
          >
            <div>
              <span className="font-mono font-semibold text-violet-300">
                {fmtTime(m.peak_time)}
              </span>
              <span className="ml-2 text-zinc-400">z={m.velocity_zscore.toFixed(1)}</span>
            </div>
            <div className="flex gap-1">
              {m.top_emotes.slice(0, 2).map((e) => (
                <span
                  key={e}
                  className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] font-medium text-zinc-200"
                >
                  {e}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
