# 歌词视频生成器 · s2v

[**中文**](README.md) · [English](README.en.md) · [日本語](README.ja.md)

把「歌曲 + 歌词」自动做成带逐字高亮、翻译、假名和自定义背景的歌词视频。

本地运行，不需要上传歌曲到第三方；只有启用在线翻译时，歌词会发送到你选择的大模型 API。

![界面预览](docs/style-preview.png)

## 功能

- **人声分离**：Demucs 提取人声，减少伴奏对识别的干扰（可关闭）。
- **歌词对齐**：faster-whisper 识别演唱内容，再用动态规划把「你提供的歌词」和识别结果对齐到字/词级；不是单纯按节拍平均分配。
- **LRC 优先**：有同步 LRC 时直接用 LRC 时间轴，精度最高；没有时可以按歌名/歌手从 LRCLIB 自动匹配。
- **多语言**：中文、日语、英语、法语、韩语；中文不显示小字翻译，其他语言可自动生成中文字幕。
- **日语假名**：汉字上方自动标假名（ruby），基于 fugashi/unidic。
- **逐字扫光**：ASS `\kf` 卡拉 OK 效果，可关闭。
- **字幕样式**：字体、颜色、字号、垂直位置、左/中/右对齐，网页里带实时预览。
- **背景**：图片、GIF、视频；自动缩放裁切、压暗、底部渐变；视频输入会自动提取音轨并作为背景。
- **三种入口**：网页界面、桌面 GUI、命令行。
- **不保存隐私**：网页模式的上传、Key、日志、成片只存在临时目录，任务结束/页面关闭后删除。

## 工作流程

```text
歌曲 ──> Demucs 人声分离 ──> faster-whisper 词级时间戳
                                      │
歌词文本 ──> 分词/权重 ──> 动态规划对齐 ──> 行/字时间
                                      │
LRC（可选）──────────────────────────┘
                                      │
                         翻译 / 假名 / 样式
                                      │
                              ASS + ffmpeg 成片
```

## 环境要求

- Python 3.10–3.12（推荐 3.11/3.12）
- ffmpeg 6+，并且 `ffmpeg`、`ffprobe` 在 PATH 里
- 首次运行会下载 Whisper 模型（tiny ~75 MB，medium ~1.5 GB）
- Demucs 默认使用 CPU 也能跑，但会比较慢；有 NVIDIA GPU 会快很多

Windows 安装 ffmpeg：

```bat
winget install Gyan.FFmpeg
```

或从 <https://www.gyan.dev/ffmpeg/builds/> 下载，把 `bin` 加进 PATH。

## 安装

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

如果只想先跑通、不装 Demucs，可以跳过 `demucs`，运行时加 `--no-demucs`。

## 快速开始

### 网页界面（推荐）

```bash
python s2v_web.py
```

浏览器打开 <http://127.0.0.1:8765/>。没有设置 `S2V_PASSWORD` 时，终端会打印一个临时登录密码。

也可以双击 `start_web.bat`（Windows）或执行 `./start_web.sh`。

网页里可以：

1. 上传歌曲或带声音的视频；
2. 上传歌词、直接粘贴，或只填歌名/歌手走在线 LRC；
3. 选语言、翻译目标、模型；
4. 调字体/颜色/大小/位置/对齐，右侧实时预览；
5. 点「开始生成」，完成后播放或下载。

### 命令行

```bash
python -m s2v.run song.wav -l lyrics.txt --bg background.jpg
```

默认输出 `song_lyrics.mp4`，同时生成同名 `.srt` 和 `.lrc`。

常用示例：

```bash
# 已经有同步 LRC，直接用 LRC 时间轴
python -m s2v.run song.wav -l lyrics.txt --lrc song.lrc --no-demucs

# 没有 LRC：按歌名/歌手从 LRCLIB 自动匹配
python -m s2v.run song.wav -l lyrics.txt --lrc-auto --title "歌名" --artist "歌手"

# 只有歌名和 LRC，不提供歌词文本
python -m s2v.run song.wav --lrc-auto --title "歌名" --artist "歌手"

# 日语歌：自动假名 + 中文字幕
python -m s2v.run song.wav -l lyrics_ja.txt --lang ja --provider gemini --gemini-model gemini-3.8-flash

# 使用现成翻译，不调用 API
python -m s2v.run song.wav -l lyrics_en.txt --lang en --translation-file lyrics_en_zh.txt

# 竖屏 1080x1920
python -m s2v.run song.wav -l lyrics.txt --width 1080 --height 1920

# 字幕样式
python -m s2v.run song.wav -l lyrics.txt --sub-font "Microsoft YaHei" --sub-color "#FFD166" --sub-size 120 --sub-y 75 --sub-align left
```

### 桌面 GUI

```bash
python s2v_gui.pyw
```

或双击 `start_gui.bat`（Windows）。GUI 适合本机快速试听和批量生成。

## 命令行参数

| 参数 | 说明 |
| --- | --- |
| `-l, --lyrics` | 纯歌词文本，一行一句；有 LRC 时可省略 |
| `--lang` | `auto/zh/ja/en/fr/ko`，默认自动检测 |
| `--bg` | 背景图片/GIF/视频 |
| `--out` | 输出文件，默认 `<歌名>_lyrics.mp4` |
| `--lrc` | 指定同步 LRC |
| `--lrc-auto` | 用歌名/歌手从 LRCLIB 匹配 LRC |
| `--no-demucs` | 跳过人声分离 |
| `--no-snap` | 不做行首能量微调 |
| `--translate / --no-translate` | 是否生成小字翻译 |
| `--translation-file` | 使用现成翻译文件（一行对应一行） |
| `--provider` | `gemini/openai/anthropic/deepseek/qwen/moonshot/zhipu/openrouter` |
| `--gemini-model` | 翻译/清洗模型名（历史命名，所有服务商通用） |
| `--trans-lang` | 翻译目标语言，如 `zh-CN/zh-TW/en/ja` |
| `--model` | Whisper 模型：`tiny/base/small/medium/large-v3` |
| `--sub-font` | 主字幕字体 |
| `--sub-size` | 主字幕字号（相对 1080p，默认 100） |
| `--sub-color` | 主字幕颜色，如 `#FFFFFF` |
| `--sub-y` | 垂直位置，55–90（默认 73） |
| `--sub-align` | `center/left/right` |
| `--width / --height / --fps` | 画面参数 |
| `--crf / --preset` | x264 质量/速度 |
| `--no-karaoke` | 关闭逐字扫光 |

完整参数看：

```bash
python -m s2v.run --help
```

## 翻译服务

翻译是可选的。网页里选择服务商并填 Key；命令行可以用环境变量：

| 服务商 | 环境变量 | 示例模型 |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` / `GOOGLE_API_KEY` | `gemini-3.8-flash` |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-3-5-sonnet-latest` |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| 通义千问 | `DASHSCOPE_API_KEY` | `qwen-plus` |
| Moonshot | `MOONSHOT_API_KEY` | `moonshot-v1-8k` |
| 智谱 | `ZHIPU_API_KEY` | `glm-4-flash` |
| OpenRouter | `OPENROUTER_API_KEY` | `openai/gpt-4o-mini` |

Key 只从环境变量/网页表单读取，不写入项目文件。不要把 Key 提交到 Git。

## 语言规则

- 中文：主字幕 + 逐字扫光；默认不生成小字翻译。
- 日语：主字幕 + 汉字上方假名 + 下方中文字幕。
- 英语/法语/韩语：主字幕 + 下方中文字幕。
- 翻译目标可以在网页里改；命令行用 `--trans-lang`。

## LRC 与对齐

- 有同步 LRC：`--lrc` 或网页里上传，时间轴最准。
- 没有 LRC：`--lrc-auto` 会查 LRCLIB；匹配不到再退回 Whisper 对齐。
- 只有 LRC、没有歌词：`python -m s2v.run song.wav --lrc-auto --title "..." --artist "..."`。
- 歌词行数必须和 LRC 文本大致对应；如果 LRC 是逐句、歌词是整段，工具会按文本比例拆分。

## 数据与隐私

- 网页模式默认把任务放到 `runs/` 或 `S2V_RUNS_DIR`；任务完成/页面关闭/超时后会清理。
- 上传文件、Key、日志、成片不会写进 Git。
- 只有启用在线翻译时，歌词才会发给你选择的服务商；不启用翻译则完全本地。
- 公开部署时请设置 `S2V_PASSWORD`，并只监听 `127.0.0.1`，前面套 Nginx/TLS。

## 部署

`deploy/` 里提供了 Docker、systemd、Nginx 示例：

```bash
cd deploy
cp .env.example .env
# 修改 S2V_PASSWORD
docker compose up -d --build
```

详见 [deploy/README.md](deploy/README.md)。

## 项目结构

```text
s2v/
  run.py        # 命令行入口/编排
  asr.py        # faster-whisper
  align.py      # 歌词-识别结果动态规划对齐 + LRC
  lyrics.py     # LRCLIB 查询
  translate.py  # 多服务商翻译
  assgen.py     # ASS 字幕/假名/扫光/样式
  render.py     # ffmpeg 合成
  textutil.py   # 分词/假名/宽度估计
web/            # 网页界面
s2v_web.py      # 本地 HTTP 服务
s2v_gui.pyw     # Tkinter GUI
deploy/         # Docker/systemd/Nginx
demo/           # 示例音频/歌词
```

## 常见问题

**ffmpeg 找不到**：把 ffmpeg `bin` 加进 PATH，重新开终端，`ffmpeg -version` 能输出版本。

**首次很慢**：正在下载 Whisper 模型；`medium` 约 1.5 GB。想快先用 `--model tiny`。

**Demucs 很慢/内存不够**：加 `--no-demucs`，或换有 GPU 的机器。

**翻译 401/403**：Key 没生效、额度用完或模型名不对；也可以先用 `--translation-file`。

**字幕是方框**：系统缺中文字体；Windows 一般有微软雅黑，Linux 装 `fonts-noto-cjk`。

**对齐不准**：优先用同步 LRC；没有 LRC 时确认歌词和歌曲版本一致，现场版/翻唱可能对不上。

**日语假名不对**：人名、专有名词可能读错；可以在歌词里用 `漢字(かんじ)` 形式手动指定。

## 许可

MIT License，见 [LICENSE](LICENSE)。

## 致谢

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [Demucs](https://github.com/facebookresearch/demucs)
- [FFmpeg](https://ffmpeg.org/) / libass
- [fugashi](https://github.com/polm/fugashi) / [unidic-lite](https://github.com/polm/unidic-lite)
- [LRCLIB](https://lrclib.net/)
- 以及 Gemini、OpenAI、Anthropic、DeepSeek 等服务商
