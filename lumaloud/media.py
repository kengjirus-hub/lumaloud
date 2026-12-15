"""
สื่อสำหรับหน้าผลตรวจ (สร้างเมื่อผู้ใช้เปิดดูเท่านั้น)
  Preview   : สำเนาเบา H.264 360p + AAC ที่หน้าต่างแอปเล่นได้ (เปิดเป็น file:// ของไฟล์ในเครื่อง) (MXF / ProRes / PCM เล่นตรงไม่ได้) เวลาตรงกับต้นฉบับ
              เลือกฟังเสียงได้ทีละ channel · เก็บ 10 ไฟล์ล่าสุด
  Thumbnail : ภาพนิ่ง ณ เวลาที่พบปัญหา (JPEG)
  Clip      : Export ช่วงที่พบปัญหาเป็น .mp4 (ภาพ + เสียง sync) ไปที่โฟลเดอร์ Export
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .engine import binaries
from .engine.probe import probe
from .engine.proc import NO_WINDOW

log = logging.getLogger(__name__)
KEEP = 10


def safe_name(name: str) -> str:
    return re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")[:60] or "clip"


def _run(cmd: List[str], timeout: Optional[float] = 300) -> None:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                       encoding="utf-8", errors="replace", **NO_WINDOW)
    if p.returncode != 0:
        raise RuntimeError((p.stderr.strip().splitlines() or ["ffmpeg failed"])[-1])


def _vf(info: Dict[str, Any], height: int) -> str:
    v = info.get("video") or {}
    parts = (["yadif=mode=0"] if v.get("scan") in ("tff", "bff") else []) + [f"scale=-2:{height}", "format=yuv420p"]
    return ",".join(parts)


def audio_options(info: Dict[str, Any]) -> List[Dict[str, Any]]:
    out, n = [], 0
    for a in info.get("audio") or []:
        for c in range(max(1, a["channels"])):
            n += 1
            out.append({"ch": n, "index": a["index"], "channel": c,
                        "label": f"A{a['order'] + 1} Ch{c + 1}" if a["channels"] > 1 else f"A{a['order'] + 1}"})
    return out


def _stereo_args(info: Dict[str, Any], ch: Optional[int] = None) -> List[str]:
    """เสียงของ Preview / Clip: ค่าเริ่มต้น = channel 1 ซ้าย + 2 ขวา · ch = ฟัง channel เดียวทั้งสองข้าง"""
    opts = audio_options(info)
    if not opts:
        return ["-an"]
    if ch:
        o = next((x for x in opts if x["ch"] == ch), None)
        if not o:
            raise ValueError(f"ไม่มี channel ที่ {ch}")
        fc = f"[0:{o['index']}]pan=stereo|c0=c{o['channel']}|c1=c{o['channel']}[aout]"
    else:
        l, r = opts[0], opts[1] if len(opts) > 1 else opts[0]
        if l["index"] == r["index"]:
            fc = f"[0:{l['index']}]pan=stereo|c0=c{l['channel']}|c1=c{r['channel']}[aout]"
        else:
            fc = (f"[0:{l['index']}]pan=mono|c0=c{l['channel']},aformat=sample_fmts=fltp:channel_layouts=mono[al];"
                  f"[0:{r['index']}]pan=mono|c0=c{r['channel']},aformat=sample_fmts=fltp:channel_layouts=mono[ar];"
                  f"[al][ar]join=inputs=2:channel_layout=stereo[aout]")
    return ["-filter_complex", fc, "-map", "[aout]", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"]


class Media:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.work = threading.Semaphore(1)
        self.jobs: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def key(path: str, mtime: Any) -> str:
        return hashlib.sha1(f"{path}|{mtime}".encode("utf-8")).hexdigest()[:16]

    def _dir(self, key: str) -> Path:
        return self.root / key

    # ------------------------------------------------------------------ preview
    def preview_status(self, path: str, mtime: Any) -> Dict[str, Any]:
        k = self.key(path, mtime)
        with self.lock:
            j = self.jobs.get(k)
            if j and j["state"] in ("queued", "running"):
                return {"state": j["state"], "progress": j["progress"], "key": k}
        p = self._dir(k) / "proxy.mp4"
        if p.is_file():
            return {"state": "done", "progress": 1.0, "key": k, "url": p.as_uri()}
        if j and j["state"] == "error":
            return {"state": "error", "error": j["error"], "key": k}
        if not os.path.isfile(path):
            return {"state": "missing", "error": "ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย / ลบ)", "key": k}
        return {"state": "none", "key": k}

    def start_preview(self, path: str, mtime: Any) -> Dict[str, Any]:
        st = self.preview_status(path, mtime)
        if st["state"] in ("none", "error"):
            k = st["key"]
            with self.lock:
                self.jobs[k] = {"state": "queued", "progress": 0.0, "error": None, "cancel": threading.Event()}
            threading.Thread(target=self._make_proxy, args=(k, path), daemon=True, name="preview").start()
            return self.preview_status(path, mtime)
        return st

    def _make_proxy(self, k: str, path: str) -> None:
        j = self.jobs[k]
        with self.work:
            j["state"] = "running"
            d = self._dir(k)
            d.mkdir(parents=True, exist_ok=True)
            out, tmp = d / "proxy.mp4", d / "proxy.part.mp4"
            try:
                info = probe(path)
                dur = info["duration"] or 0.0
                cmd = [binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", path]
                if info.get("video"):
                    cmd += ["-map", f"0:{info['video']['index']}", "-vf", _vf(info, 360), "-c:v", "libx264",
                            "-preset", "ultrafast", "-crf", "28", "-g", "25"]
                cmd += _stereo_args(info) + ["-dn", "-sn", "-write_tmcd", "0", "-movflags", "+faststart",
                                             "-progress", "pipe:1", "-nostats", str(tmp)]
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
                err: List[str] = []
                threading.Thread(target=lambda: err.extend(p.stderr.read().splitlines()), daemon=True).start()
                for line in p.stdout:
                    if j["cancel"].is_set():
                        p.kill()
                        break
                    if line.startswith("out_time_us=") and dur > 0:
                        try:
                            j["progress"] = round(min(0.99, int(line.split("=", 1)[1]) / 1e6 / dur), 3)
                        except ValueError:
                            pass
                p.wait()
                if p.returncode != 0 or not tmp.is_file():
                    raise RuntimeError((err or ["ffmpeg failed"])[-1])
                os.replace(tmp, out)
                j.update(state="done", progress=1.0)
                self._cleanup(k)
            except Exception as e:
                tmp.unlink(missing_ok=True)
                j.update(state="error", error=f"สร้าง Preview ไม่สำเร็จ: {e}")
                log.warning("preview %s: %s", path, e)

    def channel_variant(self, path: str, mtime: Any, ch: int) -> str:
        """Preview ที่เสียงเป็น channel เดียว (ภาพ copy จาก proxy) -> file:// url"""
        k = self.key(path, mtime)
        proxy = self._dir(k) / "proxy.mp4"
        if not proxy.is_file():
            raise FileNotFoundError("ยังไม่มี Preview")
        out = self._dir(k) / f"ch{int(ch)}.mp4"
        if not out.is_file():
            info = probe(path)
            fc = _stereo_args(info, int(ch))
            tmp = out.with_name(out.stem + ".part.mp4")
            cmd = [binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", path, "-i", str(proxy),
                   *fc, "-map", "1:v:0?", "-c:v", "copy", "-dn", "-movflags", "+faststart", str(tmp)]
            _run(cmd, None)
            os.replace(tmp, out)
        return out.as_uri()

    def _cleanup(self, keep: str) -> None:
        dirs = sorted((d for d in self.root.iterdir() if d.is_dir() and (d / "proxy.mp4").exists()),
                      key=lambda d: (d / "proxy.mp4").stat().st_mtime, reverse=True)
        for d in dirs[KEEP:]:
            if d.name != keep:
                shutil.rmtree(d, ignore_errors=True)

    def cancel_all(self) -> None:
        with self.lock:
            for j in self.jobs.values():
                j["cancel"].set()

    # ------------------------------------------------------------------ thumbnail / clip
    def thumbnail(self, path: str, mtime: Any, t: float, height: int = 180) -> Path:
        k = self.key(path, mtime)
        ms = int(max(0.0, t) * 1000)
        out = self._dir(k) / f"thumb_{ms}.jpg"
        if out.is_file():
            return out
        if not os.path.isfile(path):
            raise FileNotFoundError("ไม่พบไฟล์ต้นฉบับ")
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".part.jpg")
        _run([binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", path,
              "-frames:v", "1", "-vf", f"yadif=deint=interlaced,scale=-2:{height}", "-q:v", "4", "-f", "image2", str(tmp)], 60)
        os.replace(tmp, out)
        return out

    def export_clip(self, path: str, start: float, end: float, out_dir: Path, label: str, height: int = 540) -> Path:
        if not os.path.isfile(path):
            raise FileNotFoundError("ไม่พบไฟล์ต้นฉบับที่เดิม (ถูกย้าย / ลบ)")
        info = probe(path)
        start = max(0.0, start)
        dur = max(0.2, end - start)
        stem = safe_name(os.path.splitext(os.path.basename(path))[0])
        h, r = divmod(int(start), 3600)
        m, s = divmod(r, 60)
        out_dir = Path(out_dir) / stem
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{stem}_{h:02d}-{m:02d}-{s:02d}_{safe_name(label)}.mp4"
        cmd = [binaries.ffmpeg(), "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", path,
               "-t", f"{dur:.3f}"]
        if info.get("video"):
            cmd += ["-map", f"0:{info['video']['index']}", "-vf", _vf(info, height), "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "20"]
        cmd += _stereo_args(info) + ["-dn", "-sn", "-write_tmcd", "0", "-movflags", "+faststart", str(out)]
        _run(cmd, 600)
        return out
