import { CaptionWord } from "@/lib/api";

export interface CaptionLine {
  start: number;
  end: number;
  words: CaptionWord[];
}

/** The same grouping the renderer uses: up to 3 words, split at pauses and sentence ends. */
export function captionLines(words: CaptionWord[]): CaptionLine[] {
  const lines: CaptionLine[] = [];
  for (const w of words) {
    const line = lines[lines.length - 1];
    const last = line?.words[line.words.length - 1];
    if (line && line.words.length < 3 && w.start - last.end < 0.6 && !/[.?!]$/.test(last.word)) {
      line.words.push(w);
      line.end = w.end;
    } else {
      lines.push({ start: w.start, end: w.end, words: [w] });
    }
  }
  return lines;
}

export function lineText(line: CaptionLine): string {
  return line.words.map((w) => w.word).join(" ");
}

/** New text for a line. The same word count keeps each word's timing; otherwise it's shared out. */
export function retime(line: CaptionLine, text: string): CaptionWord[] {
  const tokens = text.trim().split(/\s+/).filter(Boolean).map((t) => t.slice(0, 60));
  if (tokens.length === line.words.length) {
    return line.words.map((w, i) => ({ ...w, word: tokens[i] }));
  }
  const step = (line.end - line.start) / Math.max(1, tokens.length);
  return tokens.map((word, i) => ({
    word,
    start: line.start + i * step,
    end: line.start + (i + 1) * step,
  }));
}
