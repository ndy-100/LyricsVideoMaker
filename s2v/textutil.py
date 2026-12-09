"""Text helpers: language detection, tokenization, furigana, width estimates."""
from __future__ import annotations

import re
import unicodedata

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
LATIN_RE = re.compile(
    r"[0-9A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff\u0100-\u017f\u0400-\u04ff]"
    r"+(?:['\u2019\-][0-9A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff\u0100-\u017f\u0400-\u04ff]+)*"
)

SECTION_RE = re.compile(r"^\s*[\[\(【（].{0,30}[\]\)】）]\s*$")
SMALL_KANA = set("ぁぃぅぇぉゃゅょゎァィゥェォャュョヮ")

FRENCH_HINTS = {
    "le", "la", "les", "un", "une", "des", "du", "je", "tu", "il", "elle",
    "nous", "vous", "ils", "elles", "et", "est", "dans", "pour", "avec",
    "mon", "ma", "mes", "ton", "ta", "tes", "ce", "cette", "qui", "que",
    "pas", "plus", "sur", "au", "aux", "ne", "se", "sa", "son", "leur",
    "quand", "nuit", "tombe", "moi", "toi", "lui", "tres", "etre", "fait",
    "rien", "tout", "comme", "mais", "encore", "toujours", "jamais", "ou",
    "comment", "pourquoi", "parce", "sans", "sous", "entre", "vers", "chez",
    "depuis", "pendant", "apres", "avant", "aussi", "bien", "peu", "trop",
    "assez", "oui", "non", "j", "entends", "voix", "coeur", "amour",
}

ENGLISH_HINTS = {
    "the", "and", "you", "your", "me", "my", "we", "they", "this", "that",
    "with", "for", "from", "have", "been", "are", "was", "were", "will",
    "would", "can", "could", "should", "not", "but", "all", "just", "like",
    "when", "what", "where", "who", "how", "why", "night", "fall", "falls",
    "down", "hear", "voice", "again", "star", "stars", "calling", "name",
}


def detect_language(text: str, hint: str = "auto") -> str:
    """Best-effort language code from the lyric text itself."""
    hint = (hint or "auto").lower()
    if hint not in ("", "auto"):
        return {"jp": "ja", "cn": "zh", "zh-cn": "zh", "zh-tw": "zh"}.get(hint, hint)
    if KANA_RE.search(text):
        return "ja"
    if HANGUL_RE.search(text):
        return "ko"
    if CJK_RE.search(text):
        # All-kanji lyrics are far more often Chinese than Japanese.
        return "zh"
    low = text.lower()
    if re.search(r"[\u00e0\u00e2\u00e7\u00e8\u00e9\u00ea\u00eb\u00ee\u00ef\u00f4\u00f9\u00fb\u00fc\u00ff\u0153\u00e6]", low):
        return "fr"
    words = re.findall(r"[a-z]+", low)
    fr_hits = sum(1 for w in words if w in FRENCH_HINTS)
    en_hits = sum(1 for w in words if w in ENGLISH_HINTS)
    if fr_hits >= 2 and fr_hits >= en_hits:
        return "fr"
    if fr_hits >= 1 and en_hits == 0 and len(words) <= 5:
        return "fr"
    return "en"


def split_lyric_lines(text: str) -> list[str]:
    """Clean a plain lyric file: BOM, blank lines and [Chorus]-style markers."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if SECTION_RE.match(line):
            continue
        out.append(line)
    return out


def _is_word_char(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return not (cat[0] in ("P", "S", "Z", "C"))


def tokenize(text: str, lang: str) -> list[str]:
    return [t for t, _, _ in tokenize_spans(text, lang)]


def tokenize_spans(text: str, lang: str) -> list[tuple[str, int, int]]:
    """Return (token, start_char, end_char). CJK/Korean = per character, others = words."""
    spans: list[tuple[str, int, int]] = []
    if lang in ("ja", "zh", "ko"):
        for i, ch in enumerate(text):
            if ch.isspace():
                continue
            if not _is_word_char(ch):
                continue
            spans.append((ch, i, i + 1))
    else:
        for m in LATIN_RE.finditer(text):
            spans.append((m.group(0), m.start(), m.end()))
    return spans


def norm_token(token: str) -> str:
    token = unicodedata.normalize("NFKC", token).lower()
    return "".join(
        ch for ch in token
        if not ch.isspace() and unicodedata.category(ch)[0] != "P"
    )


def unit_weight(token: str, lang: str) -> float:
    """Rough sung length, used only to distribute time inside a line."""
    if lang == "ja":
        if token in SMALL_KANA:
            return 0.35
        if token in ("っ", "ッ"):
            return 0.8
        if token in ("ん", "ン"):
            return 0.9
        if token == "ー":
            return 1.0
        if CJK_RE.match(token):
            return 1.2
        return 1.0
    if lang == "zh":
        return 1.0
    if lang == "ko":
        return 1.0
    return float(_latin_syllables(token))


def _latin_syllables(word: str) -> int:
    w = word.lower()
    groups = re.findall(r"[aeiouy\u00e0\u00e2\u00e4\u00e9\u00e8\u00ea\u00eb\u00ee\u00ef\u00f4\u00f6\u00f9\u00fb\u00fc\u00ff\u0153\u00e6]+", w)
    n = len(groups)
    if w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    return max(1, n)


def est_width(text: str, font_size: float) -> float:
    """Estimate rendered width in pixels for a line of text."""
    total = 0.0
    for ch in text:
        if ch == " ":
            total += 0.34
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            total += 1.0
        elif ch in "ilI.,'!|:;":
            total += 0.30
        elif ch in "mwMW@%":
            total += 0.85
        else:
            total += 0.56
    # libass renders ASS font sizes at 0.75x in script pixels (points -> px).
    return total * font_size * 0.75


def katakana_to_hiragana(text: str) -> str:
    out = []
    for ch in text:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        elif ch == "\u30f7":
            out.append("\u3094")
        else:
            out.append(ch)
    return "".join(out)


_TAGGER = None


def _tagger():
    global _TAGGER
    if _TAGGER is None:
        import fugashi  # imported lazily: only Japanese needs it
        _TAGGER = fugashi.Tagger()
    return _TAGGER


def furigana(line: str) -> list[dict]:
    """Return [{surface,start,end,reading}] for tokens containing kanji."""
    try:
        tagger = _tagger()
    except Exception:
        return []
    out: list[dict] = []
    cursor = 0
    for node in tagger(line):
        surface = node.surface
        if not surface:
            continue
        idx = line.find(surface, cursor)
        if idx < 0:
            idx = line.find(surface)
        if idx < 0:
            continue
        cursor = idx + len(surface)
        if not CJK_RE.search(surface):
            continue
        try:
            kana = node.feature.kana
        except Exception:
            kana = None
        if not kana or kana == "*":
            continue
        reading = katakana_to_hiragana(kana)
        if reading == surface:
            continue
        out.append({
            "surface": surface,
            "start": idx,
            "end": idx + len(surface),
            "reading": reading,
        })
    return out


def mora_count(kana: str) -> int:
    n = 0
    for ch in kana:
        if ch in SMALL_KANA:
            continue
        n += 1
    return max(1, n)
