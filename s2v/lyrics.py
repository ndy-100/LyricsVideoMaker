"""Fetch synced lyrics from LRCLIB (free, no API key).

LRCLIB is a public lyrics database with LRC timestamps contributed from music
platforms.  When a song has a matching entry, using that timeline is far more
accurate than transcribing a sung vocal with a speech model.
"""
from __future__ import annotations

import difflib
import json
import urllib.parse
import urllib.request


def _norm(s: str) -> str:
    return "".join(ch.lower() for ch in s if ch.isalnum())


def fetch_lrclib(title: str, artist: str = "", duration: float = 0.0,
                 timeout: float = 15.0) -> str | None:
    query = " ".join(x for x in (title, artist) if x).strip()
    if not query:
        return None
    url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers={"User-Agent": "s2v-lyrics/1.0"})
    try:
        data = json.load(urllib.request.urlopen(req, timeout=timeout))
    except Exception:
        return None
    if not isinstance(data, list):
        return None

    best = None
    best_score = -1e9
    for item in data:
        text = item.get("syncedLyrics") or ""
        if not text.strip():
            continue
        name = item.get("trackName") or ""
        who = item.get("artistName") or ""
        dur = item.get("duration") or 0
        score = 0.0
        if title:
            score += 2.0 * difflib.SequenceMatcher(None, _norm(title), _norm(name)).ratio()
        if artist:
            score += difflib.SequenceMatcher(None, _norm(artist), _norm(who)).ratio()
        if duration and dur:
            diff = abs(float(dur) - duration)
            if diff <= 2.0:
                score += 3.0
            elif diff <= 7.0:
                score += 1.0
            else:
                score -= min(6.0, diff / 5.0)
        if score > best_score:
            best_score = score
            best = text
    if best is None or best_score < 2.0:
        return None
    return best
