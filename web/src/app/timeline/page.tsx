"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Clock,
  ExternalLink,
  Loader2,
  RefreshCw,
} from "lucide-react";
import {
  cancelJob,
  fetchMe,
  fetchRecentJobs,
  getStoredToken,
  JobResponse,
  UserProfile,
} from "@/lib/api";
import { Navbar } from "@/components/Navbar";
import { AuthGate } from "@/components/AuthGate";

type RecentJobItem = JobResponse & { preset: string; created_at: string };

function fmtRelative(iso: string): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
}

export default function JobsActivityPage() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [jobs, setJobs] = useState<RecentJobItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  async function loadJobs(showSpinner = false) {
    if (showSpinner) setRefreshing(true);
    try {
      const [u, list] = await Promise.all([fetchMe(), fetchRecentJobs(25)]);
      setUser(u);
      setJobs(list);
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setLoading(false);
      return;
    }
    loadJobs();
  }, []);

  // Poll every 5s while any job is queued or running
  useEffect(() => {
    const hasActive = jobs.some((j) => j.status === "queued" || j.status === "running");
    if (!hasActive) return;
    const timer = window.setInterval(() => {
      fetchRecentJobs(25).then(setJobs).catch(() => {});
    }, 5000);
    return () => window.clearInterval(timer);
  }, [jobs]);

  const activeCount = jobs.filter((j) => j.status === "queued" || j.status === "running").length;
  const completedCount = jobs.filter((j) => j.status === "completed").length;

  return (
    <div className="min-h-screen bg-bg text-text-primary lg:flex">
      <Navbar user={user} onSignOut={() => setUser(null)} />

      <main className="flex-1 px-4 py-6 pb-24 sm:px-8 lg:px-10 lg:pb-10">
        <div className="mx-auto max-w-5xl space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <Link
                href="/app"
                className="flex h-10 w-10 items-center justify-center rounded-[10px] border border-border-strong text-text-secondary transition hover:text-text-primary"
                title="Back to Studio"
              >
                <ArrowLeft className="h-4 w-4" />
              </Link>
              <div>
                <h1 className="font-display text-2xl font-bold tracking-tight text-text-primary">
                  Jobs &amp; Activity
                </h1>
                <p className="text-xs text-text-muted">
                  Live status of your clipping runs ({activeCount} active · {completedCount} completed)
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={() => loadJobs(true)}
                disabled={refreshing}
                className="inline-flex h-10 items-center gap-2 rounded-[10px] border border-border-strong px-3.5 text-xs font-medium text-text-primary transition hover:bg-surface disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                <span>Refresh</span>
              </button>
              <Link
                href="/clips"
                className="inline-flex h-10 items-center gap-2 rounded-[10px] bg-hype px-4 text-xs font-semibold text-bg transition hover:opacity-90"
              >
                <span>Review Clips</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>

          {loading ? (
            <div className="flex items-center justify-center py-16">
              <Loader2 className="h-6 w-6 animate-spin text-hype" />
            </div>
          ) : !user ? (
            <AuthGate onSuccess={() => loadJobs()} />
          ) : jobs.length === 0 ? (
            <div className="rounded-[18px] border border-border-subtle bg-surface p-10 text-center">
              <p className="text-sm text-text-secondary">No clip jobs yet.</p>
              <Link
                href="/"
                className="mt-4 inline-flex h-10 items-center gap-2 rounded-[10px] bg-hype px-4 text-xs font-semibold text-bg"
              >
                <span>Start your first job</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          ) : (
            <div className="space-y-3">
              {jobs.map((job) => {
                const isActive = job.status === "queued" || job.status === "running";
                const isDone = job.status === "completed";
                return (
                  <div
                    key={job.id}
                    className="rounded-[16px] border border-border-subtle bg-surface p-4 transition hover:border-border-strong"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          {isDone ? (
                            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" />
                          ) : isActive ? (
                            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-hype" />
                          ) : (
                            <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
                          )}
                          <span className="font-semibold capitalize text-text-primary">
                            {job.status} · {job.stage}
                          </span>
                          <span className="rounded-full border border-border-subtle bg-surface-sunken px-2 py-0.5 font-mono text-[11px] text-text-secondary">
                            {job.preset.replace(/_/g, " ")}
                          </span>
                          <span className="flex items-center gap-1 font-mono text-[11px] text-text-muted">
                            <Clock className="h-3 w-3" />
                            {fmtRelative(job.created_at)}
                          </span>
                        </div>

                        <div className="flex items-center gap-2 font-mono text-xs text-text-muted">
                          <span className="truncate">{job.vod_url}</span>
                          <a
                            href={job.vod_url}
                            target="_blank"
                            rel="noreferrer"
                            className="shrink-0 text-text-secondary hover:text-text-primary"
                            title="Open source VOD"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                        </div>

                        {job.error_message && (
                          <p className="mt-1 rounded-lg border border-red-500/30 bg-red-500/10 px-2.5 py-1.5 text-xs text-red-300">
                            {job.error_message}
                          </p>
                        )}
                      </div>

                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-text-muted">
                          {job.progress_percent}%
                        </span>
                        {isActive && (
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                await cancelJob(job.id);
                                if (typeof window !== "undefined" && localStorage.getItem("tv_active_job_id") === job.id) {
                                  localStorage.removeItem("tv_active_job_id");
                                }
                                loadJobs();
                              } catch {
                                // ignore
                              }
                            }}
                            className="inline-flex h-9 items-center rounded-[10px] border border-red-500/40 bg-red-500/10 px-3 text-xs font-semibold text-red-300 transition hover:bg-red-500/20"
                          >
                            Force Stop
                          </button>
                        )}
                        {isDone && (
                          <Link
                            href="/clips"
                            className="inline-flex h-9 items-center gap-1.5 rounded-[10px] bg-hype-tint px-3 text-xs font-semibold text-hype transition hover:bg-hype hover:text-bg"
                          >
                            <span>View Clips</span>
                            <ArrowRight className="h-3.5 w-3.5" />
                          </Link>
                        )}
                      </div>
                    </div>

                    {isActive && (
                      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-surface-sunken">
                        <div
                          className="h-full rounded-full bg-hype transition-all duration-500"
                          style={{ width: `${Math.max(5, job.progress_percent)}%` }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
