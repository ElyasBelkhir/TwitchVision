"use client";

import { useEffect, useRef, useState } from "react";
import { Film, Loader2, Play, RotateCcw, ShieldCheck, X } from "lucide-react";
import {
  CaptionStyle,
  ClipItem,
  fetchClipContext,
  rerenderClip,
  RerenderPayload,
} from "@/lib/api";
import { captionLines, lineText, retime } from "@/lib/captions";

interface TrimStudioModalProps {
  clip: ClipItem;
  onClose: () => void;
  onQueued: (request: RerenderPayload) => void;
}

function fmtSec(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = (sec % 60).toFixed(1).padStart(4, "0");
  return `${m}:${s}`;
}

export function TrimStudioModal({ clip, onClose, onQueued }: TrimStudioModalProps) {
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

  // Corrected text by line number, and a shift that applies to every caption
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [shift, setShift] = useState(0);
  const [playhead, setPlayhead] = useState(activeBase);
  const lines = captionLines(clip.captions ?? []);
  const shownLines = lines
    .map((line, i) => ({ line, i }))
    .filter(({ line }) => line.end + shift > trimStart && line.start + shift < trimEnd);
  const current = shownLines.find(
    ({ line }) => playhead >= line.start + shift && playhead < line.end + shift
  );

  function editedCaptions() {
    if (shift === 0 && Object.keys(edits).length === 0) return undefined;
    return lines
      .flatMap((line, i) => (i in edits ? retime(line, edits[i]) : line.words))
      .map((w) => ({
        word: w.word,
        start: Math.max(0, w.start + shift),
        end: Math.max(0, w.end + shift),
      }));
  }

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
      setPlayhead(absNow);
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
      const request: RerenderPayload = {
        start_time: trimStart,
        end_time: trimEnd,
        hook_caption: hookCaption,
        caption_style: captionStyle,
        show_hook_banner: showHookBanner,
        layout_mode: clip.layout_mode,
        captions: editedCaptions(),
      };
      await rerenderClip(clip.id, request);
      onQueued(request);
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
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-border bg-surface md:flex-row">
        {/* Left: Video Player + Overlays */}
        <div className="relative flex flex-1 items-center justify-center bg-black p-4">
          <div className="relative aspect-[9/16] h-[420px] overflow-hidden rounded-xl border border-border bg-surface-sunken">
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

            {ctxUrl && captionStyle !== "none" && current && (
              <div
                className={`pointer-events-none absolute bottom-16 left-4 right-4 text-center text-xs font-extrabold uppercase tracking-wide drop-shadow-[0_2px_2px_rgba(0,0,0,0.9)] ${
                  captionStyle === "bold_yellow" ? "text-yellow-300" : "text-white"
                }`}
              >
                {edits[current.i] ?? lineText(current.line)}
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
        <div className="flex w-full flex-col justify-between overflow-y-auto border-t border-border p-5 md:w-[380px] md:border-l md:border-t-0">
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-white">Visual Trim Studio</h2>
              <button
                onClick={onClose}
                className="rounded-lg p-1 text-text-muted hover:bg-surface-selected hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {!ctxUrl ? (
              <button
                type="button"
                onClick={handleLoadContext}
                disabled={loadingCtx}
                className="flex w-full items-center justify-center gap-2 rounded-xl border border-accent/40 bg-accent-tint py-2 text-xs font-semibold text-accent hover:bg-accent-tint disabled:opacity-50"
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
            <div className="space-y-2 rounded-xl border border-border bg-surface-sunken p-3">
              <div className="flex items-center justify-between text-xs">
                <span className="font-mono text-text-secondary">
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

              <div className="relative h-3 w-full rounded-full bg-surface-selected">
                <div
                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                  className="absolute top-0 h-full rounded-full bg-accent"
                />
              </div>

              <div className="space-y-1.5 pt-1">
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="text-text-muted">Start</span>
                  <input
                    type="range"
                    min={ctxStart}
                    max={trimEnd - 5}
                    step={0.5}
                    value={trimStart}
                    onChange={(e) => setTrimStart(Number(e.target.value))}
                    className="flex-1 accent-accent"
                  />
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => nudgeStart(-1)}
                      className="rounded bg-surface-selected px-1.5 py-0.5 text-text hover:bg-border-strong"
                    >
                      -1s
                    </button>
                    <button
                      type="button"
                      onClick={() => nudgeStart(1)}
                      className="rounded bg-surface-selected px-1.5 py-0.5 text-text hover:bg-border-strong"
                    >
                      +1s
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className="text-text-muted">End</span>
                  <input
                    type="range"
                    min={trimStart + 5}
                    max={ctxEnd}
                    step={0.5}
                    value={trimEnd}
                    onChange={(e) => setTrimEnd(Number(e.target.value))}
                    className="flex-1 accent-accent"
                  />
                  <div className="flex gap-1">
                    <button
                      type="button"
                      onClick={() => nudgeEnd(-1)}
                      className="rounded bg-surface-selected px-1.5 py-0.5 text-text hover:bg-border-strong"
                    >
                      -1s
                    </button>
                    <button
                      type="button"
                      onClick={() => nudgeEnd(1)}
                      className="rounded bg-surface-selected px-1.5 py-0.5 text-text hover:bg-border-strong"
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
                  className="flex flex-1 items-center justify-center gap-1 rounded-lg bg-surface-selected py-1.5 text-xs font-semibold text-white hover:bg-border-strong"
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
                  className="flex items-center gap-1 rounded-lg border border-border-strong px-2.5 py-1.5 text-xs text-text-secondary hover:bg-surface-selected"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {captionStyle !== "none" && (
              <fieldset className="space-y-2 rounded-xl border border-border bg-surface-sunken p-3">
                <legend className="px-1 text-xs font-medium text-text-secondary">
                  Caption text
                </legend>
                {!clip.captions ? (
                  <p className="text-xs text-text-muted">
                    This clip was made before captions could be edited. Re-render it once and the
                    text will show up here.
                  </p>
                ) : shownLines.length === 0 ? (
                  <p className="text-xs text-text-muted">No speech in this part.</p>
                ) : (
                  <>
                    <div className="flex items-center justify-between gap-2 text-[11px] text-text-muted">
                      <span>
                        Timing {shift > 0 ? "+" : ""}
                        {shift.toFixed(1)}s
                      </span>
                      <span className="flex gap-1">
                        <button
                          type="button"
                          onClick={() => setShift(Math.round((shift - 0.1) * 10) / 10)}
                          className="h-9 rounded-[10px] border border-border-strong px-3 text-text"
                        >
                          Earlier
                        </button>
                        <button
                          type="button"
                          onClick={() => setShift(Math.round((shift + 0.1) * 10) / 10)}
                          className="h-9 rounded-[10px] border border-border-strong px-3 text-text"
                        >
                          Later
                        </button>
                      </span>
                    </div>
                    <div className="max-h-48 space-y-1.5 overflow-y-auto">
                      {shownLines.map(({ line, i }) => (
                        <label key={i} className="flex items-center gap-2">
                          <span className="w-10 shrink-0 font-mono text-[11px] text-text-muted">
                            {Math.max(0, line.start + shift - trimStart).toFixed(1)}s
                          </span>
                          <input
                            type="text"
                            value={edits[i] ?? lineText(line)}
                            onChange={(e) => setEdits({ ...edits, [i]: e.target.value })}
                            className="h-9 min-w-0 flex-1 rounded-[10px] border border-border-strong bg-surface px-2.5 text-xs text-text focus:border-accent focus:outline-none"
                          />
                        </label>
                      ))}
                    </div>
                  </>
                )}
              </fieldset>
            )}

            <div className="space-y-2 text-xs">
              <label className="block text-text-muted">
                Hook title
                <input
                  type="text"
                  value={hookCaption}
                  onChange={(e) => setHookCaption(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-border-strong bg-surface-sunken px-3 py-1.5 text-white"
                />
              </label>

              <div className="flex items-center justify-between gap-2">
                <select
                  value={captionStyle}
                  onChange={(e) => setCaptionStyle(e.target.value as CaptionStyle)}
                  className="rounded-lg border border-border-strong bg-surface-sunken px-2.5 py-1.5 text-white"
                >
                  <option value="bold_yellow">Bold Yellow Pop</option>
                  <option value="clean_white">Clean White</option>
                  <option value="none">No Captions</option>
                </select>
                <label className="flex items-center gap-1.5 text-text-secondary">
                  <input
                    type="checkbox"
                    checked={showHookBanner}
                    onChange={(e) => setShowHookBanner(e.target.checked)}
                    className="accent-accent"
                  />
                  3s Banner
                </label>
              </div>

              <button
                type="button"
                onClick={() => setShowSafeZone(!showSafeZone)}
                className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-border bg-surface-sunken py-1.5 text-text-secondary hover:bg-surface-selected"
              >
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                <span>{showSafeZone ? "Hide" : "Show"} TikTok Safe Zone</span>
              </button>
            </div>
          </div>

          <div className="mt-4 space-y-2 border-t border-border pt-3">
            {error && <p className="text-xs text-red-400">{error}</p>}
            <button
              type="button"
              onClick={handleSubmit}
              disabled={submitting}
              className="w-full rounded-xl bg-accent py-2.5 text-sm font-semibold text-bg hover:bg-accent-hover disabled:opacity-50"
            >
              {submitting ? "Starting..." : "Re-Render at 1080p"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
