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

// 安全收口：webview 只许加载 diary/ 下的 file://，且强制隔离、禁脚本导航/新窗口
app.on("web-contents-created", (_e, contents) => {
  contents.on("will-attach-webview", (e, webPreferences, params) => {
    delete webPreferences.preload;
    webPreferences.nodeIntegration = false;
    webPreferences.contextIsolation = true;
    const ok = (params.src || "").startsWith("file://" + DIARY) ||
               (params.src || "").startsWith("file://" + path.join(DIARY, ""));
    if (!ok && params.src && params.src !== "about:blank") e.preventDefault();
  });
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  contents.on("will-navigate", (e, url) => {
    if (!url.startsWith("file://")) e.preventDefault();
  });
});

// ---------- 工具 ----------
const isDate = (d) => typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d);
const SAFE_NAME = /^[A-Za-z0-9_一-鿿-]{1,64}$/;
function insideRoot(p) {                       // 防 ../ 路径穿越
  const r = path.resolve(p);
  return r === ROOT || r.startsWith(ROOT + path.sep);
}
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
  if (!isDate(date)) return [];
  const clipsDir = path.join(STATE, date, "clips");
  if (!fs.existsSync(clipsDir)) return [];
  return fs.readdirSync(clipsDir).map((cid) => {
    const mp = path.join(clipsDir, cid, "manifest.json");
    if (!fs.existsSync(mp)) return null;
    let m;
    try { m = JSON.parse(fs.readFileSync(mp, "utf8")); }
    catch (e) { return null; }                    // 单个坏 manifest 跳过，不白屏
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
  if (!isDate(date)) return "";
  const p = path.join(STATE, date, "diary.json");
  return fs.existsSync(p) ? fs.readFileSync(p, "utf8") : "";
});
ipcMain.handle("writeDiary", (_e, date, text) => {
  if (!isDate(date)) return { ok: false, error: "日期非法" };
  try {
    JSON.parse(text);                          // 校验
  } catch (e) {
    const m = /position (\d+)/.exec(e.message || "");
    let where = "";
    if (m) {                                    // 把字符偏移换算成行号，给可读提示
      const line = text.slice(0, +m[1]).split("\n").length;
      where = `第 ${line} 行附近`;
    }
    return { ok: false, error: `JSON 格式有误${where ? "（" + where + "）" : ""}：${e.message}` };
  }
  fs.mkdirSync(path.join(STATE, date), { recursive: true });
  fs.writeFileSync(path.join(STATE, date, "diary.json"), text, "utf8");
  return { ok: true };
});

ipcMain.handle("diaryUrl", (_e, date) => {
  if (!isDate(date)) return "";
  const p = path.join(DIARY, date, "index.html");
  return fs.existsSync(p) ? "file://" + p : "";
});
ipcMain.handle("openExternal", (_e, target) => {
  // 只放行 http(s)，拒绝 file:// 等本地协议
  if (typeof target === "string" && /^https?:\/\//.test(target)) shell.openExternal(target);
});
// 在系统默认浏览器里打开本地手帐（仅限 diary/ 下，校验后用 openPath）
ipcMain.handle("openDiary", (_e, date) => {
  if (!isDate(date)) return;
  const p = path.join(DIARY, date, "index.html");
  if (fs.existsSync(p) && insideRoot(p)) shell.openPath(p);
});

// 长任务：ingest / scaffold / render —— 用事件回传日志
ipcMain.handle("ingest", async (_e, date) => {
  if (!isDate(date)) return { code: 2, out: "日期非法" };
  emit("log", `\n▶ 归集素材 ${date} …`);
  const r = await runVd(["ingest", "--date", date], (l) => emit("log", l));
  emit("done", { task: "ingest", code: r.code });
  return r;
});
ipcMain.handle("scaffold", async (_e, date, style) => {
  if (!isDate(date)) return { code: 2, out: "日期非法" };
  const st = SAFE_NAME.test(style || "") ? style : "documentary";
  const r = await runVd(["scaffold", date, "--style", st], (l) => emit("log", l));
  return r;
});
ipcMain.handle("render", async (_e, date) => {
  if (!isDate(date)) return { code: 2, out: "日期非法" };
  emit("log", `\n▶ 渲染手帐 ${date} …`);
  const r = await runVd(["render", date], (l) => emit("log", l));
  emit("done", { task: "render", code: r.code });
  return r;
});

// 下载视频链接到 inbox（B站/抖音/YouTube 等）
ipcMain.handle("fetch", async (_e, url) => {
  if (typeof url !== "string" || !/^https?:\/\//.test(url)) return { code: 2, out: "请输入 http(s) 链接" };
  emit("log", `\n▶ 下载链接 ${url} …`);
  const r = await runVd(["fetch", url], (l) => emit("log", l));
  emit("done", { task: "fetch", code: r.code });
  return r;
});

// 从参考视频(链接或本地)抽素材，供 Claude 提炼成风格
ipcMain.handle("styleFrom", async (_e, src, name) => {
  if (name && !SAFE_NAME.test(name)) return { code: 2, out: "风格名只能是字母数字汉字-_" };
  if (typeof src !== "string" || !src) return { code: 2, out: "缺少参考视频" };
  emit("log", `\n▶ 抽取参考素材 → 风格「${name}」 …`);
  const args = ["style-from", src];
  if (name) args.push("--name", name);
  const r = await runVd(args, (l) => emit("log", l));
  emit("done", { task: "styleFrom", code: r.code });
  return r;
});

// 列出某个风格参考的关键帧（供 app 展示，让 Claude 据此提炼）
ipcMain.handle("styleRef", (_e, name) => {
  if (!SAFE_NAME.test(name || "")) return null;
  const refdir = path.join(STATE, "_style_refs", name);
  const refp = path.join(refdir, "ref.json");
  if (!fs.existsSync(refp) || !insideRoot(refdir)) return null;
  let ref;
  try { ref = JSON.parse(fs.readFileSync(refp, "utf8")); } catch (e) { return null; }
  const framesDir = path.join(refdir, "frames");
  ref.frames = (ref.frames || []).map((f) => ({ t: f.t, url: "file://" + path.join(framesDir, f.file) }));
  return ref;
});
