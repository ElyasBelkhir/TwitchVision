"use client";

import { useMemo } from "react";
import Link from "next/link";
import { ArrowRight, BarChart2 } from "lucide-react";
import { HypeMoment } from "@/lib/api";

interface SampleClip {
  id: string;
  rank: number;
  start_time: number;
  end_time: number;
  overall_score: number;
  hook_caption: string;
  reason: string;
}

export interface SampleResult {
  vod_title: string;
  channel: string;
  duration_seconds: number;
  hype_moments: HypeMoment[];
  clips: SampleClip[];
}

function fmtHMS(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export function SampleResultView({ data }: { data: SampleResult }) {
  const safeDur = Math.max(data.duration_seconds || 1, 1);
  const bars = useMemo(() => {
    const count = 64;
    const step = safeDur / count;
    const moments = data.hype_moments || [];
    const clips = data.clips || [];
    return Array.from({ length: count }, (_, i) => {
      const t = (i + 0.5) * step;
      let isSpike = false;
      let h = 16 + ((i * 7) % 18);

      for (const m of moments) {
        if (t >= m.start_time - step * 1.5 && t <= m.end_time + step * 1.5) {
          isSpike = true;
          h = Math.max(h, Math.min(100, Math.round((m.composite_score || 0.75) * 100)));
        }
      }
      if (!moments.length) {
        for (const c of clips) {
          if (t >= c.start_time - step * 1.5 && t <= c.end_time + step * 1.5) {
            isSpike = true;
            h = Math.max(h, Math.min(100, Math.round((c.overall_score || 8) * 10)));
          }
        }
      }
      return { h, isSpike };
    });
  }, [data.hype_moments, data.clips, safeDur]);

  const totalCount = data.clips.length || data.hype_moments.length;

  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Top Bar */}
      <header className="border-b border-border bg-bg-raised px-5 py-3.5 sm:px-8">
        <div className="mx-auto flex max-w-[1200px] items-center justify-between gap-4">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-bg">
              <BarChart2 className="h-4 w-4 stroke-[2.5]" />
            </span>
            <span className="font-display text-base font-bold tracking-tight text-text">
              TwitchVision
            </span>
          </Link>

          <Link
            href="/app"
            className="inline-flex h-10 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg transition hover:bg-accent-hover"
          >
            Make my clips
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-[1200px] px-5 py-8 sm:px-8">
        <div className="grid gap-8 lg:grid-cols-[1fr_340px]">
          {/* Left Column: Summary, Timeline, and 9:16 Clip Cards */}
          <div className="space-y-6">
            <div>
              <div className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-accent">
                EXAMPLE RESULT
              </div>
              <h1 className="mt-2 font-display text-[clamp(24px,3.2vw,36px)] font-bold leading-tight tracking-tight text-text">
                {`We found ${totalCount} hype moments in ${data.vod_title}`}
              </h1>
              <p className="mt-1.5 font-mono text-xs text-text-muted">
                {data.channel} · {fmtHMS(safeDur)} · chat + audio
              </p>
            </div>

            {/* Hype Timeline Bar Strip */}
            <div className="rounded-[16px] border border-border bg-surface p-4 sm:p-5">
              <div className="flex h-24 items-end gap-[2px] border-b border-border pb-2.5">
                {bars.map((b, i) => (
                  <div
                    key={i}
                    className={`flex-1 rounded-t-[2px] ${
                      b.isSpike ? "bg-accent" : "bg-bar-idle"
                    }`}
                    style={{ height: `${b.h}%` }}
                  />
                ))}
              </div>
              <div className="mt-2 flex justify-between font-mono text-[11px] text-text-muted">
                <span>0:00:00</span>
                <span>{fmtHMS(safeDur / 2)}</span>
                <span>{fmtHMS(safeDur)}</span>
              </div>
            </div>

            {/* 3-Column 9:16 Clip Grid */}
            <div className="grid gap-4 sm:grid-cols-2 md:grid-cols-3">
              {data.clips.map((clip) => {
                const rankLabel = String(clip.rank).padStart(2, "0");
                const score100 = Math.min(
                  100,
                  Math.max(1, Math.round(clip.overall_score <= 10 ? clip.overall_score * 10 : clip.overall_score))
                );

                return (
                  <div key={clip.id} className="space-y-2">
                    <div className="relative aspect-[9/16] overflow-hidden rounded-[16px] border border-border bg-surface">
                      {/* Rank Badge */}
                      <span
                        className="absolute left-3 top-3 z-20 rounded-[6px] px-2 py-0.5 font-display text-[11px] font-bold bg-accent text-bg"
                      >
                        {rankLabel}
                      </span>

                      <span className="flex h-full w-full items-center justify-center bg-surface-sunken px-4 text-center text-sm font-semibold text-text-secondary">
                        {clip.hook_caption}
                      </span>
                    </div>

                    <div className="space-y-0.5 px-0.5">
                      <div className="truncate text-xs font-medium text-text">
                        {clip.reason || clip.hook_caption || "Chat & audio spike"}
                      </div>
                      <div className="font-mono text-[11px] text-text-muted">
                        {fmtHMS(clip.start_time)} · score {score100}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right column */}
          <aside className="lg:sticky lg:top-6 lg:self-start">
              <div className="space-y-4 rounded-[18px] border border-border bg-surface p-6">
                <h2 className="font-display text-lg font-bold text-text">Try it on your stream</h2>
                <p className="text-sm text-text-muted">
                  This is an example of a finished result. Paste your own link to get clips you can
                  watch and download.
                </p>
                <Link
                  href="/app"
                  className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-[12px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover"
                >
                  <span>Make my clips</span>
                  <ArrowRight className="h-4 w-4" />
                </Link>
              </div>
          </aside>
        </div>
      </main>
    </div>
  );
}
