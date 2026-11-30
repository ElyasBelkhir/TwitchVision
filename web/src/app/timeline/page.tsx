"use client";

import Link from "next/link";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { HypeMoment } from "@/lib/api";
import { HypeTimeline } from "@/components/HypeTimeline";

const DEMO_MOMENTS: HypeMoment[] = [
  {
    start_time: 2110,
    end_time: 2155,
    peak_time: 2132,
    chat_velocity: 4.8,
    velocity_zscore: 4.9,
    top_emotes: ["KEKW", "Raid"],
    composite_score: 0.78,
  },
  {
    start_time: 5780,
    end_time: 5825,
    peak_time: 5800,
    chat_velocity: 6.4,
    velocity_zscore: 6.1,
    top_emotes: ["OMEGALUL", "LUL"],
    composite_score: 0.91,
  },
  {
    start_time: 7351,
    end_time: 7396,
    peak_time: 7370,
    chat_velocity: 4.1,
    velocity_zscore: 4.2,
    top_emotes: ["Pog", "monkaS"],
    composite_score: 0.71,
  },
  {
    start_time: 9667,
    end_time: 9712,
    peak_time: 9689,
    chat_velocity: 8.2,
    velocity_zscore: 7.4,
    top_emotes: ["CLIP IT", "KEKW"],
    composite_score: 0.97,
  },
  {
    start_time: 14324,
    end_time: 14369,
    peak_time: 14345,
    chat_velocity: 5.9,
    velocity_zscore: 5.6,
    top_emotes: ["CLIP IT", "ICANT"],
    composite_score: 0.86,
  },
];

export default function TimelineScreenPage() {
  return (
    <div className="min-h-screen bg-bg text-text-primary">
      {/* Top Bar matching 02-timeline.png */}
      <header className="border-b border-border-subtle bg-bg-sidebar px-6 py-4">
        <div className="mx-auto flex max-w-[1360px] flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Link
              href="/"
              className="flex h-11 w-11 items-center justify-center rounded-[10px] border border-border-strong text-text-secondary transition hover:text-text-primary"
              title="Back to Studio"
            >
              <ArrowLeft className="h-4 w-4" />
            </Link>
            <div>
              <h1 className="font-display text-lg font-bold tracking-tight text-text-primary">
                Druski | This Past Weekend w/ Theo Von #489
              </h1>
              <p className="font-mono text-xs text-text-muted">
                Twitch · 4:12:08 · analyzed chat + audio
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <Link
              href="/"
              className="inline-flex h-11 items-center rounded-[12px] border border-border-strong px-4 text-sm font-medium text-text-primary transition hover:bg-surface"
            >
              Re-tune sensitivity
            </Link>
            <Link
              href="/clips"
              className="inline-flex h-11 items-center gap-2 rounded-[12px] bg-hype px-5 text-sm font-semibold text-bg transition hover:opacity-90"
            >
              <span>Review 12 clips</span>
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-[1360px] px-6 py-6">
        <HypeTimeline
          durationSeconds={15128}
          moments={DEMO_MOMENTS}
          title="Druski | This Past Weekend w/ Theo Von #489"
          channel="Twitch"
        />
      </main>
    </div>
  );
}
