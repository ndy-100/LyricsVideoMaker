"""Native Windows desktop UI for the s2v lyric-video pipeline.

Tkinter only: no browser, no server, no extra dependency.
Double-click 启动歌词视频.bat (or this file with pythonw.exe) to open it.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

BASE = Path(__file__).resolve().parent
LANGUAGES = [
    ("自动检测", "auto"),
    ("中文", "zh"),
    ("日语", "ja"),
    ("英语", "en"),
    ("法语", "fr"),
    ("韩语", "ko"),
]
MODELS = ["tiny", "base", "small", "medium", "large-v3"]


def child_python() -> str:
    """Prefer python.exe so the child keeps a normal stdout pipe under pythonw."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def build_command(
    song: str,
    lyrics: str,
    bg: str = "",
    out: str = "",
    lang: str = "auto",
    title: str = "",
    artist: str = "",
    model: str = "medium",
    width: int = 1920,
    height: int = 1080,
    demucs: bool = True,
    translate: bool = True,
    snap: bool = True,
    karaoke: bool = True,
    force: bool = False,
) -> list[str]:
    cmd = [child_python(), "-m", "s2v.run", song, "-l", lyrics]
    if bg:
        cmd += ["--bg", bg]
    if out:
        cmd += ["--out", out]
    if lang and lang != "auto":
        cmd += ["--lang", lang]
    if title.strip():
        cmd += ["--title", title.strip()]
    if artist.strip():
        cmd += ["--artist", artist.strip()]
    if model != "medium":
        cmd += ["--model", model]
    if width != 1920 or height != 1080:
        cmd += ["--width", str(width), "--height", str(height)]
    if not demucs:
        cmd += ["--no-demucs"]
    if not translate:
        cmd += ["--no-translate"]
    if not snap:
        cmd += ["--no-snap"]
    if not karaoke:
        cmd += ["--no-karaoke"]
    if force:
        cmd += ["--force"]
    return cmd


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("歌词视频生成器")
        self.geometry("960x780")
        self.minsize(880, 700)

        self.var_song = tk.StringVar()
        self.var_lyrics = tk.StringVar()
        self.var_bg = tk.StringVar()
        self.var_out = tk.StringVar()
        self.var_title = tk.StringVar()
        self.var_artist = tk.StringVar()
        self.var_lang = tk.StringVar(value="自动检测")
        self.var_model = tk.StringVar(value="medium")
        self.var_width = tk.StringVar(value="1920")
        self.var_height = tk.StringVar(value="1080")
        self.var_demucs = tk.BooleanVar(value=True)
        self.var_translate = tk.BooleanVar(value=True)
        self.var_snap = tk.BooleanVar(value=True)
        self.var_karaoke = tk.BooleanVar(value=True)
        self.var_force = tk.BooleanVar(value=False)
        self.var_key = tk.StringVar(value=os.environ.get("GEMINI_API_KEY", ""))
        self.var_status = tk.StringVar(value="就绪")

        self.proc: subprocess.Popen | None = None
        self.queue: queue.Queue = queue.Queue()
        self.last_output: Path | None = None
        self.last_song: str = ""

        self._setup_fonts()
        self._build()
        self.after(100, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------------------------------------------------------------- layout
    def _setup_fonts(self) -> None:
        try:
            import tkinter.font as tkfont

            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
                tkfont.nametofont(name).configure(family="Microsoft YaHei UI", size=10)
        except Exception:
            pass

    def _build(self) -> None:
        outer = ttk.Frame(self, padding=12)
        outer.pack(fill="both", expand=True)

        # ---- files
        files = ttk.LabelFrame(outer, text="1. 文件", padding=10)
        files.pack(fill="x", pady=(0, 8))
        files.columnconfigure(1, weight=1)

        self._file_row(files, 0, "歌曲 *", self.var_song, "song")
        self._file_row(files, 1, "歌词 *", self.var_lyrics, "lyrics")
        self._file_row(files, 2, "背景（可选）", self.var_bg, "bg")
        self._file_row(files, 3, "输出（可空）", self.var_out, "out")

        # ---- metadata
        meta = ttk.LabelFrame(outer, text="2. 歌曲信息", padding=10)
        meta.pack(fill="x", pady=(0, 8))
        meta.columnconfigure(1, weight=1)
        meta.columnconfigure(3, weight=1)

        ttk.Label(meta, text="歌名").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(meta, textvariable=self.var_title).grid(row=0, column=1, sticky="ew", padx=(4, 14), pady=3)
        ttk.Label(meta, text="歌手").grid(row=0, column=2, sticky="w", pady=3)
        ttk.Entry(meta, textvariable=self.var_artist).grid(row=0, column=3, sticky="ew", padx=4, pady=3)

        ttk.Label(meta, text="语言").grid(row=1, column=0, sticky="w", pady=3)
        lang_box = ttk.Combobox(
            meta,
            textvariable=self.var_lang,
            values=[label for label, _ in LANGUAGES],
            state="readonly",
        )
        lang_box.grid(row=1, column=1, sticky="ew", padx=(4, 14), pady=3)
        ttk.Label(meta, text="识别模型").grid(row=1, column=2, sticky="w", pady=3)
        model_box = ttk.Combobox(meta, textvariable=self.var_model, values=MODELS, state="readonly")
        model_box.grid(row=1, column=3, sticky="ew", padx=4, pady=3)
        ttk.Label(
            meta,
            text="首次使用所选模型会从 Hugging Face 下载（medium 约 1.5GB），请保持网络。",
            foreground="#666666",
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))

        # ---- options
        opts = ttk.LabelFrame(outer, text="3. 选项", padding=10)
        opts.pack(fill="x", pady=(0, 8))
        for col in range(5):
            opts.columnconfigure(col, weight=1)

        ttk.Checkbutton(opts, text="人声分离（更准）", variable=self.var_demucs).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(opts, text="Gemini 翻译", variable=self.var_translate).grid(row=0, column=1, sticky="w")
        ttk.Checkbutton(opts, text="逐字扫光", variable=self.var_karaoke).grid(row=0, column=2, sticky="w")
        ttk.Checkbutton(opts, text="行首微调", variable=self.var_snap).grid(row=0, column=3, sticky="w")
        ttk.Checkbutton(opts, text="忽略缓存", variable=self.var_force).grid(row=0, column=4, sticky="w")

        size = ttk.Frame(opts)
        size.grid(row=1, column=0, columnspan=5, sticky="w", pady=(8, 0))
        ttk.Label(size, text="画面").pack(side="left")
        ttk.Spinbox(size, from_=320, to=7680, width=7, textvariable=self.var_width).pack(side="left", padx=(6, 2))
        ttk.Label(size, text="×").pack(side="left")
        ttk.Spinbox(size, from_=320, to=7680, width=7, textvariable=self.var_height).pack(side="left", padx=(2, 12))
        ttk.Label(size, text="默认 1920×1080；竖屏可填 1080×1920").pack(side="left")

        # ---- Gemini
        keybox = ttk.LabelFrame(outer, text="4. 翻译 Key（非中文歌可选）", padding=10)
        keybox.pack(fill="x", pady=(0, 8))
        keybox.columnconfigure(1, weight=1)
        ttk.Label(keybox, text="GEMINI_API_KEY").grid(row=0, column=0, sticky="w")
        self.key_entry = ttk.Entry(keybox, textvariable=self.var_key, show="*")
        self.key_entry.grid(row=0, column=1, sticky="ew", padx=6)
        ttk.Checkbutton(keybox, text="显示", command=self._toggle_key).grid(row=0, column=2, sticky="w")
        ttk.Label(
            keybox,
            text="只在本机子进程中使用，不写入项目；留空则用系统环境变量。",
            foreground="#666666",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # ---- log
        logbox = ttk.LabelFrame(outer, text="日志", padding=8)
        logbox.pack(fill="both", expand=True, pady=(0, 8))
        logbox.rowconfigure(0, weight=1)
        logbox.columnconfigure(0, weight=1)
        self.log = tk.Text(logbox, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(logbox, orient="vertical", command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set)

        # ---- bottom bar
        bottom = ttk.Frame(outer)
        bottom.pack(fill="x")
        ttk.Label(bottom, textvariable=self.var_status, foreground="#444444").pack(side="left")
        self.progress = ttk.Progressbar(bottom, mode="indeterminate", length=160)
        self.progress.pack(side="left", padx=12)

        self.btn_play = ttk.Button(bottom, text="播放成片", command=self._play, state="disabled")
        self.btn_play.pack(side="right", padx=(6, 0))
        self.btn_open = ttk.Button(bottom, text="打开输出文件夹", command=self._open_folder, state="disabled")
        self.btn_open.pack(side="right", padx=(6, 0))
        self.btn_stop = ttk.Button(bottom, text="停止", command=self._stop, state="disabled")
        self.btn_stop.pack(side="right", padx=(6, 0))
        self.btn_start = ttk.Button(bottom, text="开始生成", command=self._start)
        self.btn_start.pack(side="right")

    def _file_row(self, parent: ttk.LabelFrame, row: int, label: str, var: tk.StringVar, kind: str) -> None:
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        ttk.Entry(parent, textvariable=var).grid(row=row, column=1, sticky="ew", padx=6, pady=3)
        ttk.Button(parent, text="浏览…", width=8, command=lambda: self._browse(var, kind)).grid(
            row=row, column=2, sticky="e", pady=3
        )

    def _toggle_key(self) -> None:
        self.key_entry.configure(show="" if self.key_entry.cget("show") else "*")

    # ---------------------------------------------------------------- files
    def _browse(self, var: tk.StringVar, kind: str) -> None:
        if kind == "song":
            path = filedialog.askopenfilename(
                title="选择歌曲",
                filetypes=[
                    ("音频", "*.wav *.mp3 *.flac *.m4a *.aac *.ogg *.opus"),
                    ("所有文件", "*.*"),
                ],
            )
            if path:
                var.set(path)
                self.last_song = path
        elif kind == "lyrics":
            path = filedialog.askopenfilename(
                title="选择歌词",
                filetypes=[("文本", "*.txt *.lrc"), ("所有文件", "*.*")],
            )
            if path:
                var.set(path)
        elif kind == "bg":
            path = filedialog.askopenfilename(
                title="选择背景",
                filetypes=[
                    ("图片 / 动图 / 视频", "*.jpg *.jpeg *.png *.webp *.bmp *.gif *.mp4 *.mov *.webm"),
                    ("所有文件", "*.*"),
                ],
            )
            if path:
                var.set(path)
        else:
            path = filedialog.asksaveasfilename(
                title="输出视频",
                defaultextension=".mp4",
                filetypes=[("MP4 视频", "*.mp4"), ("所有文件", "*.*")],
            )
            if path:
                var.set(path)

    # ---------------------------------------------------------------- run
    def _start(self) -> None:
        song = self.var_song.get().strip()
        lyrics = self.var_lyrics.get().strip()
        if not song or not Path(song).is_file():
            messagebox.showwarning("缺少歌曲", "请先选择歌曲文件。")
            return
        if not lyrics or not Path(lyrics).is_file():
            messagebox.showwarning("缺少歌词", "请先选择歌词文本（一行一句）。")
            return
        bg = self.var_bg.get().strip()
        if bg and not Path(bg).is_file():
            messagebox.showwarning("背景不存在", "背景文件不存在，请重新选择。")
            return
        try:
            width = int(self.var_width.get())
            height = int(self.var_height.get())
            if not (320 <= width <= 7680 and 320 <= height <= 7680):
                raise ValueError
        except ValueError:
            messagebox.showwarning("画面尺寸不对", "宽高需要是 320–7680 之间的整数。")
            return

        lang = dict((label, code) for label, code in LANGUAGES).get(self.var_lang.get(), "auto")
        out = self.var_out.get().strip()
        if not out:
            out = str(Path(song).with_name(Path(song).stem + "_lyrics.mp4"))

        cmd = build_command(
            song=song,
            lyrics=lyrics,
            bg=bg,
            out=out,
            lang=lang,
            title=self.var_title.get(),
            artist=self.var_artist.get(),
            model=self.var_model.get(),
            width=width,
            height=height,
            demucs=self.var_demucs.get(),
            translate=self.var_translate.get(),
            snap=self.var_snap.get(),
            karaoke=self.var_karaoke.get(),
            force=self.var_force.get(),
        )

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        key = self.var_key.get().strip()
        if key:
            env["GEMINI_API_KEY"] = key

        self._log_clear()
        self._append("开始生成：")
        self._append("  " + song)
        self._append("  输出 -> " + out)
        self._append("")

        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        try:
            self.proc = subprocess.Popen(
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
        except OSError as exc:
            self.proc = None
            messagebox.showerror("启动失败", str(exc))
            return

        self.last_output = Path(out)
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.btn_open.configure(state="disabled")
        self.btn_play.configure(state="disabled")
        self.progress.start(12)
        self.var_status.set("生成中… 可以最小化窗口，但不要关闭")
        threading.Thread(target=self._reader, args=(self.proc,), daemon=True).start()

    def _reader(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            self.queue.put(("line", line.rstrip("\r\n")))
        proc.wait()
        self.queue.put(("done", proc.returncode))

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.queue.get_nowait()
                if kind == "line":
                    self._append(str(value))
                    text = str(value).strip()
                    if text.startswith("[") and "/6]" in text:
                        self.var_status.set(text)
                else:
                    self._finish(int(value))
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _finish(self, code: int) -> None:
        self.proc = None
        self.progress.stop()
        self.btn_stop.configure(state="disabled")
        self.btn_start.configure(state="normal")
        if code == 0:
            self.var_status.set("完成")
            self.btn_open.configure(state="normal")
            self.btn_play.configure(state="normal")
            out = str(self.last_output) if self.last_output else ""
            self._append("")
            self._append("完成：" + out)
            messagebox.showinfo("生成完成", "视频已生成：\n" + out + "\n\n字幕在同目录的 .srt / .lrc 文件。")
        else:
            self.var_status.set(f"失败（退出码 {code}）")
            self._append("")
            self._append(f"生成失败，退出码 {code}。请把上面的日志发给我。")
            messagebox.showerror("生成失败", "请查看窗口里的日志；常见原因是 ffmpeg 不在 PATH、网络下载模型失败或路径含特殊字符。")

    def _stop(self) -> None:
        proc = self.proc
        if not proc:
            return
        self.var_status.set("正在停止…")
        self.btn_stop.configure(state="disabled")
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
            try:
                proc.terminate()
            except Exception:
                pass

    # ---------------------------------------------------------------- misc
    def _append(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _log_clear(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _open_folder(self) -> None:
        if self.last_output:
            os.startfile(str(self.last_output.parent))

    def _play(self) -> None:
        if self.last_output and self.last_output.exists():
            os.startfile(str(self.last_output))

    def _on_close(self) -> None:
        if self.proc:
            if not messagebox.askyesno("仍在生成", "视频还在生成，确定停止并退出吗？"):
                return
            self._stop()
        self.destroy()


def main() -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    app = App()
    if os.environ.get("S2V_GUI_SMOKE") == "1" or "--smoke" in sys.argv:
        app.after(600, app.destroy)
    app.mainloop()


if __name__ == "__main__":
    main()
