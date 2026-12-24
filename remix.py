"""Core pipeline: fetch reels/posts, then build a 9:16 video from
one reel's audio + other creators' photos/clips, with burned-in captions."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
AUDIO_EXT = {".m4a", ".mp3", ".aac", ".wav", ".ogg", ".opus", ".flac"}

W, H, FPS = 1080, 1920, 30


class RemixError(Exception):
    pass


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def run(cmd: list[str], log, cwd: Path | None = None) -> str:
    log("$ " + " ".join(str(c) for c in cmd[:6]) + (" …" if len(cmd) > 6 else ""))
    p = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = "\n".join((p.stderr or p.stdout).strip().splitlines()[-12:])
        raise RemixError(f"{Path(str(cmd[0])).name} failed:\n{tail}")
    return p.stdout


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)], capture_output=True, text=True).stdout
    try:
        return float(json.loads(out)["format"]["duration"])
    except Exception:
        return 0.0


def has_audio(path: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
         "stream=index", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return bool(out.strip())


def kind(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return None


def parse_time(s: str) -> float:
    """'1:05.5' -> 65.5 ; '12' -> 12"""
    s = s.strip()
    parts = s.split(":")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


# --------------------------------------------------------------------------
# downloading
# --------------------------------------------------------------------------

@dataclass
class Auth:
    cookies_file: Path | None = None
    browser: str | None = None  # e.g. "chrome", "firefox", "safari"

    def ytdlp(self) -> list[str]:
        if self.cookies_file:
            return ["--cookies", str(self.cookies_file)]
        if self.browser:
            return ["--cookies-from-browser", self.browser]
        return []

    def gallerydl(self) -> list[str]:
        if self.cookies_file:
            return ["--cookies", str(self.cookies_file)]
        if self.browser:
            return ["--cookies-from-browser", self.browser]
        return []


def _natural(p: Path):
    """Sort "post_2.jpg" before "post_10.jpg", so a photo dump keeps its order."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(p))]


def _new_files(folder: Path, before: set[Path]) -> list[Path]:
    return sorted((p for p in folder.rglob("*") if p.is_file() and p not in before
                   and kind(p) is not None), key=_natural)


def fetch_media(url: str, dest: Path, auth: Auth, log) -> list[Path]:
    """Download every image/video in a reel or carousel post."""
    dest.mkdir(parents=True, exist_ok=True)
    before = set(dest.rglob("*"))
    errors = []
    # gallery-dl handles carousels of photos (yt-dlp can't do image posts)
    if shutil.which("gallery-dl"):
        try:
            run(["gallery-dl", *auth.gallerydl(), "-D", dest, url], log)
            files = _new_files(dest, before)
            if files:
                return files
        except RemixError as e:
            errors.append(str(e))
    try:
        run(["yt-dlp", *auth.ytdlp(), "--no-playlist", "-f", "bv*+ba/b",
             "--merge-output-format", "mp4", "-o", str(dest / "%(id)s.%(ext)s"), url], log)
        files = _new_files(dest, before)
        if files:
            return files
    except RemixError as e:
        errors.append(str(e))
    raise RemixError(
        f"Couldn't download {url}. Instagram often requires you to be logged in: "
        "pick the browser you're logged in with ('Use my Instagram login from'), or upload a cookies.txt in the classic view.\n\n"
        + "\n\n".join(errors))


def fetch_audio(url: str, dest: Path, auth: Auth, log) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    before = set(dest.rglob("*"))
    try:
        run(["yt-dlp", *auth.ytdlp(), "--no-playlist", "-f", "ba/b",
             "-o", str(dest / "audio_src.%(ext)s"), url], log)
        files = _new_files(dest, before)
    except RemixError:
        files = fetch_media(url, dest, auth, log)
    for f in files:
        if kind(f) in ("audio", "video") and has_audio(f):
            return f
    raise RemixError(f"No audio track found in {url}")


# --------------------------------------------------------------------------
# captions (ASS)
# --------------------------------------------------------------------------

@dataclass
class CaptionStyle:
    font: str = "Helvetica Neue"
    size: int = 46                # px on a 1080x1920 canvas
    color: str = "#FFFFFF"
    opacity: float = 0.9          # 0..1
    position: str = "bottom"      # top | center | bottom
    margin: int = 260             # vertical margin from edge (px)
    uppercase: bool = False
    italic: bool = False
    bold: bool = False
    letter_spacing: float = 1.0
    shadow: float = 1.5           # soft drop shadow depth
    outline: float = 0.0
    box: bool = False             # translucent box behind text
    fade_ms: int = 400


def _ass_color(hex_color: str, opacity: float) -> str:
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    alpha = round((1 - max(0.0, min(1.0, opacity))) * 255)
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


TIMED = re.compile(r"^\s*\[?\s*([\d:.]+)\s*-\s*([\d:.]+)\s*\]?\s*[|]?\s*(.*)$")


def parse_captions(text: str, duration: float) -> list[tuple[float, float, str]]:
    """Lines may be timed ("0:02-0:05 text" / "[2-5] text") or plain.
    Plain lines are spread evenly across the video."""
    lines = [l for l in (text or "").splitlines() if l.strip()]
    timed, plain = [], []
    for l in lines:
        m = TIMED.match(l)
        if m and m.group(3).strip():
            try:
                timed.append((parse_time(m.group(1)), parse_time(m.group(2)), m.group(3).strip()))
                continue
            except ValueError:
                pass
        plain.append(l.strip())
    if plain and not timed:
        slot = duration / len(plain)
        gap = min(0.3, slot * 0.1)
        timed = [(i * slot + gap, (i + 1) * slot - gap, t) for i, t in enumerate(plain)]
    elif plain:  # mixed: append untimed lines after the last timed one
        start = max(e for _, e, _ in timed)
        slot = max(0.5, (duration - start) / len(plain))
        timed += [(start + i * slot, start + (i + 1) * slot, t) for i, t in enumerate(plain)]
    return [(s, min(e, duration), t) for s, e, t in timed if s < duration and e > s]


def write_ass(path: Path, captions, st: CaptionStyle):
    align = {"top": 8, "center": 5, "bottom": 2}.get(st.position, 2)
    primary = _ass_color(st.color, st.opacity)
    back = _ass_color("#000000", 0.45 if st.box else 0.55 * st.opacity)
    outline_col = _ass_color("#000000", 0.6 * st.opacity)
    border_style = 3 if st.box else 1
    outline = 14 if st.box else st.outline
    shadow = 0 if st.box else st.shadow
    if st.box:
        outline_col = back
    style = (f"Style: Cap,{st.font},{st.size},{primary},{primary},{outline_col},{back},"
             f"{-1 if st.bold else 0},{-1 if st.italic else 0},0,0,100,100,"
             f"{st.letter_spacing},0,{border_style},{outline},{shadow},{align},90,90,"
             f"{st.margin if align != 5 else 0},1")
    events = []
    for s, e, t in captions:
        t = t.upper() if st.uppercase else t
        # literal "\n" or " / " in the text = line break
        t = t.replace("{", "(").replace("}", ")").replace("\\n", "\\N").replace(" / ", "\\N")
        fx = f"{{\\fad({st.fade_ms},{st.fade_ms})}}" if st.fade_ms else ""
        events.append(f"Dialogue: 0,{_ass_time(s)},{_ass_time(e)},Cap,,0,0,0,,{fx}{t}")
    path.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n"
        "WrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        f"MarginV, Encoding\n{style}\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n" + "\n".join(events) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------

@dataclass
class Options:
    audio_start: float = 0.0
    max_duration: float = 0.0       # 0 = full audio
    seconds_per_item: float = 0.0   # 0 = spread visuals evenly over audio
    fit: str = "fill"               # fill (crop) | fit (blurred background)
    ken_burns: bool = True
    crossfade: float = 0.4
    audio_fade: float = 1.0
    shuffle: bool = False
    captions: str = ""
    style: CaptionStyle = field(default_factory=CaptionStyle)


def _frame_filter(fit: str) -> str:
    if fit == "fit":
        return (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},boxblur=30:3,eq=brightness=-0.08[bg];"
                f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2")
    return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"


def make_segment(src: Path, out: Path, dur: float, idx: int, opt: Options, log):
    frames = max(1, round(dur * FPS))
    base = _frame_filter(opt.fit)
    if kind(src) == "image":
        if opt.ken_burns:
            # render at 2x then slowly zoom; alternate zoom-in / zoom-out
            z = "1+0.08*on/{n}" if idx % 2 == 0 else "1.08-0.08*on/{n}"
            z = z.format(n=frames)
            vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
                  if opt.fit == "fill" else f"{base},scale={W*2}:{H*2},")
            vf += (f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                   f":d={frames}:s={W}x{H}:fps={FPS}")
        else:
            vf = f"{base},fps={FPS}"
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", src, "-t", f"{dur:.3f}"]
    else:
        vf = f"{base},fps={FPS}"
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", src, "-t", f"{dur:.3f}", "-an"]
    cmd += ["-filter_complex", f"[0:v]{vf},setsar=1,format=yuv420p[v]", "-map", "[v]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-r", str(FPS), out]
    run(cmd, log)


def build(audio_src: Path, visuals: list[Path], work: Path, out: Path,
          opt: Options, log) -> Path:
    if not visuals:
        raise RemixError("No photos/videos to use.")
    visuals = [v for v in visuals if kind(v) in ("image", "video")]
    if opt.shuffle:
        import random
        random.shuffle(visuals)

    total = probe_duration(audio_src) - opt.audio_start
    if total <= 0:
        raise RemixError("Audio start is past the end of the audio.")
    if opt.max_duration > 0:
        total = min(total, opt.max_duration)
    log(f"Output length: {total:.1f}s from {len(visuals)} visual(s)")

    per = opt.seconds_per_item or total / len(visuals)
    per = max(per, 1.0)
    fade = min(opt.crossfade, per / 3) if opt.crossfade > 0 else 0.0

    # sequence of (source, duration) until the audio is covered
    seq, t, i = [], 0.0, 0
    while t < total - 0.05:
        d = min(per, total - t)
        seq.append((visuals[i % len(visuals)], d))
        t += d
        i += 1
    if len(seq) > 1 and seq[-1][1] < 0.6:  # fold a tiny tail into the previous shot
        src, d = seq.pop()
        seq[-1] = (seq[-1][0], seq[-1][1] + d)

    segs = []
    for n, (src, d) in enumerate(seq):
        seg = work / f"seg_{n:03d}.mp4"
        extra = fade if n < len(seq) - 1 else 0.0
        log(f"Segment {n+1}/{len(seq)}: {src.name} ({d:.1f}s)")
        make_segment(src, seg, d + extra, n, opt, log)
        segs.append((seg, d + extra))

    # join segments
    joined = work / "joined.mp4"
    if len(segs) == 1:
        shutil.copy(segs[0][0], joined)
    elif fade > 0:
        inputs, chain, prev, offset = [], [], "[0:v]", 0.0
        for n, (seg, d) in enumerate(segs):
            inputs += ["-i", seg]
        for n in range(1, len(segs)):
            offset += segs[n - 1][1] - fade
            label = f"[x{n}]"
            chain.append(f"{prev}[{n}:v]xfade=transition=fade:duration={fade:.3f}"
                         f":offset={offset:.3f}{label}")
            prev = label
        run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(chain), "-map", prev,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
             joined], log)
    else:
        lst = work / "list.txt"
        lst.write_text("".join(f"file '{s.name}'\n" for s, _ in segs))
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst.name, "-c", "copy",
             joined.name], log, cwd=work)

    # captions + audio
    caps = parse_captions(opt.captions, total)
    vf = "null"
    if caps:
        write_ass(work / "captions.ass", caps, opt.style)
        fonts = Path(__file__).parent / "fonts"
        vf = "ass=captions.ass" + (f":fontsdir={fonts}" if fonts.is_dir() else "")
    af = []
    if opt.audio_fade > 0:
        f = min(opt.audio_fade, total / 4)
        af = [f"afade=t=in:d={min(0.3, f):.2f}",
              f"afade=t=out:st={max(0, total - f):.2f}:d={f:.2f}"]
    run(["ffmpeg", "-y", "-i", joined.name, "-ss", f"{opt.audio_start:.3f}", "-i", audio_src,
         "-t", f"{total:.3f}", "-map", "0:v", "-map", "1:a",
         "-vf", vf, *(["-af", ",".join(af)] if af else []),
         "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest",
         str(out.resolve())], log, cwd=work)
    log(f"Done → {out.name}")
    return out
