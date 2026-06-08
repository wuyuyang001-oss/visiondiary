// VisionDiary 桌面端 · 主进程
// 定位：把 bin/vd 这套 CLI 包成可视化控制台 + 手帐阅读器。
// 「理解视频」这一步由 Claude 完成（app 负责展示关键帧、给出指令、编辑 diary.json）。
const { app, BrowserWindow, ipcMain, dialog, shell } = require("electron");
const path = require("path");
const fs = require("fs");
const { spawn } = require("child_process");

const ROOT = path.resolve(__dirname, "..");          // visiondiary/
const BIN = path.join(ROOT, "bin", "vd");
const INBOX = path.join(ROOT, "inbox");
const STATE = path.join(ROOT, "state");
const DIARY = path.join(ROOT, "diary");
const STYLES = path.join(ROOT, "styles");
const VIDEO_EXT = [".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".3gp"];

let win;

function createWindow() {
  win = new BrowserWindow({
    width: 1180,
    height: 820,
    minWidth: 900,
    minHeight: 640,
    title: "VisionDiary",
    backgroundColor: "#26231d",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true,
    },
  });
  win.loadFile(path.join(__dirname, "renderer", "index.html"));
}

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

// ---------- 工具 ----------
function todayStr() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}
function isVideo(f) {
  return VIDEO_EXT.includes(path.extname(f).toLowerCase());
}
function listDates() {
  if (!fs.existsSync(STATE)) return [];
  return fs.readdirSync(STATE)
    .filter((n) => /^\d{4}-\d{2}-\d{2}$/.test(n))
    .sort()
    .reverse();
}
function runVd(args, onLine) {
  return new Promise((resolve) => {
    const p = spawn("python3", [path.join(ROOT, "bin", "vd.py"), ...args], { cwd: ROOT });
    let out = "";
    const feed = (buf) => {
      const s = buf.toString();
      out += s;
      if (onLine) s.split("\n").forEach((l) => l.trim() && onLine(l));
    };
    p.stdout.on("data", feed);
    p.stderr.on("data", feed);
    p.on("close", (code) => resolve({ code, out }));
  });
}
function emit(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

// ---------- IPC ----------
ipcMain.handle("paths", () => ({ ROOT, INBOX, DIARY, STATE }));

ipcMain.handle("today", () => todayStr());

ipcMain.handle("pickVideos", async () => {
  const r = await dialog.showOpenDialog(win, {
    title: "选择要加入的视频",
    properties: ["openFile", "multiSelections"],
    filters: [{ name: "视频", extensions: VIDEO_EXT.map((e) => e.slice(1)) }],
  });
  if (r.canceled) return { added: 0 };
  fs.mkdirSync(INBOX, { recursive: true });
  let added = 0;
  for (const src of r.filePaths) {
    const dest = path.join(INBOX, path.basename(src));
    try { fs.copyFileSync(src, dest); added++; } catch (e) {}
  }
  return { added };
});

// 选单个文件返回其路径（不拷贝，用于参考视频）
ipcMain.handle("pickFile", async () => {
  const r = await dialog.showOpenDialog(win, {
    title: "选择参考视频",
    properties: ["openFile"],
    filters: [{ name: "视频", extensions: VIDEO_EXT.map((e) => e.slice(1)) }],
  });
  return r.canceled || !r.filePaths.length ? "" : r.filePaths[0];
});

// 拖拽进来的文件路径
ipcMain.handle("addFiles", async (_e, filePaths) => {
  fs.mkdirSync(INBOX, { recursive: true });
  let added = 0;
  for (const src of filePaths || []) {
    if (!isVideo(src)) continue;
    try { fs.copyFileSync(src, path.join(INBOX, path.basename(src))); added++; } catch (e) {}
  }
  return { added };
});

ipcMain.handle("inbox", () => {
  if (!fs.existsSync(INBOX)) return [];
  return fs.readdirSync(INBOX).filter(isVideo).map((n) => {
    const st = fs.statSync(path.join(INBOX, n));
    return { name: n, size: st.size };
  });
});

ipcMain.handle("dates", () => {
  return listDates().map((d) => {
    const clipsDir = path.join(STATE, d, "clips");
    const nClips = fs.existsSync(clipsDir) ? fs.readdirSync(clipsDir).length : 0;
    const hasDiary = fs.existsSync(path.join(STATE, d, "diary.json"));
    const built = fs.existsSync(path.join(DIARY, d, "index.html"));
    return { date: d, nClips, hasDiary, built };
  });
});

ipcMain.handle("clips", (_e, date) => {
  const clipsDir = path.join(STATE, date, "clips");
  if (!fs.existsSync(clipsDir)) return [];
  return fs.readdirSync(clipsDir).map((cid) => {
    const mp = path.join(clipsDir, cid, "manifest.json");
    if (!fs.existsSync(mp)) return null;
    const m = JSON.parse(fs.readFileSync(mp, "utf8"));
    const framesDir = path.join(clipsDir, cid, "frames");
    const frames = (m.frames || []).map((f) => ({
      t: f.t, file: f.file,
      url: "file://" + path.join(framesDir, f.file),
    }));
    let transcript = "";
    if (m.transcript) {
      const tp = path.join(clipsDir, cid, m.transcript);
      if (fs.existsSync(tp)) transcript = fs.readFileSync(tp, "utf8");
    }
    return { ...m, frames, transcript };
  }).filter(Boolean);
});

ipcMain.handle("styles", () => {
  if (!fs.existsSync(STYLES)) return [];
  return fs.readdirSync(STYLES).filter((f) => f.endsWith(".json")).map((f) => {
    try {
      const s = JSON.parse(fs.readFileSync(path.join(STYLES, f), "utf8"));
      return { slug: f.replace(/\.json$/, ""), ...s };
    } catch (e) { return { slug: f, display: "(解析失败)" }; }
  });
});

ipcMain.handle("readDiary", (_e, date) => {
  const p = path.join(STATE, date, "diary.json");
  return fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "";
});
ipcMain.handle("writeDiary", (_e, date, text) => {
  try {
    JSON.parse(text);                          // 校验
    fs.mkdirSync(path.join(STATE, date), { recursive: true });
    fs.writeFileSync(path.join(STATE, date, "diary.json"), text, "utf8");
    return { ok: true };
  } catch (e) {
    return { ok: false, error: String(e.message || e) };
  }
});

ipcMain.handle("diaryUrl", (_e, date) => {
  const p = path.join(DIARY, date, "index.html");
  return fs.existsSync(p) ? "file://" + p : "";
});
ipcMain.handle("openExternal", (_e, target) => {
  if (target.startsWith("file://") || target.startsWith("http")) shell.openExternal(target);
  else shell.openPath(target);
});

// 长任务：ingest / scaffold / render —— 用事件回传日志
ipcMain.handle("ingest", async (_e, date) => {
  emit("log", `\n▶ 归集素材 ${date} …`);
  const r = await runVd(["ingest", "--date", date], (l) => emit("log", l));
  emit("done", { task: "ingest", code: r.code });
  return r;
});
ipcMain.handle("scaffold", async (_e, date, style) => {
  const r = await runVd(["scaffold", date, "--style", style || "documentary"], (l) => emit("log", l));
  return r;
});
ipcMain.handle("render", async (_e, date) => {
  emit("log", `\n▶ 渲染手帐 ${date} …`);
  const r = await runVd(["render", date], (l) => emit("log", l));
  emit("done", { task: "render", code: r.code });
  return r;
});

// 下载视频链接到 inbox（B站/抖音/YouTube 等）
ipcMain.handle("fetch", async (_e, url) => {
  emit("log", `\n▶ 下载链接 ${url} …`);
  const r = await runVd(["fetch", url], (l) => emit("log", l));
  emit("done", { task: "fetch", code: r.code });
  return r;
});

// 从参考视频(链接或本地)抽素材，供 Claude 提炼成风格
ipcMain.handle("styleFrom", async (_e, src, name) => {
  emit("log", `\n▶ 抽取参考素材 → 风格「${name}」 …`);
  const args = ["style-from", src];
  if (name) args.push("--name", name);
  const r = await runVd(args, (l) => emit("log", l));
  emit("done", { task: "styleFrom", code: r.code });
  return r;
});

// 列出某个风格参考的关键帧（供 app 展示，让 Claude 据此提炼）
ipcMain.handle("styleRef", (_e, name) => {
  const refdir = path.join(STATE, "_style_refs", name);
  const refp = path.join(refdir, "ref.json");
  if (!fs.existsSync(refp)) return null;
  const ref = JSON.parse(fs.readFileSync(refp, "utf8"));
  const framesDir = path.join(refdir, "frames");
  ref.frames = (ref.frames || []).map((f) => ({ t: f.t, url: "file://" + path.join(framesDir, f.file) }));
  return ref;
});
