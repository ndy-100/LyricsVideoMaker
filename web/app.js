"use strict";

const $ = (id) => document.getElementById(id);
const T = window.S2V_T || ((key) => key);
const RUN_HTML = $("run").innerHTML;

function guard(res) {
  if (res.status === 401) {
    location.replace("login");
    throw new Error(T("请重新登录"));
  }
  return res;
}

const LLM_MODELS = {
  gemini: [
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
  openai: ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "o4-mini"],
  anthropic: ["claude-3-5-haiku-latest", "claude-sonnet-4-20250514"],
  deepseek: ["deepseek-chat", "deepseek-reasoner"],
  qwen: ["qwen-plus", "qwen-turbo", "qwen-max"],
  moonshot: ["moonshot-v1-8k", "moonshot-v1-32k"],
  zhipu: ["glm-4-flash", "glm-4-plus"],
  openrouter: ["openai/gpt-4o-mini", "anthropic/claude-3.5-sonnet", "google/gemini-2.5-flash"],
};

function syncProviderModels() {
  const provider = $("provider").value;
  const models = LLM_MODELS[provider] || [];
  $("llm-model").innerHTML = models.map((m) => `<option value="${m}">${m}</option>`).join("");
}

fetch("api/config").then((r) => r.json()).then((cfg) => {
  if (cfg && cfg.demucs === false) {
    const box = $("demucs");
    box.checked = false;
    box.disabled = true;
    const row = box.closest("label");
    if (row) {
      row.classList.add("disabled");
      row.title = "服务器为 ARM，人声分离不可用；可用 LRC 或本机运行";
    }
    STEP_NAMES[1] = "跳过人声分离";
    const step2 = document.querySelector('#steps li[data-step="2"]');
    if (step2) step2.hidden = true;
    const chip = $("chip-demucs");
    if (chip) chip.hidden = true;
  }
}).catch(() => {});


const state = {
  song: null,
  lyrics: null,
  bg: null,
  lrc: null,
  job: null,
  timer: null,
  polling: false,
  active: false,
  toastTimer: null,
  autoTitle: "",
};

const STEP_NAMES = ["读取歌词", "分离人声", "识别与对齐", "翻译 / 假名", "生成字幕", "渲染视频"];

function cleanupJob(useBeacon = true) {
  const id = state.job;
  if (!id) return;
  state.job = null;
  state.active = false;
  clearTimeout(state.timer);
  state.timer = null;
  const payload = JSON.stringify({ id });
  if (useBeacon && navigator.sendBeacon) {
    navigator.sendBeacon("api/cleanup", new Blob([payload], { type: "application/json" }));
    return null;
  }
  return fetch("api/cleanup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: payload,
    keepalive: true,
  }).catch(() => {});
}

function fmtSize(bytes) {
  if (!bytes && bytes !== 0) return "";
  if (bytes < 1024) return bytes + " B";
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
  return (bytes / 1024 / 1024).toFixed(1) + " MB";
}

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.hidden = false;
  requestAnimationFrame(() => el.classList.add("show"));
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    el.classList.remove("show");
    setTimeout(() => { el.hidden = true; }, 220);
  }, 3600);
}


function updatePreview() {
  const stage = $("sub-preview");
  const main = $("preview-main");
  const trans = $("preview-trans");
  if (!stage || !main || !trans) return;
  const font = $("sub-font").value;
  const color = $("sub-color").value;
  const size = Number($("sub-size").value);
  const y = Number($("sub-y").value);
  const align = $("sub-align").value;
  main.style.fontFamily = `"${font}", "Microsoft YaHei", "Meiryo", sans-serif`;
  main.style.color = color;
  main.style.fontSize = Math.round(24 * size / 100) + "px";
  main.style.top = y + "%";
  main.style.textAlign = align;
  trans.style.textAlign = align;
  trans.style.top = Math.min(88, y + 16) + "%";
  trans.style.textAlign = align;
  $("sub-size-val").textContent = size + "%";
  $("sub-y-val").textContent = y + "%";
  if (state.bg) {
    if (state.bgPreviewUrl) URL.revokeObjectURL(state.bgPreviewUrl);
    state.bgPreviewUrl = URL.createObjectURL(state.bg);
    stage.style.backgroundImage = `linear-gradient(rgba(4,7,14,.35), rgba(4,7,14,.55)), url("${state.bgPreviewUrl}")`;
  } else {
    stage.style.backgroundImage = "";
  }
}

["sub-font", "sub-color", "sub-size", "sub-y", "sub-align"].forEach((id) => {
  const el = $(id);
  if (!el) return;
  el.addEventListener("input", updatePreview);
  el.addEventListener("change", updatePreview);
});

function setFile(kind, file) {
  if (!file) return;
  if (file.size > 600 * 1024 * 1024) {
    toast(T("文件超过 600MB，换个小一点的吧"));
    return;
  }
  state[kind] = file;
  const drop = document.querySelector(`.drop[data-kind="${kind}"]`);
  const chip = $("chip-" + kind);
  if (drop) drop.classList.add("has-file");
  if (chip) chip.textContent = file.name + " · " + fmtSize(file.size);
  if (kind === "song" && !$("title").value.trim()) {
    state.autoTitle = file.name.replace(/\.[^.]+$/, "").slice(0, 80);
    $("title").value = state.autoTitle;
  }
  if (kind === "bg") updatePreview();
}

const CLEAR_INPUT = { song: "file-song", lyrics: "file-lyrics", bg: "file-bg" };

function clearFile(kind) {
  state[kind] = null;
  if (kind === "song" && $("title").value === state.autoTitle) {
    $("title").value = "";
    state.autoTitle = "";
  }
  if (kind === "lyrics") {
    $("lyrics-text").value = "";
    updateLyricsCount();
  }
  if (kind === "lrc") {
    $("file-lrc").value = "";
    $("lrc-name").textContent = T("选择 .lrc");
    $("lrc-name").classList.remove("picked");
    document.querySelector(".lrc-row").classList.remove("has-file");
    return;
  }
  const input = $(CLEAR_INPUT[kind]);
  if (input) input.value = "";
  const drop = document.querySelector(`.drop[data-kind="${kind}"]`);
  const chip = $("chip-" + kind);
  if (drop) drop.classList.remove("has-file");
  if (chip) chip.textContent = "";
}

function lyricsFromTextarea() {
  const text = $("lyrics-text").value.trim();
  if (!text) return false;
  setFile("lyrics", new File([text], "pasted-lyrics.txt", { type: "text/plain" }));
  return true;
}

function updateLyricsCount() {
  const text = $("lyrics-text").value;
  const lines = text.split(/\r?\n/).filter((line) => line.trim()).length;
  $("lyrics-count").textContent = lines ? `${lines} ${T("行")} · ${text.length} ${T("字")}` : "";
}

async function cleanLyrics() {
  const text = $("lyrics-text").value.trim();
  if (!text) {
    toast(T("先粘贴歌词"));
    return;
  }
  const btn = $("clean-lyrics");
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = T("清洗中…");
  try {
    const res = await guard(fetch("api/clean_lyrics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        key: $("key").value.trim(),
        provider: $("provider").value,
        model: $("llm-model").value,
      }),
    }));
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `${T("清洗失败")} (${res.status})`);
    $("lyrics-text").value = data.text || text;
    updateLyricsCount();
    toast(T("已去掉歌词外的内容"));
  } catch (err) {
    toast(err.message || T("清洗失败"));
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
}

function autoWrapLyrics() {
  const text = $("lyrics-text").value;
  if (!text.trim()) {
    toast(T("先粘贴歌词"));
    return;
  }
  const out = [];
  for (const raw of text.split(/\r?\n/)) {
    let line = raw.trim();
    if (!line) continue;
    const cjk = /[\u4e00-\u9fff\u3040-\u30ff]/.test(line);
    const limit = cjk ? 18 : 46;
    while (line.length > limit) {
      let cut = limit;
      for (let i = limit - 1; i >= Math.floor(limit * 0.55); i -= 1) {
        if ("，。！？；、,.!?; ".includes(line[i])) {
          cut = i + 1;
          break;
        }
      }
      out.push(line.slice(0, cut).trim());
      line = line.slice(cut).trim();
    }
    if (line) out.push(line);
  }
  $("lyrics-text").value = out.join("\n");
  updateLyricsCount();
  toast(T("已按语义/长度换行"));
}

function bindDrop(kind, inputId) {
  const input = $(inputId);
  const drop = document.querySelector(`.drop[data-kind="${kind}"]`);
  input.addEventListener("change", () => {
    if (input.files && input.files[0]) setFile(kind, input.files[0]);
  });
  ["dragenter", "dragover"].forEach((evt) => {
    drop.addEventListener(evt, (e) => {
      e.preventDefault();
      e.stopPropagation();
      drop.classList.add("drag");
    });
  });
  ["dragleave", "dragend"].forEach((evt) => {
    drop.addEventListener(evt, () => drop.classList.remove("drag"));
  });
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    e.stopPropagation();
    drop.classList.remove("drag");
    const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (file) setFile(kind, file);
  });
}

function setBusy(busy) {
  const btn = $("run");
  btn.disabled = busy;
  btn.innerHTML = busy
    ? `<span class="spinner"></span><span>${T("生成中…")}</span>`
    : RUN_HTML;
}

function setBadge(text, cls) {
  const badge = $("badge");
  badge.textContent = T(text);
  badge.className = "status-pill" + (cls ? " " + cls : "");
}

function showProgress() {
  $("empty").hidden = true;
  $("result").hidden = true;
  $("progress").hidden = false;
  $("bar").style.width = "0%";
  $("percent").textContent = "0%";
  $("status-text").textContent = T("上传素材…");
  $("cancel").hidden = false;
  $("cancel").disabled = false;
  setBadge(T("处理中"), "running");
  document.querySelectorAll("#steps li").forEach((li) => li.classList.remove("active", "done"));
  $("log").textContent = "";
  $("log-count").textContent = T("0 行");
}

function renderSteps(progress, status) {
  document.querySelectorAll("#steps li").forEach((li) => {
    if (li.hidden) return;
    const n = Number(li.dataset.step);
    li.classList.toggle("done", status === "done" || n < progress);
    li.classList.toggle("active", status !== "done" && n === progress);
  });
}

function statusLabel(s) {
  if (s.status === "done") return T("渲染完成");
  if (s.status === "cancelled") return T("已停止");
  if (s.status === "error") return T("生成失败");
  if (s.progress <= 0) return T("准备中…");
  if (s.progress >= 6) return T("封片中…");
  return T(STEP_NAMES[Math.min(5, s.progress - 1)]) + "…";
}

function renderLog(s) {
  const lines = s.log || [];
  $("log").textContent = lines.join("\n");
  $("log-count").textContent = lines.length + " " + T("行");
  const box = $("log");
  box.scrollTop = box.scrollHeight;
}

function renderStatus(s) {
  const running = s.status === "running";
  const percent = s.status === "done" ? 100 : Math.min(99, Math.round((s.progress / 6) * 100));
  $("status-text").textContent = statusLabel(s);
  $("percent").textContent = percent + "%";
  $("bar").style.width = percent + "%";
  renderSteps(s.progress, s.status);
  renderLog(s);

  if (s.status === "done") {
    finishDone(s);
    return;
  }

  if (s.status === "error") {
    state.active = false;
    setBadge(T("失败"), "error");
    $("cancel").hidden = true;
    document.querySelector(".log-box").open = true;
    setBusy(false);
    toast((s.error || T("生成失败")).split("\n").slice(-1)[0]);
    return;
  }

  if (s.status === "cancelled") {
    state.active = false;
    setBadge(T("已停止"), "");
    $("status-text").textContent = T("已停止");
    $("cancel").hidden = true;
    setBusy(false);
    return;
  }

  setBadge(T("处理中"), "running");
}

function finishDone(s) {
  state.active = false;
  $("progress").hidden = true;
  $("result").hidden = false;
  $("empty").hidden = true;
  $("badge").textContent = T("已完成");
  $("badge").className = "status-pill done";

  const video = $("video");
  video.src = `api/video/${s.id}?v=${Date.now()}`;
  $("result-name").textContent = s.filename || "out.mp4";
  const dl = $("download");
  dl.href = `api/download/${s.id}`;
  dl.setAttribute("download", s.filename || "lyrics.mp4");
  setBusy(false);
}

async function poll() {
  if (!state.job || !state.active || state.polling) return;
  state.polling = true;
  let next = 900;
  try {
    const res = await guard(fetch(`api/status/${state.job}`, { cache: "no-store" }));
    if (!res.ok) throw new Error("server");
    const s = await res.json();
    renderStatus(s);
    if (s.status === "running") {
      next = 800;
    } else {
      state.timer = null;
      return;
    }
  } catch (err) {
    next = 1600;
  } finally {
    state.polling = false;
    if (state.job && state.active) state.timer = setTimeout(poll, next);
  }
}

async function start() {
  if (!state.song) return toast(T("先选一首歌"));
  if (!state.lyrics && $("lyrics-text").value.trim()) lyricsFromTextarea();
  if (!state.lyrics && !state.lrc && !$("lrc-auto").checked) {
    return toast(T("没有歌词：粘贴/上传歌词或 LRC，或勾选“在线 LRC”"));
  }
  if (!state.lyrics && !state.lrc && !$("title").value.trim()) {
    return toast(T("没上传歌词时，请填歌名，才能在线匹配 LRC"));
  }

  const fd = new FormData();
  fd.append("song", state.song);
  if (state.lyrics) fd.append("lyrics", state.lyrics);
  fd.append("sub_font", $("sub-font").value);
  fd.append("sub_color", $("sub-color").value);
  fd.append("sub_size", $("sub-size").value);
  fd.append("sub_y", $("sub-y").value);
  fd.append("sub_align", $("sub-align").value);
  if (state.bg) fd.append("bg", state.bg);
  if (state.lrc) fd.append("lrc", state.lrc);
  fd.append("title", $("title").value.trim());
  fd.append("artist", $("artist").value.trim());
  fd.append("lang", $("lang").value);
  fd.append("model", $("model").value);
  fd.append("provider", $("provider").value);
  fd.append("llm_model", $("llm-model").value);
  fd.append("width", $("width").value || "1920");
  fd.append("height", $("height").value || "1080");
  const key = $("key").value.trim();
  if (key) fd.append("key", key);
  if (!$("demucs").checked) fd.append("no_demucs", "1");
  if (!$("translate").checked) fd.append("no_translate", "1");
  const transLang = $("trans-lang").value;
  if (transLang === "none") fd.append("no_translate", "1");
  else fd.append("trans_lang", transLang);
  if (!$("karaoke").checked) fd.append("no_karaoke", "1");
  if (!$("snap").checked) fd.append("no_snap", "1");
  if ($("force").checked) fd.append("force", "1");
  if ($("lrc-auto").checked) fd.append("lrc_auto", "1");

  // A retranslate run replaces the previous output: remove it first so nothing
  // older than this page survives on disk.
  cleanupJob(false);
  showProgress();
  setBusy(true);
  state.active = true;

  try {
    const res = await guard(fetch("api/run", { method: "POST", body: fd }));
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `${T("启动失败")} (${res.status})`);
    state.job = data.id;
    $("status-text").textContent = T("已上传，开始处理…");
    clearTimeout(state.timer);
    state.timer = setTimeout(poll, 500);
  } catch (err) {
    state.active = false;
    setBusy(false);
    setBadge(T("失败"), "error");
    $("status-text").textContent = T("启动失败");
    $("progress").hidden = true;
    $("empty").hidden = false;
    toast(err.message || T("启动失败"));
  }
}

async function cancel() {
  if (!state.job) return;
  $("cancel").disabled = true;
  $("cancel").textContent = T("正在停止…");
  try {
    await guard(fetch(`api/cancel/${state.job}`, { method: "POST" }));
  } catch (err) {
    toast(T("停止请求没有送达"));
  }
}

function again() {
  cleanupJob(false);
  clearTimeout(state.timer);
  state.timer = null;
  state.job = null;
  state.active = false;
  const video = $("video");
  video.pause();
  video.removeAttribute("src");
  video.load();
  $("result").hidden = true;
  $("progress").hidden = true;
  $("empty").hidden = false;
  $("badge").textContent = T("待开始");
  $("badge").className = "status-pill";
  $("cancel").textContent = T("停止生成");
  $("cancel").disabled = false;
  $("cancel").hidden = false;
  setBusy(false);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// ---------------------------------------------------------------- wiring
["song", "lyrics", "bg"].forEach((kind) => {
  bindDrop(kind, "file-" + kind);
});

$("file-lrc").addEventListener("change", () => {
  const file = $("file-lrc").files[0] || null;
  state.lrc = file;
  $("lrc-name").textContent = file ? file.name : T("选择 .lrc");
  $("lrc-name").classList.toggle("picked", !!file);
  document.querySelector(".lrc-row").classList.toggle("has-file", !!file);
});

document.querySelectorAll("[data-clear]").forEach((btn) => {
  btn.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    clearFile(btn.dataset.clear);
  });
});

$("lyrics-text").addEventListener("input", updateLyricsCount);
$("use-lyrics").addEventListener("click", () => {
  if (lyricsFromTextarea()) toast(T("已载入粘贴的歌词"));
  else toast(T("先粘贴歌词"));
});
$("wrap-lyrics").addEventListener("click", autoWrapLyrics);
$("clean-lyrics").addEventListener("click", cleanLyrics);

// 防止把文件拖到页面空白处时浏览器直接打开它
window.addEventListener("dragover", (e) => e.preventDefault(), false);
window.addEventListener("drop", (e) => e.preventDefault(), false);

$("run").addEventListener("click", start);
$("retranslate").addEventListener("click", start);
$("cancel").addEventListener("click", cancel);
$("again").addEventListener("click", again);
$("show-key").addEventListener("click", () => {
  const input = $("key");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  $("show-key").textContent = T(show ? "隐藏" : "显示");
});

$("provider").addEventListener("change", syncProviderModels);
syncProviderModels();

$("lang").addEventListener("change", () => {
  const same = $("lang").value === "zh" && $("trans-lang").value === "zh-CN";
  $("translate").checked = !same;
});

$("trans-lang").addEventListener("change", () => {
  const none = $("trans-lang").value === "none";
  $("translate").checked = !none;
});

$("video").addEventListener("error", () => {
  if ($("video").getAttribute("src")) toast(T("视频加载失败，点下载按钮试试"));
});

// 刷新/关闭页面：用 sendBeacon 让服务端立刻删掉这个任务的上传与成片。
window.addEventListener("pagehide", () => cleanupJob(true));
window.addEventListener("pageshow", (event) => {
  $("key").value = "";
  if (event.persisted) again();
});

updatePreview();

$("logout").addEventListener("click", async () => {
  await cleanupJob(false);
  // This button means "leave this page", not "log out of the portal".
  // Go back to the page that opened the tool; only fall back to the portal
  // home when there is no usable history entry.
  if (history.length > 1) {
    history.back();
  } else {
    location.href = "../../";
  }
});

