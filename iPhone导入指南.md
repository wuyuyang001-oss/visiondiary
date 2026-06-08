# iPhone 眼镜视频 → VisionDiary（USB 导入即删，最省空间）

你的选择：**iCloud 不扩容、不想占手机存储**。
所以让 iPhone 只当"中转站"——视频拷到 Mac 后立刻从手机删除。
手机和 iCloud 都不留东西，全程不依赖云。

---

## 一次性准备（只做一次）
无需准备账号/插件。`ffmpeg`、`adb`、监听脚本都已就绪。

## 每次出片，4 步

### ① 眼镜 → iPhone（手动，App 限制绕不开）
打开「千问穿戴」App，把当天想要的片段**导入到 iPhone 相册**。

### ② iPhone → Mac（USB 拷贝并删手机，约 30 秒点击）
1. 数据线把 iPhone 连到这台 Mac，手机上点【信任】。
2. 打开 macOS 自带的 **「图像捕捉 / Image Capture」**（聚光灯搜 "图像捕捉"）。
3. 左侧选中你的 iPhone。
4. 左下角【导入到】选：
   `Desktop/visiondiary/inbox`
5. ✅ 勾选左下角的 **「导入后删除项目」(Delete after import)**。
6. 选中那几个眼镜视频 →【导入】。
   → 视频拷进 inbox 的同时**从 iPhone 删掉**，手机空间立即释放。

> 临时偷懒版：也可以直接把视频 **AirDrop** 到 Mac，再拖进 `inbox/`（但不会自动删手机）。

### ③ 自动 ingest（开着就行，零操作）
开一个终端，跑一次监听，它会盯着 inbox，**视频一拷完就自动处理**：
```bash
cd ~/Desktop/visiondiary
bin/vd watch
```
（想关就 Ctrl+C。也可以不开监听，导入后手动 `bin/vd ingest`。）

### ④ 让我生成手帐
对我说一句：
> 「处理今天的 VisionDiary，用治愈慢剪风格，生成手帐」

我会看关键帧+逐字稿、剪片、写日记，产出 `diary/<今天>/index.html`——
双击就是一本能翻页的影像手帐。

---

## 出片后，彻底清空（可选）
手帐生成后，inbox 里的原始视频已无用，可删：
```bash
rm ~/Desktop/visiondiary/inbox/*.mp4   # 原片，剪好的成片在 diary/ 里
```
这样 iPhone、iCloud、Mac inbox 全部不囤原始大文件，只留下成品手帐。

---

## 备选：要"全自动"再考虑（会占 iCloud）
若哪天你愿意用 iCloud：开【设置→照片→iCloud 照片 +「优化 iPhone 存储」】，
手机只留缩略图，然后 `bin/vd-iphone 1` 每天自动从 Mac「照片」导出当天视频。
现在按你的选择，默认走上面的 USB 路线。
