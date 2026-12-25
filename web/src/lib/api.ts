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
  thumbnail_url?: string | null;
  user_feedback?: number | null;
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

export interface WatchItem {
  id: string;
  channel_login: string;
  preset: PromptPreset;
  ai_mode: AIMode;
  max_clips_per_stream: number;
  cooldown_minutes: number;
  discord_webhook_url?: string | null;
  enabled: boolean;
  created_at: string;
}

export interface LedgerEntry {
  id: string;
  entry_type: string;
  delta: number;
  balance_after: number;
  description: string;
  created_at: string;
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

/** Emails a one-time sign-in link. */
export async function requestSignInLink(email: string) {
  return apiFetch<{ sent: boolean }>("/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

/** Signs in with the token from the emailed link; the current guest's clips come along. */
export async function verifySignInLink(token: string) {
  const data = await apiFetch<UserProfile & { access_token: string }>("/v1/auth/login/verify", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
  setStoredToken(data.access_token);
  return data;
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

/** True only for people who signed in; guests and visitors are not. */
export function hasAccount(user: UserProfile | null): user is UserProfile {
  return user !== null && user.tier !== "guest";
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

/** Start a run for anyone, creating a guest session first if needed. */
export async function startClipJob(vodUrl: string, options: ClipOptions = DEFAULT_CLIP_OPTIONS) {
  await ensureSession();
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

export async function fetchLedger() {
  return apiFetch<{ credit_balance: number; tier: string; entries: LedgerEntry[] }>(
    "/v1/billing/ledger"
  );
}

export async function startCheckout(product_key: string) {
  return apiFetch<{ checkout_url: string }>("/v1/billing/checkout", {
    method: "POST",
    body: JSON.stringify({ product_key }),
  });
}

export async function updateClipHookTitle(clipId: string, hook_caption: string) {
  return apiFetch<{ id: string; hook_caption: string }>(`/v1/clips/${clipId}`, {
    method: "PATCH",
    body: JSON.stringify({ hook_caption }),
  });
}

export async function rerenderClip(
  clipId: string,
  payload: {
    start_time: number;
    end_time: number;
    hook_caption?: string;
    caption_style: CaptionStyle;
    show_hook_banner: boolean;
    layout_mode?: LayoutMode;
  }
) {
  return apiFetch<{
    status: string;
    clip_id: string;
    caption_style: CaptionStyle;
    layout_mode?: LayoutMode;
  }>(`/v1/clips/${clipId}/rerender`, { method: "POST", body: JSON.stringify(payload) });
}

export async function sendClipToDiscord(clipId: string, webhook_url: string) {
  return apiFetch<{ status: string; clip_id: string }>(`/v1/clips/${clipId}/discord`, {
    method: "POST",
    body: JSON.stringify({ webhook_url }),
  });
}

export async function fetchWatchlist() {
  return apiFetch<WatchItem[]>("/v1/watchlist");
}

export async function addWatchChannel(payload: {
  channel: string;
  preset: PromptPreset;
  ai_mode: AIMode;
  max_clips_per_stream: number;
  discord_webhook_url?: string;
}) {
  return apiFetch<{ id: string; channel_login: string; enabled: boolean }>("/v1/watchlist", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeWatchChannel(watchId: string) {
  return apiFetch<{ deleted: string }>(`/v1/watchlist/${watchId}`, { method: "DELETE" });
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

export type RecentJob = JobResponse & { preset: string; created_at: string };

export async function fetchRecentJobs(limit = 6) {
  return apiFetch<RecentJob[]>(`/v1/jobs?limit=${limit}`);
}

export interface GuestClipItem {
  id: string;
  rank: number;
  start_time: number;
  end_time: number;
  duration_seconds: number;
  overall_score: number;
  hook_caption: string;
  reason: string;
  signals: Record<string, unknown>;
  locked: boolean;
  video_url: string | null;
  thumbnail_url: string | null;
}

export interface GuestJobResultResponse {
  id: string;
  vod_id: string;
  vod_url: string;
  vod_title: string;
  channel: string;
  duration_seconds: number;
  status: "queued" | "running" | "completed" | "failed";
  stage: string;
  progress_percent: number;
  error_message?: string | null;
  is_owner: boolean;
  hype_moments: HypeMoment[];
  clips: GuestClipItem[];
}

export async function fetchGuestJobResult(jobId: string, guestToken?: string | null) {
  const headers: Record<string, string> = {};
  if (guestToken) headers["X-Guest-Token"] = guestToken;
  return apiFetch<GuestJobResultResponse>(`/v1/jobs/guest/${jobId}`, { headers });
}

export async function claimGuestJob(jobId: string, guestToken?: string | null) {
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
