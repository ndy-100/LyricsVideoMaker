# Lyric Video Studio · s2v

[中文](README.md) · [**English**](README.en.md) · [日本語](README.ja.md)

Turn a song and its lyrics into a lyric video with word-by-word highlighting, translation, Japanese ruby, and your own background.

Runs locally. Audio is not uploaded anywhere unless you explicitly enable an online translation provider.

![UI preview](docs/style-preview.png)

## Features

- **Vocal separation** with Demucs (optional) to improve alignment on noisy mixes.
- **Lyric alignment**: faster-whisper transcribes the vocal, then dynamic programming aligns *your* lyric text to the recognized words. It does not just distribute lines evenly over beats.
- **LRC first**: an existing synced LRC is the most accurate timing source; without one, LRCLIB lookup by title/artist is supported.
- **Languages**: Chinese, Japanese, English, French, Korean. Chinese gets no small translation line; other languages can get a Chinese translation.
- **Japanese ruby**: kanji readings above the main line using fugashi/unidic.
- **Karaoke sweep**: ASS `\kf`, can be disabled.
- **Subtitle style**: font, color, size, vertical position, left/center/right alignment, with live preview in the web UI.
- **Backgrounds**: image, GIF, or video; auto cover/crop, darkening, and a bottom gradient. Video input is also used as the background and its audio is extracted.
- **Three entry points**: web UI, desktop GUI, CLI.
- **Ephemeral by design**: in web mode, uploads, keys, logs, and renders live in a temp directory and are removed after the job/page is closed.

## Pipeline

```text
song ──> Demucs vocals ──> faster-whisper word timestamps
                                  │
lyrics ──> tokens/weights ──> DP alignment ──> line/char times
                                  │
LRC (optional) ───────────────────┘
                                  │
                     translation / ruby / style
                                  │
                          ASS + ffmpeg render
```

## Requirements

- Python 3.10–3.12 (3.11/3.12 recommended)
- ffmpeg 6+ with `ffmpeg` and `ffprobe` on PATH
- First run downloads a Whisper model (tiny ~75 MB, medium ~1.5 GB)
- Demucs runs on CPU, but is much faster with an NVIDIA GPU

Install ffmpeg on Windows:

```bat
winget install Gyan.FFmpeg
```

## Install

```bash
git clone <your-repo-url> lyric-video-studio
cd lyric-video-studio
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
ffmpeg -version
```

If you only want a quick test and do not need Demucs, skip installing it and use `--no-demucs`.

## Quick start

### Web UI (recommended)

```bash
python s2v_web.py
```

Open <http://127.0.0.1:8765/>. If `S2V_PASSWORD` is not set, the terminal prints a temporary password.

On Windows you can also double-click `start_web.bat`; on macOS/Linux run `./start_web.sh`.

In the UI: upload a song or a video with audio, upload/paste lyrics (or use online LRC), choose language and model, adjust subtitle style with live preview, then generate and download.

### CLI

```bash
python -m s2v.run song.wav -l lyrics.txt --bg background.jpg
```

The default output is `song_lyrics.mp4`, plus `.srt` and `.lrc`.

Examples:

```bash
# use an existing synced LRC
python -m s2v.run song.wav -l lyrics.txt --lrc song.lrc --no-demucs

# look up a synced LRC on LRCLIB
python -m s2v.run song.wav -l lyrics.txt --lrc-auto --title "Song" --artist "Artist"

# only title/artist, LRC supplies the lyrics
python -m s2v.run song.wav --lrc-auto --title "Song" --artist "Artist"

# Japanese: ruby + Chinese translation
python -m s2v.run song.wav -l lyrics_ja.txt --lang ja --provider gemini --gemini-model gemini-3.8-flash

# use a prepared translation file (no API call)
python -m s2v.run song.wav -l lyrics_en.txt --lang en --translation-file lyrics_en_zh.txt

# vertical 1080x1920
python -m s2v.run song.wav -l lyrics.txt --width 1080 --height 1920

# subtitle style
python -m s2v.run song.wav -l lyrics.txt --sub-font "Microsoft YaHei" --sub-color "#FFD166" --sub-size 120 --sub-y 75 --sub-align left
```

### Desktop GUI

```bash
python s2v_gui.pyw
```

or double-click `start_gui.bat` on Windows.

## CLI options

| Option | Description |
| --- | --- |
| `-l, --lyrics` | Plain lyrics, one line per lyric; optional when LRC supplies text |
| `--lang` | `auto/zh/ja/en/fr/ko` |
| `--bg` | Background image/GIF/video |
| `--out` | Output file (default `<song>_lyrics.mp4`) |
| `--lrc` | Explicit synced LRC |
| `--lrc-auto` | Look up LRC on LRCLIB by title/artist |
| `--no-demucs` | Align on the full mix |
| `--no-snap` | Disable line-start energy snapping |
| `--translate / --no-translate` | Enable/disable the small translation line |
| `--translation-file` | Pre-made translation, one line per lyric |
| `--provider` | `gemini/openai/anthropic/deepseek/qwen/moonshot/zhipu/openrouter` |
| `--gemini-model` | LLM model name (legacy flag, used for all providers) |
| `--trans-lang` | Target language, e.g. `zh-CN/zh-TW/en/ja` |
| `--model` | Whisper model: `tiny/base/small/medium/large-v3` |
| `--sub-font` | Main subtitle font |
| `--sub-size` | Main subtitle size (relative to 1080p, default 100) |
| `--sub-color` | Main subtitle color, e.g. `#FFFFFF` |
| `--sub-y` | Vertical position 55–90 (default 73) |
| `--sub-align` | `center/left/right` |
| `--width / --height / --fps` | Frame parameters |
| `--crf / --preset` | x264 quality/speed |
| `--no-karaoke` | Disable the sweep |

See all options:

```bash
python -m s2v.run --help
```

## Translation providers

| Provider | Environment variable | Example model |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` / `GOOGLE_API_KEY` | `gemini-3.8-flash` |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-3-5-sonnet-latest` |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| Qwen | `DASHSCOPE_API_KEY` | `qwen-plus` |
| Moonshot | `MOONSHOT_API_KEY` | `moonshot-v1-8k` |
| Zhipu | `ZHIPU_API_KEY` | `glm-4-flash` |
| OpenRouter | `OPENROUTER_API_KEY` | `openai/gpt-4o-mini` |

Keys are read from the environment or the web form only; they are not written to the repo. Never commit a key.

## Language rules

- Chinese: main line + sweep; no small translation line by default.
- Japanese: main line + kanji ruby + Chinese translation below.
- English/French/Korean: main line + Chinese translation below.
- Target language is configurable; CLI `--trans-lang`.

## LRC and alignment

- With a synced LRC (`--lrc` or web upload), timing comes from LRC.
- Without one, `--lrc-auto` queries LRCLIB; if not found, falls back to Whisper alignment.
- Lyrics can be omitted when LRC is used.
- For best results use the exact studio version of the song; live/cover versions may not align.

## Data and privacy

- Web jobs live under `runs/` or `S2V_RUNS_DIR`; cleaned on completion, page close, or timeout.
- Uploads, keys, logs, and renders are not committed to Git.
- Only lyric text is sent to the selected LLM when translation is enabled; otherwise everything stays local.
- For public deployments set `S2V_PASSWORD`, bind to `127.0.0.1`, and put Nginx/TLS in front.

## Deployment

See [deploy/README.md](deploy/README.md) for Docker, systemd, and Nginx examples:

```bash
cd deploy
cp .env.example .env
# set a strong S2V_PASSWORD
docker compose up -d --build
```

## Project layout

```text
s2v/            pipeline (ASR, alignment, LRC, translation, ASS, ffmpeg)
web/            web UI
s2v_web.py      local HTTP server
s2v_gui.pyw     Tkinter GUI
deploy/         Docker/systemd/Nginx
demo/           sample audio/lyrics
```

## Troubleshooting

- **ffmpeg not found**: add its `bin` directory to PATH and restart the terminal.
- **First run is slow**: the Whisper model is downloading; try `--model tiny`.
- **Demucs is slow/OOM**: use `--no-demucs` or a GPU machine.
- **Translation 401/403**: check the key/quota/model; or use `--translation-file`.
- **Tofu boxes**: install a CJK font (`fonts-noto-cjk` on Linux).
- **Poor alignment**: prefer a synced LRC; make sure the lyrics match the exact recording.

## License

MIT License, see [LICENSE](LICENSE).

## Acknowledgements

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [Demucs](https://github.com/facebookresearch/demucs)
- [FFmpeg](https://ffmpeg.org/) / libass
- [fugashi](https://github.com/polm/fugashi) / [unidic-lite](https://github.com/polm/unidic-lite)
- [LRCLIB](https://lrclib.net/)
- Gemini, OpenAI, Anthropic, DeepSeek and other providers
