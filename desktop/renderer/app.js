// VisionDiary 桌面端 · 渲染层
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
let curDate = null;

function esc(s) {                       // 防 XSS：所有外部字符串进 innerHTML 前转义
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function toast(msg, ok) {               // 顶部横幅，把错误/结果摆到用户眼前
  let t = document.getElementById("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.textContent = msg;
  t.className = ok ? "ok" : "bad";
  t.style.display = "block";
  clearTimeout(t._h); t._h = setTimeout(() => { t.style.display = "none"; }, 6000);
}
function fmtMB(b) { return (b / 1048576).toFixed(1) + "MB"; }
function fmtSecs(s) { s = Math.round(s || 0); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; }
function log(line) {
  const el = $("#logOut"); el.textContent += line + "\n"; el.scrollTop = el.scrollHeight;
}

// ---------- 标签切换 ----------
$$(".navitem").forEach((b) => b.addEventListener("click", () => {
  $$(".navitem").forEach((x) => x.classList.remove("active"));
  $$(".tab").forEach((x) => x.classList.remove("active"));
  b.classList.add("active");
  $("#tab-" + b.dataset.tab).classList.add("active");
  if (b.dataset.tab === "edit") loadEdit();
  if (b.dataset.tab === "book") loadBook();
  if (b.dataset.tab === "style") loadStyles();
}));

// ---------- 日期下拉 ----------
async function refreshDates() {
  const dates = await window.vd.dates();
  const today = await window.vd.today();
  const sel = $("#dateSel");
  const set = new Set(dates.map((d) => d.date));
  if (!set.has(today)) dates.unshift({ date: today, nClips: 0, hasDiary: false, built: false });
  sel.innerHTML = dates.map((d) => `<option value="${d.date}">${d.date}${d.date === today ? "（今天）" : ""}</option>`).join("");
  if (!curDate || !sel.querySelector(`option[value="${curDate}"]`)) curDate = sel.value;
  sel.value = curDate;
  renderDayCards(dates);
}
$("#dateSel").addEventListener("change", (e) => { curDate = e.target.value; refreshAll(); });
$("#refreshBtn").addEventListener("click", () => refreshAll());

function renderDayCards(dates) {
  $("#dayCards").innerHTML = dates.map((d) => `
    <div class="daycard" data-date="${d.date}">
      <div class="d">${d.date}</div>
      <div class="meta">
        素材 ${d.nClips} 段<br/>
        <span class="badge ${d.hasDiary ? "ok" : "no"}">决策 ${d.hasDiary ? "✓" : "✗"}</span>
        <span class="badge ${d.built ? "ok" : "no"}">手帐 ${d.built ? "✓" : "✗"}</span>
      </div>
    </div>`).join("") || '<div class="empty">还没有任何素材</div>';
  $$("#dayCards .daycard").forEach((c) => c.addEventListener("click", () => {
    curDate = c.dataset.date; $("#dateSel").value = curDate;
    $$(".navitem").forEach((x) => x.classList.remove("active"));
    $$(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelector('.navitem[data-tab="edit"]').classList.add("active");
    $("#tab-edit").classList.add("active");
    refreshAll();
  }));
}

// ---------- 工作台 ----------
async function refreshInbox() {
  const items = await window.vd.inbox();
  $("#inboxCount").textContent = items.length;
  $("#inboxList").innerHTML = items.map((i) =>
    `<li><span>${i.name}</span><span class="sz">${fmtMB(i.size)}</span></li>`).join("")
    || '<li class="empty" style="justify-content:center">inbox 是空的，拖个视频进来吧</li>';
}
$("#pickBtn").addEventListener("click", async () => {
  const r = await window.vd.pickVideos();
  if (r.added) log(`已加入 ${r.added} 个视频到 inbox`);
  refreshInbox();
});
$("#ingestBtn").addEventListener("click", async () => {
  setBusy(true);
  const r = await window.vd.ingest(curDate);
  setBusy(false);
  refreshAll();
  if (r && r.code === 0) {
    toast("已归集素材，去「理解与剪辑」让 Claude 看关键帧写决策 →", true);
    document.querySelector('.navitem[data-tab="edit"]').click();   // 自动衔接下一步
  } else {
    toast("归集失败，详见运行日志", false);
  }
});
$("#fetchBtn").addEventListener("click", async () => {
  const url = $("#urlInput").value.trim();
  if (!url) return;
  setBusy(true);
  const r = await window.vd.fetch(url);
  setBusy(false);
  refreshInbox();
  if (r && r.code === 0) { toast("已下载到 inbox ✓", true); $("#urlInput").value = ""; }
  else { toast("下载失败（链接无效/站点不支持/未装 yt-dlp），详见日志", false); }
});

// 拖拽
const dz = $("#drop");
["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("hot"); }));
["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("hot"); }));
dz.addEventListener("drop", async (e) => {
  const paths = [...e.dataTransfer.files].map((f) => window.vd.pathForFile(f)).filter(Boolean);
  const r = await window.vd.addFiles(paths);
  log(`拖入 ${r.added} 个视频`); refreshInbox();
});

// ---------- 理解与剪辑 ----------
async function loadEdit() {
  $("#editDate").textContent = curDate;
  const clips = await window.vd.clips(curDate);
  if (!clips.length) {
    $("#clipsView").innerHTML = '<div class="empty">这一天还没归集素材。先去工作台「归集素材」。</div>';
  } else {
    $("#clipsView").innerHTML = clips.map((c, i) => `
      <div class="clipblock">
        <div class="ch"><b>${esc(c.source_name)}</b><span class="cid">${fmtSecs(c.duration)} · ${esc(c.width)}x${esc(c.height)}</span></div>
        <div class="frames">${c.frames.map((f) =>
          `<div class="fr"><img src="${encodeURI(f.url)}"><span class="ft">${fmtSecs(f.t)}</span></div>`).join("")}</div>
        ${c.transcript ? `<button class="ghost mini trtoggle" data-i="${i}">逐字稿</button><div class="tr" id="tr${i}">${esc(c.transcript)}</div>` : '<div class="hint" style="margin-top:6px">（无音轨/字幕）</div>'}
      </div>`).join("");
    $$(".trtoggle").forEach((b) => b.addEventListener("click", () => $("#tr" + b.dataset.i).classList.toggle("show")));
  }
  $("#diaryJson").value = await window.vd.readDiary(curDate);
  const styles = await window.vd.styles();
  $("#scaffoldStyle").innerHTML = styles.map((s) => `<option value="${s.slug}">${s.display || s.slug}</option>`).join("");
}
$("#scaffoldBtn").addEventListener("click", async () => {
  await window.vd.scaffold(curDate, $("#scaffoldStyle").value);
  $("#diaryJson").value = await window.vd.readDiary(curDate);
  log("已生成 diary.json 模板");
});
$("#saveDiaryBtn").addEventListener("click", async () => {
  const r = await window.vd.writeDiary(curDate, $("#diaryJson").value);
  $("#jsonErr").textContent = r.ok ? "" : "JSON 格式错误：" + r.error;
  if (r.ok) log("diary.json 已保存");
});
$("#copyPromptBtn").addEventListener("click", () => {
  const p = `处理 VisionDiary ${curDate} 的视频：读 state/${curDate}/clips/*/frames 的关键帧和 audio.txt 逐字稿，理解后写出 state/${curDate}/diary.json（标题、日记正文、每个片段保留哪几段 segments{start,end,caption}、用哪个风格、选封面和照片），然后渲染。`;
  navigator.clipboard.writeText(p);
  log("已复制指令，去 Claude Code 对话里粘贴即可。");
});
$("#renderBtn").addEventListener("click", async () => {
  const w = await window.vd.writeDiary(curDate, $("#diaryJson").value);
  if (!w.ok) { $("#jsonErr").textContent = w.error; toast(w.error, false); return; }
  $("#jsonErr").textContent = "";
  setBusy(true);
  const r = await window.vd.render(curDate);
  setBusy(false);
  refreshDates();
  if (r && r.code === 0) {
    toast("手帐已生成 ✓", true);
    document.querySelector('.navitem[data-tab="book"]').click();   // 成功才跳转
  } else {
    toast("渲染未成功：" + (r && r.out ? r.out.split("\n").filter(Boolean).slice(-1)[0] : "见运行日志"), false);
    $("#console").classList.remove("collapsed");                    // 失败留在原页并展开日志
  }
});

// ---------- 手帐 ----------
async function loadBook() {
  $("#bookDate").textContent = curDate;
  const url = await window.vd.diaryUrl(curDate);
  const wv = $("#bookView"), empty = $("#bookEmpty");
  if (url) { wv.src = url; wv.style.display = "block"; empty.style.display = "none"; }
  else { wv.style.display = "none"; empty.style.display = "block"; }
}
$("#openExtBtn").addEventListener("click", () => window.vd.openDiary(curDate));

// ---------- 风格 ----------
async function loadStyles() {
  const styles = await window.vd.styles();
  $("#styleCards").innerHTML = styles.map((s) => `
    <div class="stylecard">
      <div class="name">${esc(s.display || s.slug)}</div>
      <div class="slug">${esc(s.slug)}</div>
      <div class="desc">${esc(s.description || "")}</div>
      <span class="asp">画幅 ${esc(s.aspect || "original")}</span>
    </div>`).join("") || '<div class="empty">还没有风格</div>';
}
async function extractRef(src) {
  const name = $("#refName").value.trim() || "ref-" + Date.now().toString(36);
  $("#refName").value = name;
  setBusy(true);
  await window.vd.styleFrom(src, name);
  setBusy(false);
  const ref = await window.vd.styleRef(name);
  if (!ref) { $("#refResult").innerHTML = '<div class="err">抽取失败，看运行日志</div>'; return; }
  const prompt = `分析 VisionDiary 参考视频 state/_style_refs/${name}/frames 的关键帧（和 ref.json/逐字稿），总结它的节奏、调色、字幕、画幅，写出 styles/${name}.json 作为新剪辑风格。`;
  $("#refResult").innerHTML = `
    <div class="okline">✅ 已抽取 ${ref.frames.length} 帧到 <code>_style_refs/${esc(name)}</code></div>
    <div class="frames refframes">${ref.frames.map((f) => `<div class="fr"><img src="${encodeURI(f.url)}"><span class="ft">${fmtSecs(f.t)}</span></div>`).join("")}</div>
    <button class="ghost" id="refCopyBtn">📋 复制给 Claude：分析并生成 ${esc(name)} 风格</button>`;
  $("#refCopyBtn").onclick = () => { navigator.clipboard.writeText(prompt); log("已复制提炼指令，去对话里粘贴。"); };
}
$("#refUrlBtn").addEventListener("click", () => {
  const u = $("#refUrl").value.trim(); if (u) extractRef(u);
});
$("#refPickBtn").addEventListener("click", async () => {
  const p = await window.vd.pickFile(); if (p) extractRef(p);
});

// ---------- 杂项 ----------
function setBusy(b) {
  $("#ingestBtn").disabled = b; $("#renderBtn").disabled = b;
  if (b) { $("#console").classList.remove("collapsed"); $("#toggleLog").textContent = "收起"; }
}
$("#toggleLog").addEventListener("click", () => {
  $("#console").classList.toggle("collapsed");
  $("#toggleLog").textContent = $("#console").classList.contains("collapsed") ? "展开" : "收起";
});
window.vd.onLog((l) => log(l));
window.vd.onDone((info) => log(`✔ ${info.task} 完成 (code ${info.code})`));

function refreshAll() {
  refreshInbox();
  const active = document.querySelector(".navitem.active").dataset.tab;
  if (active === "edit") loadEdit();
  if (active === "book") loadBook();
  if (active === "style") loadStyles();
}

(async function init() {
  curDate = await window.vd.today();
  await refreshDates();
  await refreshInbox();
  log("VisionDiary 就绪。");
})();
