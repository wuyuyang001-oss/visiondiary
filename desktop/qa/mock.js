// 沙箱 QA：mock 掉 Electron 的 window.vd，让渲染层能在浏览器里跑起来验证布局
const FR = (n) => "frames/" + n;
const clips = [
  { clip_id: "morning-walk-cbb5c5", source_name: "morning_walk.mp4", duration: 12, width: 1280, height: 720,
    transcript: "[00:01] 这是一段示例逐字稿\n[00:05] 用于沙箱里验证排版", frames: [
      { t: 1, url: FR("f001.jpg") }, { t: 3, url: FR("f002.jpg") }, { t: 5, url: FR("f003.jpg") },
      { t: 7, url: FR("f004.jpg") }, { t: 9, url: FR("f001.jpg") }, { t: 11, url: FR("f002.jpg") } ] },
  { clip_id: "cafe-afternoon-94d3d6", source_name: "cafe_afternoon.mp4", duration: 10, width: 1280, height: 720,
    transcript: "", frames: [
      { t: 1, url: FR("c_f001.jpg") }, { t: 4, url: FR("f003.jpg") }, { t: 7, url: FR("f004.jpg") }, { t: 9, url: FR("f002.jpg") } ] },
];
const styles = [
  { slug: "documentary", display: "纪实流水账", aspect: "original", description: "最少加工、保留原声。" },
  { slug: "slow-vlog", display: "治愈慢剪 vlog", aspect: "original", description: "暖调、长镜头、交叉淡化。" },
  { slug: "cinematic", display: "电影感叙事", aspect: "2.39:1", description: "宽画幅黑边、冷暖对比、留白。" },
  { slug: "fast-beat", display: "快节奏卡点", aspect: "9:16", description: "短切、高饱和、提速。" },
];
const diaryJson = JSON.stringify({ date: "2026-06-08", title: "色彩漫游的一天", clips: [], photos: [] }, null, 2);
window.vd = {
  today: async () => "2026-06-08",
  paths: async () => ({}),
  dates: async () => [{ date: "2026-06-08", nClips: 2, hasDiary: true, built: true }],
  inbox: async () => [{ name: "morning_walk.mp4", size: 4726310 }, { name: "cafe_afternoon.mp4", size: 18688 }],
  clips: async () => clips,
  styles: async () => styles,
  readDiary: async () => diaryJson,
  writeDiary: async () => ({ ok: true }),
  diaryUrl: async () => "",
  scaffold: async () => ({ code: 0 }),
  ingest: async () => ({ code: 0 }),
  render: async () => ({ code: 0 }),
  fetch: async () => ({ code: 0 }),
  styleFrom: async () => ({ code: 0 }),
  styleRef: async () => ({ frames: [{ t: 1, url: FR("f001.jpg") }, { t: 2, url: FR("f002.jpg") }] }),
  pickVideos: async () => ({ added: 0 }),
  pickFile: async () => "",
  addFiles: async () => ({ added: 0 }),
  pathForFile: () => "",
  openExternal: () => {},
  openDiary: () => {},
  onLog: () => {},
  onDone: () => {},
};
