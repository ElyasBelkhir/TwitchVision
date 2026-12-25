"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Loader2 } from "lucide-react";
import { AuthGate } from "@/components/AuthGate";
import { Navbar } from "@/components/Navbar";
import { verifySignInLink } from "@/lib/api";

export default function SignInPage() {
  const router = useRouter();
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState("");
  const started = useRef(false); // links work once, so never verify twice

  useEffect(() => {
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (!token || started.current) return;
    started.current = true;
    setVerifying(true);
    window.history.replaceState(null, "", "/signin");
    verifySignInLink(token)
      .then(() => router.push("/clips"))
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Could not sign you in");
        setVerifying(false);
      });
  }, [router]);

  return (
    <div className="min-h-screen bg-bg pb-24 lg:pb-0 lg:pl-[228px]">
      <Navbar user={null} onSignOut={() => {}} />
      <main className="px-4 py-8">
        {verifying ? (
          <p className="mt-10 flex items-center justify-center gap-2 text-sm text-text-muted">
            <Loader2 className="h-4 w-4 animate-spin text-accent" />
            Signing you in...
          </p>
        ) : (
          <>
            {error && (
              <p className="mx-auto max-w-md rounded-[12px] border border-red-500/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
                {error} Ask for a new link below.
              </p>
            )}
            <AuthGate />
          </>
        )}
      </main>
    </div>
  );
}
