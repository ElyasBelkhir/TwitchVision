"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { BarChart2, ChevronRight, Loader2 } from "lucide-react";
import { createGuestJob, getStoredToken } from "@/lib/api";

const SAMPLE_BARS = [
  16, 18, 14, 22, 17, 15, 20, 48, 72, 96, 84, 52, 24, 18, 16, 14, 20, 26,
  18, 15, 22, 54, 78, 94, 88, 60, 26, 17, 15, 19, 22, 16, 14, 20, 46, 68,
  92, 100, 74, 42, 18, 16, 20, 15,
];

const SAMPLE_ROWS = [
  { rank: "01", reason: "Chat 6× baseline · scream peak", time: "2:41:07" },
  { rank: "02", reason: "Emote wall · laughter", time: "1:36:28" },
  { rank: "03", reason: '"CLIP IT" spam · loud reaction', time: "3:58:44" },
];

const HOW_IT_WORKS = [
  {
    num: "01",
    title: "Paste or connect",
    body: "Drop in a VOD link, or connect your channel and every new stream gets processed automatically.",
  },
  {
    num: "02",
    title: "We find the hype",
    body: 'Chat velocity, emote walls, "CLIP IT" spam and audio peaks are scored together. Every clip tells you why it was picked.',
  },
  {
    num: "03",
    title: "Review and post",
    body: "Approve clips, tweak the cut, then post or schedule to TikTok, Shorts and Reels in one go.",
  },
];

const FEATURES = [
  {
    title: "Hype detection that explains itself",
    body: "Every clip shows the signals behind it: chat spike, emote wall, audio peak. No black-box score.",
  },
  {
    title: "Facecam-aware vertical crops",
    body: "Cam + gameplay split, gameplay only, or cam only, with the face kept in frame automatically.",
  },
  {
    title: "Animated captions in your style",
    body: "Word-by-word captions with keyword highlights. Save fonts, colors and logo as a template.",
  },
  {
    title: "Autopilot for your channel",
    body: "Connect Twitch or YouTube and new VODs are clipped the moment they finish. Get an email when clips are ready.",
  },
  {
    title: "Post and schedule everywhere",
    body: "Send approved clips to TikTok, YouTube Shorts and Instagram Reels, with AI titles and hashtags.",
  },
  {
    title: "Made for Just Chatting too",
    body: "Chat and audio signals catch reactions, rants and bits that game-event detectors miss.",
  },
];

const FAQS = [
  {
    q: "Does it work for Just Chatting and IRL streams?",
    a: "Yes. Because we score chat velocity, emote walls, and audio energy together rather than relying on game kill-feeds, Just Chatting, podcasts, and IRL streams work out of the box.",
  },
  {
    q: "Can I clip streams that aren't mine?",
    a: "Only clip and publish content you own or have permission from the creator to repurpose. Autopilot and direct publishing are designed for your own connected channels.",
  },
  {
    q: "How long does processing take?",
    a: "Scanning chat spikes takes a few seconds. Full transcription, AI ranking, and vertical 1080p rendering typically finish in 1.5 to 3 minutes.",
  },
  {
    q: "What counts as a credit?",
    a: "1 credit equals 1 minute of source VOD analyzed, or 1 clip re-render. Unused clips are automatically refunded, and top-up credit packs never expire.",
  },
];

export default function LandingPage() {
  const router = useRouter();
  const [vodUrl, setVodUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [openFaq, setOpenFaq] = useState<number | null>(null);

  async function handleFindClips(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = vodUrl.trim();
    if (!trimmed) {
      router.push("/app");
      return;
    }

    // Signed-in users go straight to Studio with URL prefilled
    if (getStoredToken()) {
      router.push(`/app?url=${encodeURIComponent(trimmed)}`);
      return;
    }

    // Signed-out guests run a free preview analysis and land on /r/[jobId]
    setSubmitting(true);
    setError("");
    try {
      const cookieId =
        typeof window !== "undefined" ? localStorage.getItem("tv_guest_cookie_id") : null;
      const res = await createGuestJob(trimmed, cookieId);
      if (typeof window !== "undefined") {
        localStorage.setItem(`tv_guest_token:${res.job_id}`, res.guest_token);
        localStorage.setItem("tv_guest_cookie_id", res.guest_cookie_id);
      }
      router.push(`/r/${res.job_id}`);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not start guest preview. Sign in to continue."
      );
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-bg text-text">
      {/* Top Nav */}
      <header className="border-b border-border/70 bg-bg">
        <div className="mx-auto flex h-16 max-w-[1200px] items-center justify-between px-5 sm:px-8">
          <Link href="/" className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-[10px] bg-accent text-bg">
              <BarChart2 className="h-4 w-4 stroke-[2.5]" />
            </span>
            <span className="font-display text-base font-bold tracking-tight text-text">
              TwitchVision
            </span>
          </Link>

          <nav className="hidden items-center gap-6 text-sm text-text-secondary md:flex">
            <a href="#how-it-works" className="transition hover:text-text">
              How it works
            </a>
            <a href="#features" className="transition hover:text-text">
              Features
            </a>
            <a href="#pricing" className="transition hover:text-text">
              Pricing
            </a>
            <a href="#faq" className="transition hover:text-text">
              FAQ
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <Link
              href="/app"
              className="inline-flex h-10 items-center rounded-[10px] border border-border-strong px-4 text-sm font-medium text-text transition hover:bg-surface"
            >
              Sign in
            </Link>
            <Link
              href="/app"
              className="inline-flex h-10 items-center rounded-[10px] bg-accent px-4 text-sm font-semibold text-bg transition hover:bg-accent-hover"
            >
              Start free
            </Link>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="bg-bg py-14 sm:py-20">
        <div className="mx-auto grid max-w-[1200px] items-center gap-10 px-5 sm:px-8 lg:grid-cols-[1.12fr_1fr]">
          <div>
            <div className="font-mono text-xs font-medium uppercase tracking-[0.08em] text-accent">
              AI CLIPPER FOR STREAMERS
            </div>
            <h1 className="mt-4 font-display text-[clamp(32px,5vw,56px)] font-bold leading-[1.04] tracking-[-0.02em] text-text">
              Find the moments your chat lost it.
            </h1>
            <p className="mt-5 max-w-xl text-base leading-relaxed text-text-muted sm:text-[17px]">
              Paste a Twitch or YouTube VOD. We read chat velocity, emote spam and stream audio,
              then hand you ranked vertical clips with captions, ready for Shorts, TikTok and Reels.
            </p>

            <form
              onSubmit={handleFindClips}
              className="mt-7 flex flex-col gap-2 rounded-[14px] border border-border-strong bg-surface p-1.5 sm:flex-row sm:items-center"
            >
              <input
                type="text"
                placeholder="Paste a Twitch VOD or YouTube link"
                value={vodUrl}
                onChange={(e) => setVodUrl(e.target.value)}
                className="h-11 flex-1 bg-transparent px-3.5 font-mono text-sm text-text placeholder-text-muted focus:outline-none"
              />
              <button
                type="submit"
                disabled={submitting}
                className="inline-flex h-11 shrink-0 items-center justify-center gap-2 rounded-[10px] bg-accent px-5 text-sm font-semibold text-bg transition hover:bg-accent-hover disabled:opacity-60"
              >
                {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
                <span>{submitting ? "Starting..." : "Find my clips"}</span>
              </button>
            </form>

            {error && (
              <div className="mt-3 rounded-[10px] border border-red-500/40 bg-red-500/10 px-3.5 py-2 text-xs text-red-300">
                {error}{" "}
                <Link href="/app" className="font-semibold text-accent underline">
                  Sign in here
                </Link>
              </div>
            )}

            <div className="mt-3.5 flex flex-wrap items-center gap-3 text-xs">
              <Link
                href="/sample"
                className="font-medium text-accent transition hover:text-accent-hover"
              >
                Try a sample VOD →
              </Link>
              <span className="text-text-muted">
                No sign-up to preview · 10 free credits to export
              </span>
            </div>
          </div>

          {/* Sample Hype Timeline Card */}
          <div className="rounded-[20px] border border-border bg-surface p-5 sm:p-6">
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-text">Hype timeline</span>
              <span className="font-mono text-xs text-text-muted">sample · 4:12:08</span>
            </div>

            <div className="mt-5 flex h-28 items-end gap-[3px] border-b border-border pb-3">
              {SAMPLE_BARS.map((height, idx) => {
                const isSpike = height >= 45;
                return (
                  <div
                    key={idx}
                    className={`flex-1 rounded-t-[2px] ${
                      isSpike ? "bg-accent" : "bg-bar-idle"
                    }`}
                    style={{ height: `${height}%` }}
                  />
                );
              })}
            </div>

            <div className="mt-4 space-y-2">
              {SAMPLE_ROWS.map((row) => (
                <div
                  key={row.rank}
                  className="flex items-center justify-between gap-3 rounded-[10px] border border-border bg-surface-sunken px-3.5 py-2.5 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="font-mono font-semibold text-accent">{row.rank}</span>
                    <span className="truncate text-text-secondary">{row.reason}</span>
                  </div>
                  <span className="shrink-0 font-mono text-text-muted">{row.time}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* How It Works */}
      <section id="how-it-works" className="bg-bg-raised py-16 sm:py-20">
        <div className="mx-auto max-w-[1200px] px-5 sm:px-8">
          <h2 className="font-display text-[clamp(26px,3vw,36px)] font-bold tracking-tight text-text">
            From 4-hour stream to posted Short
          </h2>
          <div className="mt-10 grid gap-8 md:grid-cols-3">
            {HOW_IT_WORKS.map((step) => (
              <div key={step.num} className="space-y-2.5">
                <div className="font-mono text-xs font-semibold text-accent">{step.num}</div>
                <h3 className="text-base font-semibold text-text">{step.title}</h3>
                <p className="text-sm leading-relaxed text-text-muted">{step.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Features */}
      <section id="features" className="bg-bg py-16 sm:py-20">
        <div className="mx-auto max-w-[1200px] px-5 sm:px-8">
          <h2 className="font-display text-[clamp(26px,3vw,36px)] font-bold tracking-tight text-text">
            Built for how streams actually go viral
          </h2>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map((feat) => (
              <div
                key={feat.title}
                className="rounded-[16px] border border-border bg-surface p-5 sm:p-6"
              >
                <h3 className="text-[15px] font-semibold text-text">{feat.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-text-muted">{feat.body}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Pricing */}
      <section id="pricing" className="bg-bg-raised py-16 sm:py-20">
        <div className="mx-auto max-w-[1200px] px-5 sm:px-8">
          <h2 className="font-display text-[clamp(26px,3vw,36px)] font-bold tracking-tight text-text">
            Pricing
          </h2>
          <p className="mt-2 text-sm text-text-muted">
            1 credit = 1 minute of VOD analyzed. Top-up packs never expire.
          </p>

          <div className="mt-10 grid gap-5 lg:grid-cols-3">
            {/* Free Tier */}
            <div className="flex flex-col justify-between rounded-[18px] border border-border bg-surface p-6">
              <div>
                <div className="text-sm font-medium text-text-secondary">Free</div>
                <div className="mt-2 font-display text-3xl font-bold text-text">$0</div>
                <ul className="mt-5 space-y-2.5 text-sm text-text-muted">
                  <li>• [N] credits / month</li>
                  <li>• 720p exports with watermark</li>
                  <li>• Manual paste only</li>
                  <li>• Default caption style</li>
                </ul>
              </div>
              <Link
                href="/app"
                className="mt-7 inline-flex h-11 items-center justify-center rounded-[12px] border border-border-strong text-sm font-semibold text-text transition hover:bg-surface-selected"
              >
                Start free
              </Link>
            </div>

            {/* Creator Tier */}
            <div className="flex flex-col justify-between rounded-[18px] border border-accent bg-surface p-6">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium text-text-secondary">Creator</span>
                  <span className="rounded-full bg-accent px-2.5 py-0.5 text-[11px] font-semibold text-bg">
                    Most popular
                  </span>
                </div>
                <div className="mt-2 flex items-baseline gap-1">
                  <span className="font-display text-3xl font-bold text-text">[PRICE]</span>
                  <span className="text-sm text-text-muted">/ mo</span>
                </div>
                <ul className="mt-5 space-y-2.5 text-sm text-text-secondary">
                  <li>• [N] credits / month</li>
                  <li>• 1080p, no watermark</li>
                  <li>• Autopilot for 1 connected channel</li>
                  <li>• Caption templates + brand kit</li>
                  <li>• Post &amp; schedule to TikTok, Shorts, Reels</li>
                </ul>
              </div>
              <Link
                href="/billing"
                className="mt-7 inline-flex h-11 items-center justify-center rounded-[12px] bg-accent text-sm font-semibold text-bg transition hover:bg-accent-hover"
              >
                Choose Creator
              </Link>
            </div>

            {/* Clipper / Agency Tier */}
            <div className="flex flex-col justify-between rounded-[18px] border border-border bg-surface p-6">
              <div>
                <div className="text-sm font-medium text-text-secondary">Clipper / Agency</div>
                <div className="mt-2 flex items-baseline gap-1">
                  <span className="font-display text-3xl font-bold text-text">[PRICE]</span>
                  <span className="text-sm text-text-muted">/ mo</span>
                </div>
                <ul className="mt-5 space-y-2.5 text-sm text-text-muted">
                  <li>• [N] credits / month</li>
                  <li>• Up to [N] channels on autopilot</li>
                  <li>• Per-client brand templates</li>
                  <li>• Bulk export + team seats</li>
                  <li>• Priority processing</li>
                </ul>
              </div>
              <Link
                href="/billing"
                className="mt-7 inline-flex h-11 items-center justify-center rounded-[12px] border border-border-strong text-sm font-semibold text-text transition hover:bg-surface-selected"
              >
                Choose Agency
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section id="faq" className="bg-bg py-16 sm:py-20">
        <div className="mx-auto max-w-[760px] px-5 sm:px-8">
          <h2 className="font-display text-[clamp(26px,3vw,36px)] font-bold tracking-tight text-text">
            FAQ
          </h2>
          <div className="mt-8 space-y-2.5">
            {FAQS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div
                  key={item.q}
                  className="rounded-[12px] border border-border bg-surface"
                >
                  <button
                    type="button"
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                    className="flex min-h-[52px] w-full items-center gap-3 px-4 py-3 text-left text-sm font-medium text-text"
                  >
                    <ChevronRight
                      className={`h-4 w-4 shrink-0 text-text-muted transition-transform ${
                        isOpen ? "rotate-90 text-accent" : ""
                      }`}
                    />
                    <span>{item.q}</span>
                  </button>
                  {isOpen && (
                    <div className="border-t border-border px-11 py-3 text-sm leading-relaxed text-text-muted">
                      {item.a}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-border bg-bg py-8">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center justify-between gap-4 px-5 text-xs text-text-muted sm:px-8">
          <span>© TwitchVision. Not affiliated with Twitch or YouTube.</span>
          <div className="flex items-center gap-5">
            <a href="#faq" className="hover:text-text">
              Terms
            </a>
            <a href="#faq" className="hover:text-text">
              Privacy
            </a>
            <Link href="/app" className="hover:text-text">
              Contact
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
}
