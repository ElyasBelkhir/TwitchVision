"use client";

import { useEffect, useState } from "react";
import { Download, Link2, Undo2 } from "lucide-react";
import { getStoredToken, previousLibraryCount, restorePreviousLibrary } from "@/lib/api";

/** There are no accounts, so this is how clips are saved elsewhere or opened on another device. */
export function BackupPanel({
  clipCount,
  onDownloadAll,
}: {
  clipCount: number;
  onDownloadAll: () => void;
}) {
  const [message, setMessage] = useState("");
  const [link, setLink] = useState("");
  const [hasPrevious, setHasPrevious] = useState(false);

  useEffect(() => setHasPrevious(previousLibraryCount() > 0), []);

  async function copyLink() {
    const token = getStoredToken();
    if (!token) return;
    const url = `${window.location.origin}/open#key=${token}`;
    try {
      await navigator.clipboard.writeText(url);
      setLink("");
      setMessage("Private link copied. Open it on your other device.");
    } catch {
      setLink(url);
      setMessage("Copy this link and open it on your other device.");
    }
  }

  if (clipCount === 0 && !hasPrevious) return null;

  return (
    <section
      aria-label="Keep your clips"
      className="mt-8 rounded-[18px] border border-border-subtle bg-surface p-5"
    >
      <h2 className="text-sm font-semibold text-text">Keep your clips</h2>
      <p className="mt-1 max-w-2xl text-xs leading-relaxed text-text-muted">
        This browser holds the only key to your clips. Download them, or copy a private link that
        opens the same clips on another phone or computer. Anyone with that link can see and change
        them, so keep it to yourself.
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        {clipCount > 0 && (
          <>
            <button
              type="button"
              onClick={copyLink}
              className="inline-flex h-11 items-center gap-2 rounded-[10px] bg-accent px-4 text-xs font-semibold text-bg"
            >
              <Link2 className="h-3.5 w-3.5" />
              Copy private link
            </button>
            <button
              type="button"
              onClick={onDownloadAll}
              className="inline-flex h-11 items-center gap-2 rounded-[10px] border border-border-strong px-4 text-xs font-semibold text-text"
            >
              <Download className="h-3.5 w-3.5" />
              Download all {clipCount} {clipCount === 1 ? "clip" : "clips"}
            </button>
          </>
        )}
        {hasPrevious && (
          <button
            type="button"
            onClick={() => {
              restorePreviousLibrary();
              window.location.assign("/clips");
            }}
            className="inline-flex h-11 items-center gap-2 rounded-[10px] border border-border-strong px-4 text-xs font-semibold text-text"
          >
            <Undo2 className="h-3.5 w-3.5" />
            Switch back to this browser&apos;s earlier clips
          </button>
        )}
      </div>
      {message && <p className="mt-2 text-xs text-accent">{message}</p>}
      {link && (
        <input
          readOnly
          aria-label="Private link"
          value={link}
          onFocus={(e) => e.target.select()}
          className="mt-2 h-11 w-full rounded-[10px] border border-border-strong bg-surface-sunken px-3 font-mono text-xs text-text"
        />
      )}
    </section>
  );
}
