"use client";

import { SampleResult, SampleResultView } from "@/components/SampleResultView";

const SAMPLE_DATA: SampleResult = {
  vod_title: "Just Chatting + Reacts · Late Night Stream",
  channel: "Twitch",
  duration_seconds: 15128,
  hype_moments: [
    { start_time: 2110, end_time: 2150, peak_time: 2130, chat_velocity: 4.8, velocity_zscore: 4.9, top_emotes: ["KEKW"], composite_score: 0.78 },
    { start_time: 5780, end_time: 5820, peak_time: 5788, chat_velocity: 6.4, velocity_zscore: 6.1, top_emotes: ["OMEGALUL"], composite_score: 0.91 },
    { start_time: 7350, end_time: 7390, peak_time: 7351, chat_velocity: 4.1, velocity_zscore: 4.2, top_emotes: ["Pog"], composite_score: 0.71 },
    { start_time: 9667, end_time: 9705, peak_time: 9667, chat_velocity: 8.2, velocity_zscore: 7.4, top_emotes: ["CLIP IT"], composite_score: 0.97 },
    { start_time: 11520, end_time: 11560, peak_time: 11522, chat_velocity: 3.9, velocity_zscore: 3.8, top_emotes: ["LUL"], composite_score: 0.68 },
    { start_time: 14320, end_time: 14360, peak_time: 14324, chat_velocity: 5.9, velocity_zscore: 5.6, top_emotes: ["ICANT"], composite_score: 0.86 },
  ],
  clips: [
    {
      id: "sample_1",
      rank: 1,
      start_time: 9667,
      end_time: 9697,
      overall_score: 9.7,
      hook_caption: "He really thought nobody noticed",
      reason: "Chat 6× baseline · scream peak",
    },
    {
      id: "sample_2",
      rank: 2,
      start_time: 5788,
      end_time: 5818,
      overall_score: 9.1,
      hook_caption: "Chat lost it at this timing",
      reason: "Emote wall · laughter",
    },
    {
      id: "sample_3",
      rank: 3,
      start_time: 14324,
      end_time: 14354,
      overall_score: 8.6,
      hook_caption: "CLIP IT spam for 20 seconds straight",
      reason: '"CLIP IT" spam · loud reaction',
    },
    {
      id: "sample_4",
      rank: 4,
      start_time: 2110,
      end_time: 2140,
      overall_score: 7.8,
      hook_caption: "Raid arrival reaction",
      reason: "Chat spike · raid arrival",
    },
    {
      id: "sample_5",
      rank: 5,
      start_time: 7351,
      end_time: 7381,
      overall_score: 7.1,
      hook_caption: "Unexpected plot twist",
      reason: "Audio surge",
    },
    {
      id: "sample_6",
      rank: 6,
      start_time: 11522,
      end_time: 11552,
      overall_score: 6.8,
      hook_caption: "Emote wall moment",
      reason: "Emote wall",
    },
  ],
};

export default function SampleResultPage() {
  return <SampleResultView data={SAMPLE_DATA} />;
}
