#!/usr/bin/env python3
"""
Deshaker driver for GitHub-hosted Windows runners.

- Bitness of .exe / .vdf is read from the PE header (file names are unreliable:
  both Deshaker zips ship a file called Deshaker.vdf).
- Modern VirtualDub2 names its console app vdub2.exe (GUI: VirtualDub2.exe).
- Config() string is generated from the official 67-field '|'-separated spec.
"""
from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path

import common as C

FILTER_NAMES = ["Deshaker v3.1", "Deshaker v3.0", "deshaker (3.1)",
                "deshaker (3.0)", "Deshaker", "deshaker"]
# label, token inserted into VirtualDub.video.SetCompression(<token>,0,10000,0)
COMPRESSIONS = [("FFV1", "0x31564646"), ("FFV1 (name)", '"FFV1"'),
                ("Huffyuv", "0x55594648"), ("UtVideo YUV420", "0x30594C55"),
                ("uncompressed", None)]

PARAM_ORDER = [
    "version", "pass", "block_size", "search_range", "par_src", "par_src_sel", "par_dst", "par_dst_sel",
    "dest_w", "dest_h", "stop_scale", "match_pixel_inc", "smooth_x", "smooth_y", "smooth_rot", "smooth_zoom",
    "pixels_off_discard", "video_output", "edge_comp", "resample", "skip_frame_pct", "initial_search_range",
    "discard_match", "discard_2nd", "log_file", "log_append", "ignore_outside", "out_l", "out_r", "out_t",
    "out_b", "ignore_inside", "in_l", "in_r", "in_t", "in_b", "interlaced", "tff", "extra_zoom", "limit_x",
    "limit_y", "limit_rot", "limit_zoom", "use_old", "use_future", "old_frames", "future_frames",
    "follow_outside", "deep_analysis", "rolling_shutter", "interlaced_prog", "dest_same_as_src",
    "soft_borders", "extrapolate", "edge_transition_px", "abs_pixels_discard", "remember_discarded",
    "ers_amount", "detect_rot", "detect_zoom", "scene_threshold", "adaptive_zoom_smooth",
    "adaptive_zoom_amount", "discard_pixel_diff", "detect_scenes", "use_color_mask", "mask_color",
]

DEFAULTS = dict(
    version=19, block_size=30, search_range=4, par_src=1, par_src_sel=0, par_dst=1, par_dst_sel=0,
    dest_w=640, dest_h=480, stop_scale=1, match_pixel_inc=2, smooth_x=1000, smooth_y=1000,
    smooth_rot=1000, smooth_zoom=1000, pixels_off_discard=4, video_output=1, edge_comp=0, resample=2,
    skip_frame_pct=8, initial_search_range=30, discard_match=300, discard_2nd=4, log_append=0,
    ignore_outside=0, out_l=0, out_r=0, out_t=0, out_b=0, ignore_inside=0, in_l=0, in_r=0, in_t=0,
    in_b=0, interlaced=0, tff=0, extra_zoom=1, limit_x=15, limit_y=15, limit_rot=5, limit_zoom=15,
    use_old=0, use_future=0, old_frames=30, future_frames=30, follow_outside=0, deep_analysis=0,
    rolling_shutter=0, interlaced_prog=0, dest_same_as_src=1, soft_borders=0, extrapolate=0,
    edge_transition_px=10, abs_pixels_discard=1000, remember_discarded=1, ers_amount=88,
    detect_rot=1, detect_zoom=1, scene_threshold=20, adaptive_zoom_smooth=5000,
    adaptive_zoom_amount=100, discard_pixel_diff=20, detect_scenes=1, use_color_mask=0,
    mask_color="ff00ff",
)

# edge_comp: 0 none, 1 adaptive zoom average, 3 fixed, 4 adaptive+fixed, 6 adaptive zoom full
PRESETS = {
    "light": dict(smooth_x=500, smooth_y=500, smooth_rot=500, smooth_zoom=500, edge_comp=1,
                  use_old=1, use_future=1, old_frames=15, future_frames=15,
                  soft_borders=1, extrapolate=1),
    "medium": dict(smooth_x=1000, smooth_y=1000, smooth_rot=1000, smooth_zoom=1000, edge_comp=6,
                   use_old=1, use_future=1, old_frames=20, future_frames=20,
                   soft_borders=1, extrapolate=1),
    "strong": dict(smooth_x=3000, smooth_y=3000, smooth_rot=3000, smooth_zoom=3000, edge_comp=6,
                   use_old=1, use_future=1, old_frames=30, future_frames=30,
                   soft_borders=1, extrapolate=1, limit_x=30, limit_y=30, limit_rot=10, limit_zoom=30),
}
PRESETS["default"] = PRESETS["medium"]


def pe_bits(path):
    """32 / 64 from the PE header, None if not a PE file."""
    try:
        with open(path, "rb") as f:
            head = f.read(0x40)
            if len(head) < 0x40 or head[:2] != b"MZ":
                return None
            off = int.from_bytes(head[0x3C:0x40], "little")
            f.seek(off)
            sig = f.read(6)
            if len(sig) < 6 or sig[:4] != b"PE\x00\x00":
                return None
            machine = int.from_bytes(sig[4:6], "little")
        return {0x014C: 32, 0x8664: 64, 0xAA64: 64}.get(machine)
    except OSError:
        return None


def files_under(root: Path, suffix: str):
    if not root.is_dir():
        return []
    return sorted(p for p in root.rglob("*")
                  if p.is_file() and p.suffix.lower() == suffix)


def find_exes(vdub_dir: Path):
    out = []
    for p in files_under(vdub_dir, ".exe"):
        n = p.name.lower()
        if not (n.startswith("vdub") or n.startswith("virtualdub")):
            continue
        bits = pe_bits(p)
        if bits:
            out.append((p, bits, n.startswith("vdub")))  # console first
    return out


def dump_tree(root: Path, limit=40):
    C.log("contents of %s:" % root)
    if not root.exists():
        C.log("  (directory does not exist)")
        return
    for i, p in enumerate(sorted(root.rglob("*"))):
        if i >= limit:
            C.log("  ...")
            break
        C.log("  " + str(p))


def pick_runtime(vdub_dir: Path, plugin_dir: Path):
    plugins = [(p, pe_bits(p)) for p in files_under(plugin_dir, ".vdf")]
    plugins = [(p, b) for p, b in plugins if b]
    exes = find_exes(vdub_dir)
    for p, b in plugins:
        C.log("plugin: %d-bit %s" % (b, p))
    for p, b, console in exes:
        C.log("exe: %d-bit %s (%s)" % (b, p, "console" if console else "gui"))
    if not plugins:
        dump_tree(plugin_dir)
        raise SystemExit("No usable Deshaker .vdf found under %s" % plugin_dir)
    if not exes:
        dump_tree(vdub_dir)
        raise SystemExit("No VirtualDub executable found under %s "
                         "(expected vdub2.exe / VirtualDub2.exe)" % vdub_dir)
    for want in (64, 32):
        pl = [p for p, b in plugins if b == want]
        ex = [(p, c) for p, b, c in exes if b == want]
        if pl and ex:
            ex.sort(key=lambda t: not t[1])
            return ex[0][0], want, pl[0]
    raise SystemExit("Bitness mismatch: plugins=%s exes=%s. "
                     "VirtualDub2 2.1+ is x64-only, so you need Deshaker31_64.zip."
                     % ([b for _, b in plugins], [b for _, b, _ in exes]))


def install_plugin(exe: Path, bits: int, plugin: Path):
    for folder in (["plugins64"] if bits == 64 else ["plugins32", "plugins"]):
        d = exe.parent / folder
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(plugin, d / plugin.name)
        C.log("installed %s -> %s" % (plugin.name, d))


def make_config(pass_no: int, log_path: Path, preset: str, rolling_shutter: float = 0) -> str:
    v = dict(DEFAULTS)
    v.update(PRESETS.get(preset, PRESETS["medium"]))
    v["pass"] = pass_no
    v["log_file"] = str(log_path)
    if rolling_shutter > 0:
        v["rolling_shutter"] = 1
        v["ers_amount"] = rolling_shutter
    if pass_no == 1:
        v["video_output"] = 0
    s = "|".join(str(v[n]) for n in PARAM_ORDER)
    assert len(s.split("|")) == 67
    return s


def load_override(path: Path, pass_no: int, log_path: Path):
    if not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "|" not in s:
            continue
        f = s.split("|")
        if len(f) == 67:
            f[1] = str(pass_no)
            f[24] = str(log_path)
            if pass_no == 1:
                f[17] = "0"
            return "|".join(f)
        C.log("WARNING: %s has %d fields (expected 67); using verbatim" % (path.name, len(f)))
        return s
    return None


def sylia_path(p) -> str:
    return str(Path(p).resolve()).replace("\\", "/").replace('"', '\\"')


def probe_script(src: Path, name: str) -> str:
    return "\n".join([
        'VirtualDub.Open("%s");' % sylia_path(src),
        "VirtualDub.video.filters.Clear();",
        'VirtualDub.video.filters.Add("%s");' % name,
        "VirtualDub.Close();",
    ]) + "\n"


def build_script(src: Path, name: str, config: str, out_avi, fourcc, null_pass: bool) -> str:
    lines = [
        'VirtualDub.Open("%s");' % sylia_path(src),
        "VirtualDub.audio.SetSource(0);",
        "VirtualDub.audio.SetMode(0);",
        "VirtualDub.video.SetMode(3);",
        "VirtualDub.video.SetRange(0,0);",
        "VirtualDub.video.filters.Clear();",
        'VirtualDub.video.filters.Add("%s");' % name,
    ]
    cfg = config.replace("\\", "\\\\").replace('"', '\\"')
    lines.append('VirtualDub.video.filters.instance[0].Config("%s");' % cfg)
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
    (work / ("%s.console.txt" % tag)).write_text(proc.stdout or "", encoding="utf-8")
    return proc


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
    ap.add_argument("--allow-experimental", action="store_true", help="deprecated, ignored")
    ap.add_argument("--rolling-shutter", type=float, default=0)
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
    names = []
    fn = cfg_dir / "filter_name.txt"
    if fn.is_file():
        names += [l.strip() for l in fn.read_text(encoding="utf-8-sig").splitlines()
                  if l.strip() and not l.strip().startswith("#")]
    names += FILTER_NAMES

    exe, bits, plugin = pick_runtime(Path(a.vdub_dir).resolve(), Path(a.plugin_dir).resolve())
    C.log("using %s (%d-bit) + %s" % (exe.name, bits, plugin.name))
    install_plugin(exe, bits, plugin)

    src = C.fetch_source(a.source, work)
    prep = C.normalize(src, work, a.limit_seconds, a.max_height)

    log_path = work / "deshaker.log"
    if log_path.exists():
        log_path.unlink()

    ov1 = load_override(cfg_dir / ("%s.pass1.txt" % a.profile), 1, log_path)
    ov2 = load_override(cfg_dir / ("%s.pass2.txt" % a.profile), 2, log_path)
    cfg1 = ov1 or make_config(1, log_path, a.profile, a.rolling_shutter)
    cfg2 = ov2 or make_config(2, log_path, a.profile, a.rolling_shutter)
    C.log("pass2 config: " + cfg2)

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
            p1 = run_script(exe, build_script(current, name, cfg1, None, None, True),
                            work, "pass1", a.vdub_timeout)
            if p1.returncode == 0 and log_path.exists() and log_path.stat().st_size > 0:
                chosen = {"input": current, "name": name}
                C.log("PASS 1 OK | filter=%s | log=%d bytes" % (name, log_path.stat().st_size))
                break
            C.log("pass 1 failed (name=%s rc=%s log_exists=%s)"
                  % (name, p1.returncode, log_path.exists()))
        if chosen:
            break

    if not chosen:
        raise SystemExit("Deshaker PASS 1 failed - see work/probe.console.txt and "
                         "work/pass1.console.txt in the artifact.")

    nframes = frames_of(chosen["input"]) or max(prep["frames"], 1)
    est_gb = prep["width"] * prep["height"] * 3 * nframes / (1024 ** 3)

    result = None
    for label, token in COMPRESSIONS:
        if token is None:
            free = C.free_gb(work)
            if est_gb > 0.5 * free:
                C.log("skip uncompressed: needs ~%.1f GB, free %.1f GB" % (est_gb, free))
                continue
        avi_out = work / "stabilized.avi"
        if avi_out.exists():
            avi_out.unlink()
        p2 = run_script(exe, build_script(chosen["input"], chosen["name"], cfg2,
                                          avi_out, token, False),
                        work, "pass2", a.vdub_timeout)
        if p2.returncode == 0 and avi_out.exists() and avi_out.stat().st_size > 1_000_000:
            result = {"compression": label, "avi": avi_out}
            C.log("PASS 2 OK | compression=%s" % label)
            break
        C.log("pass 2 failed (compression=%s rc=%s)" % (label, p2.returncode))

    if not result:
        raise SystemExit("Deshaker PASS 2 failed - see work/pass2.console.txt in the artifact.")

    C.encode(result["avi"], prep["audio"], out, a.crf, a.x264_preset)

    C.write_report(out.parent, {
        "engine": "Deshaker v3.1 via VirtualDub2 (%d-bit)" % bits,
        "virtualdub_exe": exe.name,
        "filter_name": chosen["name"],
        "profile": a.profile,
        "config_source": "override" if ov2 else "generated from official 67-field spec",
        "pass2_config": cfg2,
        "motion_log_kb": round(log_path.stat().st_size / 1024, 1),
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
