#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
VisionDiary · 安卓自动抓取（千问 G1 眼镜视频）

眼镜→手机 这一跳目前只能靠「千问穿戴」App 手动导入（无官方自动同步）。
导入后视频会落到手机的共享相册目录（DCIM/Pictures/Movies 之一）。
本脚本通过 adb 把这些新视频自动拉到 inbox/，再可选直接触发剪辑。

用法（手机需开「USB 调试」并用数据线连上、在手机上点「允许」）：
  vd-android detect           # 看设备连上没、型号
  vd-android packages         # 找疑似千问穿戴的 App 包名
  vd-android find [--days 14] # 在手机共享目录里找最近的视频，定位眼镜视频在哪个文件夹
  vd-android pull [--days 14] [--dir /sdcard/DCIM/xxx]  # 拉新视频进 inbox/（自动去重）
  vd-android watch [--interval 60]   # 插着线时每分钟自动拉新视频并触发 ingest

发现确切目录后，建议把它写进 pull 的 --dir，最稳。
"""
import argparse, json, os, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADB = str(ROOT / "tools" / "platform-tools" / "adb")
INBOX = ROOT / "inbox"
STATE = ROOT / "state"
PULLED_DB = STATE / "android_pulled.json"

# 千问穿戴导入后视频最可能出现的共享目录（adb 可读；App 私有目录 Android/data 在新系统不可读）
SHARED_DIRS = ["/sdcard/DCIM", "/sdcard/Pictures", "/sdcard/Movies",
               "/sdcard/Download", "/sdcard/Camera"]
VIDEO_EXT = ("mp4", "mov", "m4v", "mkv", "avi", "webm", "3gp")
PKG_HINTS = ["qianwen", "tongyi", "qwen", "wear", "glass", "chuandai", "aliyun", "alibaba", "quark", "kuake"]


def log(*a): print("[android]", *a, flush=True)


def adb(*args, timeout=120):
    if not os.path.exists(ADB):
        sys.exit(f"adb 不存在：{ADB}")
    p = subprocess.run([ADB, *args], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, errors="ignore", timeout=timeout)
    return p.returncode, p.stdout


def require_device():
    code, out = adb("devices")
    lines = [l for l in out.splitlines()[1:] if l.strip() and "\t" in l]
    devs = [l.split("\t")[0] for l in lines if l.split("\t")[1].strip() == "device"]
    unauth = [l for l in lines if "unauthorized" in l]
    if unauth:
        sys.exit("手机已连接但未授权：请在手机屏幕上点「允许 USB 调试」后重试。")
    if not devs:
        sys.exit("没检测到设备。请：①手机开发者选项里开『USB调试』 ②数据线连接 ③手机上点『允许』。")
    return devs[0]


def cmd_detect(args):
    code, out = adb("devices", "-l")
    print(out.strip())
    require_device()
    _, model = adb("shell", "getprop", "ro.product.model")
    _, brand = adb("shell", "getprop", "ro.product.brand")
    _, rel = adb("shell", "getprop", "ro.build.version.release")
    log(f"设备：{brand.strip()} {model.strip()}  Android {rel.strip()}")


def cmd_packages(args):
    require_device()
    _, out = adb("shell", "pm", "list", "packages")
    pkgs = [l.replace("package:", "").strip() for l in out.splitlines() if l.startswith("package:")]
    hits = [p for p in pkgs if any(h in p.lower() for h in PKG_HINTS)]
    if hits:
        log("疑似相关 App 包名：")
        for p in hits:
            print("   ", p)
    else:
        log("没匹配到明显的千问/穿戴包名。全部第三方包里手动找找：")
        for p in pkgs:
            if not p.startswith(("com.android", "com.google", "android")):
                print("   ", p)


def find_videos(days):
    """在共享目录里找视频，返回 [(path, size, mtime)]。"""
    found = []
    pat = " -o ".join(f"-iname '*.{e}'" for e in VIDEO_EXT)
    for d in SHARED_DIRS:
        # toybox find 支持 -mtime；找不到目录会静默
        cmd = f"find '{d}' -type f \\( {pat} \\) -mtime -{days} 2>/dev/null"
        code, out = adb("shell", cmd)
        for line in out.splitlines():
            p = line.strip()
            if not p:
                continue
            _, st = adb("shell", f"stat -c '%s|%Y' '{p}' 2>/dev/null")
            st = st.strip()
            if "|" in st:
                size, mt = st.split("|")
                try:
                    found.append((p, int(size), int(mt)))
                except ValueError:
                    pass
    # 去重（不同目录软链）
    seen = {}
    for p, s, m in found:
        seen[p] = (s, m)
    return [(p, v[0], v[1]) for p, v in seen.items()]


def cmd_find(args):
    require_device()
    log(f"扫描手机共享目录里最近 {args.days} 天的视频…")
    vids = find_videos(args.days)
    if not vids:
        log("没找到。可能：①还没在 App 里导入 ②导入到了 adb 读不到的 App 私有目录。")
        log("先跑 vd-android packages 找到包名，再在手机文件管理里看 Android/data/<包名>/ 下有没有。")
        return
    # 按目录归类
    by_dir = {}
    for p, s, m in vids:
        d = os.path.dirname(p)
        by_dir.setdefault(d, []).append((p, s, m))
    log(f"共 {len(vids)} 个视频，分布在 {len(by_dir)} 个目录：")
    for d, items in sorted(by_dir.items(), key=lambda x: -len(x[1])):
        items.sort(key=lambda x: -x[2])
        newest = time.strftime("%m-%d %H:%M", time.localtime(items[0][2]))
        tot = sum(i[1] for i in items) / 1048576
        print(f"\n  📁 {d}   ({len(items)} 个, {tot:.0f}MB, 最新 {newest})")
        for p, s, m in items[:4]:
            ts = time.strftime("%m-%d %H:%M", time.localtime(m))
            print(f"       {ts}  {s/1048576:6.1f}MB  {os.path.basename(p)}")
    log("\n看哪个目录像是眼镜拍的，记下它，之后用： vd-android pull --dir <目录>")


def load_pulled():
    if PULLED_DB.exists():
        return json.loads(PULLED_DB.read_text())
    return {}


def save_pulled(db):
    PULLED_DB.parent.mkdir(parents=True, exist_ok=True)
    PULLED_DB.write_text(json.dumps(db, ensure_ascii=False, indent=2))


def cmd_pull(args, quiet=False):
    require_device()
    if args.dir:
        pat = " -o ".join(f"-iname '*.{e}'" for e in VIDEO_EXT)
        cmd = f"find '{args.dir}' -type f \\( {pat} \\) -mtime -{args.days} 2>/dev/null"
        _, out = adb("shell", cmd)
        paths = [l.strip() for l in out.splitlines() if l.strip()]
        vids = []
        for p in paths:
            _, st = adb("shell", f"stat -c '%s|%Y' '{p}' 2>/dev/null")
            if "|" in st:
                s, m = st.strip().split("|")
                vids.append((p, int(s), int(m)))
    else:
        vids = find_videos(args.days)
    db = load_pulled()
    INBOX.mkdir(parents=True, exist_ok=True)
    new = 0
    for p, size, mt in sorted(vids, key=lambda x: x[2]):
        key = f"{p}|{size}"
        if key in db:
            continue
        base = os.path.basename(p)
        # 加日期前缀避免重名
        day = time.strftime("%Y%m%d", time.localtime(mt))
        dest = INBOX / f"{day}_{base}"
        i = 1
        while dest.exists():
            dest = INBOX / f"{day}_{i}_{base}"; i += 1
        log(f"拉取 {base}  ({size/1048576:.1f}MB)")
        code, o = adb("pull", p, str(dest), timeout=600)
        if dest.exists() and dest.stat().st_size > 0:
            db[key] = {"dest": dest.name, "mtime": mt, "pulled_at": int(time.time())}
            new += 1
        else:
            log("  拉取失败：", o[-200:])
    save_pulled(db)
    if not quiet:
        log(f"完成，新增 {new} 个视频到 inbox/")
    return new


def cmd_watch(args):
    require_device()
    log(f"监听模式：每 {args.interval}s 拉新视频并触发 ingest。Ctrl+C 退出。")
    vd = str(ROOT / "bin" / "vd")
    while True:
        try:
            n = cmd_pull(args, quiet=True)
            if n:
                log(f"拉到 {n} 个新视频，开始 ingest…")
                subprocess.run([vd, "ingest"])
        except subprocess.TimeoutExpired:
            log("adb 超时，重试…")
        except KeyboardInterrupt:
            log("退出。"); break
        time.sleep(args.interval)


def main():
    ap = argparse.ArgumentParser(prog="vd-android")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("detect").set_defaults(func=cmd_detect)
    sub.add_parser("packages").set_defaults(func=cmd_packages)
    p = sub.add_parser("find"); p.add_argument("--days", type=int, default=14); p.set_defaults(func=cmd_find)
    p = sub.add_parser("pull"); p.add_argument("--days", type=int, default=14)
    p.add_argument("--dir", help="只从这个手机目录拉"); p.set_defaults(func=cmd_pull)
    p = sub.add_parser("watch"); p.add_argument("--days", type=int, default=3)
    p.add_argument("--dir"); p.add_argument("--interval", type=int, default=60); p.set_defaults(func=cmd_watch)
    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help(); return
    args.func(args)


if __name__ == "__main__":
    main()
