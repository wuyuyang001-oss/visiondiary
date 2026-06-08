#!/usr/bin/env bash
# 沙箱 QA：把 Electron 渲染层 + mock 数据组装到 /tmp/vd_qa，
# 用浏览器(Claude 预览服务器/任意 http server)验证界面，**不启动真应用、不占用桌面**。
#
#   bash desktop/qa/build.sh
#   # 然后用 Claude 预览(指向 /tmp/vd_qa)或： python3 -m http.server 8778 --directory /tmp/vd_qa
#
# 说明：真应用里关键帧/视频走 file://（CSP 允许）；QA 页用 http，缩略图会被 CSP 挡成破图，
# 属正常现象，只验证布局/交互即可。
set -e
DIR="$(cd "$(dirname "$0")/../.." && pwd)"
OUT=/tmp/vd_qa
rm -rf "$OUT"; mkdir -p "$OUT/frames"
cp "$DIR/desktop/renderer/style.css" "$DIR/desktop/renderer/app.js" "$OUT/"
cp "$DIR/desktop/qa/mock.js" "$OUT/"
# 注入 mock（在 app.js 之前）
python3 - "$DIR/desktop/renderer/index.html" "$OUT/index.html" <<'PY'
import sys
src, dst = sys.argv[1], sys.argv[2]
h = open(src, encoding='utf-8').read()
h = h.replace('<script src="app.js"></script>',
              '<script src="mock.js"></script>\n  <script src="app.js"></script>')
open(dst, 'w', encoding='utf-8').write(h)
PY
# 拷一些真实关键帧供展示（可选）
find "$DIR/state" -path '*/frames/*.jpg' 2>/dev/null | head -7 | while read f; do cp "$f" "$OUT/frames/" 2>/dev/null || true; done
echo "QA harness 就绪：$OUT"
echo "用 Claude 预览(vdpreview 指向 /tmp/vd_preview) 或自起 http server 验证。"
