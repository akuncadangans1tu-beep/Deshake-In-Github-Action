#!/usr/bin/env python3
"""
Headless Deshaker (VirtualDub plugin) driver for GitHub-hosted Windows runners.

Strategy:
  1. normalize input with ffmpeg (CFR / trim / scale) + split audio
  2. locate VirtualDub console exe + matching-bitness Deshaker .vdf, install plugin
  3. probe the exact filter name, then run Deshaker PASS 1 (null video pass -> motion log)
  4. run PASS 2 -> AVI (tries lossless codecs, falls back to uncompressed if disk allows)
  5. encode to MP4 and mux the original audio back

Deshaker's Config() string is an opaque list of numbers, so it is NOT generated here:
it is read from config/deshaker/<profile>.pass{1,2}.txt (one candidate per line).
"""
from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path

import common as C

FILTER_NAMES = [
    "deshaker (3.0)", "Deshaker (3.0)", "deshaker (3.0.0)",
    "Deshaker", "deshaker", "deshaker (2.7)", "deshaker (2.6)",
]
EXES = [("vdub64.exe", 64), ("vdub.exe", 32), ("VirtualDub64.exe", 64), ("VirtualDub.exe", 32)]
COMPRESSIONS = [("FFV1", "0x31564646"), ("UtVideo YUV420", "0x30594C55"), ("uncompressed", None)]

HELP_PASS1 = """
=== Deshaker PASS 1 failed ===
Check, in order:
 1. Bitness: a 64-bit VirtualDub needs a 64-bit Deshaker.vdf (plugins64), 32-bit -> plugins32.
 2. Filter name: open VirtualDub > Video > Filters > Add, copy the EXACT name and put it
    as the first line of config/deshaker/filter_name.txt
 3. Pass 1 config must really be "Pass 1". Leave default.pass1.txt as DEFAULT to use
    Deshaker's factory settings (which are Pass 1).
 4. Read the uploaded artifact: work/probe.console.txt and work/pass1.console.txt
"""

HELP_PASS2 = """
=== Deshaker PASS 2 failed / no config available ===
Deshaker's Config("...") string is version-specific and cannot be guessed reliably.
Export yours once (5 minutes, on any Windows PC):
 1. Install VirtualDub2 + Deshaker, open any clip.
 2. Video > Filters > Add > deshaker > set "Pass 2" + your settings > OK.
 3. File > Save processing settings... > save as my.vdscript
 4. Open my.vdscript, copy the string inside
      VirtualDub.video.filters.instance[0].Config("HERE")
    into config/deshaker/default.pass2.txt (one line, no quotes), commit.
 5. Keep the log-file setting identical between Pass 1 and Pass 2.
Optional: re-run with allow_experimental=true to try unverified best-effort strings.
"""


def sylia_path(p) -> str:
    return str(Path(p).resolve()).replace("\\", "/").replace('"', '\\"')


def looks64(p: Path) -> bool:
    return any("64" in part.lower() for part in p.parts[-3:])


def read_candidates(path: Path):
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            out.append(s)
    return out


def pick_runtime(vdub_dir: Path, plugin_dir: Path):
    plugins = sorted(plugin_dir.rglob("*.vdf"))
    if not plugins:
        raise SystemExit("No Deshaker .vdf under %s - see vendor/README.md" % plugin_dir)
    p64 = [p for p in plugins if looks64(p)]
    p32 = [p for p in plugins if not looks64(p)]
    exes = {}
    for name, bits in EXES:
        hits = sorted(vdub_dir.rglob(name))
        if hits and bits not in exes:
            exes[bits] = hits[0]
    if p64 and 64 in exes:
        return exes[64], 64, p64[0]
    if p32 and 32 in exes:
        return exes[32], 32, p32[0]
    raise SystemExit("Bitness mismatch. plugins=%s exes=%s"
                     % ([str(x) for x in plugins], [str(v) for v in exes.values()]))


def install_plugin(exe: Path, bits: int, plugin: Path):
    folders = ["plugins64"] if bits == 64 else ["plugins32", "plugins"]
    for folder in folders:
        d = exe.parent / folder
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(plugin, d / plugin.name)
        C.log("installed %s -> %s" % (plugin.name, d))


def probe_script(src: Path, name: str) -> str:
    return "\n".join([
        'VirtualDub.Open("%s");' % sylia_path(src),
        "VirtualDub.video.filters.Clear();",
        'VirtualDub.video.filters.Add("%s");' % name,
        "VirtualDub.Close();",
    ]) + "\n"


def build_script(src: Path, name: str, config, out_avi, fourcc, null_pass: bool) -> str:
    lines = [
        'VirtualDub.Open("%s");' % sylia_path(src),
        "VirtualDub.audio.SetSource(0);",
        "VirtualDub.audio.SetMode(0);",
        "VirtualDub.video.SetMode(3);",
        "VirtualDub.video.SetRange(0,0);",
        "VirtualDub.video.filters.Clear();",
        'VirtualDub.video.filters.Add("%s");' % name,
    ]
    if config and config.upper() != "DEFAULT":
        lines.append('VirtualDub.video.filters.instance[0].Config("%s");'
                     % config.replace('"', '\\"'))
    if null_pass:
        lines.append("VirtualDub.RunNullVideoPass();")
    else:
        if fourcc:
            lines.append("VirtualDub.video.SetCompression(%s,0,10000,0);" % fourcc)
        lines.append('VirtualDub.SaveAVI("%s");' % sylia_path(out_avi))
    lines.append("VirtualDub.Close();")
    return "\n".join(lines) + "\n"


def run_script(exe: Path, text: str, work: Path, tag: str, timeout: int):
    script = work / ("%s.jobs" % tag)
    script.write_text(text, encoding="utf-8")
    proc = C.run([exe, "/s", script], cwd=work, check=False, capture=True, timeout=timeout)
    # .txt on purpose: *.log in work/ is reserved for Deshaker's motion log
    (work / ("%s.console.txt" % tag)).write_text(proc.stdout or "", encoding="utf-8")
    return proc


def log_snapshot(dirs):
    snap = {}
    for d in dirs:
        try:
            for p in Path(d).glob("*.log"):
                st = p.stat()
                snap[str(p)] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
    return snap


def new_logs(before, dirs):
    after = log_snapshot(dirs)
    return [k for k, v in after.items() if before.get(k) != v]


def frames_of(path: Path) -> int:
    try:
        v = C.video_stream(C.probe(path))
        n = v.get("nb_frames")
        if n and str(n).isdigit():
            return int(n)
    except Exception:
        pass
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--vdub-dir", required=True)
    ap.add_argument("--plugin-dir", required=True)
    ap.add_argument("--profile", default="default")
    ap.add_argument("--config-dir", default="config/deshaker")
    ap.add_argument("--allow-experimental", action="store_true")
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output/stabilized_deshaker.mp4")
    ap.add_argument("--limit-seconds", type=float, default=0)
    ap.add_argument("--max-height", type=int, default=0)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--x264-preset", default="medium")
    ap.add_argument("--vdub-timeout", type=int, default=12000)
    a = ap.parse_args()

    t0 = time.time()
    work = Path(a.work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    out = Path(a.out).resolve()

    cfg_dir = Path(a.config_dir)
    if not cfg_dir.is_absolute():
        cfg_dir = C.ROOT / cfg_dir

    names = read_candidates(cfg_dir / "filter_name.txt") + FILTER_NAMES
    pass1 = read_candidates(cfg_dir / ("%s.pass1.txt" % a.profile)) or ["DEFAULT"]
    pass2 = read_candidates(cfg_dir / ("%s.pass2.txt" % a.profile))
    config_source = "user profile"
    if not pass2:
        if a.allow_experimental:
            pass2 = read_candidates(cfg_dir / "experimental.pass2.txt")
            config_source = "UNVERIFIED best-effort defaults - verify the result visually!"
            C.log("WARNING: " + config_source)
        if not pass2:
            raise SystemExit(HELP_PASS2)

    exe, bits, plugin = pick_runtime(Path(a.vdub_dir).resolve(), Path(a.plugin_dir).resolve())
    C.log("VirtualDub: %s (%d-bit) | plugin: %s" % (exe, bits, plugin))
    install_plugin(exe, bits, plugin)

    src = C.fetch_source(a.source, work)
    prep = C.normalize(src, work, a.limit_seconds, a.max_height)

    watch = [work, exe.parent, Path.home()]
    chosen = None
    for variant in ("mp4", "avi"):
        if variant == "mp4":
            current = prep["video"]
        else:
            current = work / "source.avi"
            if not current.exists():
                C.log("MP4 rejected by VirtualDub -> building FFV1 AVI intermediate")
                C.run([C.FFMPEG, "-hide_banner", "-loglevel", "warning", "-stats", "-y",
                       "-i", prep["video"], "-c:v", "ffv1", "-level", "3",
                       "-pix_fmt", "yuv420p", "-an", current])
        for name in names:
            pr = run_script(exe, probe_script(current, name), work, "probe", 600)
            if pr.returncode != 0:
                C.log("filter name rejected: %s" % name)
                continue
            for cfg in pass1:
                before = log_snapshot(watch)
                p1 = run_script(exe, build_script(current, name, cfg, None, None, True),
                                work, "pass1", a.vdub_timeout)
                logs = new_logs(before, watch)
                if p1.returncode == 0 and logs:
                    chosen = {"input": current, "name": name, "pass1": cfg, "log": logs[0]}
                    C.log("PASS 1 OK | filter=%s | log=%s" % (name, logs[0]))
                    break
                C.log("pass 1 failed (name=%s rc=%s logs=%s)" % (name, p1.returncode, logs))
            if chosen:
                break
        if chosen:
            break
    if not chosen:
        raise SystemExit(HelpPass1 := HELP_PASS1)

    nframes = frames_of(chosen["input"]) or max(prep["frames"], 1)
    est_gb = prep["width"] * prep["height"] * 3 * nframes / (1024 ** 3)

    result = None
    for cfg in pass2:
        for label, fourcc in COMPRESSIONS:
            if fourcc is None:
                free = C.free_gb(work)
                if est_gb > 0.5 * free:
                    C.log("skip uncompressed: needs ~%.1f GB, free %.1f GB" % (est_gb, free))
                    continue
            avi_out = work / "stabilized.avi"
            if avi_out.exists():
                avi_out.unlink()
            p2 = run_script(exe, build_script(chosen["input"], chosen["name"], cfg,
                                              avi_out, fourcc, False),
                            work, "pass2", a.vdub_timeout)
            if p2.returncode == 0 and avi_out.exists() and avi_out.stat().st_size > 1_000_000:
                result = {"cfg": cfg, "compression": label, "avi": avi_out}
                C.log("PASS 2 OK | compression=%s" % label)
                break
            C.log("pass 2 failed (compression=%s rc=%s)" % (label, p2.returncode))
        if result:
            break
    if not result:
        raise SystemExit(HELP_PASS2)

    C.encode(result["avi"], prep["audio"], out, a.crf, a.x264_preset)

    C.write_report(out.parent, {
        "engine": "Deshaker via VirtualDub (%d-bit)" % bits,
        "filter_name": chosen["name"],
        "config_source": config_source,
        "pass1_config": chosen["pass1"][:120],
        "pass2_config": result["cfg"][:120],
        "motion_log": chosen["log"],
        "intermediate_codec": result["compression"],
        "input_format": chosen["input"].suffix,
        "input_duration_s": prep["duration_in"],
        "processed_duration_s": prep["duration_out"],
        "trimmed": prep["trimmed"],
        "resolution": "%dx%d" % (prep["width"], prep["height"]),
        "audio": "yes" if prep["audio"] else "none",
        "total_seconds": round(time.time() - t0, 1),
        "output": out.name,
        "output_mb": C.size_mb(out),
        "free_disk_gb": round(C.free_gb(work), 1),
    })


if __name__ == "__main__":
    main()
