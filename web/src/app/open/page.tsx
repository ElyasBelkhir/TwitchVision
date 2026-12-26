"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { checkLibraryKey, getStoredToken, openLibrary } from "@/lib/api";

type State = "checking" | "ready" | "bad" | "offline";

/** Where a private link lands: asks before this browser starts showing those clips. */
export default function OpenPage() {
  const router = useRouter();
  const [state, setState] = useState<State>("checking");
  const [key, setKey] = useState("");

  async function check(token: string) {
    setState("checking");
    try {
      setState((await checkLibraryKey(token)) ? "ready" : "bad");
    } catch {
      setState("offline");
    }
  }

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("key");
    if (!token) {
      // Effects can run twice in development, after the key is already out of the address bar
      if (!key) setState("bad");
      return;
    }
    // Keep the key out of the address bar and the browser history
    window.history.replaceState(null, "", "/open");
    setKey(token);
    check(token);
  }, []);

  const hasOwnClips = state === "ready" && !!getStoredToken() && getStoredToken() !== key;
  const button =
    "mt-4 inline-flex h-11 items-center rounded-[10px] bg-accent px-5 text-sm font-semibold text-bg";

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-bg px-6 text-center text-text">
      {state === "checking" && <Loader2 className="h-6 w-6 animate-spin text-accent" />}
      {state === "ready" && (
        <>
          <h1 className="font-display text-xl font-bold">Open these clips here?</h1>
          <p className="mt-3 max-w-sm text-sm text-text-secondary">
            Only continue if the link is your own. This browser will show those clips, and new ones
            you make will be saved with them.
            {hasOwnClips &&
              " The clips this browser has now are set aside, not deleted. You can switch back from My clips."}
          </p>
          <button
            type="button"
            onClick={() => {
              openLibrary(key);
              router.replace("/clips");
            }}
            className={button}
          >
            Open clips
          </button>
          <Link href="/clips" className="mt-2 inline-flex h-11 items-center text-sm text-text-muted">
            Cancel
          </Link>
        </>
      )}
      {state === "offline" && (
        <>
          <p className="text-sm text-text-secondary">Couldn&apos;t check the link.</p>
          <button type="button" onClick={() => check(key)} className={button}>
            Try again
          </button>
        </>
      )}
      {state === "bad" && (
        <>
          <p className="text-sm text-text-secondary">
            This link doesn&apos;t work. Copy a new one from My clips on your other device.
          </p>
          <Link href="/clips" className={button}>
            My clips
          </Link>
        </>
      )}
    </main>
  );
}
