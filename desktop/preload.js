// 安全桥：只暴露受限 API 给渲染层
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("vd", {
  paths: () => ipcRenderer.invoke("paths"),
  today: () => ipcRenderer.invoke("today"),
  pickVideos: () => ipcRenderer.invoke("pickVideos"),
  pickFile: () => ipcRenderer.invoke("pickFile"),
  addFiles: (paths) => ipcRenderer.invoke("addFiles", paths),
  inbox: () => ipcRenderer.invoke("inbox"),
  dates: () => ipcRenderer.invoke("dates"),
  clips: (date) => ipcRenderer.invoke("clips", date),
  styles: () => ipcRenderer.invoke("styles"),
  readDiary: (date) => ipcRenderer.invoke("readDiary", date),
  writeDiary: (date, text) => ipcRenderer.invoke("writeDiary", date, text),
  diaryUrl: (date) => ipcRenderer.invoke("diaryUrl", date),
  openExternal: (t) => ipcRenderer.invoke("openExternal", t),
  openDiary: (date) => ipcRenderer.invoke("openDiary", date),
  ingest: (date) => ipcRenderer.invoke("ingest", date),
  scaffold: (date, style) => ipcRenderer.invoke("scaffold", date, style),
  render: (date) => ipcRenderer.invoke("render", date),
  fetch: (url) => ipcRenderer.invoke("fetch", url),
  styleFrom: (src, name) => ipcRenderer.invoke("styleFrom", src, name),
  styleRef: (name) => ipcRenderer.invoke("styleRef", name),
  // 拖拽文件取真实路径（Electron 32+ 用 webUtils）
  pathForFile: (file) => { try { return webUtils.getPathForFile(file); } catch (e) { return file.path || ""; } },
  onLog: (cb) => ipcRenderer.on("log", (_e, line) => cb(line)),
  onDone: (cb) => ipcRenderer.on("done", (_e, info) => cb(info)),
});
