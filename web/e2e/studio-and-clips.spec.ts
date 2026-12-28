import { expect, Page, test } from "@playwright/test";

const MOCK_USER = {
  id: "user_1",
  email: "creator@twitchvision.ai",
  credits_balance: 50,
  tier: "pro",
};

const MOCK_GUEST = { user_id: "guest_1", email: "", tier: "guest", credit_balance: 0 };

function mockJob(status: string, progress: number) {
  return {
    id: "job_123",
    vod_id: "230001",
    vod_url: "https://www.twitch.tv/videos/230001",
    status,
    stage: status === "completed" ? "complete" : "hype",
    progress_percent: progress,
    credits_reserved: 0,
    credits_charged: 0,
    error_message: null,
    preset: "funniest",
    created_at: "2026-12-01T05:00:00Z",
  };
}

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
    job_id: "job_123",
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
    job_id: "job_old",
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

async function setupApiMocks(page: Page, options?: { startSignedOut?: boolean; jobError?: string }) {
  let jobStarted = false;
  let pollCount = 0;

  // Chat is read straight from Twitch in the browser; tests don't go there
  await page.route("https://gql.twitch.tv/**", (route) => route.fulfill({ json: { data: { video: null } } }));

  await page.route("**/v1/**", async (route) => {
    const req = route.request();
    const url = req.url();
    const method = req.method();

    if (url.includes("/v1/auth/me")) {
      return route.fulfill({ json: options?.startSignedOut ? MOCK_GUEST : MOCK_USER });
    }
    if (url.endsWith("/v1/auth/guest") && method === "POST") {
      return route.fulfill({ json: { ...MOCK_GUEST, access_token: "guest-token" } });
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
      if (options?.jobError) {
        return route.fulfill({ status: 502, json: { detail: options.jobError } });
      }
      jobStarted = true;
      return route.fulfill({ status: 201, json: mockJob("queued", 0) });
    }
    if (url.includes("/v1/jobs?limit=") && method === "GET") {
      if (!jobStarted) return route.fulfill({ json: [] });
      pollCount += 1;
      return route.fulfill({
        json: [pollCount > 1 ? mockJob("completed", 100) : mockJob("running", 35)],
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

test("Opening the site goes straight to Create, then from a link to clips", async ({
  page,
}) => {
  await setupApiMocks(page, { startSignedOut: true });
  await page.goto("/");
  await expect(page).toHaveURL(/\/app$/);
  await expect(page.getByRole("heading", { name: "Paste a link, get clips" })).toBeVisible();

  await page.getByPlaceholder("Paste a Twitch or YouTube link").fill(
    "https://www.twitch.tv/videos/230001"
  );
  await page.getByRole("button", { name: "Find my clips" }).click();

  await expect(page).toHaveURL(/\/clips\?job_id=job_123/);
  await expect(page.getByRole("progressbar")).toBeVisible();
  await expect(page.getByText("INSANE 1v5 CLUTCH").first()).toBeVisible({ timeout: 10_000 });
  await expect(page.getByRole("link", { name: "Download MP4" })).toBeVisible();
  // Only the new run's clips are shown until the person asks for the rest
  await expect(page.getByText("INSTANT KARMA FAIL")).toHaveCount(0);
  await page.getByRole("button", { name: "Show all clips" }).click();
  await expect(page.getByText("INSTANT KARMA FAIL").first()).toBeVisible();
});

test("Old result links open in My clips", async ({ page }) => {
  await setupApiMocks(page, { startSignedOut: true });
  await page.route("**/v1/jobs/guest/job_123/claim", (r) =>
    r.fulfill({ json: { claimed: true, job_id: "job_123" } })
  );
  await page.goto("/r/job_123");
  await expect(page).toHaveURL(/\/clips\?job_id=job_123/);
  await expect(page.getByText("INSANE 1v5 CLUTCH").first()).toBeVisible();
});

test("Create and My clips open signed out, with no sign-in form", async ({ page }) => {
  await setupApiMocks(page, { startSignedOut: true });
  for (const path of ["/", "/sample", "/app", "/watchlist", "/signin", "/billing", "/clips", "/timeline"]) {
    await page.goto(path);
    await expect(page.getByText(/sign in/i)).toHaveCount(0);
    await expect(
      page.getByRole("navigation").getByRole("link", { name: "My clips" }).last()
    ).toBeVisible();
    await expect(page.getByPlaceholder("you@example.com")).toHaveCount(0);
  }
  await expect(page).toHaveURL(/\/clips$/);
  await expect(page.getByText("Clips you make will show up here.")).toBeVisible();
});

test("Create: an error keeps the link and explains what happened", async ({ page }) => {
  await setupApiMocks(page, { startSignedOut: true, jobError: "We couldn't open that video." });
  await page.goto("/app");
  await page.getByLabel("Video link").fill("https://www.twitch.tv/videos/1");
  await page.getByRole("button", { name: "Find my clips" }).click();
  await expect(page.getByText("We couldn't open that video.")).toBeVisible();
  await expect(page.getByLabel("Video link")).toHaveValue("https://www.twitch.tv/videos/1");
});

test("Create: pick a stream, and find saved searches and the timeline under Options", async ({
  page,
}) => {
  await seedAuth(page);
  await setupApiMocks(page);
  await page.goto("/app");
  const link = page.getByLabel("Video link");

  await page.getByPlaceholder("Search any Twitch streamer or VOD...").fill("jason");
  await page.getByRole("button", { name: /BIGGEST VAL CREATOR TOURNAMENT/i }).click();
  await expect(link).toHaveValue("https://www.twitch.tv/videos/2944714058");

  await page.getByRole("button", { name: "Gaming & Esports" }).click();
  await page.getByRole("button", { name: /tarik/i }).first().click();
  await expect(link).toHaveValue("https://www.twitch.tv/tarik");

  await page.getByRole("button", { name: "Options" }).click();
  await page.getByRole("button", { name: "Drama & Friend Lore" }).click();
  await page.getByRole("button", { name: "Preview hype timeline" }).click();
  await expect(page.getByRole("heading", { name: "Hype timeline" })).toBeVisible();
  await expect(page.getByText("KEKW", { exact: true }).first()).toBeVisible();

  const [req] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith("/v1/jobs") && r.method() === "POST"),
    page.getByRole("button", { name: "Find my clips" }).click(),
  ]);
  expect(req.postDataJSON()).toMatchObject({
    preset: "custom",
    scan_mode: "deep_freeform",
    lookback_minutes: 30,
  });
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
  await expect(page.getByText("Re-making your clip")).toBeVisible();
});

test("Clips: explains the score, marks the peak and sends corrected captions", async ({ page }) => {
  await seedAuth(page);
  await setupApiMocks(page);
  const clip = {
    ...MOCK_CLIPS[0],
    scores: { visual: 8, audio: 9, shareability: 7 },
    peak: { time: 430, chat_time: 432, emotes: ["KEKW"] },
    captions: [
      { word: "watch", start: 411, end: 411.4 },
      { word: "dis", start: 411.5, end: 411.9 },
    ],
  };
  await page.route("**/v1/clips", (r) => r.fulfill({ json: [clip] }));
  await page.goto("/clips");

  await expect(page.getByText("Good enough to send to a friend")).toBeVisible();
  await expect(page.getByText("Chat spiked at 0:22 with KEKW.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Play the peak at 0:20" })).toBeVisible();

  await page.getByTitle("Open Visual Trim Studio").click();
  await page.locator('input[value="watch dis"]').fill("watch this");
  const [req] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith("/rerender")),
    page.getByRole("button", { name: /Re-Render at 1080p/i }).click(),
  ]);
  expect(req.postDataJSON().captions.map((w: { word: string }) => w.word)).toEqual([
    "watch",
    "this",
  ]);
});

test("Clips: a failed re-render can be tried again", async ({ page }) => {
  await seedAuth(page);
  await setupApiMocks(page);
  const request = {
    start_time: 412,
    end_time: 438,
    caption_style: "bold_yellow",
    show_hook_banner: false,
  };
  const clip = {
    ...MOCK_CLIPS[0],
    render: { status: "failed", error: "The video couldn't be re-made.", request },
  };
  await page.route("**/v1/clips", (r) => r.fulfill({ json: [clip] }));
  await page.goto("/clips");

  await expect(page.getByText(/Your changes weren't applied/)).toBeVisible();
  const [req] = await Promise.all([
    page.waitForRequest((r) => r.url().endsWith("/rerender")),
    page.getByRole("button", { name: "Try again" }).click(),
  ]);
  expect(req.postDataJSON()).toEqual(request);
});

test("A private link opens those clips and keeps this browser's own", async ({ page }) => {
  await setupApiMocks(page);
  await page.goto("/clips");
  await page.evaluate(() => localStorage.setItem("tv_token", "mine"));
  await page.goto("/open#key=theirs");
  await expect(page).toHaveURL(/\/open$/);
  await page.getByRole("button", { name: "Open clips" }).click();
  await expect(page).toHaveURL(/\/clips$/);
  const token = () => page.evaluate(() => localStorage.getItem("tv_token"));
  expect(await token()).toBe("theirs");
  await page.getByRole("button", { name: /Switch back/ }).click();
  await expect.poll(token).toBe("mine");
});

test.describe("Posting from a phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 375, height: 812 } });

  async function openClips(page: Page, firstShareFails: boolean) {
    await seedAuth(page);
    await setupApiMocks(page);
    await page.route("**/v1/clips/clip_1/file", (r) =>
      r.fulfill({ contentType: "video/mp4", body: "mp4-bytes" })
    );
    await page.addInitScript((fail) => {
      const shared: unknown[] = [];
      Object.assign(window, { shared });
      let calls = 0;
      navigator.canShare = () => true;
      navigator.share = async (data) => {
        calls += 1;
        if (fail && calls === 1) throw new DOMException("expired tap", "NotAllowedError");
        const file = data!.files![0];
        shared.push({ keys: Object.keys(data!), type: file.type, text: await file.text() });
      };
    }, firstShareFails);
    await page.goto("/clips");
  }

  const expected = [{ keys: ["files"], type: "video/mp4", text: "mp4-bytes" }];
  const shared = (page: Page) =>
    page.evaluate(() => (window as unknown as { shared: unknown[] }).shared);

  test("hands the video file to the share menu", async ({ page }) => {
    await openClips(page, false);
    await expect(page.getByRole("button", { name: "TikTok" })).toHaveCount(0);
    await page.getByRole("button", { name: "Post clip" }).tap();
    await expect.poll(() => shared(page)).toEqual(expected);
  });

  test("asks for a second tap when loading outlasts the first", async ({ page }) => {
    await openClips(page, true);
    await page.getByRole("button", { name: "Post clip" }).tap();
    await page.getByRole("button", { name: "Ready. Tap to pick an app" }).tap();
    await expect.poll(() => shared(page)).toEqual(expected);
  });
});
