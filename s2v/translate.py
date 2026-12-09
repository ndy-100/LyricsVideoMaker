"""Optional Gemini translation of lyric lines into Simplified Chinese."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

LANG_NAMES = {
    "ja": "Japanese",
    "en": "English",
    "fr": "French",
    "ko": "Korean",
    "zh": "Chinese",
}

# Grouped by company; every non-Gemini chat provider below except Anthropic uses
# an OpenAI-compatible /chat/completions endpoint.
PROVIDERS = {
    "gemini": {
        "label": "Google",
        "models": [
            "gemini-3.8-flash",
            "gemini-3.7-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash",
            "gemini-3.1-pro-preview",
            "gemini-3-flash-preview",
            "gemini-3.1-flash-lite",
            "gemini-2.5-flash",
            "gemini-2.5-pro",
            "gemini-4-argon",
        ],
    },
    "openai": {
        "label": "OpenAI",
        "base": "https://api.openai.com/v1",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "o4-mini"],
    },
    "anthropic": {
        "label": "Anthropic",
        "models": ["claude-3-5-haiku-latest", "claude-sonnet-4-20250514"],
    },
    "deepseek": {
        "label": "DeepSeek",
        "base": "https://api.deepseek.com/v1",
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    "qwen": {
        "label": "Alibaba Qwen",
        "base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max"],
    },
    "moonshot": {
        "label": "Moonshot",
        "base": "https://api.moonshot.cn/v1",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k"],
    },
    "zhipu": {
        "label": "Zhipu",
        "base": "https://open.bigmodel.cn/api/paas/v4",
        "models": ["glm-4-flash", "glm-4-plus"],
    },
    "openrouter": {
        "label": "OpenRouter",
        "base": "https://openrouter.ai/api/v1",
        "models": [
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-sonnet",
            "google/gemini-2.5-flash",
        ],
    },
}

KEY_ENV = {
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "deepseek": ("DEEPSEEK_API_KEY",),
    "qwen": ("DASHSCOPE_API_KEY",),
    "moonshot": ("MOONSHOT_API_KEY",),
    "zhipu": ("ZHIPU_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
}


def resolve_key(explicit: str | None = None, provider: str = "gemini") -> str | None:
    if explicit:
        return explicit
    # The web UI passes one generic, per-child key without ever writing it to disk.
    if os.environ.get("S2V_LLM_KEY"):
        return os.environ["S2V_LLM_KEY"]
    for name in KEY_ENV.get(provider, ()):
        if os.environ.get(name):
            return os.environ[name]
    if provider == "gemini":
        return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    return None


def _prompt(lines: list[str], src_lang: str) -> str:
    numbered = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
    return (
        f"Translate these {LANG_NAMES.get(src_lang, src_lang)} song lyrics into natural, "
        "singable Simplified Chinese (zh-CN).\n"
        f"Output exactly {len(lines)} lines, one translation for each input line, in the same order.\n"
        "Never merge or split lines. Do not add explanations, romanization, quotes or numbering other "
        "than the line number. Keep names, interjections and repeated lines.\n\n"
        f"Input:\n{numbered}"
    )


def _parse(text: str, expected: int) -> list[str] | None:
    text = text.strip()
    text = re.sub(r"^```.*?\n|```$", "", text, flags=re.S).strip()
    numbered: dict[int, str] = {}
    for raw in text.splitlines():
        m = re.match(r"^\s*(\d{1,3})\s*[.、)．:：]\s*(.+?)\s*$", raw)
        if m:
            numbered[int(m.group(1))] = m.group(2)
    if len(numbered) == expected and all(i in numbered for i in range(1, expected + 1)):
        return [numbered[i] for i in range(1, expected + 1)]
    plain = [ln.strip() for ln in text.splitlines() if ln.strip()]
    plain = [re.sub(r"^\s*\d{1,3}\s*[.、)．:：]\s*", "", ln) for ln in plain]
    if len(plain) == expected:
        return plain
    return None


def _call_gemini(prompt: str, key: str, model: str, timeout: int = 120) -> str:
    url = ENDPOINT.format(model=model)
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.25,
            "topP": 0.95,
            "maxOutputTokens": 8192,
        },
    }
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = requests.post(url, params={"key": key}, json=payload, timeout=timeout)
            if r.status_code in (400, 401, 403, 404):
                raise RuntimeError(f"Gemini HTTP {r.status_code}: {r.text[:300].replace(chr(10), ' ')}")
            if r.status_code in (429, 500, 503):
                if attempt < 3:
                    wait = 8 * (attempt + 1)
                    print(f"  Gemini busy ({r.status_code}); retrying in {wait}s ...", flush=True)
                    time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts)
            if text.strip():
                return text
            last_err = RuntimeError(f"empty response: {data}")
        except RuntimeError:
            raise
        except Exception as exc:  # network / quota / parse
            last_err = exc
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Gemini request failed: {last_err}")


def _call_openai(prompt: str, key: str, model: str, base: str, provider: str = "openai",
                 timeout: int = 120) -> str:
    url = base.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if provider == "openrouter":
        headers["HTTP-Referer"] = "http://127.0.0.1:8765"
        headers["X-Title"] = "s2v lyric video"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.25,
        "max_tokens": 8192,
    }
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code in (400, 401, 403, 404):
                raise RuntimeError(f"{provider} HTTP {r.status_code}: {r.text[:300]}")
            if r.status_code in (429, 500, 503):
                if attempt < 3:
                    wait = 8 * (attempt + 1)
                    print(f"  {provider} busy ({r.status_code}); retrying in {wait}s ...", flush=True)
                    time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if text and text.strip():
                return text
            last_err = RuntimeError(f"empty response: {data}")
        except RuntimeError:
            raise
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"{provider} request failed: {last_err}")


def _call_anthropic(prompt: str, key: str, model: str, timeout: int = 120) -> str:
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": model,
        "max_tokens": 8192,
        "temperature": 0.25,
        "messages": [{"role": "user", "content": prompt}],
    }
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            r = requests.post(url, headers=headers, json=payload, timeout=timeout)
            if r.status_code in (400, 401, 403, 404):
                raise RuntimeError(f"anthropic HTTP {r.status_code}: {r.text[:300]}")
            if r.status_code in (429, 500, 503):
                if attempt < 3:
                    wait = 8 * (attempt + 1)
                    print(f"  anthropic busy ({r.status_code}); retrying in {wait}s ...", flush=True)
                    time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            parts = data.get("content", [])
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            if text.strip():
                return text
            last_err = RuntimeError(f"empty response: {data}")
        except RuntimeError:
            raise
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"anthropic request failed: {last_err}")


def _call(prompt: str, key: str, model: str, provider: str = "gemini",
          timeout: int = 120) -> str:
    if provider == "gemini":
        return _call_gemini(prompt, key, model, timeout)
    if provider == "anthropic":
        return _call_anthropic(prompt, key, model, timeout)
    cfg = PROVIDERS.get(provider)
    if not cfg or not cfg.get("base"):
        raise RuntimeError(f"unknown provider: {provider}")
    return _call_openai(prompt, key, model, cfg["base"], provider, timeout)


CLEAN_PROMPT = (
    "Clean the following lyrics text for a lyric video. Remove everything that is "
    "not a sung lyric line: credits (作词/作曲/编曲/制作人/监制/发行/OP/SP), platform "
    "ads, timestamps, section labels like [Verse 1] or 【副歌】, translator notes, "
    "and duplicated metadata. Keep the original sung words, their language and their "
    "order. Do not translate, rewrite or add lines. Output only the cleaned lyric "
    "lines, one line per line.\n\n"
)


def _basic_clean(text: str) -> str:
    credit = re.compile(
        r"^\s*(作词|作曲|编曲|制作人|监制|混音|母带|录音|和声|出品|发行|词|曲|OP|SP|"
        r"Lyrics?|Composer|Arranger|Producer|Mixed|Mastered)\s*[:：]",
        re.I,
    )
    junk = re.compile(r"^(QQ音乐|网易云音乐|酷狗音乐|酷我音乐|未经许可|不得翻唱|关注|订阅|打开|下载)")
    out: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]\s*", "", line)
        if re.fullmatch(r"\[[^\]]{1,40}\]", line) or re.fullmatch(r"【[^】]{1,40}】", line):
            continue
        if credit.match(line) or junk.match(line):
            continue
        out.append(line)
    return "\n".join(out)


def clean_lyrics(text: str, key: str | None = None, model: str = "gemini-3.8-flash",
                 provider: str = "gemini") -> str:
    """Remove non-lyric metadata; use the selected LLM when a key is available, else a regex pass."""
    text = text.strip()
    if not text:
        return ""
    if key:
        try:
            cleaned = _call(CLEAN_PROMPT + text, key, model, provider=provider, timeout=90).strip()
            cleaned = re.sub(r"^```.*?\n|```$", "", cleaned, flags=re.S).strip()
            if cleaned:
                return cleaned
        except Exception as exc:
            print(f"  lyric cleanup failed ({exc}); using basic cleanup", flush=True)
    return _basic_clean(text)


TARGET_NAMES = {
    "zh-CN": "natural, singable Simplified Chinese (zh-CN)",
    "zh-TW": "natural, singable Traditional Chinese (zh-TW)",
    "en": "natural, singable English",
    "ja": "natural, singable Japanese",
    "ko": "natural, singable Korean",
    "fr": "natural, singable French",
    "de": "natural, singable German",
    "es": "natural, singable Spanish",
    "ru": "natural, singable Russian",
    "pt": "natural, singable Portuguese",
    "it": "natural, singable Italian",
    "th": "natural, singable Thai",
    "vi": "natural, singable Vietnamese",
}


def _prompt_target(lines: list[str], src_lang: str, target_lang: str) -> str:
    numbered = "\n".join(f"{i + 1}. {line}" for i, line in enumerate(lines))
    target = TARGET_NAMES.get(target_lang, f"natural, singable {target_lang}")
    return (
        f"Translate these {LANG_NAMES.get(src_lang, src_lang)} song lyrics into {target}.\n"
        f"Output exactly {len(lines)} lines, one translation for each input line, in the same order.\n"
        "Never merge or split lines. Do not add explanations, romanization, quotes or numbering other "
        "than the line number. Keep names, interjections and repeated lines.\n\n"
        f"Input:\n{numbered}"
    )


def translate_lines(
    lines: list[str],
    src_lang: str,
    key: str,
    model: str,
    cache_path: Path,
    batch_size: int = 25,
    target_lang: str = "zh-CN",
    provider: str = "gemini",
) -> list[str]:
    cache: dict[str, list[str]] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    out: list[str] = []
    for start in range(0, len(lines), batch_size):
        batch = lines[start:start + batch_size]
        digest = hashlib.sha1(
            ("\x1f".join(batch) + f"\x1e{src_lang}\x1e{target_lang}\x1e{provider}\x1e{model}").encode("utf-8")
        ).hexdigest()
        if digest in cache and len(cache[digest]) == len(batch):
            out.extend(cache[digest])
            continue
        print(f"  translating lines {start + 1}-{start + len(batch)} ...", flush=True)
        text = _call(_prompt_target(batch, src_lang, target_lang), key, model, provider=provider)
        parsed = _parse(text, len(batch))
        if parsed is None:
            text = _call(
                _prompt_target(batch, src_lang, target_lang)
                + "\n\nStrictly one output line per input line; no blank lines.",
                key,
                model,
                provider=provider,
            )
            parsed = _parse(text, len(batch))
        if parsed is None:
            # Keep the pipeline moving: fall back to the original text.
            print("  ! translation line count mismatch; using source text for this batch", flush=True)
            parsed = batch
        out.extend(parsed)
        cache[digest] = parsed
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        if start + batch_size < len(lines):
            time.sleep(2.0)
    return out


def load_translation_file(path: Path, expected: int) -> list[str]:
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines()]
    while len(lines) < expected:
        lines.append("")
    return lines[:expected]
