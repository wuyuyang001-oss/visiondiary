# VisionDiary 🎬📔

把每天的视频，沉淀成一本**可翻页的影像手帐**。

模型（Claude）会「看」你的视频 —— 读关键帧 + 中文逐字稿，理解这一天，
按你选的**剪辑风格**剪成短片，再配上手写体的文字、照片，
拼成一本能翻页的电子手帐（一个 `index.html` + 同目录 `assets/`，离线可看；
分享时连同 `assets/` 文件夹一起发，或打包整个日期目录）。

> ⚠️ **平台**：目前在 **macOS（Apple Silicon）** 上验证。中文逐字稿用 `podcast-transcribe`
> （底层 mlx-whisper，仅 Apple Silicon）；其它平台可跳过转写——**无字幕也能正常出片**，
> 仅靠关键帧理解。剪辑/翻页书本身跨平台。

> 🧠 **"理解视频"这一环由 Claude 完成**（读关键帧+逐字稿写 `diary.json`），
> 目前通过 Claude Code 对话或手填模板触发，本仓库不内置可独立运行的视觉模型。

---

## 怎么用（三步）

```
visiondiary/
  inbox/        ← 把当天的视频丢进来
  diary/        ← 生成的翻页手帐在这里（双击 index.html 打开）
  styles/       ← 剪辑风格（可生长）
```

### 1. 放视频 + 归集素材（不需要模型）
```bash
# 把视频拖进 inbox/，然后：
bin/vd ingest                      # 处理 inbox/，归到今天
bin/vd ingest 某文件夹 --date 2026-06-08
```
这一步抽元数据、关键帧、并把音轨转成**中文逐字稿**（mlx-whisper，国内 CDN）。

### 2. 让模型理解并决定怎么剪
直接对 Claude 说一句：
> 「处理今天 VisionDiary 的视频，用治愈慢剪风格，生成手帐」

Claude 会读关键帧+逐字稿，写出 `state/<日期>/diary.json`
（标题、日记正文、每个片段保留哪几段、字幕、用哪个风格、选哪些照片）。
也可以先生成模板自己填：`bin/vd scaffold <日期>`。

### 3. 渲染成翻页手帐
```bash
bin/vd render 2026-06-08
# → diary/2026-06-08/index.html  双击打开就是一本能翻页的书
```

查看进度：`bin/vd status`

---

## 剪辑风格（可生长）

内置 4 种垫底风格：

| slug | 风格 | 画幅 | 特点 |
|------|------|------|------|
| `documentary` | 纪实流水账 | 原始 | 最少加工、保留原声 |
| `slow-vlog`   | 治愈慢剪 vlog | 原始 | 暖调、长镜头、交叉淡化 |
| `cinematic`   | 电影感叙事 | 2.39:1 | 宽画幅黑边、冷暖对比、留白 |
| `fast-beat`   | 快节奏卡点 | 9:16 | 短切、高饱和、提速 |

`bin/vd styles` 查看全部。

### 从你的参考视频提炼新风格
你给一个「想模仿的」视频，Claude 帮你提炼成一个风格文件：
```bash
bin/vd style-from ~/Downloads/某个我喜欢的剪辑.mp4 --name my-style
```
然后对 Claude 说「分析这个参考视频，沉淀成 my-style 风格」，
它会读参考素材，分析节奏/调色/字幕/画幅，写出 `styles/my-style.json`。
之后在 diary.json 里把某个片段的 `style` 设成 `my-style` 即可。

风格文件可手改，字段见 `styles/*.json`：画幅 `aspect`、调色 `color`、
节奏 `pacing`（交叉淡化/段落淡入）、`speed` 倍速、`captions` 字幕样式、
`bgm` 背景音乐（放在 `assets/music/` 下，填文件名）。

---

## 从安卓手机自动抓取（千问 G1 眼镜）

眼镜→手机这一跳只能在「千问穿戴」App 里手动导入（官方暂无自动同步）。
导入到手机后，用 adb 把视频自动拉进 inbox/：

```bash
# 前置：手机【开发者选项→USB调试】打开，数据线连 Mac，手机上点「允许」
bin/vd-android detect          # 确认连上
bin/vd-android packages        # 找千问穿戴 App 包名（辅助定位）
bin/vd-android find            # 扫描手机相册目录，定位眼镜视频在哪个文件夹
bin/vd-android pull --dir /sdcard/DCIM/xxx   # 把新视频拉进 inbox（自动去重）
bin/vd-android watch           # 插着线时每分钟自动拉+ingest
```
adb 在 `tools/platform-tools/`（已随项目下载，免安装）。

## 从 iPhone 抓取（千问 G1 眼镜）—— 默认走 USB 导入即删

眼镜无数据口，必须先经「千问穿戴」App 导入 iPhone 相册。
**当前默认（iCloud 不扩容、最省空间）**：让手机只做中转。
1. iPhone 插 Mac → 「图像捕捉 Image Capture」→ 导入到 `inbox/` → **勾「导入后删除」**；
2. `bin/vd watch` 监听 inbox，视频拷完**自动 ingest**；
3. 对我说「生成今天的手帐」。

完整步骤见 [iPhone导入指南.md](iPhone导入指南.md)。

备选（要全自动、愿用 iCloud）：开「iCloud 照片 + 优化 iPhone 存储」后用
`bin/vd-iphone 1` 自动从 Mac「照片」导出。（osxphotos 因本机 Python 3.9 不可用，故用 AppleScript 实现。）

## 每天自动（两种都给你，自己选）

- **手动**（默认）：随时对 Claude 说「处理今天的 VisionDiary」。
- **半自动**：把 `bin/vd-daily` 挂 cron，每天自动归集素材（不花模型），
  再由你/定时任务触发理解+剪辑。
  ```
  30 23 * * *  /Users/wuyuyang/Desktop/visiondiary/bin/vd-daily >> .../state/cron.log 2>&1
  ```
- **全自动**：用 Claude Code 的 `/schedule` 建一个每天的远程任务，
  内容就是「处理今天的 VisionDiary 视频并生成手帐」。

---

## 桌面端（可选，可视化控制台）

```bash
cd desktop
npm install        # 装 Electron（国内可：npm i --registry=https://registry.npmmirror.com）
npm start          # 启动 VisionDiary 桌面应用
```
四个标签：**工作台**（拖视频 / 粘链接下载 / 归集）、**理解与剪辑**（看关键帧+逐字稿、编辑 `diary.json`、渲染）、**手帐**（内嵌翻页书）、**风格**（从参考视频提炼新风格）。
依赖系统 `python3` 在 PATH（桌面端通过它调用 `bin/vd.py` 同一套引擎）。

界面改动想在沙箱里验证、不启动真应用：`bash desktop/qa/build.sh` 后用浏览器打开 `/tmp/vd_qa`。

---

## 依赖与获取

| 依赖 | 用途 | 获取 |
|------|------|------|
| `ffmpeg`（带 libass/freetype） | 剪辑、烧字幕、抽帧 | 放进 PATH 或 `~/.local/bin`（如 imageio 静态构建）。**注意本项目所用构建无 `ffprobe`**，元数据由解析 `ffmpeg -i` 得到 |
| Python 3 | 引擎，仅标准库 | 系统自带 |
| `podcast-transcribe`（mlx-whisper，**仅 Apple Silicon**） | 中文逐字稿，走 ModelScope 国内 CDN | 独立命令行工具；缺失则跳过转写，仅靠关键帧 |
| `yt-dlp` | `vd fetch <url>` / 从链接提炼风格 | `pip3 install --user yt-dlp` |
| Electron | 桌面端 | `cd desktop && npm install` |
| `adb`（仅安卓抓取） | 从安卓手机拉视频 | `tools/` 未入库，按需下官方 platform-tools |

字幕中文字体用 `Hiragino Sans GB`（可在 `bin/vd.py` 顶部 `CJK_FONT` 改）。

## 子命令一览
`ingest`（归集）· `scaffold`（生成 diary.json 模板）· `render`（剪辑+生成手帐）·
`status`（进度）· `styles`（列风格）· `style-from <视频/链接>`（提炼风格）·
`watch`（监听 inbox 自动归集）· `fetch <url>`（下载链接到 inbox）

## License
[MIT](LICENSE)
