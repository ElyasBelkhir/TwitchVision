import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TwitchVision — AI Stream & Video Clipper",
  description:
    "Turn Twitch streams, VODs, and YouTube videos into vertical TikToks, Reels, and Shorts using hype detection, Whisper captions, and AI curation.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className="dark">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link
          href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=JetBrains+Mono:wght@400;500&family=Unbounded:wght@500;700;800&display=swap"
          rel="stylesheet"
        />
      </head>
      <body className="min-h-screen bg-bg text-text-primary antialiased">
        {children}
      </body>
    </html>
  );
}
