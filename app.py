"""Reel Remix — local web app.  Run:  python app.py   then open http://127.0.0.1:5000"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file, abort
from werkzeug.utils import secure_filename

import remix

ROOT = Path(__file__).parent
JOBS_DIR = ROOT / "jobs"
OUT_DIR = ROOT / "outputs"
JOBS_DIR.mkdir(exist_ok=True)
OUT_DIR.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024  # 1 GB uploads
JOBS: dict[str, dict] = {}


def _f(form, key, default=0.0):
    try:
        return float(form.get(key, default) or default)
    except ValueError:
        return default


def _b(form, key):
    return form.get(key) in ("on", "true", "1")


def _process(job_id: str, form: dict, uploads: dict[str, list[Path]], cookies: Path | None):
    job = JOBS[job_id]
    work = JOBS_DIR / job_id

    def log(msg):
        job["log"].append(msg)

    try:
        auth = remix.Auth(cookies_file=cookies, browser=form.get("browser") or None)

        # ---- audio
        job["stage"] = "Fetching audio"
        if uploads["audio_file"]:
            audio = uploads["audio_file"][0]
        elif form.get("audio_url", "").strip():
            audio = remix.fetch_audio(form["audio_url"].strip(), work / "audio", auth, log)
        else:
            raise remix.RemixError("Add an audio reel link or upload an audio/video file.")
        log(f"Audio: {audio.name} ({remix.probe_duration(audio):.1f}s)")

        # ---- visuals
        job["stage"] = "Fetching photography"
        visuals: list[Path] = []
        urls = [u.strip() for u in form.get("visual_urls", "").splitlines() if u.strip()]
        for n, url in enumerate(urls):
            got = remix.fetch_media(url, work / f"visual_{n}", auth, log)
            got = [g for g in got if remix.kind(g) in ("image", "video")]
            log(f"{url} → {len(got)} item(s)")
            visuals += got
        visuals += uploads["visual_files"]

        # ---- render
        job["stage"] = "Rendering"
        st = remix.CaptionStyle(
            font=form.get("font") or "Helvetica Neue",
            size=int(_f(form, "size", 46)),
            color=form.get("color") or "#FFFFFF",
            opacity=_f(form, "opacity", 90) / 100,
            position=form.get("position", "bottom"),
            margin=int(_f(form, "margin", 260)),
            uppercase=_b(form, "uppercase"),
            italic=_b(form, "italic"),
            bold=_b(form, "bold"),
            letter_spacing=_f(form, "letter_spacing", 1),
            shadow=_f(form, "shadow", 1.5),
            box=_b(form, "box"),
            fade_ms=int(_f(form, "fade_ms", 400)),
        )
        opt = remix.Options(
            audio_start=remix.parse_time(form.get("audio_start") or "0"),
            max_duration=_f(form, "max_duration", 0),
            seconds_per_item=_f(form, "seconds_per_item", 0),
            fit=form.get("fit", "fill"),
            ken_burns=_b(form, "ken_burns"),
            crossfade=_f(form, "crossfade", 0.4),
            audio_fade=_f(form, "audio_fade", 1.0),
            shuffle=_b(form, "shuffle"),
            captions=form.get("captions", ""),
            style=st,
        )
        out = OUT_DIR / f"remix_{time.strftime('%Y%m%d_%H%M%S')}_{job_id[:6]}.mp4"
        remix.build(audio, visuals, work, out, opt, log)
        job.update(status="done", stage="Done", output=out.name)
    except remix.RemixError as e:
        job.update(status="error", error=str(e))
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=f"{e}\n{traceback.format_exc()[-1500:]}")


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/remix")
def start():
    job_id = uuid.uuid4().hex
    work = JOBS_DIR / job_id
    (work / "uploads").mkdir(parents=True)
    uploads: dict[str, list[Path]] = {"audio_file": [], "visual_files": []}
    for key in uploads:
        for n, f in enumerate(request.files.getlist(key)):
            if f and f.filename:
                p = work / "uploads" / f"{key}_{n}_{secure_filename(f.filename)}"
                f.save(p)
                uploads[key].append(p)
    cookies = None
    cf = request.files.get("cookies")
    if cf and cf.filename:
        cookies = work / "cookies.txt"
        cf.save(cookies)
    JOBS[job_id] = {"status": "running", "stage": "Starting", "log": [], "output": None,
                    "error": None}
    threading.Thread(target=_process, args=(job_id, request.form.to_dict(), uploads, cookies),
                     daemon=True).start()
    return jsonify(id=job_id)


@app.get("/api/jobs/<job_id>")
def status(job_id):
    job = JOBS.get(job_id) or abort(404)
    return jsonify(job)


@app.get("/outputs/<name>")
def output(name):
    p = OUT_DIR / secure_filename(name)
    if not p.exists():
        abort(404)
    return send_file(p, as_attachment=request.args.get("dl") == "1")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
