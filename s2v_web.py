"""Local web UI for s2v — a small, dependency-free HTTP server.

Run `python s2v_web.py` (or start_web.bat) and the browser opens
http://127.0.0.1:8765/.  Everything stays on this machine: the page is served
from ./web, uploads go to ./runs/<job>/, and the pipeline runs as a child
process of this server.
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from collections import deque
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, urlparse

from s2v import translate as s2v_translate

BASE = Path(__file__).resolve().parent
WEB = BASE / "web"
RUNS = Path(os.environ.get("S2V_RUNS_DIR", BASE / "runs")).resolve()
RUNS.mkdir(parents=True, exist_ok=True)

MAX_BODY = 600 * 1024 * 1024
AUDIO_EXT = {".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".mp4", ".mov", ".webm", ".mkv"}
LANG_CODES = {"auto", "zh", "ja", "en", "fr", "ko"}
MODELS = {"tiny", "base", "small", "medium", "large-v3"}

# ---------------------------------------------------------------- access + retention
# Single shared password (there are deliberately no per-user accounts and no saved
# progress).  On a public server always set S2V_PASSWORD explicitly.
AUTH_PASSWORD = os.environ.get("S2V_PASSWORD", "").strip()
AUTH_GENERATED = not AUTH_PASSWORD
if not AUTH_PASSWORD:
    AUTH_PASSWORD = secrets.token_urlsafe(9)

# If the tool is mounted behind an existing portal, the portal can authenticate the
# request and inject a header.  Only enable this when the reverse proxy strips any
# client-supplied copy of that header before forwarding.
TRUSTED_HEADER = os.environ.get("S2V_TRUSTED_HEADER", "").strip()

# Mount path when served behind the portal, e.g. /mini-apps/s2v (no trailing slash).
BASE_PATH = os.environ.get("S2V_BASE_PATH", "").rstrip("/")

SESSION_TTL = int(os.environ.get("S2V_SESSION_TTL", "43200"))       # 12 h
JOB_TTL = int(os.environ.get("S2V_JOB_TTL", "1800"))                 # idle job, 30 min
MAX_JOB_TTL = int(os.environ.get("S2V_MAX_JOB_TTL", "14400"))        # hard cap, 4 h
COOKIE_SECURE = os.environ.get("S2V_COOKIE_SECURE", "").lower() in {"1", "true", "yes"}
COOKIE_NAME = "s2v_session"

SESSIONS: dict[str, float] = {}
SESSIONS_LOCK = threading.Lock()

JOBS: dict[str, "Job"] = {}
JOBS_LOCK = threading.Lock()


def child_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def safe_stem(name: str, fallback: str = "song") -> str:
    stem = Path(name or fallback).stem or fallback
    stem = re.sub(r'[\\/:*?"<>|\r\n]+', "_", stem).strip(" .")
    return stem[:80] or fallback


class Job:
    def __init__(self, job_id: str, workdir: Path, download_name: str) -> None:
        self.id = job_id
        self.workdir = workdir
        self.download_name = download_name
        self.status = "running"  # running / done / error / cancelled
        self.progress = 0
        self.log: deque[str] = deque(maxlen=800)
        self.error = ""
        self.output: Path | None = None
        self.proc: subprocess.Popen | None = None
        self.cancelled = False
        self.created = time.time()
        self.seen = self.created


def parse_multipart(headers, body: bytes) -> tuple[dict, dict]:
    ctype = headers.get("Content-Type", "")
    if not ctype.lower().startswith("multipart/form-data"):
        raise ValueError("expected multipart/form-data")
    raw = (
        "Content-Type: " + ctype + "\r\nMIME-Version: 1.0\r\n\r\n"
    ).encode("utf-8") + body
    msg = BytesParser(policy=default).parsebytes(raw)
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename is not None:
            files[name] = (filename, payload)
        else:
            charset = part.get_content_charset() or "utf-8"
            fields[name] = payload.decode(charset, "replace")
    return fields, files


def build_command(song: Path, lyrics: Path | None, bg: Path | None, out: Path,
                  fields: dict, lrc: Path | None = None) -> list[str]:
    lang = fields.get("lang", "auto")
    if lang not in LANG_CODES:
        lang = "auto"
    model = fields.get("model", "medium")
    if model not in MODELS:
        model = "medium"
    try:
        width = int(fields.get("width", "1920"))
        height = int(fields.get("height", "1080"))
    except ValueError:
        width, height = 1920, 1080
    width = min(max(width, 320), 7680)
    height = min(max(height, 320), 7680)

    cmd = [child_python(), "-m", "s2v.run", str(song)]
    if lyrics is not None:
        cmd += ["-l", str(lyrics)]
    cmd += ["--out", str(out)]
    if bg is not None:
        cmd += ["--bg", str(bg)]
    if lang != "auto":
        cmd += ["--lang", lang]
    title = fields.get("title", "").strip()
    artist = fields.get("artist", "").strip()
    if title:
        cmd += ["--title", title]
    if artist:
        cmd += ["--artist", artist]
    if model != "medium":
        cmd += ["--model", model]
    provider = fields.get("provider", "gemini").strip() or "gemini"
    llm_model = (fields.get("llm_model") or fields.get("gemini_model") or "").strip()
    if provider != "gemini":
        cmd += ["--provider", provider]
    if llm_model:
        cmd += ["--gemini-model", llm_model]
    if width != 1920 or height != 1080:
        cmd += ["--width", str(width), "--height", str(height)]
    sub_font = fields.get("sub_font", "").strip()
    if sub_font:
        cmd += ["--sub-font", sub_font[:80]]
    color = fields.get("sub_color", "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        cmd += ["--sub-color", color]
    try:
        sub_size = max(70.0, min(140.0, float(fields.get("sub_size", "100"))))
        sub_y = max(55.0, min(90.0, float(fields.get("sub_y", "73"))))
    except ValueError:
        sub_size, sub_y = 100.0, 73.0
    cmd += ["--sub-size", f"{sub_size:g}", "--sub-y", f"{sub_y:g}"]
    sub_align = fields.get("sub_align", "center")
    if sub_align in {"left", "center", "right"}:
        cmd += ["--sub-align", sub_align]
    if fields.get("no_demucs") == "1" or os.environ.get("S2V_NO_DEMUCS") == "1":
        cmd += ["--no-demucs"]
    if fields.get("no_translate") == "1":
        cmd += ["--no-translate"]
    elif fields.get("trans_lang"):
        cmd += ["--trans-lang", str(fields["trans_lang"])]
    if fields.get("no_snap") == "1":
        cmd += ["--no-snap"]
    if fields.get("no_karaoke") == "1":
        cmd += ["--no-karaoke"]
    if fields.get("force") == "1":
        cmd += ["--force"]
    if lrc is not None:
        cmd += ["--lrc", str(lrc)]
    elif fields.get("lrc_auto") == "1" and (title or artist):
        cmd += ["--lrc-auto"]
    return cmd


def pump(job: Job, out: Path) -> None:
    proc = job.proc
    assert proc is not None and proc.stdout is not None
    for raw in proc.stdout:
        line = raw.rstrip("\r\n")
        job.log.append(line)
        m = re.match(r"\[([1-6])/6\]", line)
        if m:
            job.progress = int(m.group(1))
    code = proc.wait()
    if job.cancelled:
        job.status = "cancelled"
        job.error = "已停止"
        shutil.rmtree(job.workdir, ignore_errors=True)
    elif code == 0 and out.exists() and out.stat().st_size > 1000:
        job.status = "done"
        job.progress = 6
        job.output = out
        # Keep only the finished video until the page is refreshed; uploads,
        # separated stems and logs are removed immediately.
        for child in list(job.workdir.iterdir()):
            if child.name == out.name:
                continue
            try:
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                pass
    else:
        job.status = "error"
        tail = "\n".join(list(job.log)[-10:]).strip()
        job.error = tail or f"生成失败（退出码 {code}）"
        shutil.rmtree(job.workdir, ignore_errors=True)


def start_job(files: dict[str, tuple[str, bytes]], fields: dict) -> Job:
    if "song" not in files:
        raise ValueError("需要上传歌曲")
    if "lyrics" not in files and "lrc" not in files and fields.get("lrc_auto") != "1":
        raise ValueError("需要歌词，或上传 LRC，或勾选“在线 LRC”")

    job_id = uuid.uuid4().hex[:12]
    workdir = RUNS / job_id
    workdir.mkdir(parents=True, exist_ok=False)

    song_name, song_data = files["song"]
    song_suffix = Path(song_name).suffix.lower()
    if song_suffix not in AUDIO_EXT:
        song_suffix = ".wav"
    song_path = workdir / ("song" + song_suffix)
    song_path.write_bytes(song_data)

    lyrics_path: Path | None = None
    if "lyrics" in files and files["lyrics"][1]:
        lyrics_path = workdir / "lyrics.txt"
        lyrics_path.write_bytes(files["lyrics"][1])

    lrc_path: Path | None = None
    if "lrc" in files and files["lrc"][1]:
        lrc_path = workdir / "lyrics.lrc"
        lrc_path.write_bytes(files["lrc"][1])

    bg_path: Path | None = None
    if "bg" in files and files["bg"][1]:
        bg_name, bg_data = files["bg"]
        bg_suffix = Path(bg_name).suffix.lower()
        if bg_suffix not in IMAGE_EXT:
            bg_suffix = ".jpg"
        bg_path = workdir / ("bg" + bg_suffix)
        bg_path.write_bytes(bg_data)

    out = workdir / "out.mp4"
    cmd = build_command(song_path, lyrics_path, bg_path, out, fields, lrc_path)
    key = fields.get("key", "").strip()
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    if key:
        # Keep the key out of argv and out of every file: env is per-child only.
        env["S2V_LLM_KEY"] = key
        if fields.get("provider", "gemini") == "gemini":
            env["GEMINI_API_KEY"] = key

    download_name = safe_stem(song_name) + "_lyrics.mp4"
    job = Job(job_id, workdir, download_name)
    job.log.append("$ " + " ".join(cmd[:4]) + " ...")
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    job.proc = subprocess.Popen(
        cmd,
        cwd=str(BASE),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
        creationflags=creationflags,
    )
    with JOBS_LOCK:
        JOBS[job_id] = job
    threading.Thread(target=pump, args=(job, out), daemon=True).start()
    return job


def cancel_job(job: Job) -> None:
    job.cancelled = True
    proc = job.proc
    if proc is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            proc.terminate()
    except Exception:
        pass


def clean_job(job: Job) -> None:
    """Kill the child, forget the job and remove every byte it wrote."""
    proc = job.proc
    if proc is not None and proc.poll() is None:
        cancel_job(job)
        try:
            proc.wait(timeout=8)
        except Exception:
            pass
    with JOBS_LOCK:
        JOBS.pop(job.id, None)
    shutil.rmtree(job.workdir, ignore_errors=True)


def purge_runs() -> None:
    """A restart must not resurrect files from an earlier browser session."""
    for child in RUNS.iterdir():
        try:
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
        except OSError:
            pass


def janitor() -> None:
    """Delete jobs whose browser went away without a clean pagehide beacon."""
    while True:
        time.sleep(20)
        now = time.time()
        with JOBS_LOCK:
            jobs = list(JOBS.values())
        for job in jobs:
            alive = job.proc is not None and job.proc.poll() is None
            if alive and now - job.created > MAX_JOB_TTL:
                clean_job(job)
            elif not alive and now - job.seen > JOB_TTL:
                clean_job(job)


def issue_session() -> str:
    token = secrets.token_urlsafe(32)
    with SESSIONS_LOCK:
        SESSIONS[token] = time.time() + SESSION_TTL
    return token


def session_valid(token: str) -> bool:
    with SESSIONS_LOCK:
        expires = SESSIONS.get(token)
        if not expires:
            return False
        if expires < time.time():
            SESSIONS.pop(token, None)
            return False
        return True


def job_status(job: Job) -> dict:
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "error": job.error,
        "filename": job.download_name,
        "log": list(job.log)[-200:],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "s2v-web/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print("[web] " + fmt % args, flush=True)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/login":
            if self._authed():
                return self._redirect("/")
            return self._static("login.html", "text/html; charset=utf-8")
        if path == "/":
            if not self._authed():
                return self._redirect("/login")
            return self._static("index.html", "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self._empty(204)
        if path.startswith("/static/"):
            name = path[len("/static/"):]
            if name in {"style.css", "app.js", "i18n.js"}:
                ctype = "text/css; charset=utf-8" if name.endswith(".css") else "application/javascript; charset=utf-8"
                return self._static(name, ctype)
            return self._json({"error": "not found"}, 404)
        if not self._authed():
            return self._json({"error": "请先登录", "login": True}, 401)
        if path == "/api/config":
            return self._json({"demucs": os.environ.get("S2V_NO_DEMUCS") != "1"})
        if path.startswith("/api/status/"):
            job = JOBS.get(path.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "job not found"}, 404)
            job.seen = time.time()
            return self._json(job_status(job))
        if path.startswith("/api/video/") or path.startswith("/api/download/"):
            attachment = path.startswith("/api/download/")
            job = JOBS.get(path.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "job not found"}, 404)
            return self._video(job, attachment)
        return self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            return self._json({"error": "文件太大（上限 600MB）"}, 413)
        body = self.rfile.read(length) if length else b""

        if path == "/api/login":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                return self._json({"error": "请求格式不对"}, 400)
            password = str(data.get("password") or "")
            if not hmac.compare_digest(password, AUTH_PASSWORD):
                time.sleep(0.4)
                return self._json({"error": "密码错误"}, 401)
            token = issue_session()
            return self._json({"ok": True}, 200, self._cookie_header(token, SESSION_TTL))

        if path == "/api/logout":
            return self._json({"ok": True}, 200, self._cookie_header("", 0))

        if not self._authed():
            return self._json({"error": "请先登录", "login": True}, 401)

        if path == "/api/cleanup":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
            except ValueError:
                return self._json({"error": "请求格式不对"}, 400)
            job_id = str(data.get("id") or "")
            job = JOBS.get(job_id)
            if job:
                clean_job(job)
            elif re.fullmatch(r"[0-9a-f]{12}", job_id):
                shutil.rmtree(RUNS / job_id, ignore_errors=True)
            return self._json({"ok": True})

        if path == "/api/clean_lyrics":
            try:
                data = json.loads(body.decode("utf-8") or "{}")
                text = str(data.get("text") or "").strip()
                if not text:
                    return self._json({"error": "没有可清洗的歌词"}, 400)
                provider = (data.get("provider") or "gemini").strip()
                model = (data.get("model") or "").strip()
                if not model:
                    models = s2v_translate.PROVIDERS.get(provider, {}).get("models") or ["gemini-3.8-flash"]
                    model = models[0]
                cleaned = s2v_translate.clean_lyrics(
                    text,
                    key=s2v_translate.resolve_key((data.get("key") or "").strip() or None, provider),
                    model=model,
                    provider=provider,
                )
                return self._json({"text": cleaned})
            except Exception as exc:
                return self._json({"error": f"清洗失败：{exc}"}, 500)

        if path == "/api/run":
            try:
                fields, files = parse_multipart(self.headers, body)
                job = start_job(files, fields)
            except ValueError as exc:
                return self._json({"error": str(exc)}, 400)
            except Exception as exc:  # pragma: no cover - local diagnostics
                return self._json({"error": f"启动失败：{exc}"}, 500)
            return self._json({"id": job.id, "status": job.status}, 201)

        if path.startswith("/api/cancel/"):
            job = JOBS.get(path.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "job not found"}, 404)
            cancel_job(job)
            return self._json({"ok": True})

        if path == "/api/shutdown":
            self._json({"ok": True})
            threading.Timer(0.3, lambda: os._exit(0)).start()
            return

        return self._json({"error": "not found"}, 404)

    # ------------------------------------------------------------- helpers
    def _cookie_header(self, token: str, max_age: int) -> str:
        bits = [f"{COOKIE_NAME}={token}", f"Path={BASE_PATH or '/'}", "HttpOnly", "SameSite=Lax", f"Max-Age={max_age}"]
        if COOKIE_SECURE:
            bits.append("Secure")
        return "; ".join(bits)

    def _authed(self) -> bool:
        if TRUSTED_HEADER and (self.headers.get(TRUSTED_HEADER) or "").strip():
            return True
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE_NAME and value:
                return session_valid(value)
        return False

    def _redirect(self, location: str) -> None:
        if BASE_PATH and location.startswith("/"):
            location = BASE_PATH + location
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, obj: dict, code: int = 200, cookie: str | None = None) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(data)

    def _empty(self, code: int) -> None:
        self.send_response(code)
        self.end_headers()

    def _static(self, name: str, ctype: str) -> None:
        path = WEB / name
        if not path.is_file():
            return self._json({"error": "missing web asset"}, 500)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _video(self, job: Job, attachment: bool) -> None:
        if job.status != "done" or not job.output or not job.output.exists():
            return self._json({"error": "视频还没生成好"}, 404)
        path = job.output
        size = path.stat().st_size
        start, end = 0, size - 1
        range_header = self.headers.get("Range")
        partial = False
        if range_header:
            m = re.match(r"bytes=(\d*)-(\d*)", range_header)
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
                if start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                partial = True
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if attachment:
            quoted = quote(job.download_name)
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
        self.end_headers()
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(description="Web UI for s2v (single shared login, ephemeral jobs)")
    parser.add_argument("--host", default=os.environ.get("S2V_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("S2V_PORT", "8765")))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    purge_runs()
    threading.Thread(target=janitor, daemon=True).start()

    httpd = None
    port = args.port
    for offset in range(30):
        candidate = args.port + offset
        try:
            httpd = ThreadingHTTPServer((args.host, candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    if httpd is None:
        raise SystemExit(f"找不到可用端口（{args.port}–{args.port + 29}）")

    shown_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
    url = f"http://{shown_host}:{port}/"
    print(f"s2v web UI: {url}", flush=True)
    if AUTH_GENERATED:
        print(f"临时登录密码: {AUTH_PASSWORD}", flush=True)
        print("（公开部署请设置 S2V_PASSWORD 固定密码）", flush=True)
    else:
        print("登录密码: 已由 S2V_PASSWORD 设置", flush=True)
    if TRUSTED_HEADER:
        print(f"信任反代登录头: {TRUSTED_HEADER}", flush=True)
    print("上传、Key、成片只存在内存/临时目录；刷新页面即清理。", flush=True)
    print("按 Ctrl+C 停止；或关闭这个窗口。", flush=True)
    if not args.no_browser and shown_host in {"127.0.0.1", "localhost"}:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
