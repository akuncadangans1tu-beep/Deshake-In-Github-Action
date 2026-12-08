"""Shared helpers: fetch input, normalize, probe, mux, report."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = os.environ.get("FFMPEG_BIN", "ffmpeg")
FFPROBE = os.environ.get("FFPROBE_BIN", "ffprobe")


def log(msg):
    print(msg, flush=True)


def run(cmd, cwd=None, check=True, capture=False, timeout=None):
    cmd = [str(c) for c in cmd]
    log("+ " + " ".join(cmd))
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        text=True,
        errors="replace",
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if capture and proc.stdout:
        log(proc.stdout[-8000:])
    if check and proc.returncode != 0:
        raise RuntimeError("command failed (exit %s): %s" % (proc.returncode, " ".join(cmd)))
    return proc


def probe(path) -> dict:
    p = subprocess.run(
        [FFPROBE, "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, errors="replace",
    )
    if p.returncode != 0:
        raise RuntimeError("ffprobe failed for %s: %s" % (path, p.stderr[-2000:]))
    return json.loads(p.stdout)


def video_stream(info) -> dict:
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            return s
    raise RuntimeError("no video stream found")


def has_audio(info) -> bool:
    return any(s.get("codec_type") == "audio" for s in info.get("streams", []))


def duration(info) -> float:
    try:
        return float(info["format"]["duration"])
    except Exception:
        return 0.0


def free_gb(path=".") -> float:
    return shutil.disk_usage(str(path)).free / (1024 ** 3)


def size_mb(path) -> float:
    try:
        return round(Path(path).stat().st_size / (1024 ** 2), 2)
    except OSError:
        return 0.0


def fetch_source(source: str, work: Path) -> Path:
    """Accept a repo-relative path or a direct http(s) URL to a media file."""
    work.mkdir(parents=True, exist_ok=True)
    if source.startswith(("http://", "https://")):
        dest = work / "original.bin"
        log("downloading %s" % source)
        req = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0 stabilizer-actions"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f, 1024 * 1024)
        if dest.stat().st_size < 1024:
            raise RuntimeError("downloaded file is suspiciously small - is the URL a direct media link?")
        return dest
    p = Path(source)
    if not p.is_absolute():
        p = ROOT / source
    if not p.is_file():
        raise RuntimeError("input not found: %s (commit it, or pass a direct URL)" % p)
    return p


def extract_audio(src: Path, work: Path, limit_seconds: float = 0):
    info = probe(src)
    if not has_audio(info):
        return None
    a = next(s for s in info["streams"] if s.get("codec_type") == "audio")
    out = work / "audio.m4a"
    head = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-y", "-i", src]
    if limit_seconds and limit_seconds > 0:
        head += ["-t", str(limit_seconds)]
    head += ["-vn", "-sn", "-dn"]
    copy = ["-c:a", "copy"] if a.get("codec_name") == "aac" else ["-c:a", "aac", "-b:a", "192k"]
    try:
        run(head + copy + [out])
    except RuntimeError:
        run(head + ["-c:a", "aac", "-b:a", "192k", out])
    return out if out.exists() and out.stat().st_size > 0 else None


def normalize(src: Path, work: Path, limit_seconds: float = 0, max_height: int = 0) -> dict:
    """One shared pre-step for both engines: CFR, yuv420p, optional trim/scale, audio split."""
    work.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    v = video_stream(info)
    dur_in = duration(info)

    vf = []
    if max_height and int(v.get("height") or 0) > max_height:
        vf.append("scale=-2:'min(%d,ih)'" % max_height)
    vf.append("format=yuv420p")

    out = work / "source.mp4"
    head = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y", "-i", src]
    if limit_seconds and limit_seconds > 0:
        head += ["-t", str(limit_seconds)]
    tail = ["-vf", ",".join(vf), "-an", "-sn", "-dn",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", out]
    try:
        run(head + ["-fps_mode", "cfr"] + tail)
    except RuntimeError:
        log("normalize: retrying with legacy -vsync cfr")
        run(head + ["-vsync", "cfr"] + tail)

    audio = extract_audio(src, work, limit_seconds)
    oinfo = probe(out)
    ov = video_stream(oinfo)
    trimmed = bool(limit_seconds and dur_in and dur_in > limit_seconds)
    if trimmed:
        log("NOTE: input trimmed to %s seconds (limit_seconds)" % limit_seconds)
    return {
        "video": out,
        "audio": audio,
        "trimmed": trimmed,
        "duration_in": round(dur_in, 3),
        "duration_out": round(duration(oinfo), 3),
        "width": int(ov.get("width") or 0),
        "height": int(ov.get("height") or 0),
        "frames": int(ov.get("nb_frames") or 0),
    }


def mux(video: Path, audio, out: Path):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y", "-i", video]
    if audio:
        cmd += ["-i", audio]
    cmd += ["-map", "0:v:0"]
    if audio:
        cmd += ["-map", "1:a:0", "-c:a", "copy"]
    cmd += ["-c:v", "copy", "-movflags", "+faststart", out]
    run(cmd)


def encode(video_in: Path, audio, out: Path, crf=18, preset="medium", vf=None):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y", "-i", video_in]
    if audio:
        cmd += ["-i", audio]
    if vf:
        cmd += ["-vf", vf]
    cmd += ["-map", "0:v:0"]
    if audio:
        cmd += ["-map", "1:a:0", "-c:a", "copy"]
    cmd += ["-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]
    run(cmd)


def write_report(out_dir, data: dict):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    rows = ["## Stabilization report", "", "| key | value |", "| --- | --- |"]
    for k, v in data.items():
        rows.append("| %s | %s |" % (k, str(v).replace("|", "\\|")))
    text = "\n".join(rows) + "\n"
    log(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
