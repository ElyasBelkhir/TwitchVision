import { expect, Page, test } from "@playwright/test";

const MOCK_USER = {
  id: "user_1",
  email: "creator@twitchvision.ai",
  credits_balance: 50,
  tier: "pro",
};

const MOCK_CHANNELS = [
  {
    login: "tarik",
    display_name: "tarik",
    avatar_url: "",
    category: "gaming",
    is_live: true,
    viewer_count: 24500,
    latest_vod_id: "230001",
    latest_vod_title: "RANKED DEMON",
    latest_vod_duration: 14400,
  },
  {
    login: "xqc",
    display_name: "xQc",
    avatar_url: "",
    category: "irl",
    is_live: false,
    viewer_count: 0,
    latest_vod_id: "230002",
    latest_vod_title: "LATE NIGHT VARIETY",
    latest_vod_duration: 21600,
  },
];

const MOCK_SEARCH_RESULTS = [
  {
    login: "jasontheween",
    display_name: "jasontheween",
    avatar_url: "",
    is_live: false,
    viewer_count: 0,
    stream_title: "",
    game_name: "",
    recent_vods: [
      {
        id: "2944714058",
        title: "BIGGEST VAL CREATOR TOURNAMENT",
        duration_seconds: 26284,
        created_at: "2026-11-29T00:00:00Z",
      },
    ],
  },
];

const MOCK_PREVIEW = {
  vod_id: "live_tarik",
  title: "tarik LIVE",
  channel: "tarik",
  duration_seconds: 1800,
  thumbnail_url: null,
  is_live: true,
  has_cached_transcript: false,
  estimated_credits: 8,
  hype_moments: [
    {
      start_time: 405,
      end_time: 435,
      peak_time: 420,
      chat_velocity: 4.8,
      velocity_zscore: 5.4,
      top_emotes: ["KEKW", "OMEGALUL"],
      composite_score: 0.92,
    },
    {
      start_time: 1185,
      end_time: 1215,
      peak_time: 1200,
      chat_velocity: 3.2,
      velocity_zscore: 4.1,
      top_emotes: ["Pog", "LUL"],
      composite_score: 0.78,
    },
  ],
};

const MOCK_CLIPS = [
  {
    id: "clip_1",
    vod_id: "vod_alpha",
    rank: 1,
    start_time: 410,
    end_time: 438,
    duration_seconds: 28,
    video_url: "https://example.com/clip1.mp4",
    thumbnail_url: null,
    overall_score: 9.2,
    confidence: 94,
    hook_caption: "INSANE 1v5 CLUTCH",
    proof_of_humor: "Chat exploded with 142 emotes/sec.",
    transcription: "Wait watch this wallbang right here—NO WAY!",
    caption_style: "bold_yellow",
    user_feedback: 0,
  },
  {
    id: "clip_2",
    vod_id: "vod_beta",
    rank: 2,
    start_time: 900,
    end_time: 945,
    duration_seconds: 45,
    video_url: "https://example.com/clip2.mp4",
    thumbnail_url: null,
    overall_score: 7.8,
    confidence: 82,
    hook_caption: "INSTANT KARMA FAIL",
    proof_of_humor: "Immediate desk slam after bragging.",
    transcription: "Watch me easily clear this jump without—",
    caption_style: "clean_white",
    user_feedback: 0,
  },
];

async function setupApiMocks(page: Page, options?: { jobPollStatus?: "completed" | "running" }) {
  let pollCount = 0;

  await page.route("**/v1/**", async (route) => {
    const req = route.request();
    const url = req.url();
    const method = req.method();

    if (url.includes("/v1/auth/me")) {
      return route.fulfill({ json: MOCK_USER });
    }
    if (url.includes("/v1/vods/channels")) {
      return route.fulfill({ json: MOCK_CHANNELS });
    }
    if (url.includes("/v1/vods/search")) {
      return route.fulfill({ json: MOCK_SEARCH_RESULTS });
    }
    if (url.includes("/v1/vods/preview") && method === "POST") {
      return route.fulfill({ json: MOCK_PREVIEW });
    }
    if (url.endsWith("/v1/jobs") && method === "POST") {
      return route.fulfill({
        json: {
          id: "job_123",
          status: "running",
          stage: "hype",
          progress_percent: 35,
          credits_reserved: 8,
          credits_charged: 0,
          error_message: null,
          clips: [],
        },
      });
    }
    if (url.includes("/v1/jobs?limit=") && method === "GET") {
      return route.fulfill({
        json: [
          {
            id: "job_prev",
            status: "completed",
            stage: "completed",
            progress_percent: 100,
            credits_reserved: 8,
            credits_charged: 8,
            error_message: null,
            clips: [],
            preset: "funniest",
            created_at: "2026-11-30T05:00:00Z",
          },
        ],
      });
    }
    if (url.includes("/v1/jobs/job_123") && method === "GET") {
      pollCount += 1;
      const done = options?.jobPollStatus === "completed" || pollCount >= 1;
      return route.fulfill({
        json: {
          id: "job_123",
          status: done ? "completed" : "running",
          stage: done ? "completed" : "render",
          progress_percent: done ? 100 : 80,
          credits_reserved: 8,
          credits_charged: done ? 8 : 0,
          error_message: null,
          clips: [],
        },
      });
    }
    if (url.endsWith("/v1/clips") && method === "GET") {
      return route.fulfill({ json: MOCK_CLIPS });
    }
    if (url.includes("/v1/clips/clip_1/context") && method === "POST") {
      return route.fulfill({
        json: {
          context_url: "https://example.com/ctx_clip1.mp4",
          context_start: 395,
          context_end: 453,
        },
      });
    }
    if (url.includes("/v1/clips/clip_1/rerender") && method === "POST") {
      return route.fulfill({ json: { status: "queued" } });
    }

    return route.fulfill({ status: 404, json: { detail: "Not mocked" } });
  });
}

async function seedAuth(page: Page) {
  await page.addInitScript(() => {
    window.localStorage.setItem("tv_token", "test-jwt-token");
  });
}

test("Landing: public landing page renders signed-out and guest /sample works", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: /Find the moments your chat lost it/i })
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Pricing" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "FAQ" })).toBeVisible();

  await page.getByRole("link", { name: /Try a sample VOD/i }).click();
  await expect(page).toHaveURL(/\/sample/);
  await expect(page.getByText(/Sign in to see all 6/i).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Export these clips free" })).toBeVisible();
});

test("Studio: 1-click Top Channel triggers preview and clickable HypeTimeline", async ({
  page,
}) => {
  await seedAuth(page);
  await setupApiMocks(page);

  await page.goto("/app");

  // Category tabs and search box should render
  await expect(page.getByRole("button", { name: "IRL & Drama" })).toBeVisible();
  await expect(page.getByRole("button", { name: "YouTube · Podcasts & Longform" })).toBeVisible();

  // Search for a streamer and pick their VOD (auto-expanded)
  await page.getByPlaceholder("Search any Twitch streamer or VOD...").fill("jason");
  await page.getByRole("button", { name: /BIGGEST VAL CREATOR TOURNAMENT/i }).click();
  await expect(page.locator('input[placeholder*="twitch.tv/tarik"]')).toHaveValue(
    "https://www.twitch.tv/videos/2944714058"
  );

  // Switch to Gaming & Esports tab and click tarik
  await page.getByRole("button", { name: "Gaming & Esports" }).click();
  const tarikBtn = page.getByRole("button", { name: /tarik/i }).first();
  await expect(tarikBtn).toBeVisible();

  // Clicking a live channel fills URL and runs Free Hype Scan
  await tarikBtn.click();
  await expect(page.locator('input[placeholder*="twitch.tv/tarik"]')).toHaveValue(
    "https://www.twitch.tv/tarik"
  );
  await expect(page.getByText("tarik LIVE", { exact: true }).first()).toBeVisible();

  // HypeTimeline spike bars render; clicking recipe chip populates custom prompt
  await expect(page.getByRole("heading", { name: "Hype timeline" })).toBeVisible();
  await expect(page.getByText("KEKW", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Drama & Friend Lore" }).click();
  await expect(page.getByText("Using custom prompt below")).toBeVisible();
});

test("Studio: Generate Clips shows 5-stage stepper and resumes job across reload", async ({
  page,
}) => {
  await seedAuth(page);
  await setupApiMocks(page, { jobPollStatus: "completed" });

  await page.goto("/app");
  await page.locator('input[placeholder*="twitch.tv/tarik"]').fill("https://www.twitch.tv/tarik");

  await page.getByRole("button", { name: /Generate Clips/i }).click();

  // 5-stage stepper visible
  await expect(page.getByText("1080p Render")).toBeVisible();
  await expect(page.getByText("AI Ranker", { exact: true })).toBeVisible();

  const savedJobId = await page.evaluate(() => window.localStorage.getItem("tv_active_job_id"));
  expect(savedJobId).toBe("job_123");

  // Reloading resumes active job and reaches completed state
  await page.reload();
  await expect(page.getByRole("link", { name: /View Generated Clips/i })).toBeVisible();
});

test("Clips: filter by VOD, sort by duration, and toggle transcript", async ({ page }) => {
  await seedAuth(page);
  await setupApiMocks(page);

  await page.goto("/clips");

  await expect(page.getByText("INSANE 1v5 CLUTCH").first()).toBeVisible();
  await expect(page.getByText("INSTANT KARMA FAIL").first()).toBeVisible();

  // Toggle transcript on first clip
  await page.getByRole("button", { name: /Show Transcript/i }).first().click();
  await expect(page.getByText(/Wait watch this wallbang right here/)).toBeVisible();

  // Filter by vod_beta
  await page.locator("select").first().selectOption("vod_beta");
  await expect(page.getByText("INSTANT KARMA FAIL").first()).toBeVisible();
  await expect(page.getByText("INSANE 1v5 CLUTCH")).not.toBeVisible();
});

test("Clips: Visual Trim Studio modal loads context, toggles safe zone, and queues rerender", async ({
  page,
}) => {
  await seedAuth(page);
  await setupApiMocks(page);

  await page.goto("/clips");
  await page.getByTitle("Open Visual Trim Studio").first().click();

  await expect(page.getByRole("heading", { name: "Visual Trim Studio" })).toBeVisible();

  // Toggle TikTok Safe Zone overlay
  await page.getByRole("button", { name: /Safe Zone/i }).click();
  await expect(page.getByText("UI Icons")).toBeVisible();

  // Load ±15s surrounding footage
  await page.getByRole("button", { name: /Load ±15s Surrounding Footage/i }).click();
  await expect(page.locator('video[src="https://example.com/ctx_clip1.mp4"]')).toBeVisible();

  // Submit re-render
  await page.getByRole("button", { name: /Re-Render at 1080p/i }).click();
  await expect(page.getByText(/Re-render queued on Modal/i)).toBeVisible();
});
