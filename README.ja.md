# 歌詞動画ジェネレーター · s2v

[中文](README.md) · [English](README.en.md) · [**日本語**](README.ja.md)

曲と歌詞から、文字ごとのハイライト・翻訳・ルビ・背景付きの歌詞動画を作ります。

ローカル実行。オンライン翻訳を有効にしない限り、音源は外部に送信されません。

![UI プレビュー](docs/style-preview.png)

## 機能

- **ボーカル分離**：Demucs で歌声を抽出（任意）。伴奏の影響を減らします。
- **歌詞アラインメント**：faster-whisper の認識結果と、渡した歌詞を動的計画法で文字/単語単位に対応付けます。拍に均等割りするだけではありません。
- **LRC 優先**：同期 LRC があればそのタイムラインを使用。なければ LRCLIB で曲名/アーティストから検索できます。
- **多言語**：中国語・日本語・英語・フランス語・韓国語。中国語以外には中国語の小さな翻訳字幕を追加できます。
- **日本語ルビ**：漢字の上に読み仮名（fugashi/unidic）。
- **カラオケ効果**：ASS `\kf` の流れるハイライト。オフにもできます。
- **字幕スタイル**：フォント、色、サイズ、縦位置、左/中央/右揃え。Web UI でライブプレビュー。
- **背景**：画像・GIF・動画。自動で cover/クロップ、暗くする、下部グラデーション。動画入力は音声を抽出して背景にも使います。
- **3 つの入口**：Web UI、デスクトップ GUI、CLI。
- **一時保存**：Web モードのアップロード・Key・ログ・完成品は一時ディレクトリに置き、終了/ページを閉じると削除。

## 処理の流れ

```text
曲 ──> Demucs ボーカル ──> faster-whisper 単語時刻
                              │
歌詞 ──> トークン/重み ──> DP アラインメント ──> 行/文字の時刻
                              │
LRC（任意）──────────────────┘
                              │
                    翻訳 / ルビ / スタイル
                              │
                      ASS + ffmpeg 書き出し
```

## 必要なもの

- Python 3.10–3.12（3.11/3.12 推奨）
- ffmpeg 6+（`ffmpeg` / `ffprobe` が PATH にあること）
- 初回は Whisper モデルをダウンロード（tiny 約 75 MB、medium 約 1.5 GB）
- Demucs は CPU でも動作しますが、NVIDIA GPU があると高速

Windows の ffmpeg：

```bat
winget install Gyan.FFmpeg
```

## インストール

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

Demucs を入れたくない場合は `--no-demucs` で実行できます。

## クイックスタート

### Web UI（おすすめ）

```bash
python s2v_web.py
```

<http://127.0.0.1:8765/> を開きます。`S2V_PASSWORD` 未設定なら、ターミナルに一時パスワードが表示されます。

Windows は `start_web.bat` をダブルクリック、macOS/Linux は `./start_web.sh` でも起動できます。

曲（音声付き動画も可）をアップロードし、歌詞をアップロード/貼り付け、または曲名・アーティストでオンライン LRC を使用。言語・モデル・字幕スタイルを選び、「生成開始」で作成・ダウンロードします。

### CLI

```bash
python -m s2v.run song.wav -l lyrics.txt --bg background.jpg
```

既定の出力は `song_lyrics.mp4`（+ `.srt` / `.lrc`）。

例：

```bash
# 同期 LRC を使う
python -m s2v.run song.wav -l lyrics.txt --lrc song.lrc --no-demucs

# LRCLIB から LRC を検索
python -m s2v.run song.wav -l lyrics.txt --lrc-auto --title "曲名" --artist "アーティスト"

# 曲名/アーティストだけ指定（LRC が歌詞を供給）
python -m s2v.run song.wav --lrc-auto --title "曲名" --artist "アーティスト"

# 日本語：ルビ + 中国語翻訳
python -m s2v.run song.wav -l lyrics_ja.txt --lang ja --provider gemini --gemini-model gemini-3.8-flash

# 既成の翻訳ファイルを使う（API なし）
python -m s2v.run song.wav -l lyrics_en.txt --lang en --translation-file lyrics_en_zh.txt

# 縦動画 1080x1920
python -m s2v.run song.wav -l lyrics.txt --width 1080 --height 1920

# 字幕スタイル
python -m s2v.run song.wav -l lyrics.txt --sub-font "Microsoft YaHei" --sub-color "#FFD166" --sub-size 120 --sub-y 75 --sub-align left
```

### デスクトップ GUI

```bash
python s2v_gui.pyw
```

または Windows で `start_gui.bat` をダブルクリック。

## 主な CLI オプション

| オプション | 説明 |
| --- | --- |
| `-l, --lyrics` | プレーン歌詞（1 行 1 歌詞）。LRC があれば省略可 |
| `--lang` | `auto/zh/ja/en/fr/ko` |
| `--bg` | 背景画像/GIF/動画 |
| `--out` | 出力ファイル（既定 `<曲名>_lyrics.mp4`） |
| `--lrc` | 同期 LRC を指定 |
| `--lrc-auto` | 曲名/アーティストで LRCLIB 検索 |
| `--no-demucs` | ボーカル分離を省略 |
| `--no-snap` | 行頭のエネルギー補正を無効化 |
| `--translate / --no-translate` | 小さな翻訳行の有無 |
| `--translation-file` | 既成翻訳（1 行対応） |
| `--provider` | `gemini/openai/anthropic/deepseek/qwen/moonshot/zhipu/openrouter` |
| `--gemini-model` | LLM モデル名（旧名だが全プロバイダー共通） |
| `--trans-lang` | 翻訳先（`zh-CN/zh-TW/en/ja` など） |
| `--model` | Whisper モデル（`tiny/base/small/medium/large-v3`） |
| `--sub-font` | メイン字幕フォント |
| `--sub-size` | メイン字幕サイズ（1080p 基準、既定 100） |
| `--sub-color` | メイン字幕色（例 `#FFFFFF`） |
| `--sub-y` | 縦位置 55–90（既定 73） |
| `--sub-align` | `center/left/right` |
| `--width / --height / --fps` | 画面設定 |
| `--crf / --preset` | x264 画質/速度 |
| `--no-karaoke` | 流れるハイライトを無効化 |

全オプション：

```bash
python -m s2v.run --help
```

## 翻訳プロバイダー

| プロバイダー | 環境変数 | 例 |
| --- | --- | --- |
| Google Gemini | `GEMINI_API_KEY` / `GOOGLE_API_KEY` | `gemini-3.8-flash` |
| OpenAI | `OPENAI_API_KEY` | `gpt-4o-mini` |
| Anthropic | `ANTHROPIC_API_KEY` | `claude-3-5-sonnet-latest` |
| DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` |
| Qwen | `DASHSCOPE_API_KEY` | `qwen-plus` |
| Moonshot | `MOONSHOT_API_KEY` | `moonshot-v1-8k` |
| Zhipu | `ZHIPU_API_KEY` | `glm-4-flash` |
| OpenRouter | `OPENROUTER_API_KEY` | `openai/gpt-4o-mini` |

Key は環境変数または Web フォームからのみ読み込み、リポジトリには書き込みません。Key をコミットしないでください。

## 言語ルール

- 中国語：メイン字幕 + 流れるハイライト。既定では小さな翻訳なし。
- 日本語：メイン字幕 + 漢字ルビ + 下に中国語翻訳。
- 英語/フランス語/韓国語：メイン字幕 + 下に中国語翻訳。
- 翻訳先は変更可能（CLI は `--trans-lang`）。

## LRC とアラインメント

- 同期 LRC がある場合（`--lrc` または Web アップロード）は LRC の時刻を使用。
- ない場合は `--lrc-auto` で LRCLIB を検索し、見つからなければ Whisper アラインメントへ。
- LRC 使用時は歌詞テキストを省略可能。
- スタジオ音源と歌詞が一致しているほど精度が上がります。ライブ/カバーはずれることがあります。

## データとプライバシー

- Web のジョブは `runs/` または `S2V_RUNS_DIR` に置き、完了/ページを閉じる/タイムアウトで削除。
- アップロード・Key・ログ・完成品は Git にコミットされません。
- 翻訳を有効にしたときだけ、歌詞が選択した LLM に送信されます。
- 公開時は `S2V_PASSWORD` を設定し、`127.0.0.1` で待ち受け、Nginx/TLS の後ろに置いてください。

## デプロイ

Docker/systemd/Nginx の例は [deploy/README.md](deploy/README.md)：

```bash
cd deploy
cp .env.example .env
# S2V_PASSWORD を変更
docker compose up -d --build
```

## 構成

```text
s2v/            ASR・アラインメント・LRC・翻訳・ASS・ffmpeg
web/            Web UI
s2v_web.py      ローカル HTTP サーバー
s2v_gui.pyw     Tkinter GUI
deploy/         Docker/systemd/Nginx
demo/           サンプル音源/歌詞
```

## トラブルシューティング

- **ffmpeg が見つからない**：`bin` を PATH に追加し、ターミナルを再起動。
- **初回が遅い**：Whisper モデルをダウンロード中。`--model tiny` で試す。
- **Demucs が遅い/メモリ不足**：`--no-demucs` または GPU マシン。
- **翻訳 401/403**：Key・残量・モデル名を確認。`--translation-file` も可。
- **文字が豆腐**：CJK フォントをインストール（Linux は `fonts-noto-cjk`）。
- **ズレる**：同期 LRC を優先し、歌詞が音源と一致しているか確認。

## ライセンス

MIT License。[LICENSE](LICENSE) を参照。

## 謝辞

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- [Demucs](https://github.com/facebookresearch/demucs)
- [FFmpeg](https://ffmpeg.org/) / libass
- [fugashi](https://github.com/polm/fugashi) / [unidic-lite](https://github.com/polm/unidic-lite)
- [LRCLIB](https://lrclib.net/)
- Gemini、OpenAI、Anthropic、DeepSeek など
