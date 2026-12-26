import { RefObject } from "react";
import { Zap } from "lucide-react";
import { ClipItem } from "@/lib/api";
import { fmtTime } from "@/lib/time";

/** The clip's length with its peak marked, and a button that plays from just before it. */
export function PeakBar({
  clip,
  videoRef,
}: {
  clip: ClipItem;
  videoRef: RefObject<HTMLVideoElement | null>;
}) {
  const time = clip.peak?.time ?? clip.peak?.chat_time ?? clip.peak?.replay_time;
  if (time == null || time < clip.start_time || time > clip.end_time) return null;
  const offset = time - clip.start_time;
  const pct = (offset / Math.max(1, clip.end_time - clip.start_time)) * 100;

  function play() {
    const el = videoRef.current;
    if (!el) return;
    el.currentTime = Math.max(0, offset - 2);
    el.play().catch(() => {});
  }

  return (
    <div className="mt-3 w-full max-w-[330px]">
      <div className="relative h-2 rounded-full bg-bar-idle">
        <span
          data-testid="peak-marker"
          className="absolute -top-1 h-4 w-1.5 -translate-x-1/2 rounded-full bg-accent"
          style={{ left: `${pct}%` }}
        />
      </div>
      <button
        type="button"
        onClick={play}
        className="mt-1 inline-flex h-11 items-center gap-1.5 text-xs font-semibold text-accent hover:text-accent-hover"
      >
        <Zap className="h-3.5 w-3.5" />
        Play the peak at {fmtTime(offset)}
      </button>
    </div>
  );
}
