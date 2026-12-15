"""ไฟล์ทดสอบสร้างด้วย ffmpeg (ใส่ปัญหาไว้ที่เวลาที่รู้แน่นอน)"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lumaloud.engine import binaries  # noqa: E402


def ff(*args: str) -> None:
    subprocess.run([binaries.ffmpeg(), "-nostdin", "-v", "error", "-y", *args], check=True, capture_output=True)


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> dict:
    d = tmp_path_factory.mktemp("media")
    out = {}

    # ภาพ: 0–3 เคลื่อนไหว · 3–5 จอดำ · 5–8 ภาพค้าง · 8–12 เคลื่อนไหว + เฟรมซ้ำ 1 เฟรม (9.2 s) + เฟรมหาย 5 เฟรม (10.4 s)
    v = d / "video_defects.mov"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=12",
       "-f", "lavfi", "-i", "sine=f=997:r=48000:d=12",
       "-filter_complex",
       "[0:v]drawbox=c=black:t=fill:enable='between(t,3,4.999)',split[x1][y1];"
       "[x1][y1]freezeframes=first=125:last=199:replace=125,split[x2][y2];"
       "[x2][y2]freezeframes=first=231:last=231:replace=230,"
       "select='not(between(n,260,264))',format=yuv420p[v]",
       "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast", "-bf", "0", "-qp", "10",
       "-fps_mode", "passthrough", "-c:a", "pcm_s24le", "-video_track_timescale", "25000", str(v))
    out["video"] = v

    # เสียง stereo 1 stream: 2–5 เงียบ · 7.00–7.05 เสียงขาด · 9–9.5 แตก (clip) · 10–11.5 เฟสกลับ (R กลับขั้ว)
    base = "0.25*sin(2*PI*997*t)*(1-between(t,2,5))*(1-between(t,7,7.05))*if(between(t,9,9.5),8,1)"
    a = d / "audio_defects.wav"
    ff("-f", "lavfi", "-i", f"aevalsrc=exprs='min(1,max(-1,{base}))|min(1,max(-1,{base}*if(between(t,10,11.5),-1,1)))':s=48000:d=12",
       "-c:a", "pcm_s24le", str(a))
    out["audio"] = a

    # ไฟล์ที่ไม่มีปัญหา: ภาพเคลื่อนไหว + เสียง 2 stream mono (A1+A2 ต้องถูกจับคู่เป็น stereo) ระดับต่ำ
    c = d / "clean.mov"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=25:d=8", "-f", "lavfi", "-i", "sine=f=500:r=48000:d=8",
       "-f", "lavfi", "-i", "sine=f=500:r=48000:d=8",
       "-map", "0", "-map", "1", "-map", "2", "-vf", "limiter=min=17:max=234", "-af", "volume=0.35", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
       "-c:a", "pcm_s16le", str(c))
    out["clean"] = c

    # กะพริบ: ดำ/ขาวสลับทุก 2 เฟรม ช่วง 2–4 s
    f = d / "flash.mp4"
    ff("-f", "lavfi", "-i", "color=c=0x202020:s=320x180:r=25:d=6",
       "-vf", "drawbox=c=white:t=fill:enable='between(t,2,4)*lt(mod(n,4),2)',format=yuv420p",
       "-c:v", "libx264", "-preset", "ultrafast", str(f))
    out["flash"] = f
    return out
