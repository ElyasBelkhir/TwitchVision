import { readTwitchChat, twitchVideoId } from "./chat";

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export type PromptPreset =
  | "funniest"
  | "hype_plays"
  | "rage_fails"
  | "stories_takes"
  | "custom";

export type AIMode = "standard" | "pro";
export type ScanMode = "preset_hype" | "deep_freeform";
export type CaptionStyle = "bold_yellow" | "clean_white" | "none";

export interface HypeMoment {
  start_time: number;
  end_time: number;
  peak_time: number;
  chat_velocity: number;
  velocity_zscore: number;
  top_emotes: string[];
  composite_score: number;
}

export interface VodPreviewResponse {
  vod_id: string;
  title: string;
  channel: string;
  duration_seconds: number;
  is_live: boolean;
  has_cached_transcript: boolean;
  estimated_credits: number;
  hype_moments: HypeMoment[];
}

export interface JobResponse {
  id: string;
  vod_id: string;
  vod_url: string;
  status: "queued" | "running" | "completed" | "failed";
  stage: string;
  progress_percent: number;
  credits_reserved: number;
  credits_charged: number;
  error_message?: string | null;
}

export interface CaptionWord {
  word: string;
  start: number;
  end: number;
}

export interface ClipPeak {
  time?: number | null;
  chat_time?: number | null;
  replay_time?: number | null;
  emotes?: string[];
}

export interface RerenderPayload {
  start_time: number;
  end_time: number;
  hook_caption?: string;
  caption_style: CaptionStyle;
  show_hook_banner: boolean;
  layout_mode?: LayoutMode;
  captions?: CaptionWord[] | null;
}

export interface ClipRender {
  status: "rendering" | "failed";
  error?: string | null;
  request: RerenderPayload;
}

export interface ClipItem {
  id: string;
  job_id: string;
  vod_id: string;
  streamer?: string;
  vod_title?: string;
  preset?: string;
  rank: number;
  start_time: number;
  end_time: number;
  duration_seconds: number;
  overall_score: number;
  confidence: number;
  intent_match_score: number;
  hook_caption: string;
  proof_of_humor: string;
  hook_strength: string;
  transcription: string;
  caption_style?: CaptionStyle;
  video_url: string;
  /** Like video_url, but the browser saves the file instead of playing it. */
  download_url?: string;
  thumbnail_url?: string | null;
  user_feedback?: number | null;
  search?: string;
  scores?: { visual: number; audio: number; shareability: number };
  peak?: ClipPeak | null;
  captions?: CaptionWord[] | null;
  layout_mode?: LayoutMode;
  /** Changes when a re-render replaces the video. */
  version?: string | null;
  render?: ClipRender | null;
  link_expires_seconds?: number;
}

export type ClipLengthRange = "15-30" | "30-60" | "60-90";
export type ChannelCategory = "all" | "irl" | "gaming" | "youtube";
export type LayoutMode = "cam_game" | "game_only" | "cam_only";

export interface YouTubeShow {
  id: string;
  channel: string;
  category: string;
  query: string;
  avatar_url: string;
  description: string;
}

export interface YouTubeSearchResult {
  id: string;
  title: string;
  channel: string;
  duration_seconds: number;
  url: string;
  thumbnail: string;
}

export interface TopChannel {
  login: string;
  display_name: string;
  avatar_url: string;
  category?: string;
  is_live: boolean;
  viewer_count: number;
  latest_vod_id?: string | null;
  latest_vod_title: string;
  latest_vod_duration: number;
}

export interface RecentVodItem {
  id: string;
  title: string;
  duration_seconds: number;
  created_at: string;
}

export interface StreamerSearchResult {
  login: string;
  display_name: string;
  avatar_url: string;
  is_live: boolean;
  viewer_count: number;
  stream_title: string;
  game_name: string;
  recent_vods: RecentVodItem[];
}

export interface ClipContextResponse {
  context_url: string;
  context_start: number;
  context_end: number;
}

export interface UserProfile {
  user_id: string;
  email: string;
  twitch_login?: string | null;
  tier: string;
  credit_balance: number;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("tv_token");
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) localStorage.setItem("tv_token", token);
  else localStorage.removeItem("tv_token");
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(
      typeof err.detail === "string" ? err.detail : `Request failed (${res.status})`,
      res.status
    );
  }
  return res.json();
}

/** The clip as a file, for the phone's share menu. */
export async function fetchClipFile(clip: ClipItem): Promise<File> {
  const res = await fetch(`${API_BASE}/v1/clips/${clip.id}/file`, {
    headers: { Authorization: `Bearer ${getStoredToken()}` },
  });
  if (!res.ok) throw new ApiError("Could not load the clip", res.status);
  return new File([await res.blob()], `clip_${clip.rank}.mp4`, { type: "video/mp4" });
}

// Keys this browser used before opening a private link, newest last
const PREVIOUS_KEYS = "tv_previous_tokens";

function previousKeys(): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(PREVIOUS_KEYS) || "[]");
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

export function previousLibraryCount(): number {
  return typeof window === "undefined" ? 0 : previousKeys().length;
}

/** Show another library in this browser. The current key is set aside, never thrown away. */
export function openLibrary(token: string): void {
  const current = getStoredToken();
  if (current && current !== token) {
    const kept = previousKeys().filter((k) => k !== current && k !== token);
    localStorage.setItem(PREVIOUS_KEYS, JSON.stringify([...kept, current]));
  }
  setStoredToken(token);
}

export function restorePreviousLibrary(): void {
  const last = previousKeys().pop();
  if (last) openLibrary(last);
}

/** Whether a private link's key still works. Throws if that can't be checked. */
export async function checkLibraryKey(token: string): Promise<boolean> {
  const res = await fetch(`${API_BASE}/v1/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (res.status === 401) return false;
  if (!res.ok) throw new ApiError("Could not check the link", res.status);
  return true;
}

export async function fetchMe() {
  return apiFetch<UserProfile>("/v1/auth/me");
}

/** The saved user, or null for a first-time visitor or an expired session. */
export async function loadSession(): Promise<UserProfile | null> {
  if (!getStoredToken()) return null;
  try {
    return await fetchMe();
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      setStoredToken(null);
      return null;
    }
    throw err;
  }
}

/** Like loadSession, but starts a guest session when there is none. */
export async function ensureSession(): Promise<UserProfile> {
  const existing = await loadSession();
  if (existing) return existing;
  const guest = await apiFetch<UserProfile & { access_token: string }>("/v1/auth/guest", {
    method: "POST",
  });
  setStoredToken(guest.access_token);
  return guest;
}

export interface ClipOptions {
  preset: PromptPreset;
  custom_prompt: string;
  ai_mode: AIMode;
  max_clips: number;
  enable_captions: boolean;
  lookback_minutes: number | null;
  target_duration_range: ClipLengthRange;
}

export const DEFAULT_CLIP_OPTIONS: ClipOptions = {
  preset: "funniest",
  custom_prompt: "",
  ai_mode: "standard",
  max_clips: 3,
  enable_captions: true,
  lookback_minutes: null,
  target_duration_range: "30-60",
};

/**
 * Read the video's chat here and hand it to the server, which can only get part of it itself.
 * A run still starts if this fails.
 */
async function sendChat(
  vodUrl: string,
  lookbackMinutes: number | null,
  onProgress?: (percent: number) => void
): Promise<void> {
  const videoId = twitchVideoId(vodUrl);
  if (!videoId || typeof CompressionStream === "undefined") return;
  const messages = await readTwitchChat(videoId, lookbackMinutes, onProgress);
  if (!messages) return;
  try {
    const json = new Blob([JSON.stringify({ messages })]);
    const body = await new Response(json.stream().pipeThrough(new CompressionStream("gzip"))).blob();
    await apiFetch(`/v1/vods/${videoId}/chat`, {
      method: "PUT",
      headers: { "Content-Type": "application/gzip" },
      body,
    });
  } catch (err) {
    console.warn("Could not send the chat", err);
  }
}

/** Start a run for anyone, creating a guest session first if needed. */
export async function startClipJob(
  vodUrl: string,
  options: ClipOptions = DEFAULT_CLIP_OPTIONS,
  onChatProgress?: (percent: number) => void
) {
  await ensureSession();
  await sendChat(vodUrl, options.lookback_minutes, onChatProgress);
  const prompt = options.custom_prompt.trim();
  return createJob({
    ...options,
    vod_url: vodUrl.trim(),
    custom_prompt: prompt,
    preset: prompt ? "custom" : options.preset,
    scan_mode: prompt ? "deep_freeform" : "preset_hype",
  });
}

export async function previewVod(payload: {
  vod_url: string;
  scan_mode: ScanMode;
  ai_mode: AIMode;
  max_clips: number;
  lookback_minutes?: number | null;
}) {
  return apiFetch<VodPreviewResponse>("/v1/vods/preview", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function createJob(payload: {
  vod_url: string;
  preset: PromptPreset;
  custom_prompt: string;
  ai_mode: AIMode;
  scan_mode: ScanMode;
  max_clips: number;
  enable_captions: boolean;
  lookback_minutes?: number | null;
  target_duration_range?: ClipLengthRange;
}) {
  return apiFetch<JobResponse>("/v1/jobs", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function fetchJob(jobId: string) {
  return apiFetch<JobResponse>(`/v1/jobs/${jobId}`);
}

export async function cancelJob(jobId: string) {
  return apiFetch<JobResponse>(`/v1/jobs/${jobId}/cancel`, {
    method: "POST",
  });
}

export async function fetchClips(jobId?: string) {
  const qs = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  return apiFetch<ClipItem[]>(`/v1/clips${qs}`);
}

export async function sendClipFeedback(clipId: string, rating: 1 | -1) {
  return apiFetch<{ clip_id: string; user_feedback: number }>(`/v1/clips/${clipId}/feedback`, {
    method: "POST",
    body: JSON.stringify({ rating }),
  });
}

export async function updateClipHookTitle(clipId: string, hook_caption: string) {
  return apiFetch<{ id: string; hook_caption: string }>(`/v1/clips/${clipId}`, {
    method: "PATCH",
    body: JSON.stringify({ hook_caption }),
  });
}

export async function rerenderClip(clipId: string, payload: RerenderPayload) {
  return apiFetch<{ status: string; clip_id: string }>(`/v1/clips/${clipId}/rerender`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function sendClipToDiscord(clipId: string, webhook_url: string) {
  return apiFetch<{ status: string; clip_id: string }>(`/v1/clips/${clipId}/discord`, {
    method: "POST",
    body: JSON.stringify({ webhook_url }),
  });
}

export async function fetchTopChannels() {
  return apiFetch<TopChannel[]>("/v1/vods/channels");
}

export async function searchChannels(query: string) {
  return apiFetch<StreamerSearchResult[]>(
    `/v1/vods/search?q=${encodeURIComponent(query.trim())}`
  );
}

export async function fetchFeaturedYouTube() {
  return apiFetch<YouTubeShow[]>("/v1/vods/youtube/featured");
}

export async function searchYouTubeVideos(query: string) {
  return apiFetch<YouTubeSearchResult[]>(
    `/v1/vods/youtube/search?q=${encodeURIComponent(query.trim())}`
  );
}

export type RecentJob = JobResponse & {
  preset: string;
  created_at: string;
  custom_prompt?: string;
  ai_mode?: AIMode;
  scan_mode?: ScanMode;
  max_clips?: number;
  enable_captions?: boolean;
  lookback_minutes?: number | null;
  target_duration_range?: ClipLengthRange;
};

/** Run a past job again with the settings it had. */
export async function retryJob(job: RecentJob) {
  await sendChat(job.vod_url, job.lookback_minutes ?? null);
  return createJob({
    vod_url: job.vod_url,
    preset: job.preset as PromptPreset,
    custom_prompt: job.custom_prompt ?? "",
    ai_mode: job.ai_mode ?? "standard",
    scan_mode: job.scan_mode ?? "preset_hype",
    max_clips: job.max_clips ?? DEFAULT_CLIP_OPTIONS.max_clips,
    enable_captions: job.enable_captions ?? true,
    lookback_minutes: job.lookback_minutes ?? null,
    target_duration_range: job.target_duration_range ?? "30-60",
  });
}

export async function fetchRecentJobs(limit = 6) {
  return apiFetch<RecentJob[]>(`/v1/jobs?limit=${limit}`);
}

export async function claimGuestJob(jobId: string, guestToken: string | null) {
  await ensureSession();
  const headers: Record<string, string> = {};
  if (guestToken) headers["X-Guest-Token"] = guestToken;
  return apiFetch<{ claimed: boolean; job_id: string }>(`/v1/jobs/guest/${jobId}/claim`, {
    method: "POST",
    headers,
  });
}

export async function fetchClipContext(clipId: string) {
  return apiFetch<ClipContextResponse>(`/v1/clips/${clipId}/context`, {
    method: "POST",
  });
}
