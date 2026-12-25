"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { Loader2 } from "lucide-react";
import { claimGuestJob } from "@/lib/api";

/** Old result links: move the run into My clips, then open it there. */
export default function OldResultPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const router = useRouter();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    claimGuestJob(jobId, localStorage.getItem(`tv_guest_token:${jobId}`))
      .then(() => router.replace(`/clips?job_id=${jobId}`))
      .catch(() => setFailed(true));
  }, [jobId, router]);

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-bg px-6 text-center text-text">
      {failed ? (
        <>
          <p className="text-sm text-text-secondary">
            These clips only open in the browser that made them.
          </p>
          <Link
            href="/app"
            className="mt-4 inline-flex h-11 items-center rounded-[10px] bg-accent px-5 text-sm font-semibold text-bg"
          >
            Make clips
          </Link>
        </>
      ) : (
        <Loader2 className="h-6 w-6 animate-spin text-accent" />
      )}
    </div>
  );
}
