#!/usr/bin/env python3
"""Two-pass vid.stab stabilization via FFmpeg (Linux runner)."""
from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path

import common as C

PRESETS = {
    "light": dict(shakiness=4, accuracy=15, stepsize=6, mincontrast=0.25,
                  smoothing=10, optzoom=1, zoomspeed=0.25, maxshift=-1, maxangle=-1,
                  crop="black", interpol="bicubic", unsharp="5:5:0.4:3:3:0.2"),
    "medium": dict(shakiness=6, accuracy=15, stepsize=6, mincontrast=0.25,
                   smoothing=30, optzoom=1, zoomspeed=0.25, maxshift=-1, maxangle=-1,
                   crop="black", interpol="bicubic", unsharp="5:5:0.6:3:3:0.3"),
    "strong": dict(shakiness=10, accuracy=15, stepsize=6, mincontrast=0.20,
                   smoothing=60, optzoom=2, zoomspeed=0.50, maxshift=-1, maxangle=-1,
                   crop="black", interpol="bicubic", unsharp="5:5:0.8:3:3:0.4"),
}


def ensure_vidstab():
    p = subprocess.run([C.FFMPEG, "-hide_banner", "-filters"],
                       capture_output=True, text=True, errors="replace")
    if "vidstabdetect" not in p.stdout or "vidstabtransform" not in p.stdout:
        raise SystemExit("This FFmpeg build has no libvidstab. Use a build with --enable-libvidstab.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--preset", default="medium", choices=sorted(PRESETS))
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output/stabilized_vidstab.mp4")
    ap.add_argument("--limit-seconds", type=float, default=0)
    ap.add_argument("--max-height", type=int, default=0)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--x264-preset", default="medium")
    ap.add_argument("--shakiness", type=int)
    ap.add_argument("--smoothing", type=int)
    ap.add_argument("--optzoom", type=int, choices=[0, 1, 2])
    a = ap.parse_args()

    t0 = time.time()
    ensure_vidstab()
    work = Path(a.work).resolve()
    out = Path(a.out).resolve()

    src = C.fetch_source(a.source, work)
    prep = C.normalize(src, work, a.limit_seconds, a.max_height)

    p = dict(PRESETS[a.preset])
    if a.shakiness is not None:
        p["shakiness"] = a.shakiness
    if a.smoothing is not None:
        p["smoothing"] = a.smoothing
    if a.optzoom is not None:
        p["optzoom"] = a.optzoom

    # ---- pass 1: detect (relative filenames + cwd=work avoids path escaping) ----
    t1 = time.time()
    detect = ("vidstabdetect=shakiness=%d:accuracy=%d:stepsize=%d:mincontrast=%s:result=transforms.trf"
              % (p["shakiness"], p["accuracy"], p["stepsize"], p["mincontrast"]))
    C.run([C.FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y",
           "-i", "source.mp4", "-vf", detect, "-an", "-f", "null", "-"], cwd=work)
    if not (work / "transforms.trf").exists():
        raise SystemExit("vidstabdetect produced no transforms.trf")
    detect_s = round(time.time() - t1, 1)

    # ---- pass 2: transform + final encode ----
    t2 = time.time()
    transform = ("vidstabtransform=input=transforms.trf:smoothing=%d:optzoom=%d:zoomspeed=%s"
                 ":maxshift=%d:maxangle=%d:crop=%s:interpol=%s"
                 % (p["smoothing"], p["optzoom"], p["zoomspeed"], p["maxshift"],
                    p["maxangle"], p["crop"], p["interpol"]))
    vf = transform + ",unsharp=" + p["unsharp"]
    C.run([C.FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y",
           "-i", "source.mp4", "-vf", vf, "-an",
           "-c:v", "libx264", "-preset", a.x264_preset, "-crf", str(a.crf),
           "-pix_fmt", "yuv420p", "stabilized_video.mp4"], cwd=work)
    transform_s = round(time.time() - t2, 1)

    C.mux(work / "stabilized_video.mp4", prep["audio"], out)

    C.write_report(out.parent, {
        "engine": "vid.stab (ffmpeg)",
        "preset": a.preset,
        "detect_params": detect,
        "transform_params": vf,
        "input_duration_s": prep["duration_in"],
        "processed_duration_s": prep["duration_out"],
        "trimmed": prep["trimmed"],
        "resolution": "%dx%d" % (prep["width"], prep["height"]),
        "audio": "yes" if prep["audio"] else "none",
        "detect_seconds": detect_s,
        "transform_seconds": transform_s,
        "total_seconds": round(time.time() - t0, 1),
        "output": out.name,
        "output_mb": C.size_mb(out),
        "free_disk_gb": round(C.free_gb(work), 1),
    })


if __name__ == "__main__":
    main()
