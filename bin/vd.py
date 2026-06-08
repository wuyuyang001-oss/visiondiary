#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VisionDiary —— 把视频沉淀成「可翻页手帐日记」的引擎

整条流水线分三步，中间一步交给「会看图的模型(Claude)」完成：

  1) vd ingest <视频/文件夹>     抽元数据 + 关键帧 + 中文字幕(逐字稿) -> state/<date>/clips/<id>/
  2) [模型理解]  人/Claude 读关键帧+逐字稿，写出 state/<date>/diary.json (剪辑决策+手帐文字)
  3) vd render <date>            按 diary.json 用 ffmpeg 剪片 + 烧字幕 + 生成翻页书 diary/<date>/index.html

辅助：
  vd status [date]               看每天的进度
  vd style-from <视频/链接> --name <slug>   抽取参考素材，供模型提炼成新的剪辑风格
  vd styles                      列出已有剪辑风格
  vd scaffold <date>             生成一个 diary.json 模板(含已 ingest 的 clip 占位)
  vd watch                       监听 inbox/，新视频拷完即自动 ingest
  vd fetch <url>                 下载视频链接(B站/抖音/YouTube)到 inbox

只依赖标准库 + 系统里的 ffmpeg / podcast-transcribe(可选) / yt-dlp(链接功能)。
"""
import argparse, json, os, re, shutil, subprocess, sys, datetime, hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "state"
DIARY = ROOT / "diary"
LIB = ROOT / "library"
STYLES = ROOT / "styles"
INBOX = ROOT / "inbox"
ASSETS = ROOT / "assets"

FFMPEG = shutil.which("ffmpeg") or str(Path.home() / ".local/bin/ffmpeg")
TRANSCRIBE = shutil.which("podcast-transcribe") or str(Path.home() / ".local/bin/podcast-transcribe")
CJK_FONT = "Hiragino Sans GB"  # 用于 libass 字幕的中文字体名

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".hevc", ".mts"}


# ----------------------------------------------------------------------------- utils
def log(*a):
    print("[vd]", *a, flush=True)


def run(cmd, quiet=True, timeout=None):
    """跑命令，返回 (code, stdout+stderr)。超时返回 (124, '...timeout...')。"""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="ignore", timeout=timeout)
    except subprocess.TimeoutExpired as e:
        log("命令超时:", " ".join(str(c) for c in cmd[:4]), "…")
        return 124, (e.output or "") + "\n[timeout]"
    except (OSError, FileNotFoundError) as e:
        return 127, f"[无法执行] {e}"
    if not quiet and p.returncode != 0:
        log("命令失败:", " ".join(str(c) for c in cmd))
        print(p.stdout)
    return p.returncode, p.stdout


def safe_load_json(path: Path):
    """读 JSON，损坏/不存在时返回 (None, 可读错误)，绝不抛异常。"""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"文件不存在：{path}"
    except json.JSONDecodeError as e:
        return None, f"{Path(path).name} 第 {e.lineno} 行附近格式错误：{e.msg}"
    except OSError as e:
        return None, f"读取失败 {path}：{e}"


# ffmpeg 三条编码路径统一参数，避免成片画质/音量漂移
def encode_args(fps=30):
    return ["-r", str(fps), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]


def atempo_chain(speed):
    """atempo 单次只支持 [0.5,2.0]，任意倍率拆成链式。"""
    speed = max(0.25, min(100.0, float(speed)))
    parts = []
    while speed > 2.0:
        parts.append("atempo=2.0"); speed /= 2.0
    while speed < 0.5:
        parts.append("atempo=0.5"); speed /= 0.5
    parts.append(f"atempo={speed:.4f}")
    return ",".join(parts)


def today_str():
    return datetime.date.today().isoformat()


def is_url(s):
    return isinstance(s, str) and s.strip().lower().startswith(("http://", "https://"))


def download_url(url, outdir: Path):
    """用 yt-dlp 下载链接视频(支持 B站/抖音/YouTube 等)。返回下载到的文件路径。"""
    import importlib.util
    if importlib.util.find_spec("yt_dlp") is None:
        log("未安装 yt-dlp。请先安装： pip3 install --user yt-dlp")
        return None
    outdir.mkdir(parents=True, exist_ok=True)
    tmpl = str(outdir / "%(title).60s-%(id)s.%(ext)s")
    log("下载链接视频中：", url)
    code, out = run([sys.executable, "-m", "yt_dlp",
                     "-f", "bv*[ext=mp4]+ba/b[ext=mp4]/b",
                     "--merge-output-format", "mp4",
                     "--no-playlist", "-o", tmpl, url], quiet=False)
    if code != 0:
        log("下载失败：", out[-400:])
        return None
    # 找最新生成的视频文件
    vids = [p for p in outdir.iterdir() if p.suffix.lower() in VIDEO_EXT]
    if not vids:
        log("下载完成但没找到视频文件"); return None
    newest = max(vids, key=lambda p: p.stat().st_mtime)
    log("已下载：", newest.name)
    return newest


def cmd_fetch(args):
    if not is_url(args.url):
        log("请传入 http(s) 链接"); sys.exit(2)
    p = download_url(args.url, INBOX)
    if not p:
        log("下载失败（链接无效 / 站点不支持 / 未装 yt-dlp）"); sys.exit(1)
    log("已存入 inbox：", p.name)
    print(str(p.resolve()))


def clip_id_for(path: Path):
    h = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:6]
    stem = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", path.stem)[:24].strip("-") or "clip"
    return f"{stem}-{h}"


def fmt_secs(s):
    m, s = divmod(int(round(s)), 60)
    return f"{m:02d}:{s:02d}"


# ----------------------------------------------------------------------------- probe
def probe(video: Path):
    """没有 ffprobe，就解析 `ffmpeg -i` 的 stderr。"""
    _, out = run([FFMPEG, "-hide_banner", "-i", str(video)], timeout=60)
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0, "has_audio": False, "ok": False}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", out)
    if m:
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
        info["ok"] = True
    m = re.search(r"Stream.*Video.*?(\d{2,5})x(\d{2,5})", out)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+(?:\.\d+)?)\s*fps", out)
    if m:
        info["fps"] = float(m.group(1))
    info["has_audio"] = bool(re.search(r"Stream.*Audio", out))
    return info


# ----------------------------------------------------------------------------- ingest
def _scene_times(video: Path, dur: float, maxn=8):
    """场景切换时间点（运动/转场处），让模型也能看到高光帧。"""
    code, out = run([FFMPEG, "-hide_banner", "-i", str(video),
                     "-vf", "select='gt(scene,0.4)',showinfo", "-an",
                     "-f", "null", "-"], timeout=120)
    ts = []
    for m in re.finditer(r"pts_time:(\d+\.?\d*)", out):
        t = float(m.group(1))
        if 0 < t < dur and all(abs(t - x) > 1.0 for x in ts):
            ts.append(t)
    return ts[:maxn]


def extract_frames(video: Path, outdir: Path, info: dict):
    """均匀采样 + 场景检测，时间戳已知，方便模型对齐字幕。"""
    outdir.mkdir(parents=True, exist_ok=True)
    dur = max(info["duration"], 0.1)
    n = int(min(20, max(6, dur / 8)))  # 约每 8s 一帧
    times = [dur * (i + 0.5) / n for i in range(n)]
    if info.get("ok") and dur > 4:
        for t in _scene_times(video, dur):           # 合并场景帧并去重
            if all(abs(t - x) > 1.0 for x in times):
                times.append(t)
    times = sorted(times)[:28]
    frames = []
    for i, t in enumerate(times):
        out = outdir / f"f{i:03d}.jpg"
        run([FFMPEG, "-hide_banner", "-y", "-ss", f"{t:.2f}",
             "-i", str(video), "-frames:v", "1",
             "-vf", "scale=640:-2", "-q:v", "3", str(out)], timeout=60)
        if out.exists():
            frames.append({"file": out.name, "t": round(t, 2)})
    return frames


def extract_transcript(video: Path, clipdir: Path, info: dict, model="small"):
    if not info["has_audio"]:
        return None
    wav = clipdir / "audio.wav"
    try:
        run([FFMPEG, "-hide_banner", "-y", "-i", str(video),
             "-vn", "-ac", "1", "-ar", "16000", str(wav)], timeout=120)
        if not wav.exists() or wav.stat().st_size < 1000:
            return None
        log("转写中文逐字稿(mlx-whisper)…", wav.name)
        # 转写超时按时长估算（至少 5 分钟，约 1x 实时上限），超时回退无字幕
        tlimit = max(300, int(info.get("duration", 0) * 1.5) + 120)
        code, out = run([sys.executable, TRANSCRIBE, str(wav),
                         "--model", model, "--out-dir", str(clipdir)], timeout=tlimit)
        txt = clipdir / "audio.txt"
        if code != 0 or not txt.exists():
            log("转写失败/超时，继续(仅靠关键帧)：", out[-200:])
            return None
        return txt.name
    finally:
        try:
            wav.unlink()
        except OSError:
            pass


def ingest_one(video: Path, date: str, model="small"):
    cid = clip_id_for(video)
    clipdir = STATE / date / "clips" / cid
    manifest_path = clipdir / "manifest.json"
    if manifest_path.exists():
        m, err = safe_load_json(manifest_path)
        if m and m.get("frames"):
            log("已 ingest，跳过：", cid)
            return m
        log("manifest 损坏/不完整，重新 ingest：", cid)   # 损坏则重做而非崩溃
    clipdir.mkdir(parents=True, exist_ok=True)
    log("ingest:", video.name, "->", cid)
    info = probe(video)
    frames = extract_frames(video, clipdir / "frames", info)
    transcript = extract_transcript(video, clipdir, info, model=model)
    manifest = {
        "clip_id": cid,
        "date": date,
        "source_path": str(video.resolve()),
        "source_name": video.name,
        "duration": round(info["duration"], 2),
        "width": info["width"], "height": info["height"], "fps": info["fps"],
        "has_audio": info["has_audio"],
        "frames": frames,
        "transcript": transcript,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    log(f"  时长 {fmt_secs(info['duration'])}  {info['width']}x{info['height']}  "
        f"帧 {len(frames)}  字幕 {'有' if transcript else '无'}")
    return manifest


def cmd_ingest(args):
    date = args.date or today_str()
    target = Path(args.path).expanduser() if args.path else INBOX
    vids = []
    if target.is_dir():
        for p in sorted(target.rglob("*")):
            if p.suffix.lower() in VIDEO_EXT:
                vids.append(p)
    elif target.is_file():
        vids = [target]
    if not vids:
        log("没找到视频文件：", target)
        return
    log(f"日期 {date}，发现 {len(vids)} 个视频")
    for v in vids:
        ingest_one(v, date, model=args.model)
    log("ingest 完成。下一步：让模型读关键帧+逐字稿，写出", f"state/{date}/diary.json")
    log("可先生成模板：  vd scaffold", date)


# ----------------------------------------------------------------------------- scaffold
def load_manifests(date):
    d = STATE / date / "clips"
    out = []
    if d.exists():
        for cd in sorted(d.iterdir()):
            mp = cd / "manifest.json"
            if mp.exists():
                m, err = safe_load_json(mp)
                if m:
                    out.append(m)
                else:
                    log("跳过损坏的 manifest：", err)
    return out


def cmd_scaffold(args):
    date = args.date or today_str()
    mans = load_manifests(date)
    if not mans:
        log("该日期没有已 ingest 的素材：", date)
        return
    clips = []
    for m in mans:
        dur = m["duration"]
        clips.append({
            "clip_id": m["clip_id"],
            "source_name": m["source_name"],
            "style": args.style,
            "include": True,
            "cover_frame": m["frames"][len(m["frames"]) // 2]["file"] if m["frames"] else None,
            "segments": [{"start": 0.0, "end": round(min(dur, 8.0), 2),
                          "caption": ""}],
        })
    diary = {
        "date": date,
        "title": "",
        "subtitle": "",
        "mood": "",
        "weather": "",
        "diary_text": "",
        "highlights": [],
        "clips": clips,
        "photos": [],
    }
    out = STATE / date / "diary.json"
    out.write_text(json.dumps(diary, ensure_ascii=False, indent=2))
    log("已生成模板：", out)
    log("模型/你来填：title/diary_text/每个 clip 的 segments(start,end,caption) 与 style")


# ----------------------------------------------------------------------------- styles
DEFAULT_STYLE = {
    "name": "documentary",
    "display": "纪实流水账",
    "aspect": "original",
    "fps": 30,
    "color": {"eq": "", "curves": "", "vignette": False, "colorbalance": ""},
    "pacing": {"crossfade": 0.0, "seg_fade": 0.15},
    "speed": 1.0,
    "captions": {"size": 40, "position": "bottom", "primary": "FFFFFF",
                 "outline": "000000", "box": False, "box_alpha": 0.35,
                 "margin_v": 60, "bold": False},
    "bgm": "",
    "bgm_volume": 0.18,
    "duck_original": False,
}


def load_style(name):
    p = STYLES / f"{name}.json"
    st = dict(DEFAULT_STYLE)
    if p.exists():
        user = json.loads(p.read_text())
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(st.get(k), dict):
                merged = dict(st[k]); merged.update(v); st[k] = merged
            else:
                st[k] = v
    else:
        log(f"风格 {name} 不存在，用默认 documentary")
    return st


def cmd_styles(args):
    ps = sorted(STYLES.glob("*.json"))
    if not ps:
        log("还没有风格文件。可用 vd style-from 从参考视频提炼。")
        return
    for p in ps:
        s = json.loads(p.read_text())
        print(f"  {p.stem:18s}  {s.get('display','')}  [{s.get('aspect','original')}]  "
              f"{s.get('description','')[:50]}")


# ----------------------------------------------------------------------------- style-from
def cmd_style_from(args):
    name = args.name or "ref"
    if is_url(args.path):
        dl = download_url(args.path, STATE / "_style_refs" / name / "_dl")
        if not dl:
            log("链接下载失败"); return
        video = dl
    else:
        video = Path(args.path).expanduser()
    if not video.is_file():
        log("参考视频不存在：", video); return
    if not args.name:
        name = clip_id_for(video)
    refdir = STATE / "_style_refs" / name
    refdir.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    frames = extract_frames(video, refdir / "frames", info)
    transcript = extract_transcript(video, refdir, info) if not args.no_audio else None
    ref = {
        "name": name, "source": str(video.resolve()),
        "duration": round(info["duration"], 2),
        "width": info["width"], "height": info["height"], "fps": info["fps"],
        "frames": frames, "transcript": transcript,
    }
    (refdir / "ref.json").write_text(json.dumps(ref, ensure_ascii=False, indent=2))
    log("参考素材已抽取：", refdir)
    log("下一步：让模型读这些关键帧+逐字稿，分析它的节奏/调色/字幕/画幅，写出 styles/%s.json" % name)
    print(json.dumps({"ref_dir": str(refdir), "frames": len(frames),
                      "transcript": transcript, "style_target": f"styles/{name}.json"},
                     ensure_ascii=False))


# ----------------------------------------------------------------------------- render: video edit
def aspect_target(aspect, w, h):
    if aspect in ("original", "", None) or w == 0:
        return w, h, "fit"
    table = {"16:9": (1920, 1080, "pad"), "9:16": (1080, 1920, "pad"),
             "1:1": (1080, 1080, "pad"), "4:5": (1080, 1350, "pad"),
             "2.39:1": (1920, 804, "crop"), "2.35:1": (1920, 817, "crop")}
    return table.get(aspect, (w, h, "fit"))


def esc_ass_path(p: str):
    # ass filter 的 filename 转义
    return p.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def ass_color(hexrgb, alpha=0):
    """RRGGBB(可选#) -> &HAABBGGRR&"""
    hexrgb = hexrgb.lstrip("#")
    if len(hexrgb) != 6:
        hexrgb = "FFFFFF"
    rr, gg, bb = hexrgb[0:2], hexrgb[2:4], hexrgb[4:6]
    aa = f"{alpha:02X}"
    return f"&H{aa}{bb}{gg}{rr}&"


def write_ass(text, duration, style, w, h, out: Path):
    cap = style["captions"]
    primary = ass_color(cap.get("primary", "FFFFFF"))
    outline = ass_color(cap.get("outline", "000000"))
    back = ass_color("000000", int(cap.get("box_alpha", 0.35) * 255))
    border = 3 if cap.get("box") else 0   # 3=opaque box, 1=outline+shadow
    bold = -1 if cap.get("bold") else 0
    size = int(cap.get("size", 40))
    mv = int(cap.get("margin_v", 60))
    align = {"bottom": 2, "center": 5, "top": 8}.get(cap.get("position", "bottom"), 2)
    end = f"{int(duration//3600):d}:{int(duration%3600//60):02d}:{duration%60:05.2f}"
    # ASS 里 { } 是 override 块定界符，反斜杠也要先转义
    safe = (text or "").replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")
    content = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV
Style: D,{CJK_FONT},{size},{primary},{outline},{back},{bold},{border},2,1,{align},80,80,{mv}

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:00.00,{end},D,{safe}
"""
    out.write_text(content, encoding="utf-8")


def build_vf(style, src_w, src_h):
    """组装单段视频滤镜（不含字幕，字幕单独追加）。"""
    aspect = style.get("aspect", "original")
    tw, th, mode = aspect_target(aspect, src_w, src_h)
    chain = []
    fps = style.get("fps", 30)
    chain.append(f"fps={fps}")
    if tw and th and (tw, th) != (src_w, src_h):
        if mode == "pad":
            chain.append(f"scale={tw}:{th}:force_original_aspect_ratio=decrease")
            chain.append(f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2:black")
        else:  # crop：按目标宽高比居中裁剪（横屏裁上下，竖屏裁左右，都不变形）
            chain.append(f"crop='min(iw\\,ih*{tw}/{th})':'min(ih\\,iw*{th}/{tw})'")
            chain.append(f"scale={tw}:{th}")
    col = style.get("color", {})
    if col.get("eq"):
        chain.append(f"eq={col['eq']}")
    if col.get("curves"):
        chain.append(f"curves={col['curves']}")
    if col.get("colorbalance"):
        chain.append(f"colorbalance={col['colorbalance']}")
    if col.get("vignette"):
        chain.append("vignette")
    chain.append("format=yuv420p")
    return ",".join(chain), (tw or src_w, th or src_h)


def render_segment(src: Path, seg, style, idx, workdir: Path, info):
    """裁一段并归一化参数，输出 workdir/seg{idx}.mp4。出错返回 (None, 原因)。"""
    if info is None:
        info = probe(src)
    dur_total = info.get("duration", 0)
    try:
        start = float(seg.get("start", 0)); end = float(seg.get("end", 0))
    except (TypeError, ValueError):
        return None, f"片段 {idx} 的 start/end 不是数字"
    # 越界裁剪：把 [start,end] 夹到 [0, 视频时长]
    if dur_total and dur_total > 0:
        start = max(0.0, min(start, dur_total))
        end = max(0.0, min(end, dur_total))
    if end - start < 0.1:
        return None, f"片段 [{start:.1f},{end:.1f}] 越界/过短，已跳过"
    dur = end - start
    speed = max(0.25, float(style.get("speed", 1.0)))
    out_dur = dur / speed
    out = workdir / f"seg{idx:03d}.mp4"
    vf, (tw, th) = build_vf(style, info["width"], info["height"])
    # 字幕 + 段落淡入淡出 —— 注意都在 setpts 之前，用【原始】dur 计时
    if seg.get("caption"):
        ass = workdir / f"seg{idx:03d}.ass"
        write_ass(seg["caption"], dur, style, tw, th, ass)
        vf += f",ass='{esc_ass_path(str(ass))}'"
    sf = float(style.get("pacing", {}).get("seg_fade", 0.0))
    if sf > 0 and dur > 2 * sf:
        vf += f",fade=t=in:st=0:d={sf},fade=t=out:st={dur-sf:.2f}:d={sf}"
    if speed != 1.0:
        vf += f",setpts={1.0/speed:.4f}*PTS"   # 变速放最后，重排时间轴
    has_audio = info["has_audio"]

    cmd = [FFMPEG, "-hide_banner", "-y", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
           "-i", str(src)]
    if not has_audio:
        cmd += ["-f", "lavfi", "-t", f"{out_dur:.2f}",
                "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    cmd += ["-vf", vf]
    if has_audio:
        af = []
        if speed != 1.0:
            af.append(atempo_chain(speed))         # 任意倍率拆成链式 atempo
        if sf > 0 and out_dur > 2 * sf:            # 音频淡化在变速【之后】的时间轴
            af.append(f"afade=t=in:st=0:d={sf},afade=t=out:st={out_dur-sf:.2f}:d={sf}")
        if af:
            cmd += ["-af", ",".join(af)]
    else:
        cmd += ["-map", "0:v", "-map", "1:a", "-shortest"]
    cmd += encode_args(style.get("fps", 30)) + [str(out)]
    code, o = run(cmd, timeout=900)
    if code != 0 or not out.exists():
        return None, f"片段 {idx} ffmpeg 失败：{o.strip().splitlines()[-1] if o.strip() else 'unknown'}"
    return out, None


def concat_segments(segfiles, out: Path, style, workdir):
    if not segfiles:
        return None
    if len(segfiles) == 1:
        shutil.copy(segfiles[0], out)
        post_bgm(out, style)
        return out
    crossfade = float(style.get("pacing", {}).get("crossfade", 0.0))
    if crossfade > 0:
        ok = concat_xfade(segfiles, out, crossfade, style)
        if ok:
            post_bgm(out, style)
            return out
        log("xfade 失败，回退硬切")
    # 硬切：concat demuxer（参数已归一化）。文件名里的单引号要转义
    listf = workdir / "concat.txt"
    listf.write_text("".join(
        "file '%s'\n" % str(f.resolve()).replace("'", "'\\''") for f in segfiles))
    code, o = run([FFMPEG, "-hide_banner", "-y", "-f", "concat", "-safe", "0",
                   "-i", str(listf), "-c", "copy", str(out)], timeout=600)
    if code != 0 or not out.exists():
        run([FFMPEG, "-hide_banner", "-y", "-f", "concat", "-safe", "0",
             "-i", str(listf)] + encode_args(style.get("fps", 30)) + [str(out)], timeout=900)
    post_bgm(out, style)
    return out if out.exists() else None


def concat_xfade(segfiles, out: Path, dur, style):
    """用 xfade + acrossfade 链式交叉淡化；对过短片段做兜底。"""
    durs = [probe(f)["duration"] for f in segfiles]
    # 实际交叉时长不能超过相邻段时长的一半，否则 offset 会算错甚至为负
    safe = min([dur] + [d / 2 for d in durs if d > 0]) if durs else dur
    if safe <= 0.05:
        return False
    inputs = []
    for f in segfiles:
        inputs += ["-i", str(f)]
    vlabel = "0:v"; alabel = "0:a"; filt = []
    offset = max(0.0, durs[0] - safe)
    for i in range(1, len(segfiles)):
        nv = f"v{i}"; na = f"a{i}"
        filt.append(f"[{vlabel}][{i}:v]xfade=transition=fade:duration={safe:.2f}:offset={offset:.2f}[{nv}]")
        filt.append(f"[{alabel}][{i}:a]acrossfade=d={safe:.2f}:c1=tri:c2=tri[{na}]")
        vlabel, alabel = nv, na
        offset = max(0.0, offset + durs[i] - safe)
    cmd = [FFMPEG, "-hide_banner", "-y"] + inputs + \
          ["-filter_complex", ";".join(filt),
           "-map", f"[{vlabel}]", "-map", f"[{alabel}]"] + \
          encode_args(style.get("fps", 30)) + [str(out)]
    code, _ = run(cmd, timeout=900)
    return code == 0 and out.exists()


def post_bgm(video: Path, style):
    bgm = style.get("bgm", "")
    if not bgm:
        return
    bgmp = (ASSETS / "music" / bgm) if not os.path.isabs(bgm) else Path(bgm)
    if not bgmp.exists():
        log("背景音乐缺失，跳过：", bgmp); return
    vol = float(style.get("bgm_volume", 0.18))
    tmp = video.with_suffix(".bgm.mp4")
    if style.get("duck_original"):
        fc = (f"[1:a]volume={vol}[bg];"
              f"[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[a]")
    else:
        fc = (f"[1:a]volume={vol}[bg];"
              f"[0:a][bg]amix=inputs=2:duration=first[a]")
    code, o = run([FFMPEG, "-hide_banner", "-y", "-i", str(video),
                   "-stream_loop", "-1", "-i", str(bgmp),
                   "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                   "-c:v", "copy", "-c:a", "aac", "-shortest", str(tmp)], timeout=600)
    if code == 0 and tmp.exists():
        tmp.replace(video)
    else:
        log("BGM 混音失败，保留无配乐版本：", o.strip()[-160:])
        try:
            tmp.unlink()
        except OSError:
            pass


# ----------------------------------------------------------------------------- render: orchestration
def cmd_render(args):
    date = args.date or today_str()
    diary_path = STATE / date / "diary.json"
    if not diary_path.exists():
        log("缺少 diary.json，请先 ingest + 让模型填写：", diary_path)
        log("或先生成模板： vd scaffold", date)
        return
    diary, err = safe_load_json(diary_path)
    if diary is None:
        log("diary.json 读取失败：", err)
        sys.exit(1)
    outdir = DIARY / date
    # 覆盖前备份上一版手帐，避免手痒重剪丢掉满意的成片
    if (outdir / "index.html").exists():
        bak = outdir / ".history" / datetime.datetime.now().strftime("%H%M%S")
        bak.mkdir(parents=True, exist_ok=True)
        for f in outdir.glob("*.html"):
            shutil.copy(f, bak / f.name)
        log("已备份上一版到", bak)
    adir = outdir / "assets"
    adir.mkdir(parents=True, exist_ok=True)

    rendered, skipped = [], []
    for clip in diary.get("clips", []):
        if not clip.get("include", True):
            continue
        cid = clip.get("clip_id", "?")
        man_p = STATE / date / "clips" / cid / "manifest.json"
        man, merr = safe_load_json(man_p)
        if man is None:
            skipped.append(f"{cid}: 素材缺失/损坏({merr})"); continue
        src = Path(man.get("source_path", ""))
        if not src.exists():
            skipped.append(f"{cid}: 源视频已移动/删除"); continue
        info = probe(src)
        if not info.get("ok"):
            skipped.append(f"{cid}: 源视频无法解析（可能已损坏）"); continue
        style = load_style(clip.get("style", "documentary"))
        work = STATE / date / "clips" / cid / "work"
        if work.exists():
            shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        segs = clip.get("segments", [])
        log(f"剪辑 {cid}  风格={style.get('name')}  段数={len(segs)}")
        segfiles = []
        for i, seg in enumerate(segs):
            log(f"  正在剪辑第 {i+1}/{len(segs)} 段…")
            sf, serr = render_segment(src, seg, style, i, work, info)
            if sf:
                segfiles.append(sf)
            else:
                skipped.append(f"{cid} 段{i+1}: {serr}")
        if not segfiles:
            skipped.append(f"{cid}: 无可用片段"); shutil.rmtree(work, ignore_errors=True); continue
        out_mp4 = adir / f"{cid}.mp4"
        if not concat_segments(segfiles, out_mp4, style, work):
            skipped.append(f"{cid}: 合成失败"); shutil.rmtree(work, ignore_errors=True); continue
        # 海报帧
        poster = adir / f"{cid}.jpg"
        cov = clip.get("cover_frame")
        if cov:
            srcframe = STATE / date / "clips" / cid / "frames" / cov
            if srcframe.exists():
                shutil.copy(srcframe, poster)
        if not poster.exists():
            run([FFMPEG, "-hide_banner", "-y", "-i", str(out_mp4),
                 "-frames:v", "1", "-vf", "scale=640:-2", str(poster)])
        clip["_video"] = f"assets/{cid}.mp4"
        clip["_poster"] = f"assets/{cid}.jpg" if poster.exists() else None
        clip["_style_display"] = style.get("display", style.get("name"))
        rendered.append(cid)
        shutil.rmtree(work, ignore_errors=True)

    # 复制 photos（手帐里的静态照片）
    photo_rel = []
    for i, ph in enumerate(diary.get("photos", [])):
        p = Path(ph)
        if not p.is_absolute():
            # 允许写成 "<cid>/<frame>" 引用关键帧
            if "/" in ph:
                cid, fr = ph.split("/", 1)
                p = STATE / date / "clips" / cid / "frames" / fr
            else:
                p = Path(ph)
        if p.exists():
            dest = adir / f"photo{i:02d}{p.suffix}"
            shutil.copy(p, dest)
            photo_rel.append(f"assets/{dest.name}")
    diary["_photos"] = photo_rel

    if not rendered and not diary.get("diary_text"):
        log("⚠ 没有任何片段渲染成功，未生成手帐。原因：")
        for s in skipped:
            log("   -", s)
        sys.exit(1)

    html = build_book_html(diary)
    (outdir / "index.html").write_text(html, encoding="utf-8")
    log("✅ 手帐已生成：", outdir / "index.html")
    log(f"   剪辑成功 {len(rendered)} 段，照片 {len(photo_rel)} 张" +
        (f"，跳过 {len(skipped)} 处" if skipped else ""))
    for s in skipped:
        log("   ⚠ 跳过：", s)
    print(str((outdir / "index.html").resolve()))


# ----------------------------------------------------------------------------- HTML flip-book
def build_book_html(diary):
    from html import escape
    date = diary.get("date", "")
    title = escape(diary.get("title") or f"{date} 的手帐")
    subtitle = escape(diary.get("subtitle", ""))
    mood = escape(diary.get("mood", ""))
    weather = escape(diary.get("weather", ""))
    body = diary.get("diary_text", "")
    highlights = diary.get("highlights", [])
    clips = [c for c in diary.get("clips", []) if c.get("_video")]
    photos = diary.get("_photos", [])

    pages = []

    # 封面
    cover_img = clips[0]["_poster"] if clips and clips[0].get("_poster") else (photos[0] if photos else None)
    cover_bg = f"background-image:url('{cover_img}');" if cover_img else ""
    pages.append(f"""
    <div class="page cover" style="{cover_bg}">
      <div class="cover-veil"></div>
      <div class="cover-inner">
        <div class="cover-date">{escape(date)}</div>
        <h1>{title}</h1>
        <div class="cover-sub">{subtitle}</div>
        <div class="cover-meta">{('☼ '+weather) if weather else ''} {('· '+mood) if mood else ''}</div>
        <div class="cover-hint">轻触右侧翻页 →</div>
      </div>
    </div>""")

    # 扉页：日记正文
    para = "".join(f"<p>{escape(line)}</p>" for line in body.split("\n") if line.strip())
    hl = ""
    if highlights:
        hl = "<ul class='hl'>" + "".join(f"<li>{escape(h)}</li>" for h in highlights) + "</ul>"
    washi = "".join(f"<span class='tape t{i%4}'></span>" for i in range(3))
    pages.append(f"""
    <div class="page diary">
      {washi}
      <div class="page-head"><span class="ph-date">{escape(date)}</span><span class="ph-tag">日记</span></div>
      <div class="diary-body">{para or '<p class="muted">（今天还没写下文字）</p>'}{hl}</div>
      <div class="page-foot">— VisionDiary —</div>
    </div>""")

    # 每个剪辑一页
    for idx, c in enumerate(clips):
        cap = ""
        segs = [s for s in c.get("segments", []) if s.get("caption")]
        if segs:
            cap = "<div class='clip-caps'>" + "".join(
                f"<span class='cap'><b>{fmt_secs(s['start'])}</b> {escape(s['caption'])}</span>"
                for s in segs[:6]) + "</div>"
        poster = f"poster='{c['_poster']}'" if c.get("_poster") else ""
        pages.append(f"""
    <div class="page clip">
      <span class="tape t{idx%4}"></span>
      <div class="page-head"><span class="ph-tag film">🎬 {escape(c.get('_style_display',''))}</span>
        <span class="ph-date">片段 {idx+1}/{len(clips)}</span></div>
      <div class="frame">
        <video controls preload="metadata" {poster} playsinline>
          <source src="{c['_video']}" type="video/mp4">
        </video>
      </div>
      <div class="clip-name">{escape(c.get('source_name',''))}</div>
      {cap}
    </div>""")

    # 照片拼贴页
    if photos:
        tiles = "".join(
            f"<div class='polaroid r{i%5}'><img src='{p}'><span class='pin'></span></div>"
            for i, p in enumerate(photos))
        pages.append(f"""
    <div class="page collage">
      <div class="page-head"><span class="ph-tag">📷 影像贴纸</span></div>
      <div class="collage-grid">{tiles}</div>
    </div>""")

    # 封底
    pages.append(f"""
    <div class="page back">
      <div class="back-inner">
        <div class="seal">VD</div>
        <p>这一天，被看见、被剪辑、被留下。</p>
        <div class="muted">{escape(date)} · VisionDiary</div>
      </div>
    </div>""")

    pages_html = "\n".join(f"<section class='leaf' data-i='{i}'>{p}</section>"
                           for i, p in enumerate(pages))
    n = len(pages)
    return HTML_TEMPLATE.replace("{{TITLE}}", title).replace("{{PAGES}}", pages_html).replace("{{N}}", str(n))


# 单文件、零依赖、CSS 3D 翻页书
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{{TITLE}}</title>
<style>
  :root{ --paper:#f6f1e7; --ink:#3a352c; --accent:#b06a4f; --edge:#e3d9c6; }
  *{box-sizing:border-box; -webkit-tap-highlight-color:transparent;}
  html,body{height:100%;margin:0;}
  body{background:radial-gradient(1200px 700px at 50% -10%,#5a5347,#26231d 70%);
       font-family:"Songti SC","STSong","Hiragino Sans GB",serif;color:var(--ink);
       display:flex;flex-direction:column;overflow:hidden;height:100vh;}
  #stage{flex:1;min-height:0;display:flex;align-items:center;justify-content:center;
         perspective:2200px;padding:12px;}
  #book{position:relative;width:min(90vw,500px);height:min(84vh,720px);}
  .leaf{position:absolute;inset:0;transform-style:preserve-3d;
        transition:transform .9s cubic-bezier(.3,.1,.2,1);
        transform-origin:left center;border-radius:4px 10px 10px 4px;
        box-shadow:0 18px 50px rgba(0,0,0,.45);}
  .leaf.flipped{transform:rotateY(-178deg);}
  .page{position:absolute;inset:0;backface-visibility:hidden;
        background:var(--paper);border-radius:4px 10px 10px 4px;
        padding:30px 30px 26px;overflow:hidden;
        background-image:
          linear-gradient(90deg,rgba(0,0,0,.10),rgba(0,0,0,0) 6%),
          repeating-linear-gradient(0deg,transparent,transparent 33px,rgba(120,100,70,.07) 34px);
        display:flex;flex-direction:column;}
  .page::after{content:"";position:absolute;inset:0;pointer-events:none;
        box-shadow:inset 0 0 60px rgba(120,90,50,.12);border-radius:inherit;}
  .page-head{display:flex;justify-content:space-between;align-items:center;
        font-size:13px;color:#8a7d63;letter-spacing:.08em;margin-bottom:14px;}
  .ph-tag{background:var(--accent);color:#fff;padding:3px 12px;border-radius:20px;font-size:12px;}
  .ph-tag.film{background:#3a352c;}
  .ph-date{font-variant-numeric:tabular-nums;}
  .page-foot{margin-top:auto;text-align:center;color:#a89a7c;font-size:12px;letter-spacing:.3em;}
  .muted{color:#a89a7c;}
  /* 封面 */
  .cover{background-size:cover;background-position:center;color:#fff;justify-content:flex-end;}
  .cover-veil{position:absolute;inset:0;background:linear-gradient(180deg,rgba(20,16,12,.15),rgba(20,16,12,.82));}
  .cover-inner{position:relative;}
  .cover-date{font-size:14px;letter-spacing:.4em;opacity:.85;}
  .cover h1{font-size:38px;margin:.2em 0;line-height:1.2;text-shadow:0 2px 16px rgba(0,0,0,.5);}
  .cover-sub{font-size:16px;opacity:.9;}
  .cover-meta{margin-top:10px;font-size:14px;opacity:.85;}
  .cover-hint{margin-top:24px;font-size:12px;opacity:.7;animation:pulse 2s infinite;}
  @keyframes pulse{50%{opacity:.3;}}
  /* 日记 */
  .diary-body{font-size:17px;line-height:1.9;overflow:auto;flex:1;}
  .diary-body p{margin:0 0 .8em;text-indent:2em;}
  ul.hl{margin-top:14px;padding-left:1.1em;color:#6b5e44;}
  ul.hl li{margin:.3em 0;}
  /* 剪辑页 */
  .frame{background:#000;border:8px solid #fff;border-radius:6px;
         box-shadow:0 10px 26px rgba(0,0,0,.35);overflow:hidden;}
  .frame video{display:block;width:100%;max-height:48vh;background:#000;}
  .clip-name{margin-top:10px;font-size:13px;color:#8a7d63;text-align:center;font-style:italic;}
  .clip-caps{margin-top:12px;display:flex;flex-direction:column;gap:6px;overflow:auto;}
  .clip-caps .cap{font-size:14px;color:#5b5142;}
  .clip-caps .cap b{color:var(--accent);font-variant-numeric:tabular-nums;margin-right:6px;}
  /* 拼贴 */
  .collage-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;overflow:auto;flex:1;
        align-content:start;padding:6px;}
  .polaroid{background:#fff;padding:8px 8px 26px;box-shadow:0 8px 18px rgba(0,0,0,.3);position:relative;}
  .polaroid img{width:100%;display:block;}
  .polaroid .pin{position:absolute;top:-7px;left:50%;width:14px;height:14px;border-radius:50%;
        background:radial-gradient(circle at 35% 30%,#e98,#b33);transform:translateX(-50%);}
  .r0{transform:rotate(-3deg);} .r1{transform:rotate(2deg);} .r2{transform:rotate(-1.5deg);}
  .r3{transform:rotate(3deg);} .r4{transform:rotate(-2.5deg);}
  /* 封底 */
  .back{align-items:center;justify-content:center;text-align:center;background:#efe7d7;}
  .back-inner p{font-size:18px;color:#5b5142;}
  .seal{width:64px;height:64px;border-radius:50%;background:var(--accent);color:#fff;
        display:flex;align-items:center;justify-content:center;font-size:24px;margin:0 auto 18px;
        box-shadow:0 6px 14px rgba(0,0,0,.3);letter-spacing:1px;}
  /* 和纸胶带 */
  .tape{position:absolute;width:96px;height:26px;opacity:.7;top:-6px;
        background:repeating-linear-gradient(45deg,rgba(176,106,79,.5),rgba(176,106,79,.5) 6px,rgba(255,255,255,.4) 6px,rgba(255,255,255,.4) 12px);
        box-shadow:0 2px 5px rgba(0,0,0,.15);}
  .tape.t0{left:24px;transform:rotate(-6deg);}
  .tape.t1{right:30px;transform:rotate(5deg);background:repeating-linear-gradient(45deg,rgba(90,120,90,.5),rgba(90,120,90,.5) 6px,rgba(255,255,255,.4) 6px,rgba(255,255,255,.4) 12px);}
  .tape.t2{left:50%;transform:translateX(-50%) rotate(2deg);}
  .tape.t3{right:60px;top:auto;bottom:30px;transform:rotate(-4deg);}
  /* 控制 */
  #nav{flex:0 0 auto;padding:10px 0 16px;display:flex;gap:14px;align-items:center;
       justify-content:center;z-index:50;}
  #nav button{background:rgba(255,255,255,.92);border:none;width:46px;height:46px;border-radius:50%;
       font-size:20px;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.3);color:#3a352c;}
  #nav button:active{transform:scale(.92);}
  #pageno{color:#e7ddc8;font-size:13px;min-width:48px;text-align:center;letter-spacing:.1em;}
  .tapzone{position:absolute;top:0;bottom:0;width:30%;z-index:40;cursor:pointer;}
  .tapzone.left{left:0;} .tapzone.right{right:0;}
</style>
</head>
<body>
  <div id="stage"><div id="book">{{PAGES}}</div></div>
  <div class="tapzone left" onclick="prev()"></div>
  <div class="tapzone right" onclick="next()"></div>
  <div id="nav">
    <button onclick="prev()">‹</button>
    <span id="pageno"></span>
    <button onclick="next()">›</button>
  </div>
<script>
  const leaves=[...document.querySelectorAll('.leaf')];
  const N={{N}}; let cur=0;
  // 叠放顺序：未翻的页在上
  function z(){ leaves.forEach((l,i)=>{ l.style.zIndex = (i<cur)? i : (N-i); }); }
  function show(){
    leaves.forEach((l,i)=> l.classList.toggle('flipped', i<cur));
    z();
    document.querySelectorAll('video').forEach(v=>{ if(!v.paused) v.pause(); });
    document.getElementById('pageno').textContent = cur+' / '+N;
  }
  function next(){ if(cur<N){ cur++; show(); } }
  function prev(){ if(cur>0){ cur--; show(); } }
  document.addEventListener('keydown',e=>{ if(e.key==='ArrowRight')next(); if(e.key==='ArrowLeft')prev();});
  z(); show();
</script>
</body>
</html>"""


# ----------------------------------------------------------------------------- status
def cmd_status(args):
    if args.date:
        dates = [args.date]
    elif STATE.exists():
        dates = sorted([p.name for p in STATE.iterdir()
                        if p.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}", p.name)])
    else:
        dates = []
    if not dates:
        log("还没有任何素材。把视频放进 inbox/ 然后 vd ingest"); return
    for d in dates:
        mans = load_manifests(d)
        has_diary = (STATE / d / "diary.json").exists()
        built = (DIARY / d / "index.html").exists()
        print(f"📅 {d}  素材 {len(mans)} 段  "
              f"diary.json {'✓' if has_diary else '✗'}  "
              f"手帐 {'✓ '+str(DIARY/d/'index.html') if built else '✗'}")
        for m in mans:
            print(f"     - {m['clip_id']:24s} {fmt_secs(m['duration'])}  "
                  f"字幕{'有' if m.get('transcript') else '无'}  {m['source_name']}")


# ----------------------------------------------------------------------------- watch inbox
def cmd_watch(args):
    """监听 inbox/，有新视频(拷贝完成)就自动 ingest。配合 iPhone「图像捕捉」导入用。"""
    import time
    interval = args.interval
    INBOX.mkdir(parents=True, exist_ok=True)
    log(f"监听 {INBOX} … 每 {interval}s 检查；视频拷完即自动 ingest。Ctrl+C 退出。")
    prev, triggered = {}, set()
    # 已 ingest 过的（任何日期）按源文件名记下，避免重复
    for d in STATE.glob("*/clips/*/manifest.json"):
        try:
            triggered.add(json.loads(d.read_text()).get("source_name", ""))
        except Exception:
            pass
    once = args.once
    while True:
        try:
            cur = {p.name: p.stat().st_size for p in INBOX.iterdir()
                   if p.is_file() and p.suffix.lower() in VIDEO_EXT}
            # 两次大小一致=拷贝完成；且没处理过
            ready = [n for n, s in cur.items()
                     if prev.get(n) == s and n not in triggered]
            if ready:
                log(f"发现新视频：{', '.join(ready)}")
                cmd_ingest(argparse.Namespace(path=None, date=None, model=args.model))
                triggered.update(cur.keys())
            prev = cur
            if once:
                break
            time.sleep(interval)
        except KeyboardInterrupt:
            log("退出监听。"); break


# ----------------------------------------------------------------------------- main
def main():
    for d in (INBOX, STATE, DIARY, LIB, STYLES, ASSETS / "music"):  # 首次运行自建目录
        d.mkdir(parents=True, exist_ok=True)
    ap = argparse.ArgumentParser(prog="vd", description="VisionDiary 引擎")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("ingest", help="抽元数据/关键帧/中文逐字稿")
    p.add_argument("path", nargs="?", help="视频文件或文件夹（默认 inbox/）")
    p.add_argument("--date", help="归属日期 YYYY-MM-DD（默认今天）")
    p.add_argument("--model", default="small", choices=["small", "medium", "large"])
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("scaffold", help="生成 diary.json 模板")
    p.add_argument("date", nargs="?")
    p.add_argument("--style", default="documentary")
    p.set_defaults(func=cmd_scaffold)

    p = sub.add_parser("render", help="按 diary.json 剪辑并生成翻页手帐")
    p.add_argument("date", nargs="?")
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("status", help="查看进度")
    p.add_argument("date", nargs="?")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("styles", help="列出剪辑风格")
    p.set_defaults(func=cmd_styles)

    p = sub.add_parser("style-from", help="从参考视频抽素材以提炼风格")
    p.add_argument("path")
    p.add_argument("--name", help="风格 slug")
    p.add_argument("--no-audio", action="store_true")
    p.set_defaults(func=cmd_style_from)

    p = sub.add_parser("watch", help="监听 inbox/，新视频拷完即自动 ingest")
    p.add_argument("--interval", type=int, default=15)
    p.add_argument("--model", default="small", choices=["small", "medium", "large"])
    p.add_argument("--once", action="store_true", help="只扫一遍就退出(测试用)")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("fetch", help="下载视频链接到 inbox（B站/抖音/YouTube 等）")
    p.add_argument("url")
    p.set_defaults(func=cmd_fetch)

    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help(); return
    args.func(args)


if __name__ == "__main__":
    main()
