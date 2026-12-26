"""Which words to burn into a re-made clip."""
from typing import Callable, List, Optional, Tuple

from core.models import TranscriptWord


def merge_captions(
    stored: Optional[dict],
    edited: Optional[List[dict]],
    start: float,
    end: float,
    transcribe: Callable[[], List[TranscriptWord]],
) -> Tuple[List[TranscriptWord], dict]:
    """
    Words for [start, end], plus the block to keep on the clip for next time.

    `stored` is {"start", "end", "words"} from the last render: the stretch already
    transcribed, including any text the person fixed. `edited` replaces those words.
    `transcribe` is only called when the new cut reaches outside that stretch.
    """
    words: List[TranscriptWord] = []
    covered: Optional[Tuple[float, float]] = None
    if stored:
        covered = (float(stored["start"]), float(stored["end"]))
        source = stored.get("words", []) if edited is None else edited
        words = [TranscriptWord(**w) for w in source]

    # Half a second of slack: a cut that barely moves needs no new transcription
    if covered and start >= covered[0] - 0.5 and end <= covered[1] + 0.5:
        lo, hi = covered
    else:
        fresh = transcribe()
        if covered and start <= covered[1] and end >= covered[0]:
            words += [w for w in fresh if w.start < covered[0] or w.start >= covered[1]]
            lo, hi = min(start, covered[0]), max(end, covered[1])
        else:
            words, lo, hi = list(fresh), start, end

    words.sort(key=lambda w: w.start)
    return words, caption_block(words, lo, hi)


def caption_block(words: List[TranscriptWord], start: float, end: float) -> dict:
    return {"start": start, "end": end, "words": [w.model_dump(mode="json") for w in words]}
