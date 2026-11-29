import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TwitchVision — AI Twitch VOD Clipper",
  description:
    "Turn hours of Twitch VODs into vertical TikToks, Reels, and Shorts using chat hype, Whisper captions, and Gemini multimodal curation.",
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
