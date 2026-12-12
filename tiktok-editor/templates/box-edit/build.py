"""Box edit: scenes in a rounded box on black, grain look, cuts on the song's beat.

Usage: python3 build.py <project_dir> [--render] [--preview SECONDS]

<project_dir> holds edit.json, the clips it names and the song. Output goes to <project_dir>/out/.
See README.md next to this file for the edit.json fields.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE.parent.parent / "vendor"
W, H, FPS = 1080, 1920, 30
LYRIC_OPACITY = 0.9  # lyrics stay a touch see-through so they sit in the picture

DEFAULTS = {
    "song": None, "song_start": 0.0, "bpm": None, "cut_every_beats": 4,
    "fade_in": 0.6, "fade_out": 1.5, "music_volume": 1.0,
    "look": {"grain": 0.6, "fade": 0.35, "saturation": 0.6, "warmth": 0.35, "vignette": 0.5},
    "box": {"width": 0.9, "aspect": 1.2, "radius": 66, "y": 0.5},
    "zoom": 0.04,
    "clips": [], "captions": [],
}


def run(cmd):
    subprocess.run(cmd, check=True)


def probe(path, entries):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries,
                          "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True).stdout
    return out.split()


def merge(base, over):
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def beat_times(cfg, proj, need):
    """Beat times (seconds from the video's start) covering at least `need` seconds."""
    if cfg["song"]:
        import librosa
        y, sr = librosa.load(str(proj / cfg["song"]), sr=22050, offset=cfg["song_start"], duration=need + 10)
        tempo, frames = librosa.beat.beat_track(y=y, sr=sr)
        beats = [float(t) for t in librosa.frames_to_time(frames, sr=sr)]
        bpm = float(tempo[0] if hasattr(tempo, "__len__") else tempo)
        if cfg["bpm"]:
            bpm = float(cfg["bpm"])
        if beats:
            # Start on the first beat, then extend on the grid past the song's detected beats.
            step = 60.0 / bpm
            while beats[-1] < need + 1:
                beats.append(beats[-1] + step)
            return [b - beats[0] for b in beats], bpm, beats[0]
    bpm = float(cfg["bpm"] or 100)
    step = 60.0 / bpm
    return [i * step for i in range(int(need / step) + 3)], bpm, 0.0


def grade_filter(look, bw, bh, fx=0.5, fy=0.5):
    g = look
    noise = int(10 + 40 * g["grain"])
    lift = 0.02 + 0.14 * g["fade"]
    top = 1.0 - 0.10 * g["fade"]
    warm = g["warmth"]
    return (
        f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh}:(iw-{bw})*{fx}:(ih-{bh})*{fy},fps={FPS},"
        f"eq=saturation={g['saturation']}:contrast=1.08:gamma=1.03,"
        f"curves=all='0/{lift:.3f} 0.5/0.48 1/{top:.3f}',"
        f"colorbalance=rs={0.06 * warm:.3f}:bs={-0.06 * warm:.3f}:rh={0.04 * warm:.3f}:bh={-0.03 * warm:.3f},"
        f"noise=alls={noise}:allf=t+u,"
        f"vignette=angle=PI/{6 - 2.5 * g['vignette']:.2f},format=yuv420p"
    )


def tonemap_if_hdr(path):
    trc = probe(path, "stream=color_transfer")
    if trc and trc[0] in ("arib-std-b67", "smpte2084"):
        return ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=tonemap=mobius:desat=0,"
                "zscale=t=bt709:m=bt709:r=tv,")
    return ""


_BARS = {}


def bars_crop(path, at):
    """Crop filter that removes black letterbox/pillarbox bars baked into the source, or ''."""
    key = (str(path), round(at))
    if key not in _BARS:
        log = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(max(0, at)), "-i", str(path), "-t", "3", "-an",
                              "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        found = [m for m in log.split() if m.startswith("crop=")]
        w, h = (int(v) for v in probe(path, "stream=width,height"))
        crop = found[-1] if found else ""
        if crop:
            cw, ch = (int(v) for v in crop[5:].split(":")[:2])
            cx, cy = (int(v) for v in crop[5:].split(":")[2:4])
            centered = abs(cx - (w - cw) / 2) <= 8 and abs(cy - (h - ch) / 2) <= 8
            if (cw >= w - 4 and ch >= h - 4) or cw * ch < 0.6 * w * h or not centered:  # no bars, or a dark scene
                crop = ""
        _BARS[key] = crop + "," if crop else ""
    return _BARS[key]


def main():
    proj = Path(sys.argv[1]).resolve()
    render = "--render" in sys.argv
    preview = float(sys.argv[sys.argv.index("--preview") + 1]) if "--preview" in sys.argv else None
    cfg = merge(DEFAULTS, json.loads((proj / "edit.json").read_text(encoding="utf-8")))
    out = proj / "out"
    work = out / "work"
    clip_dir = out / "clip"
    for d in (work, clip_dir / "assets" / "fonts"):
        d.mkdir(parents=True, exist_ok=True)

    box = cfg["box"]
    bw = int(W * box["width"]) // 2 * 2
    bh = int(bw / box["aspect"]) // 2 * 2
    bx, by = (W - bw) // 2, int(H * box["y"] - bh / 2)

    # Beats decide every cut: each clip lasts a whole number of beats.
    counts = [int(c.get("beats", cfg["cut_every_beats"])) for c in cfg["clips"]]
    rough = sum(counts) * 60.0 / float(cfg["bpm"] or 100) + 5
    beats, bpm, offset = beat_times(cfg, proj, rough * 1.5)
    spans, k = [], 0
    for n in counts:
        spans.append((beats[k], beats[k + n]))
        k += n
    total = spans[-1][1] if spans else 0.0
    if preview:
        total = min(total, preview)

    # Clips: trim, tone-map if HDR, fill the box, grade + grain. Each shot stays its own file, so it is its own
    # clip on the Studio timeline (trim, move, swap) instead of one baked track.
    shots_dir = clip_dir / "assets" / "shots"
    shutil.rmtree(shots_dir, ignore_errors=True)
    shots_dir.mkdir(parents=True)
    for i, (c, (a, b)) in enumerate(zip(cfg["clips"], spans)):
        if a >= total:
            break
        dur = round(min(b, total) - a, 3)
        src = proj / c["file"]
        speed = float(c.get("speed", 1.0))
        # "zoom_in" > 1 crops into the shot; "focus" [x, y] (0..1) picks where, e.g. one character in a two-shot.
        zi = float(c.get("zoom_in", 1.0))
        fx, fy = c.get("focus", [0.5, 0.5])
        crop = f"crop=iw/{zi}:ih/{zi}:(iw-iw/{zi})*{fx}:(ih-ih/{zi})*{fy}," if zi > 1.0 else ""
        # Dark scenes can fool bar detection; "bars": false on a clip skips it.
        bars = bars_crop(src, float(c.get("in", 0))) if c.get("bars", True) else ""
        vf = (tonemap_if_hdr(src) + bars + (f"setpts=PTS/{speed}," if speed != 1.0 else "")
              + crop + grade_filter(cfg["look"], bw, bh, *((0.5, 0.5) if zi > 1.0 else (fx, fy))) + ",setsar=1")
        run(["ffmpeg", "-v", "error", "-y", "-ss", str(c.get("in", 0)), "-i", str(src), "-t", str(dur * speed),
             "-an", "-vf", vf, "-t", str(dur), "-c:v", "libx264", "-preset", "medium", "-crf", "15",
             "-movflags", "+faststart", str(shots_dir / f"shot_{i + 1:02d}.mp4")])
    stale = clip_dir / "assets" / "aroll.mp4"
    if stale.exists():
        stale.unlink()

    # Music: from song_start, aligned so the first beat lands on the first cut.
    has_music = bool(cfg["song"])
    if has_music:
        run(["ffmpeg", "-v", "error", "-y", "-ss", str(cfg["song_start"] + offset), "-i", str(proj / cfg["song"]),
             "-t", str(total), "-af",
             f"afade=t=in:d={cfg['fade_in']},afade=t=out:st={max(0, total - cfg['fade_out'])}:d={cfg['fade_out']},"
             f"volume={cfg['music_volume']},loudnorm=I=-14:TP=-1.5:LRA=11",
             "-ar", "48000", "-ac", "2", str(clip_dir / "assets" / "music.wav")])

    shutil.copy(VENDOR / "gsap.min.js", clip_dir / "assets")
    for name in ("inter-tight-latin-900-italic.woff2", "inter-tight-latin-800-italic.woff2", "rubik-hebrew-900-normal.woff2",
                 "rubik-hebrew-700-normal.woff2"):
        shutil.copy(VENDOR / "fonts" / name, clip_dir / "assets" / "fonts")
    (clip_dir / "index.html").write_text(page(cfg, spans, total, bw, bh, bx, by, has_music, 60.0 / bpm), encoding="utf-8")
    for name in ("hyperframes.json", "meta.json", "package.json"):
        if not (clip_dir / name).exists():
            (clip_dir / name).write_text(TEMPLATE_FILES[name], encoding="utf-8")
    (out / "timeline.txt").write_text(
        f"BPM {bpm:.1f}\n" + "".join(f"{i + 1:>2}. {c['file']:<28} {a:6.2f}s → {min(b, total):6.2f}s  (from {c.get('in', 0)}s in the clip)\n"
                                     for i, (c, (a, b)) in enumerate(zip(cfg["clips"], spans)) if a < total),
        encoding="utf-8")
    print((out / "timeline.txt").read_text(encoding="utf-8"))

    if render:
        subprocess.run(["npx", "hyperframes", "render", "--sdr", "--quality", "delivery", "-o", str(out / "final.mp4")],
                       cwd=clip_dir, check=True)
        run(["ffmpeg", "-v", "error", "-y", "-i", str(out / "final.mp4"), "-an", "-c", "copy", str(out / "final_no_music.mp4")])
        print(f"rendered {out / 'final.mp4'}")


def page(cfg, spans, total, bw, bh, bx, by, has_music, beat):
    radius = cfg["box"]["radius"]
    z = cfg["zoom"]
    js, caps = [], []
    # A slow push on every shot, alternating in and out, so still shots keep breathing.
    shots = []
    for i, (a, b) in enumerate(spans):
        if a >= total:
            break
        d = min(b, total) - a
        frm, to = (1.0, 1.0 + z) if i % 2 == 0 else (1.0 + z, 1.0)
        shots.append(f'<div class="shot" id="shot{i + 1}"><video id="v{i + 1}" class="clip" src="assets/shots/shot_{i + 1:02d}.mp4" '
                     f'muted playsinline data-start="{a:.3f}" data-duration="{d:.3f}" data-track-index="0"></video></div>')
        js.append(f'tl.fromTo("#shot{i + 1}", {{ scale: {frm} }}, {{ scale: {to}, duration: {d:.3f}, ease: "none" }}, {a:.3f});')
    for ci, cap in enumerate(cfg["captions"]):
        at, dur = float(cap["at"]), float(cap.get("dur", 2.5))
        if at >= total:
            continue
        cid = f"cap{ci}"
        wids = []
        if "text" in cap:
            # Lyric line: one calm line along the bottom of the box. Words arrive one after another on the
            # song's timing, out of a soft blur, slightly see-through; the line dissolves back into blur.
            text = cap["text"]
            rtl = any("\u0590" <= ch <= "\u05ff" for ch in text)
            words = text.split()
            times = cap.get("times") or [at + min(beat / 2, dur * 0.6 / max(1, len(words))) * k for k in range(len(words))]
            spans_html = []
            for k, w in enumerate(words):
                wid = f"c{ci}w{k}"
                wids.append(wid)
                spans_html.append(f'<span id="{wid}" class="w">{w}</span>')
                js.append(f'tl.fromTo("#{wid}", {{ opacity: 0, y: 10, filter: "blur(10px)" }}, '
                          f'{{ opacity: {LYRIC_OPACITY}, y: 0, filter: "blur(0px)", duration: 0.5, ease: "power2.out" }}, {float(times[k]):.3f});')
            out_at = at + dur - 0.45 - 0.05 * (len(wids) - 1)
            for k, wid in enumerate(wids):
                js.append(f'tl.to("#{wid}", {{ opacity: 0, filter: "blur(8px)", duration: 0.45, ease: "power1.in" }}, '
                          f'{max(float(times[k]) + 0.5, out_at + 0.05 * k):.3f});')
            # Long lines get a smaller size so they stay on one line; any wrap grows upward from the bottom.
            size = 60 if len(text) <= 22 else max(40, int(60 * 22 / len(text)))
            caps.append(f'<div id="{cid}" class="clip cap lyric" style="font-size: {size}px;" dir="{"rtl" if rtl else "ltr"}" data-start="{at:.3f}" '
                        f'data-duration="{dur:.3f}" data-track-index="2">{" ".join(spans_html)}</div>')
            continue
        lines = []
        for li, line in enumerate(cap["lines"]):
            big = line.startswith("*") and line.endswith("*")
            text = line.strip("*")
            rtl = any("\u0590" <= ch <= "\u05ff" for ch in text)
            words = []
            for w in text.split():
                wid = f"c{ci}w{len(wids)}"
                wids.append(wid)
                words.append(f'<span id="{wid}" class="w">{w}</span>')
            lines.append(f'<div class="line {"big" if big else "small"}" dir="{"rtl" if rtl else "ltr"}">{" ".join(words)}</div>')
        # Words arrive out of a blur, one after another, and dissolve back into blur on the way out.
        stagger, inn, out = 0.12, 0.55, 0.5
        out_at = at + dur - out - stagger * (len(wids) - 1)
        for k, wid in enumerate(wids):
            js.append(f'tl.fromTo("#{wid}", {{ opacity: 0, scale: 1.08, filter: "blur(14px)" }}, '
                      f'{{ opacity: 1, scale: 1, filter: "blur(0px)", duration: {inn}, ease: "power2.out" }}, {at + stagger * k:.3f});')
            js.append(f'tl.to("#{wid}", {{ opacity: 0, scale: 0.97, filter: "blur(12px)", duration: {out}, ease: "power2.in" }}, '
                      f'{max(at + stagger * k + inn, out_at + stagger * k):.3f});')
        caps.append(f'<div id="{cid}" class="clip cap" data-start="{at:.3f}" data-duration="{dur:.3f}" data-track-index="2">{"".join(lines)}</div>')
    music = (f'<audio id="music" class="clip" src="assets/music.wav" data-start="0" data-duration="{total:.3f}" '
             f'data-track-index="5" data-volume="1"></audio>') if has_music else ""
    return f"""<!doctype html>
<html>
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width={W}, height={H}" />
    <script src="assets/gsap.min.js"></script>
    <style>
      @font-face {{ font-family: "Cap"; font-weight: 900; font-style: italic; src: url(assets/fonts/inter-tight-latin-900-italic.woff2) format("woff2"); }}
      @font-face {{ font-family: "Cap"; font-weight: 800; font-style: italic; src: url(assets/fonts/inter-tight-latin-800-italic.woff2) format("woff2"); }}
      @font-face {{ font-family: "CapHe"; font-weight: 900; src: url(assets/fonts/rubik-hebrew-900-normal.woff2) format("woff2"); }}
      @font-face {{ font-family: "CapHe"; font-weight: 800; src: url(assets/fonts/rubik-hebrew-700-normal.woff2) format("woff2"); }}
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ width: {W}px; height: {H}px; overflow: hidden; background: #000; }}
      #root {{ position: absolute; inset: 0; background: #000; }}
      #box {{ position: absolute; left: {bx}px; top: {by}px; width: {bw}px; height: {bh}px; border-radius: {radius}px; overflow: hidden; clip-path: inset(0 round {radius}px); isolation: isolate; background: #000; }}
      .shot {{ position: absolute; inset: 0; }}
      .shot video {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}
      .cap {{ position: absolute; left: {bx}px; width: {bw}px; top: {by + int(bh * 0.52)}px; text-align: center; overflow: visible; }}
      .line {{ font-family: "Cap", "CapHe", sans-serif; font-style: italic; color: #fff; line-height: 0.86; letter-spacing: -0.01em;
               text-shadow: 0 4px 18px rgba(0,0,0,.55); }}
      .line.small {{ font-weight: 800; font-size: 58px; }}
      .line.big {{ font-weight: 900; font-size: 150px; letter-spacing: -0.03em; }}
      .line.big .w {{ background: linear-gradient(180deg, #ffffff 0%, #e6e6e6 45%, #8d8d8d 100%); -webkit-background-clip: text; background-clip: text;
                     color: transparent; text-shadow: none; filter: drop-shadow(0 6px 14px rgba(0,0,0,.5)); }}
      .w {{ display: inline-block; margin: 0 6px; padding: 0 0.06em; }}
      .line[dir="rtl"] {{ font-family: "CapHe", "Cap", sans-serif; font-style: normal; letter-spacing: 0; }}
      .lyric {{ top: auto; bottom: {H - (by + int(bh * 0.92))}px; left: {bx + int(bw * 0.04)}px; width: {int(bw * 0.92)}px; white-space: nowrap; font-family: "CapHe", "Cap", sans-serif;
                font-weight: 800; font-size: 60px; line-height: 1.15; color: #fff; text-shadow: 0 2px 16px rgba(0,0,0,.55); }}
      .lyric .w {{ margin: 0 4px; }}
      .black {{ position: absolute; inset: 0; background: #000; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{total:.3f}" data-width="{W}" data-height="{H}">
      <div id="box">
        {"".join(shots)}
      </div>
      {"".join(caps)}
      <div id="fadein" class="clip black" data-start="0" data-duration="{cfg['fade_in']:.3f}" data-track-index="6"></div>
      <div id="fadeout" class="clip black" data-start="{max(0, total - cfg['fade_out']):.3f}" data-duration="{cfg['fade_out']:.3f}" data-track-index="6"></div>
      {music}
    </div>
    <script>
      const tl = gsap.timeline({{ paused: true }});
      tl.fromTo("#fadein", {{ opacity: 1 }}, {{ opacity: 0, duration: {cfg['fade_in']:.3f}, ease: "power2.out" }}, 0);
      tl.fromTo("#fadeout", {{ opacity: 0 }}, {{ opacity: 1, duration: {cfg['fade_out']:.3f}, ease: "power2.in" }}, {max(0, total - cfg['fade_out']):.3f});
      {chr(10).join("      " + j for j in js)}
      window.__timelines["main"] = tl;
    </script>
  </body>
</html>
"""


TEMPLATE_FILES = {
    "hyperframes.json": json.dumps({"$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                                    "paths": {"blocks": "compositions", "components": "compositions/components", "assets": "assets"},
                                    "media": {"autoProxy": True}}, indent=2),
    "meta.json": json.dumps({"id": "box-edit", "name": "box-edit"}, indent=2),
    "package.json": json.dumps({"name": "box-edit", "private": True}, indent=2),
}

if __name__ == "__main__":
    main()
