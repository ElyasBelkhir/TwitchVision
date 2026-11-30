import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TwitchVision — AI Stream & Video Clipper",
  description:
    "Turn Twitch streams, VODs, and YouTube videos into vertical TikToks, Reels, and Shorts using hype detection, Whisper captions, and AI curation.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-zinc-950 text-zinc-50 antialiased">
        {children}
      </body>
    </html>
  );
}
