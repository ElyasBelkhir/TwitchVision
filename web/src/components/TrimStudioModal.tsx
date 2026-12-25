"use client";

import { useEffect, useRef, useState } from "react";
import { Film, Loader2, Play, RotateCcw, ShieldCheck, X } from "lucide-react";
import { CaptionStyle, ClipItem, fetchClipContext, rerenderClip } from "@/lib/api";

interface TrimStudioModalProps {
  clip: ClipItem;
  /** Guests aren't charged, so they don't see credit costs. */
  showCredits: boolean;
  onClose: () => void;
  onQueued: () => void;
}

function fmtSec(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(1).padStart(4, "0");
  return `${m}:${s}`;
}

export function TrimStudioModal({ clip, showCredits, onClose, onQueued }: TrimStudioModalProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const [ctxUrl, setCtxUrl] = useState<string | null>(null);
  const [ctxStart, setCtxStart] = useState<number>(Math.max(0, clip.start_time - 15));
  const [ctxEnd, setCtxEnd] = useState<number>(clip.end_time + 15);
  const [loadingCtx, setLoadingCtx] = useState(false);
  const [ctxError, setCtxError] = useState("");

  const [trimStart, setTrimStart] = useState<number>(Math.round(clip.start_time * 10) / 10);
  const [trimEnd, setTrimEnd] = useState<number>(Math.round(clip.end_time * 10) / 10);
  const [hookCaption, setHookCaption] = useState<string>(clip.hook_caption || "");
  const [captionStyle, setCaptionStyle] = useState<CaptionStyle>(
    clip.caption_style || "bold_yellow"
  );
  const [showHookBanner, setShowHookBanner] = useState<boolean>(false);
  const [showSafeZone, setShowSafeZone] = useState<boolean>(false);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string>("");

  const activeBase = ctxUrl ? ctxStart : clip.start_time;

  async function handleLoadContext() {
    setLoadingCtx(true);
    setCtxError("");
    try {
      const res = await fetchClipContext(clip.id);
      setCtxUrl(res.context_url);
      setCtxStart(res.context_start);
      setCtxEnd(res.context_end);
    } catch (err) {
      setCtxError(err instanceof Error ? err.message : "Failed to load ±15s footage");
    } finally {
      setLoadingCtx(false);
    }
  }

  // Keep playback inside [trimStart, trimEnd] when previewing selection
  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    const onTimeUpdate = () => {
      const absNow = activeBase + el.currentTime;
      if (absNow >= trimEnd) {
        el.pause();
      }
    };
    el.addEventListener("timeupdate", onTimeUpdate);
    return () => el.removeEventListener("timeupdate", onTimeUpdate);
  }, [activeBase, trimEnd]);

  function playSelection() {
    const el = videoRef.current;
    if (!el) return;
    el.currentTime = Math.max(0, trimStart - activeBase);
    el.play().catch(() => {});
  }

  function nudgeStart(delta: number) {
    const next = Math.max(ctxStart, Math.min(trimEnd - 5, trimStart + delta));
    setTrimStart(Math.round(next * 10) / 10);
    if (videoRef.current) {
      videoRef.current.currentTime = Math.max(0, next - activeBase);
    }
  }

  function nudgeEnd(delta: number) {
    const next = Math.min(ctxEnd, Math.max(trimStart + 5, trimEnd + delta));
    setTrimEnd(Math.round(next * 10) / 10);
  }

  async function handleSubmit() {
    setSubmitting(true);
    setError("");
    try {
      await rerenderClip(clip.id, {
        start_time: trimStart,
        end_time: trimEnd,
        hook_caption: hookCaption,
        caption_style: captionStyle,
        show_hook_banner: showHookBanner,
      });
      onQueued();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Re-render failed");
    } finally {
      setSubmitting(false);
    }
  }

  const duration = Math.max(0, trimEnd - trimStart);
  const totalRange = Math.max(1, ctxEnd - ctxStart);
  const leftPct = Math.max(0, Math.min(100, ((trimStart - ctxStart) / totalRange) * 100));
  const widthPct = Math.max(2, Math.min(100 - leftPct, (duration / totalRange) * 100));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-zinc-800 bg-zinc-950 shadow-2xl md:flex-row">
        {/* Left: Video Player + Overlays */}
        <div className="relative flex flex-1 items-center justify-center bg-black p-4">
          <div className="relative aspect-[9/16] h-[420px] overflow-hidden rounded-xl border border-zinc-800 bg-zinc-900">
            <video
              ref={videoRef}
              src={ctxUrl || clip.video_url}
              controls
              className="h-full w-full object-contain"
            />

            {showHookBanner && hookCaption && (
              <div className="pointer-events-none absolute left-4 right-4 top-8 rounded-lg bg-black/75 px-3 py-1.5 text-center text-xs font-bold text-white">
                {hookCaption}
              </div>
            )}

            {captionStyle !== "none" && (
              <div
                className={`pointer-events-none absolute bottom-16 left-4 right-4 text-center text-xs font-extrabold uppercase tracking-wide drop-shadow-[0_2px_2px_rgba(0,0,0,0.9)] ${
                  captionStyle === "bold_yellow" ? "text-yellow-300" : "text-white"
                }`}
              >
                Sample {captionStyle === "bold_yellow" ? "Bold Yellow" : "Clean White"} Caption
              </div>
            )}

            {showSafeZone && (
              <div className="pointer-events-none absolute inset-0 border-2 border-dashed border-emerald-400/50">
                <div className="absolute bottom-2 right-2 flex h-36 w-12 items-center justify-center rounded bg-red-500/25 text-[9px] font-bold text-red-200">
                  UI Icons
                </div>
                <div className="absolute bottom-2 left-2 right-16 flex h-16 items-center justify-center rounded bg-red-500/25 text-[9px] font-bold text-red-200">
                  TikTok Caption Area
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right: Timeline & Controls */}
        <div className="flex w-full flex-col justify-between overflow-y-auto border-t border-zinc-800 p-5 md:w-[380px] md:border-l md:border-t-0">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-white">Visual Trim Studio</h2>
              <button
                onClick={onClose}
                className="rounded-lg p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {!ctxUrl ? (
              <button
                type="button"
                onClick={handleLoadContext}
                disabled={loadingCtx}
                className="flex w-full items-center justify-center gap-2 rounded-xl border border-cyan-500/40 bg-cyan-500/10 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
              >
                {loadingCtx ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Film className="h-3.5 w-3.5" />
                )}
                <span>
                  {loadingCtx ? "Loading ±15s Context..." : "Load ±15s Surrounding Footage"}
                </span>
              </button>
            ) : (
              <div className="rounded-lg bg-emerald-500/10 px-3 py-1.5 text-[11px] font-medium text-emerald-300">
                Loaded ±15s footage ({fmtSec(ctxStart)} – {fmtSec(ctxEnd)})
              </div>
            )}
            {ctxError && <p className="text-[11px] text-amber-300">{ctxError}</p>}

            {/* Dual-Handle Range Visualizer */}
            <div className="space-y-2 rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono text-zinc-300">
                  {fmtSec(trimStart)} → {fmtSec(trimEnd)}
                </span>
                <span
                  className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${
                    duration >= 15 && duration <= 45
                      ? "bg-emerald-500/20 text-emerald-300"
                      : "bg-amber-500/20 text-amber-300"
                  }`}
                >
                  {duration.toFixed(1)}s
                </span>
              </div>

              <div className="relative h-3 w-full rounded-full bg-zinc-800">
                <div
                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                  className="absolute top-0 h-full rounded-full bg-cyan-500"
                />
              </div>

              <div className="space-y-1.5 pt-1">
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="text-zinc-400">Start</span>
                  <input
                    type="range"
                    min={ctxStart}
                    max={trimEnd - 5}
                    step={0.5}
                    value={trimStart}
                    onChange={(e) => setTrimStart(Number(e.target.value))}
                    className="flex-1 accent-cyan-500"
                  />
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => nudgeStart(-1)}
                      className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                    >
                      -1s
                    </button>
                    <button
                      type="button"
                      onClick={() => nudgeStart(1)}
                      className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                    >
                      +1s
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="text-zinc-400">End</span>
                  <input
                    type="range"
                    min={trimStart + 5}
                    max={ctxEnd}
                    step={0.5}
                    value={trimEnd}
                    onChange={(e) => setTrimEnd(Number(e.target.value))}
                    className="flex-1 accent-cyan-500"
                  />
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => nudgeEnd(-1)}
                      className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                    >
                      -1s
                    </button>
                    <button
                      type="button"
                      onClick={() => nudgeEnd(1)}
                      className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-200 hover:bg-zinc-700"
                    >
                      +1s
                    </button>
                  </div>
                </div>
              </div>

              <div className="flex gap-2 pt-1">
                <button
                  type="button"
                  onClick={playSelection}
                  className="flex flex-1 items-center justify-center gap-1 rounded-lg bg-zinc-800 py-1.5 text-xs font-semibold text-white hover:bg-zinc-700"
                >
                  <Play className="h-3.5 w-3.5" />
                  <span>Play Selection</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setTrimStart(Math.round(clip.start_time * 10) / 10);
                    setTrimEnd(Math.round(clip.end_time * 10) / 10);
                  }}
                  className="flex items-center gap-1 rounded-lg border border-zinc-700 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            <div className="space-y-2 text-xs">
              <label className="block text-zinc-400">
                Hook Caption
                <input
                  type="text"
                  value={hookCaption}
                  onChange={(e) => setHookCaption(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-white"
                />
              </label>

              <div className="flex items-center justify-between gap-2">
                <select
                  value={captionStyle}
                  onChange={(e) => setCaptionStyle(e.target.value as CaptionStyle)}
                  className="rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1.5 text-white"
                >
                  <option value="bold_yellow">Bold Yellow Pop</option>
                  <option value="clean_white">Clean White</option>
                  <option value="none">No Captions</option>
                </select>
                <label className="flex items-center gap-1.5 text-zinc-300">
                  <input
                    type="checkbox"
                    checked={showHookBanner}
                    onChange={(e) => setShowHookBanner(e.target.checked)}
                    className="accent-cyan-500"
                  />
                  3s Banner
                </label>
              </div>

              <button
                type="button"
                onClick={() => setShowSafeZone(!showSafeZone)}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/60 py-1.5 text-zinc-300 hover:bg-zinc-800"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                <span>{showSafeZone ? "Hide" : "Show"} TikTok Safe Zone</span>
              </button>
            </div>
          </div>

          <div className="mt-4 space-y-2 border-t border-zinc-800 pt-3">
            {error && <p className="text-xs text-red-400">{error}</p>}
            <button
              type="button"
              onClick={handleSubmit}
              disabled={submitting}
              className="w-full rounded-xl bg-cyan-600 py-2.5 text-sm font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              {submitting ? "Queueing Re-Render..." : `Re-Render at 1080p${showCredits ? " (1 credit)" : ""}`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
