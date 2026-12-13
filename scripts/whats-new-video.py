#!/usr/bin/env python3
"""Make the video a release's What's new opens on (app/whats_new.py "hero"),
recorded live in the app: app/static/whats-new/<version>.mp4 and
<version>.zh.mp4, each with its poster (.webp).

    python scripts/whats-new-video.py 3.0.0
    python scripts/whats-new-video.py 3.0.0 --lang zh --provider claude_code

A fresh demo lab (scripts/demo-data.py) runs as the desktop app does, so the
AI panel can answer on a CLI on this computer (Claude Code by default; it must
be installed and signed in). Alex opens the panel with ⌘J, asks what is in a
cage, says what they weighed, approves the proposal on its card and opens
History. Every frame the browser paints is kept, at twice the size it is
shown (a CDP screencast), and then cut: the waits for the model are sped up
and say so on screen, and the camera eases in on the panel.

It prints each chapter's start in the video, for the hero's "chapters".
The model answers in its own words each time, so read the frames before you
keep a take (--keep leaves them in a folder).

Needs Playwright with Google Chrome, Pillow and ffmpeg (not app dependencies).
"""
from __future__ import annotations

import argparse
import base64
import bisect
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
VIEW = (1280, 800)              # CSS pixels, recorded at twice that
FPS, W, H = 30, 1440, 900       # the video
WAIT_OUT = 1.6                  # seconds a wait for the model lasts in it
SAY = {
    "en": ["What's in cage 106?", "Weighed 15 and 16 today: 22.1 g and 21.4 g"],
    "zh": ["106 号笼里有什么？", "今天称了 15 号和 16 号，分别 22.1 克和 21.4 克"],
}
FAST = {"en": "Waiting for the model · sped up", "zh": "等待模型 · 已加速"}
SERVE = """import sys
sys.path.insert(0, sys.argv[1])
from app.app import app
app.config["LOCAL_SETUP"] = True     # as the desktop app runs it: the CLIs answer
app.run(host="127.0.0.1", port=int(sys.argv[2]), threaded=True, use_reloader=False)
"""
SETUP = """from app.db import SessionLocal
from app import ai_settings
with SessionLocal() as s:
    ai_settings.set_lab_models(s, "any"); s.commit()
with SessionLocal() as s:
    ai_settings.save_model_settings(s, "alex", "", "", sys.argv[1]); s.commit()
"""

OVERLAY = r"""
(() => {
  if (document.getElementById('rec-cursor')) return;
  const st = document.createElement('style');
  st.textContent = `
  #rec-cursor{position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;
    transform:translate(-100px,-100px);transition:transform .55s cubic-bezier(.4,0,.2,1)}
  #rec-cursor svg{width:22px;height:22px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))}
  #rec-cursor.down::after{content:'';position:absolute;left:-12px;top:-12px;width:24px;height:24px;border-radius:50%;
    background:rgba(37,99,235,.28);animation:recpulse .45s ease-out}
  @keyframes recpulse{from{transform:scale(.3);opacity:1}to{transform:scale(1.6);opacity:0}}
  #rec-keys{position:fixed;left:50%;bottom:48px;transform:translateX(-50%) translateY(12px);z-index:2147483647;
    pointer-events:none;display:flex;gap:6px;opacity:0;transition:opacity .2s,transform .2s}
  #rec-keys.on{opacity:1;transform:translateX(-50%)}
  #rec-keys kbd{font:600 22px/1 -apple-system,"Helvetica Neue",sans-serif;color:#111;background:#fff;border:1px solid #d4d4d8;
    border-bottom-width:3px;border-radius:10px;padding:10px 14px;min-width:46px;text-align:center;box-shadow:0 8px 24px rgba(0,0,0,.18)}`;
  document.head.appendChild(st);
  const c = document.createElement('div'); c.id = 'rec-cursor';
  c.innerHTML = '<svg viewBox="0 0 24 24"><path d="M5 2l14 11.5-6.2.6 3.6 7.4-2.8 1.3-3.5-7.5L5 20z" fill="#111" stroke="#fff" stroke-width="1.4" stroke-linejoin="round"/></svg>';
  document.body.appendChild(c);
  const k = document.createElement('div'); k.id = 'rec-keys'; document.body.appendChild(k);
  window.__rec = {
    move(x, y) { c.style.transform = `translate(${x - 4}px, ${y - 2}px)`; },
    jump(x, y) { c.style.transition = 'none'; this.move(x, y); c.offsetWidth; c.style.transition = ''; },
    down() { c.classList.remove('down'); c.offsetWidth; c.classList.add('down'); },
    keys(list) { k.innerHTML = list.map(s => `<kbd>${s}</kbd>`).join(''); k.classList.add('on'); },
    hide() { k.classList.remove('on'); },
  };
})();
"""


# --------------------------------------------------------------------------- the lab

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_lab(provider: str):
    data = Path(tempfile.mkdtemp(prefix="biomanager-whats-new-")) / "lab"
    subprocess.run([sys.executable, str(ROOT / "scripts/demo-data.py"), str(data)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = {**os.environ, "BIOMANAGER_DATA_DIR": str(data), "DATABASE_URL": f"sqlite:///{data / 'biomanager.db'}",
           "BIOMANAGER_TELEMETRY": "0", "FLASK_DEBUG": "0"}
    subprocess.run([sys.executable, "-c", "import sys\n" + SETUP, provider], env=env, cwd=ROOT, check=True,
                   stderr=subprocess.DEVNULL)
    port = free_port()
    server = subprocess.Popen([sys.executable, "-c", SERVE, str(ROOT), str(port)], env=env, cwd=ROOT,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(150):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.2)
    return f"http://127.0.0.1:{port}", data, server


# --------------------------------------------------------------------------- recording

def record(BASE: str, DATA: Path, OUT: Path, LANG: str) -> None:
    SAY_ = SAY[LANG]
    password = (DATA / "demo-password").read_text().strip()
    frames_dir = OUT / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frames, marks = [], []
    cursor = {"x": 640, "y": 500}
    EXPLORE = True               # a screenshot of each step, to read before keeping a take

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--force-device-scale-factor=2"])
        ctx = browser.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, device_scale_factor=2,
                                  color_scheme="light", locale="zh-CN" if LANG == "zh" else "en-US",
                                  extra_http_headers={"Accept-Language": "zh-CN,zh" if LANG == "zh" else "en-US,en"})
        page = ctx.new_page()
        page.goto(f"{BASE}/login")
        page.fill("input[name=username]", "alex")
        page.fill("input[name=password]", password)
        page.press("input[name=password]", "Enter")
        page.wait_for_load_state("networkidle")
        if LANG == "zh":
            page.request.post(f"{BASE}/language", form={"language": "zh"}, headers={"Origin": BASE})
        # A fresh conversation, and the panel closed, before we start.
        page.evaluate("() => { try { localStorage.removeItem('bm-ai-open'); } catch (e) {} }")
        page.goto(f"{BASE}/colony")
        page.wait_for_load_state("networkidle")
        page.evaluate("() => document.querySelectorAll('dialog[open]').forEach(d => d.close())")
        page.evaluate(OVERLAY)

        def mark(name):
            marks.append({"name": name, "t": time.time()})

        def shot(name):
            if EXPLORE:
                page.screenshot(path=str(OUT / f"x-{name}.png"))

        def move_to(selector, dx=0.5, dy=0.5):
            box = page.locator(selector).first.bounding_box()
            x, y = box["x"] + box["width"] * dx, box["y"] + box["height"] * dy
            page.evaluate(f"__rec.move({x}, {y})")
            page.mouse.move(x, y, steps=8)
            cursor.update(x=x, y=y)
            page.wait_for_timeout(650)
            return x, y

        def click(selector, **kw):
            move_to(selector, **kw)
            page.evaluate("__rec.down()")
            page.locator(selector).first.click()

        sess = ctx.new_cdp_session(page)

        def on_frame(ev):
            n = len(frames)
            path = frames_dir / f"{n:05d}.jpg"
            path.write_bytes(base64.b64decode(ev["data"]))
            frames.append({"t": ev["metadata"]["timestamp"], "file": path.name})
            try:
                sess.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
            except Exception:
                pass

        sess.on("Page.screencastFrame", on_frame)
        sess.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": VIEW[0] * 2,
                                           "maxHeight": VIEW[1] * 2, "everyNthFrame": 1})
        page.evaluate("__rec.jump(700, 520)")
        page.wait_for_timeout(1400)
        mark("start")

        # 1. Open the panel with ⌘J.
        mark("open")
        page.evaluate("__rec.keys(['⌘', 'J'])")
        page.wait_for_timeout(450)
        page.keyboard.press("Meta+j")
        page.wait_for_timeout(700)
        page.evaluate("__rec.hide()")
        page.wait_for_timeout(1200)
        shot("open")

        def ask(text, done):
            before = page.locator(".ai-reply, .ai-proposal").count()
            done = done.replace("BEFORE", str(before))
            click(".ai-compose textarea")
            page.keyboard.type(text, delay=55)
            page.wait_for_timeout(350)
            click(".ai-compose .ai-send")
            mark("wait_start")
            page.wait_for_function(done, timeout=180_000, polling=200)
            mark("wait_end")
            page.wait_for_timeout(400)

        # 2. Ask a question.
        mark("ask")
        ask(SAY_[0], "() => document.querySelector('.ai-status').hidden && document.querySelectorAll('.ai-reply, .ai-proposal').length > BEFORE")
        page.wait_for_timeout(2600)
        shot("answer")

        # 3. Say what you did; approve the proposal.
        mark("propose")
        ask(SAY_[1], "() => document.querySelector('.ai-status').hidden && document.querySelector('.ai-proposal [data-do=approve]')")
        page.wait_for_timeout(1800)
        shot("proposal")
        mark("approve")
        click(".ai-proposal [data-do=approve]")
        page.wait_for_function("() => !document.querySelector('.ai-proposal [data-do=approve]')", timeout=30_000)
        page.wait_for_timeout(2200)
        shot("approved")

        # 4. History.
        mark("history")
        click(".ai-icon-btn[data-ai=history]")
        page.wait_for_timeout(2600)
        shot("history")
        mark("end")
        page.wait_for_timeout(300)
        sess.send("Page.stopScreencast")
        browser.close()

    (OUT / "frames.json").write_text(json.dumps(frames))
    (OUT / "marks.json").write_text(json.dumps(marks, indent=1))


# --------------------------------------------------------------------------- cutting

def font(lang: str, size: int):
    names = (["PingFang.ttc", "Hiragino Sans GB.ttc", "STHeiti Medium.ttc"] if lang == "zh"
             else ["HelveticaNeue.ttc", "Helvetica.ttc"])
    for root in ("/System/Library/Fonts", "/System/Library/AssetsV2", "/Library/Fonts"):
        for name in names:
            found = next(Path(root).rglob(name), None) if Path(root).exists() else None
            if found:
                return ImageFont.truetype(str(found), size)
    return ImageFont.load_default()


def cut(REC: Path, out_dir: Path, name: str, lang: str) -> list[float]:
    SRC = (2560, 1600)
    frames = json.loads((REC / "frames.json").read_text())
    marks = json.loads((REC / "marks.json").read_text())
    M = {}
    for m in marks:
        M.setdefault(m["name"], []).append(m["t"])
    t0, t_end = M["start"][0] - 1.0, M["end"][0] + 1.4
    waits = list(zip(M["wait_start"], M["wait_end"]))

    # Output time -> source time.
    segs, t = [], t0                             # (src_a, src_b, speed)
    for a, b in waits:
        segs += [(t, a, 1.0), (a, b, (b - a) / WAIT_OUT)]
        t = b
    segs.append((t, t_end, 1.0))

    def timeline():
        out = []
        for a, b, sp in segs:
            n = int(round((b - a) / sp * FPS))
            out += [(a + i / FPS * sp, sp > 1.01) for i in range(n)]
        return out

    def ease(x):
        return x * x * (3 - 2 * x)

    FULL = (1280, 800, 1.0)
    Z = 1.6                                       # 1600x1000 of the 2560x1600 frame: the panel and some page
    BOT = (2560 - 800, 1600 - 500, Z)
    TOP = (2560 - 800, 500, Z)
    o, h, p = M["open"][0], M["history"][0], M["propose"][0]
    w1 = M["wait_start"][0]
    keys = [(t0, FULL), (o + 2.0, FULL), (o + 3.0, BOT), (w1 + 0.2, BOT), (w1 + 1.4, TOP),
            (p, TOP), (p + 0.8, BOT), (h + 0.2, BOT), (h + 1.0, TOP), (t_end, TOP)]

    def cam(ts):
        for (ta, a), (tb, b) in zip(keys, keys[1:]):
            if ta <= ts <= tb:
                x = ease((ts - ta) / (tb - ta)) if tb > ta else 1
                return tuple(a[i] + (b[i] - a[i]) * x for i in range(3))
        return keys[-1][1]

    fnt = font(lang, 22)
    label = FAST[lang]

    def badge(img):
        d = ImageDraw.Draw(img, "RGBA")
        tw = d.textlength(label, font=fnt)
        x, y = 28, H - 70
        d.rounded_rectangle([x, y, x + tw + 64, y + 42], 21, fill=(17, 24, 39, 200))
        d.polygon([(x + 18, y + 13), (x + 28, y + 21), (x + 18, y + 29)], fill="white")
        d.polygon([(x + 28, y + 13), (x + 38, y + 21), (x + 28, y + 29)], fill="white")
        d.text((x + 48, y + 9), label, font=fnt, fill="white")

    ts_list = [f["t"] for f in frames]
    cache = {}

    def src_frame(ts):
        i = max(0, bisect.bisect_right(ts_list, ts) - 1)
        if i not in cache:
            cache.clear()
            cache[i] = Image.open(REC / "frames" / frames[i]["file"]).convert("RGB")
        return cache[i]

    out_dir.mkdir(parents=True, exist_ok=True)
    raw = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
           "-i", "-"]
    mp4 = subprocess.Popen(raw + ["-c:v", "libx264", "-preset", "slow", "-crf", "23", "-tune", "animation",
                                  "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_dir / f"{name}.mp4")],
                           stdin=subprocess.PIPE)
    tl = timeline()
    poster_at = None
    for n, (ts, fast) in enumerate(tl):
        cx, cy, z = cam(ts)
        cw, ch = SRC[0] / z, SRC[1] / z
        x0 = min(max(cx - cw / 2, 0), SRC[0] - cw)
        y0 = min(max(cy - ch / 2, 0), SRC[1] - ch)
        img = src_frame(ts).crop((round(x0), round(y0), round(x0 + cw), round(y0 + ch))).resize((W, H), Image.LANCZOS)
        if fast:
            badge(img)
        if poster_at is None and ts >= M["approve"][0] + 1.6:
            poster_at = n
            img.save(out_dir / f"{name}.webp", "WEBP", quality=86)
        mp4.stdin.write(img.tobytes())
    mp4.stdin.close()
    mp4.wait()
    print(f"wrote {name}.mp4: {len(tl) / FPS:.1f} s, {(out_dir / f'{name}.mp4').stat().st_size // 1024} KB")

    def out_time(x):
        o = 0.0
        for sa, sb, sp in segs:
            if x <= sa:
                break
            o += (min(x, sb) - sa) / sp
        return round(max(0.0, o - 0.2), 1)
    return [0.0] + [out_time(M[k][0]) for k in ("ask", "propose", "approve", "history")]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version")
    ap.add_argument("--lang", choices=["en", "zh"], action="append", help="default: both")
    ap.add_argument("--provider", default="claude_code", help="the model Alex uses (app/ai_settings.py PROVIDERS)")
    ap.add_argument("--out", default=str(ROOT / "app/static/whats-new"))
    ap.add_argument("--keep", action="store_true", help="keep the frames and a screenshot of each step")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="biomanager-whats-new-frames-"))
    for lang in args.lang or ["en", "zh"]:
        base, data, server = start_lab(args.provider)
        try:
            record(base, data, work / lang, lang)
        finally:
            server.terminate()
            shutil.rmtree(data.parent, ignore_errors=True)
        name = args.version + (".zh" if lang == "zh" else "")
        chapters = cut(work / lang, Path(args.out), name, lang)
        print(f"{lang} chapters (open, ask, say what you did, approve, history): {chapters}")
    if args.keep:
        print(f"frames in {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
