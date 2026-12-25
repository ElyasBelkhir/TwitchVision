"use client";

import { useState } from "react";
import Link from "next/link";
import { AlertCircle, ChevronDown, Loader2 } from "lucide-react";
import { cancelJob, RecentJob } from "@/lib/api";

interface JobActivityProps {
  jobs: RecentJob[];
  /** The run the person just started or opened; its failure is shown in full. */
  focusJobId: string | null;
  onChanged: () => void;
}

const STAGE_LABELS: Record<string, string> = {
  queued: "Waiting to start",
  ingest: "Opening the video",
  hype: "Finding the big moments",
  transcribe: "Listening to the best moments",
  discover: "Matching moments to your request",
  verify: "Picking the best clips",
  render: "Making your clips",
};

const STATUS_LABELS: Record<RecentJob["status"], string> = {
  queued: "Waiting",
  running: "Running",
  completed: "Done",
  failed: "Didn't finish",
};

function shortUrl(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/, "");
}

function retryHref(job: RecentJob): string {
  return `/app?url=${encodeURIComponent(job.vod_url)}`;
}

export function JobActivity({ jobs, focusJobId, onChanged }: JobActivityProps) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");

  const active = jobs.filter((j) => j.status === "queued" || j.status === "running");
  const failed = jobs.find((j) => j.id === focusJobId && j.status === "failed");
  const past = jobs.filter((j) => !active.includes(j) && j !== failed);
  if (jobs.length === 0) return null;

  async function handleCancel(jobId: string) {
    setError("");
    try {
      await cancelJob(jobId);
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not stop this run");
    }
  }

  return (
    <section aria-label="Runs" className="mb-6 space-y-3">
      {active.map((job) => (
        <div key={job.id} className="rounded-[16px] border border-border-subtle bg-surface p-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <Loader2 className="h-5 w-5 shrink-0 animate-spin text-accent" />
              <div className="min-w-0">
                <p className="text-sm font-semibold text-text">
                  {STAGE_LABELS[job.stage] || "Working on it"}
                </p>
                <p className="truncate font-mono text-xs text-text-muted">
                  {shortUrl(job.vod_url)}
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => handleCancel(job.id)}
              className="h-11 shrink-0 rounded-[10px] border border-border-strong px-3.5 text-xs font-medium text-text-secondary transition hover:text-text"
            >
              Cancel
            </button>
          </div>
          <div
            role="progressbar"
            aria-valuenow={job.progress_percent}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-4 h-2 overflow-hidden rounded-full bg-track"
          >
            <div
              className="h-full rounded-full bg-accent transition-all duration-500"
              style={{ width: `${Math.max(5, job.progress_percent)}%` }}
            />
          </div>
          <p className="mt-3 text-xs text-text-muted">
            This usually takes a few minutes. You can leave this page and come back.
          </p>
        </div>
      ))}

      {error && <p className="text-xs text-red-400">{error}</p>}

      {failed && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-[16px] border border-red-500/40 bg-red-500/10 p-5">
          <div className="flex min-w-0 items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-400" />
            <div className="min-w-0">
              <p className="text-sm font-semibold text-text">These clips didn&apos;t finish</p>
              <p className="mt-0.5 break-words text-xs text-text-secondary">
                {failed.error_message || "Something went wrong while making them."}
              </p>
            </div>
          </div>
          <Link
            href={retryHref(failed)}
            className="inline-flex h-11 shrink-0 items-center rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg"
          >
            Try again
          </Link>
        </div>
      )}

      {past.length > 0 && (
        <div>
          <button
            type="button"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
            className="inline-flex h-11 items-center gap-1.5 text-xs font-medium text-text-muted transition hover:text-text"
          >
            <ChevronDown className={`h-3.5 w-3.5 transition ${open ? "rotate-180" : ""}`} />
            Past runs ({past.length})
          </button>
          {open && (
            <ul className="divide-y divide-border-subtle rounded-[14px] border border-border-subtle bg-surface">
              {past.map((job) => (
                <li key={job.id} className="flex items-center justify-between gap-3 px-4 py-3 text-xs">
                  <div className="min-w-0">
                    <p className="truncate font-mono text-text-secondary">{shortUrl(job.vod_url)}</p>
                    <p className="mt-0.5 text-text-muted">
                      {STATUS_LABELS[job.status]} · {new Date(job.created_at).toLocaleString()}
                    </p>
                  </div>
                  {/* Plain links so the page reloads with the new filter */}
                  <a
                    href={job.status === "completed" ? `/clips?job_id=${job.id}` : retryHref(job)}
                    className="shrink-0 font-semibold text-accent hover:underline"
                  >
                    {job.status === "completed" ? "View clips" : "Try again"}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
