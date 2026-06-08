# VisionDiary — 给 Claude 的操作手册

当用户说「处理今天/某天的 VisionDiary 视频，生成手帐」时，按下面流程做。
**你（模型）就是这条流水线里负责"理解视频"和"决定怎么剪"的那一环。**

## 流程
1. **归集**（如果还没做）：
   `bin/vd ingest --date <YYYY-MM-DD>`
   它会在 `state/<date>/clips/<clip_id>/` 下生成 `manifest.json`、
   `frames/*.jpg`（均匀采样的关键帧，带时间戳）、`audio.txt`（中文逐字稿，可能没有）。

2. **理解**：用 Read 工具逐一查看每个 clip 的 `frames/*.jpg`，
   再读 `audio.txt`（若有）。结合帧的时间戳 + 字幕时间戳，搞清楚这段视频在拍什么、
   哪几段最值得留、情绪基调是什么。

3. **写决策** `state/<date>/diary.json`（可先 `bin/vd scaffold <date>` 出模板再改）：
   - `title` / `subtitle` / `mood` / `weather`：这一天的概括。
   - `diary_text`：**手帐正文**，用第一人称、有温度地写，分段用 `\n`。
   - `highlights`：3 条左右的高光小记。
   - 每个 `clips[]`：
     - `style`：从 `styles/` 里选（documentary/slow-vlog/cinematic/fast-beat 或用户自定义）。
       按内容选：日常→slow-vlog；有故事线→cinematic；热闹/运动→fast-beat。
     - `segments[]`：`{start, end, caption}`，**只保留精彩片段**，
       start/end 是源视频里的秒数；caption 是会**烧进画面**的中文字幕（简短）。
     - `cover_frame`：选一张 `frames/` 里最好看的当封面/海报。
   - `photos[]`：挑几张关键帧当手帐贴纸，写成 `"<clip_id>/<frame.jpg>"`。

4. **渲染**：`bin/vd render <date>` → 生成 `diary/<date>/index.html`（翻页手帐书）。
   渲染失败会在日志里报，按需调 diary.json 的 segments 时间。

## 提炼新风格
用户给参考视频 + `bin/vd style-from <video> --name <slug>` 后，
读 `state/_style_refs/<slug>/frames/*` 和 `ref.json`，分析它的：
画幅比例、调色（明暗/饱和/冷暖）、剪辑节奏（切得快还是慢、有无交叉淡化）、
字幕风格、是否提速。据此写出 `styles/<slug>.json`（字段参照已有风格文件）。

## 注意
- 预览翻页书时，Claude 预览服务器**读不了 Desktop**（macOS 沙盒），
  需先把 `diary/<date>/` 拷到 `/tmp/` 再起 http.server 截图。
- ffmpeg 是 imageio 静态构建，**没有 ffprobe**；元数据由 `bin/vd.py` 解析 `ffmpeg -i`。
- 字幕中文字体 = `Hiragino Sans GB`（vd.py 顶部 `CJK_FONT`）。
