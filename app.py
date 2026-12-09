"""Rebecca Vload - ดาวน์โหลดวิดีโอ (MP4) / เสียง (MP3) จาก YouTube, Facebook, TikTok"""
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from flask import Flask, abort, jsonify, request, send_file, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
DL_DIR = BASE_DIR / "downloads"
DL_DIR.mkdir(exist_ok=True)

FILE_TTL_SECONDS = 60 * 60      # ลบไฟล์ที่ดาวน์โหลดแล้วหลัง 1 ชั่วโมง
MAX_CONCURRENT = 3              # จำนวนงานดาวน์โหลดพร้อมกันสูงสุด

ALLOWED_DOMAINS = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
    "tiktok.com": "TikTok",
}


def find_ffmpeg():
    path = os.environ.get("FFMPEG_PATH") or shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()

app = Flask(__name__, static_folder="static")
JOBS: dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
SLOTS = threading.Semaphore(MAX_CONCURRENT)


# ---------------------------------------------------------------- helpers
def detect_platform(url: str):
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    for domain, name in ALLOWED_DOMAINS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return None


def base_opts():
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "windowsfilenames": True,
    }
    if FFMPEG:
        opts["ffmpeg_location"] = FFMPEG
    return opts


def update_job(job_id, **fields):
    with JOBS_LOCK:
        JOBS[job_id].update(fields)


def build_download_opts(job_id, fmt, quality, out_dir):
    opts = base_opts()
    opts["outtmpl"] = str(out_dir / "%(title).80B.%(ext)s")

    def progress_hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            update_job(job_id, status="downloading",
                       progress=round(done / total * 100, 1) if total else None,
                       speed=d.get("speed"), eta=d.get("eta"))
        elif d["status"] == "finished":
            update_job(job_id, status="processing", progress=100)

    def pp_hook(d):
        if d["status"] == "started":
            update_job(job_id, status="processing")

    opts["progress_hooks"] = [progress_hook]
    opts["postprocessor_hooks"] = [pp_hook]

    if fmt == "mp3":
        opts["format"] = "bestaudio/best"
        if not FFMPEG:
            raise RuntimeError("ต้องมี ffmpeg เพื่อแปลงเป็น MP3")
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": str(quality or 192),
        }]
    else:  # mp4
        h = int(quality) if quality else 1080
        if FFMPEG:
            opts["format"] = (
                f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/"
                f"bv*[height<={h}]+ba/"
                f"b[height<={h}][ext=mp4]/b[height<={h}]/b"
            )
            opts["merge_output_format"] = "mp4"
        else:
            # ไม่มี ffmpeg รวมภาพ+เสียงไม่ได้ ใช้ไฟล์ที่รวมมาแล้ว
            opts["format"] = f"b[height<={h}][ext=mp4]/b[ext=mp4]/b"
    return opts


def run_job(job_id, url, fmt, quality):
    out_dir = DL_DIR / job_id
    out_dir.mkdir(exist_ok=True)
    with SLOTS:
        try:
            update_job(job_id, status="starting")
            opts = build_download_opts(job_id, fmt, quality, out_dir)
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            files = [p for p in out_dir.iterdir()
                     if p.is_file() and not p.name.endswith((".part", ".ytdl"))]
            if not files:
                raise RuntimeError("ไม่พบไฟล์หลังดาวน์โหลด")
            result = max(files, key=lambda p: p.stat().st_size)
            update_job(job_id, status="done", progress=100,
                       filename=result.name, filesize=result.stat().st_size)
        except Exception as e:  # noqa: BLE001
            msg = str(e).replace("\x1b[0;31mERROR:\x1b[0m ", "")
            update_job(job_id, status="error", error=msg[:500])


def cleanup_loop():
    while True:
        now = time.time()
        with JOBS_LOCK:
            expired = [jid for jid, j in JOBS.items()
                       if now - j["created"] > FILE_TTL_SECONDS]
            for jid in expired:
                JOBS.pop(jid, None)
        for d in DL_DIR.iterdir():
            if d.is_dir() and now - d.stat().st_mtime > FILE_TTL_SECONDS:
                shutil.rmtree(d, ignore_errors=True)
        time.sleep(300)


# ---------------------------------------------------------------- routes
@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(app.static_folder, "favicon.ico")


@app.post("/api/info")
def api_info():
    url = (request.json or {}).get("url", "").strip()
    platform = detect_platform(url)
    if not platform:
        return jsonify(error="รองรับเฉพาะลิงก์ YouTube, Facebook, TikTok"), 400
    try:
        with yt_dlp.YoutubeDL(base_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:  # noqa: BLE001
        return jsonify(error=f"ดึงข้อมูลไม่สำเร็จ: {str(e)[:300]}"), 400

    heights = sorted({f["height"] for f in info.get("formats", [])
                      if f.get("height") and f.get("vcodec") != "none"},
                     reverse=True)
    return jsonify(
        platform=platform,
        title=info.get("title"),
        uploader=info.get("uploader"),
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail"),
        heights=heights or [720],
    )


@app.post("/api/download")
def api_download():
    data = request.json or {}
    url = data.get("url", "").strip()
    fmt = data.get("format", "mp4")
    quality = data.get("quality")
    if not detect_platform(url):
        return jsonify(error="รองรับเฉพาะลิงก์ YouTube, Facebook, TikTok"), 400
    if fmt not in ("mp4", "mp3"):
        return jsonify(error="รูปแบบต้องเป็น mp4 หรือ mp3"), 400
    try:
        quality = int(quality) if quality else None
    except (TypeError, ValueError):
        return jsonify(error="คุณภาพไม่ถูกต้อง"), 400

    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {"id": job_id, "status": "queued", "progress": 0,
                        "format": fmt, "created": time.time()}
    threading.Thread(target=run_job, args=(job_id, url, fmt, quality),
                     daemon=True).start()
    return jsonify(job_id=job_id)


@app.get("/api/jobs/<job_id>")
def api_job(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return jsonify(error="ไม่พบงาน"), 404
        return jsonify(job)


@app.get("/api/files/<job_id>")
def api_file(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job or job.get("status") != "done":
        abort(404)
    path = (DL_DIR / job_id / job["filename"]).resolve()
    if DL_DIR.resolve() not in path.parents or not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=job["filename"])


@app.get("/api/health")
def health():
    return jsonify(ok=True, ffmpeg=bool(FFMPEG), yt_dlp=yt_dlp.version.__version__)


if __name__ == "__main__":
    threading.Thread(target=cleanup_loop, daemon=True).start()
    print(f"ffmpeg: {FFMPEG or 'ไม่พบ (MP3 และวิดีโอความละเอียดสูงจะใช้ไม่ได้)'}")
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), threaded=True)
