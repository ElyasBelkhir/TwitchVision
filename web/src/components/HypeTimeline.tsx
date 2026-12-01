"use client";

import { useEffect, useMemo, useState } from "react";
import { ExternalLink, Play } from "lucide-react";
import { HypeMoment } from "@/lib/api";

interface HypeTimelineProps {
  durationSeconds: number;
  moments: HypeMoment[];
  vodId?: string;
  title?: string;
  channel?: string;
  isLive?: boolean;
}

function fmtHMS(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function fmtTwitchTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const rem = s % 60;
  return `${h}h${m}m${rem}s`;
}

export function HypeTimeline({
  durationSeconds,
  moments,
  vodId,
  title = "VOD Preview",
  channel = "Twitch",
  isLive = false,
}: HypeTimelineProps) {
  const [playerActive, setPlayerActive] = useState(false);
  const [hostname, setHostname] = useState("localhost");

  useEffect(() => {
    setHostname(window.location.hostname || "localhost");
  }, []);
  const rankedMoments = useMemo(
    () =>
      moments
        .map((m, origIdx) => ({ m, origIdx }))
        .sort((a, b) => (b.m.composite_score || 0) - (a.m.composite_score || 0))
        .slice(0, 5),
    [moments]
  );

  const [selectedIdx, setSelectedIdx] = useState<number>(() => rankedMoments[0]?.origIdx ?? 0);

  const safeDur = Math.max(
    durationSeconds || 1,
    moments.reduce((acc, m) => Math.max(acc, m.end_time || m.peak_time + 15), 1)
  );

  const selected = moments[selectedIdx] || moments[0] || null;
  const selectedRank =
    rankedMoments.findIndex((r) => r.origIdx === selectedIdx) + 1 || 1;

  const startSec = selected ? Math.max(0, Math.floor(selected.start_time)) : 0;
  const isYt = Boolean(vodId && vodId.startsWith("yt_"));
  const embedUrl = useMemo(() => {
    if (isYt && vodId) {
      const ytId = vodId.slice(3);
      return `https://www.youtube.com/embed/${ytId}?start=${startSec}&autoplay=1`;
    }
    if (vodId && /^\d+$/.test(vodId)) {
      return `https://player.twitch.tv/?video=v${vodId}&time=${fmtTwitchTime(startSec)}&parent=${encodeURIComponent(hostname)}&autoplay=true`;
    }
    if (channel && channel !== "Twitch") {
      return `https://player.twitch.tv/?channel=${encodeURIComponent(channel)}&parent=${encodeURIComponent(hostname)}`;
    }
    return null;
  }, [isYt, vodId, startSec, hostname, channel]);

  const externalUrl = useMemo(() => {
    if (isYt && vodId) {
      return `https://www.youtube.com/watch?v=${vodId.slice(3)}&t=${startSec}s`;
    }
    if (vodId && /^\d+$/.test(vodId)) {
      return `https://www.twitch.tv/videos/${vodId}?t=${fmtTwitchTime(startSec)}`;
    }
    return channel && channel !== "Twitch"
      ? `https://www.twitch.tv/${encodeURIComponent(channel)}`
      : null;
  }, [isYt, vodId, startSec, channel]);

  // Build 76 evenly-spaced timeline buckets across safeDur
  const buckets = useMemo(() => {
    const count = 76;
    const step = safeDur / count;
    return Array.from({ length: count }, (_, i) => {
      const tMid = (i + 0.5) * step;
      let matchedIdx = -1;
      let peakIntensity = 0;

      for (let j = 0; j < moments.length; j++) {
        const m = moments[j];
        const padStart = Math.max(0, m.start_time - step * 2.2);
        const padEnd = Math.min(safeDur, m.end_time + step * 2.2);
        if (tMid >= padStart && tMid <= padEnd) {
          const dist = Math.abs(tMid - m.peak_time) / Math.max(step * 2.8, (padEnd - padStart) / 2);
          const shape = Math.max(0.45, 1 - dist * 0.55);
          const scoreFactor = Math.min(1, Math.max(0.5, (m.composite_score || 0.7) * shape));
          if (scoreFactor > peakIntensity) {
            peakIntensity = scoreFactor;
            matchedIdx = j;
          }
        }
      }

      // Deterministic subtle baseline texture outside detected clips
      const baseWave = 0.14 + ((Math.sin(i * 1.7) + 1) * 0.09 + ((i * 7) % 5) * 0.03);
      const chatH = matchedIdx >= 0 ? Math.max(0.42, peakIntensity) : baseWave;
      const audioH =
        matchedIdx >= 0
          ? Math.max(0.5, peakIntensity * 0.96)
          : 0.22 + ((Math.cos(i * 2.1) + 1) * 0.14);

      return {
        idx: i,
        tMid,
        matchedIdx,
        chatPct: Math.round(chatH * 100),
        audioPct: Math.round(audioH * 100),
      };
    });
  }, [moments, safeDur]);

  const rulerTicks = useMemo(() => {
    const parts = 4;
    return Array.from({ length: parts + 1 }, (_, i) => fmtHMS((safeDur / parts) * i));
  }, [safeDur]);

  if (moments.length === 0) {
    return (
      <div className="rounded-[18px] border border-border-subtle bg-surface p-6 text-sm text-text-muted">
        No hype spikes detected in chat/heatmap. Try <strong className="text-text-primary">Custom Freeform Prompt</strong> to scan the full audio transcript.
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Upper 2-Column Split: Preview Panel + Top Moments */}
      <div className="grid gap-5 lg:grid-cols-[1fr_360px]">
        {/* Left: Interactive Moment Player */}
        <div className="relative flex min-h-[340px] flex-col justify-between overflow-hidden rounded-[18px] border border-border-subtle bg-surface p-5">
          <div className="flex items-center justify-between gap-3">
            {selected && (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-hype px-3 py-1 font-mono text-xs font-semibold text-bg">
                #{selectedRank} · {fmtHMS(selected.peak_time)}
              </span>
            )}
            <div className="flex items-center gap-2">
              {isLive && (
                <span className="rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 font-mono text-[11px] font-semibold uppercase text-red-400">
                  LIVE
                </span>
              )}
              {externalUrl && (
                <a
                  href={externalUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 rounded-full border border-border-strong px-2.5 py-1 text-[11px] font-medium text-text-secondary transition hover:border-hype hover:text-text-primary"
                >
                  <span>Open at {fmtHMS(startSec)}</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          </div>

          {playerActive && embedUrl ? (
            <div className="my-3 overflow-hidden rounded-[12px] border border-border-subtle bg-black">
              <iframe
                key={embedUrl}
                src={embedUrl}
                title={title}
                allow="autoplay; fullscreen"
                allowFullScreen
                className="h-[270px] w-full"
              />
            </div>
          ) : (
            <div className="my-6 flex flex-col items-center justify-center text-center">
              <button
                type="button"
                onClick={() => embedUrl && setPlayerActive(true)}
                disabled={!embedUrl}
                className="group flex h-14 w-14 items-center justify-center rounded-full bg-hype text-bg transition hover:scale-105 disabled:opacity-50"
                title={embedUrl ? `Watch moment at ${fmtHMS(startSec)}` : "Select a moment"}
              >
                <Play className="ml-0.5 h-5 w-5 fill-current" />
              </button>
              <span className="mt-2.5 text-xs font-semibold text-text-primary">
                {embedUrl ? `Watch Moment at ${fmtHMS(startSec)}` : "Select a moment"}
              </span>
              {selected && (
                <div className="mt-2 space-y-1.5">
                  <div className="font-mono text-xs text-text-secondary">
                    {fmtHMS(selected.start_time)} – {fmtHMS(selected.end_time)} ·{" "}
                    <span className="text-hype">
                      {selected.velocity_zscore > 0
                        ? `${selected.velocity_zscore.toFixed(1)}z spike`
                        : `${Math.round((selected.composite_score || 0.7) * 100)} heatmap`}
                    </span>
                  </div>
                  {selected.top_emotes.length > 0 && (
                    <div className="flex flex-wrap justify-center gap-1.5">
                      {selected.top_emotes.slice(0, 4).map((em) => (
                        <span
                          key={em}
                          className="rounded-full border border-hype/30 bg-hype-tint px-2 py-0.5 font-mono text-[11px] text-hype"
                        >
                          {em}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="flex items-center justify-between gap-3 font-mono text-xs text-text-muted">
            <span className="truncate">{title}</span>
            <span className="shrink-0">
              {channel} · {fmtHMS(safeDur)}
            </span>
          </div>
        </div>

        {/* Right: Top Moments Ranked List */}
        <div className="rounded-[18px] border border-border-subtle bg-surface p-5">
          <div className="mb-3.5 flex items-baseline justify-between gap-2">
            <h3 className="font-display text-base font-bold text-text-primary">
              Top moments
            </h3>
            <span className="text-xs text-text-muted">ranked by hype score</span>
          </div>

          <div className="space-y-2.5">
            {rankedMoments.map(({ m, origIdx }, rankIdx) => {
              const isSelected = origIdx === selectedIdx;
              const scorePct = Math.min(
                99,
                Math.max(40, Math.round((m.composite_score || 0.7) * 100))
              );
              const reasonText =
                m.top_emotes.length > 0
                  ? `${m.top_emotes.slice(0, 3).join(", ")} · ${m.chat_velocity.toFixed(1)} msg/s`
                  : m.velocity_zscore > 0
                    ? `Chat ${m.velocity_zscore.toFixed(1)}z · ${m.chat_velocity.toFixed(1)} msg/s`
                    : "Most replayed peak";

              return (
                <button
                  key={origIdx}
                  type="button"
                  onClick={() => setSelectedIdx(origIdx)}
                  className={`flex w-full items-center gap-3 rounded-[12px] border p-3 text-left transition ${
                    isSelected
                      ? "border-hype bg-hype-tint"
                      : "border-border-subtle bg-surface-sunken hover:border-border-strong"
                  }`}
                >
                  <span className="w-7 shrink-0 font-display text-base font-bold text-hype">
                    {String(rankIdx + 1).padStart(2, "0")}
                  </span>

                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-medium text-text-primary">
                        {fmtHMS(m.start_time)} - {fmtHMS(m.end_time)}
                      </span>
                      <span className="font-mono text-xs font-medium text-text-primary">
                        {scorePct}
                      </span>
                    </div>
                    <div className="h-1 w-full overflow-hidden rounded-full bg-border-subtle">
                      <div
                        className="h-full rounded-full bg-hype"
                        style={{ width: `${scorePct}%` }}
                      />
                    </div>
                    <div className="truncate text-[11px] text-text-muted">{reasonText}</div>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      </div>

      {/* Bottom: Dual-Track Hype Timeline */}
      <div className="rounded-[18px] border border-border-subtle bg-surface p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h3 className="font-display text-lg font-bold text-text-primary">
            Hype timeline
          </h3>
          <div className="flex flex-wrap items-center gap-4 text-xs text-text-secondary">
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[3px] bg-hype" />
              Detected clip
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[3px] bg-chat-bar" />
              Chat velocity
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-[3px] bg-audio" />
              Audio energy
            </span>
          </div>
        </div>

        {/* CHAT track (140px) */}
        <div className="flex items-end gap-3">
          <span className="w-11 shrink-0 pb-1 font-mono text-[11px] uppercase text-text-muted">
            CHAT
          </span>
          <div className="flex h-[140px] flex-1 items-end gap-[2px]">
            {buckets.map((b) => {
              const inClip = b.matchedIdx >= 0;
              const isSelectedClip = b.matchedIdx === selectedIdx;
              return (
                <button
                  key={b.idx}
                  type="button"
                  onClick={() => {
                    if (b.matchedIdx >= 0) setSelectedIdx(b.matchedIdx);
                  }}
                  title={`${fmtHMS(b.tMid)}`}
                  className={`flex-1 rounded-t-[2px] transition ${
                    inClip
                      ? isSelectedClip
                        ? "bg-hype opacity-100"
                        : "bg-hype opacity-75 hover:opacity-100"
                      : "bg-chat-bar opacity-70"
                  }`}
                  style={{ height: `${b.chatPct}%` }}
                />
              );
            })}
          </div>
        </div>

        {/* AUDIO track (44px) */}
        <div className="mt-2.5 flex items-center gap-3">
          <span className="w-11 shrink-0 font-mono text-[11px] uppercase text-text-muted">
            AUDIO
          </span>
          <div className="flex h-[44px] flex-1 items-center gap-[2px]">
            {buckets.map((b) => {
              const inClip = b.matchedIdx >= 0;
              return (
                <div
                  key={b.idx}
                  className={`flex-1 rounded-full ${
                    inClip ? "bg-audio" : "bg-audio-dim opacity-80"
                  }`}
                  style={{ height: `${b.audioPct}%` }}
                />
              );
            })}
          </div>
        </div>

        {/* Timestamp Ruler */}
        <div className="mt-3 flex justify-between pl-14 font-mono text-[11px] text-text-muted">
          {rulerTicks.map((tick, idx) => (
            <span key={idx}>{tick}</span>
          ))}
        </div>
      </div>
    </div>
  );
}
