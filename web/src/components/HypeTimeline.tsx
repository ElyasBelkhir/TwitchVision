"use client";

import { useState } from "react";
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
  const [selectedIdx, setSelectedIdx] = useState<number>(0);
  const active = moments[selectedIdx] ?? null;

  return (
    <div className="rounded-2xl border border-zinc-800 bg-zinc-900/60 p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Flame className="h-4 w-4 text-amber-400" />
          <h3 className="text-sm font-semibold text-white">
            Chat Hype Timeline ({moments.length} spikes detected)
          </h3>
        </div>
        <span className="text-xs text-zinc-400">VOD Length: {fmtTime(safeDur)}</span>
      </div>

      {/* Clickable Visual Spike Bar */}
      <div className="relative h-16 w-full overflow-hidden rounded-xl border border-zinc-800 bg-zinc-950">
        {moments.map((m, idx) => {
          const leftPct = Math.min(98, Math.max(1, (m.peak_time / safeDur) * 100));
          const heightPct = Math.min(100, Math.max(25, m.composite_score * 100));
          const isSelected = idx === selectedIdx;
          return (
            <button
              key={`${m.peak_time}-${idx}`}
              type="button"
              onClick={() => setSelectedIdx(idx)}
              title={`${fmtTime(m.peak_time)} | z=${m.velocity_zscore.toFixed(1)} | ${m.top_emotes.join(", ")}`}
              style={{ left: `${leftPct}%`, height: `${heightPct}%` }}
              className={`absolute bottom-0 w-2 -translate-x-1/2 rounded-t transition ${
                isSelected
                  ? "bg-amber-400 ring-2 ring-amber-300/60"
                  : "bg-gradient-to-t from-violet-600 to-amber-400 opacity-75 hover:opacity-100"
              }`}
            />
          );
        })}
      </div>

      {active && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-violet-500/30 bg-violet-500/10 px-3.5 py-2 text-xs">
          <div>
            <span className="font-semibold text-violet-200">Selected Peak:</span>{" "}
            <span className="font-mono font-bold text-white">{fmtTime(active.peak_time)}</span>
            <span className="ml-2 text-zinc-300">
              z={active.velocity_zscore.toFixed(1)} · {active.chat_velocity.toFixed(1)} msg/s
            </span>
          </div>
          <div className="flex gap-1">
            {active.top_emotes.slice(0, 4).map((e) => (
              <span
                key={e}
                className="rounded bg-zinc-900 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300"
              >
                {e}
              </span>
            ))}
          </div>
        </div>
      )}

      {/* Top Peaks List */}
      <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {moments.slice(0, 6).map((m, i) => (
          <button
            key={i}
            type="button"
            onClick={() => setSelectedIdx(i)}
            className={`flex items-center justify-between rounded-xl border px-3 py-2 text-xs transition ${
              i === selectedIdx
                ? "border-violet-500 bg-violet-500/15"
                : "border-zinc-800/80 bg-zinc-950/70 hover:border-zinc-700"
            }`}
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
          </button>
        ))}
      </div>
    </div>
  );
}
