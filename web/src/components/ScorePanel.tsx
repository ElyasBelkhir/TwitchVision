import { ClipItem } from "@/lib/api";
import { fmtTime } from "@/lib/time";

// The bands the AI judge is asked to score against
function verdict(score: number): string {
  if (score >= 90) return "Good enough to send to a friend";
  if (score >= 70) return "Clearly worth posting";
  if (score >= 50) return "Watchable, but not a standout";
  return "Weak. Check it before posting";
}

/** What the number on a clip means and what it was based on. */
export function ScorePanel({ clip }: { clip: ClipItem }) {
  const score = Math.round(clip.overall_score * 10);
  const parts = [
    { label: "Picture", value: clip.scores?.visual },
    { label: "Sound", value: clip.scores?.audio },
    { label: "Shareability", value: clip.scores?.shareability },
    { label: "Matches your search", value: clip.search ? clip.intent_match_score : undefined },
  ].filter((p): p is { label: string; value: number } => (p.value ?? 0) > 0);

  const offset = (t?: number | null) =>
    t != null && t >= clip.start_time && t <= clip.end_time
      ? fmtTime(t - clip.start_time)
      : null;
  const chat = offset(clip.peak?.chat_time);
  const replay = offset(clip.peak?.replay_time);

  return (
    <section aria-label="Why this clip">
      <div className="flex items-baseline gap-2">
        <span className="font-mono text-2xl font-medium text-accent">{score}</span>
        <span className="font-mono text-xs text-text-muted">/100</span>
        <span className="text-[13px] font-medium text-text">{verdict(score)}</span>
      </div>
      {clip.proof_of_humor && (
        <p className="mt-2 text-xs leading-relaxed text-text-secondary">{clip.proof_of_humor}</p>
      )}
      {chat && (
        <p className="mt-1 text-xs text-text-muted">
          Chat spiked at {chat}
          {clip.peak?.emotes?.length ? ` with ${clip.peak.emotes.join(", ")}` : ""}.
        </p>
      )}
      {replay && (
        <p className="mt-1 text-xs text-text-muted">Viewers rewatch the part around {replay}.</p>
      )}
      {parts.length > 0 && (
        <dl className="mt-3 space-y-1.5">
          {parts.map((p) => (
            <div key={p.label} className="flex items-center gap-2 text-[11px]">
              <dt className="w-32 shrink-0 text-text-muted">{p.label}</dt>
              <dd className="flex flex-1 items-center gap-2">
                <span className="h-1 flex-1 overflow-hidden rounded-full bg-track">
                  <span
                    className="block h-full rounded-full bg-accent"
                    style={{ width: `${p.value * 10}%` }}
                  />
                </span>
                <span className="w-6 text-right font-mono text-text-secondary">
                  {Math.round(p.value * 10) / 10}
                </span>
              </dd>
            </div>
          ))}
        </dl>
      )}
      <p className="mt-2 text-[11px] text-text-muted">
        An AI editor&apos;s opinion of this clip, not a prediction of views.
        {parts.length > 0 ? " The bars are out of 10." : ""}
      </p>
    </section>
  );
}
