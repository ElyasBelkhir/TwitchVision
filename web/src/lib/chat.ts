/**
 * Reads a Twitch video's chat replay in the visitor's browser. Twitch gives the clipping server
 * only a small part of a chat, but answers a browser in full.
 */
const GQL = "https://gql.twitch.tv/gql";
const CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko";
const CHAT_HASH = "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a";
const SLICE_SEC = 600;
const PARALLEL = 8;
const TIME_LIMIT_MS = 4 * 60_000;

/** [seconds into the video, chatter, text] */
export type ChatLine = [number, string, string];

interface ChatNode {
  id: string;
  contentOffsetSeconds: number;
  commenter?: { displayName?: string } | null;
  message?: { fragments?: { text: string }[] } | null;
}

export function twitchVideoId(url: string): string | null {
  const match = url.trim().match(/(?:twitch\.tv\/(?:[\w]+\/)?(?:videos?|v)\/|^)(\d{6,})/);
  return match ? match[1] : null;
}

async function gql<T>(body: unknown, signal: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    try {
      const res = await fetch(GQL, {
        method: "POST",
        headers: { "Client-ID": CLIENT_ID },
        body: JSON.stringify(body),
        signal,
      });
      if (res.ok) return (await res.json()) as T;
    } catch (err) {
      if (signal.aborted) throw err;
    }
    if (attempt === 3) throw new Error("Twitch chat stopped answering");
    await new Promise((resolve) => setTimeout(resolve, 1000 * 2 ** attempt));
  }
}

async function chatPage(videoID: string, offset: number, signal: AbortSignal): Promise<ChatNode[]> {
  const answer = await gql<{ data?: { video?: { comments?: { edges: { node: ChatNode }[] } } } }>(
    {
      operationName: "VideoCommentsByOffsetOrCursor",
      variables: { videoID, contentOffsetSeconds: offset },
      extensions: { persistedQuery: { version: 1, sha256Hash: CHAT_HASH } },
    },
    signal
  );
  return answer.data?.video?.comments?.edges.map((edge) => edge.node) ?? [];
}

async function chatSlice(
  videoID: string,
  start: number,
  end: number,
  seen: Set<string>,
  lines: ChatLine[],
  signal: AbortSignal
): Promise<void> {
  let offset = start;
  let empty = 0;
  while (offset < end && empty < 4) {
    const page = await chatPage(videoID, offset, signal);
    if (page.length === 0) {
      empty += 1;
      offset += 30;
      continue;
    }
    empty = 0;
    let last = -1;
    for (const node of page) {
      const at = node.contentOffsetSeconds;
      last = Math.max(last, Math.floor(at));
      if (at >= end || seen.has(node.id)) continue;
      seen.add(node.id);
      const text = (node.message?.fragments ?? []).map((f) => f.text).join(" ").trim();
      if (text) lines.push([at, node.commenter?.displayName ?? "", text]);
    }
    offset = last >= offset ? last + 1 : offset + 30;
  }
}

/** The video's chat, or null if it can't be read. `onProgress` gets 0 to 100. */
export async function readTwitchChat(
  videoID: string,
  lookbackMinutes: number | null,
  onProgress?: (percent: number) => void
): Promise<ChatLine[] | null> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIME_LIMIT_MS);
  try {
    const answer = await gql<{ data?: { video?: { lengthSeconds?: number } | null } }>(
      { query: "query($id: ID!) { video(id: $id) { lengthSeconds } }", variables: { id: videoID } },
      controller.signal
    );
    const length = answer.data?.video?.lengthSeconds;
    if (!length) return null;

    const first = lookbackMinutes ? Math.max(0, length - lookbackMinutes * 60) : 0;
    const starts: number[] = [];
    for (let at = first; at < length; at += SLICE_SEC) starts.push(at);

    const seen = new Set<string>();
    const lines: ChatLine[] = [];
    let next = 0;
    let done = 0;
    const reader = async () => {
      while (next < starts.length) {
        const start = starts[next++];
        await chatSlice(videoID, start, Math.min(length + 5, start + SLICE_SEC), seen, lines, controller.signal);
        onProgress?.(Math.round((++done / starts.length) * 100));
      }
    };
    await Promise.all(Array.from({ length: Math.min(PARALLEL, starts.length) }, reader));
    return lines.length ? lines.sort((a, b) => a[0] - b[0]) : null;
  } catch {
    return null;
  } finally {
    controller.abort();
    clearTimeout(timer);
  }
}
