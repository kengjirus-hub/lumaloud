"""
Alternative Metadata Extractor — No PyAV Required!
Uses FFprobe subprocess instead (FFmpeg already installed)
"""

import subprocess
import json
import logging
from typing import Dict, Any
from pathlib import Path

logger = logging.getLogger(__name__)


class FFprobeMetadataExtractor:
    """
    Extract video metadata using FFprobe (part of FFmpeg)
    No PyAV dependency needed!
    """
    
    @staticmethod
    def run_ffprobe(file_path: str) -> Dict[str, Any]:
        """
        Run FFprobe and get JSON output
        
        Args:
            file_path: Path to video file
            
        Returns:
            Dictionary with video metadata
        """
        if not Path(file_path).exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        
        try:
            from .binaries import ffprobe
            cmd = [
                ffprobe(),
                "-v", "error",
                "-show_format",
                "-show_streams",
                "-of", "json",
                file_path
            ]
            
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            
            if result.returncode != 0:
                raise RuntimeError(f"FFprobe error: {result.stderr}")
            
            return json.loads(result.stdout)
            
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"FFprobe timeout on {file_path}")
        except json.JSONDecodeError as e:
            raise RuntimeError(f"FFprobe JSON parse error: {e}")
    
    @staticmethod
    def _fps(stream: Dict[str, Any]) -> float:
        for key in ("avg_frame_rate", "r_frame_rate"):
            try:
                n, d = str(stream.get(key, "0/0")).split("/")
                if float(d) != 0 and float(n) != 0:
                    return float(n) / float(d)
            except (ValueError, ZeroDivisionError):
                continue
        return 0.0

    @staticmethod
    def extract_metadata(file_path: str) -> Dict[str, Any]:
        """
        Extract and format video metadata
        
        Returns: {
            "file_info": {...},
            "video": {...},
            "audio": {...},
            "duration": ...,
            "format": ...
        }
        """
        probe_data = FFprobeMetadataExtractor.run_ffprobe(file_path)
        
        format_data = probe_data.get("format", {})
        streams = probe_data.get("streams", [])
        
        # Find video and audio streams
        video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
        audio_streams = [s for s in streams if s.get("codec_type") == "audio"]
        
        # Extract file info
        file_path_obj = Path(file_path)
        file_size_mb = file_path_obj.stat().st_size / (1024 * 1024)
        
        # Extract video info
        video_info = {}
        if video_stream:
            video_info = {
                "codec": video_stream.get("codec_name", "unknown"),
                "profile": video_stream.get("profile", "unknown"),
                "width": video_stream.get("width", 0),
                "height": video_stream.get("height", 0),
                "fps": FFprobeMetadataExtractor._fps(video_stream),
                "pixel_format": video_stream.get("pix_fmt", "unknown"),
                "field_order": video_stream.get("field_order", "progressive")
            }
        
        # Extract audio info - count EVERY channel across all audio streams (this is how the QC engine counts tracks)
        total_channels = 0
        for st in audio_streams:
            try:
                total_channels += int(st.get("channels") or 0)
            except (TypeError, ValueError):
                pass
        if audio_streams:
            audio_info = {
                "codec": audio_streams[0].get("codec_name", "unknown"),
                "sample_rate": audio_streams[0].get("sample_rate", 48000),
                "channels": total_channels,
                "stream_count": len(audio_streams),
                "layout": "+".join(str(st.get("channels", "?")) for st in audio_streams),
            }
        else:
            audio_info = {"codec": "none", "channels": 0, "stream_count": 0, "layout": ""}

        # Duration
        try:
            duration = float(format_data.get("duration") or (video_stream or {}).get("duration") or 0)
        except (TypeError, ValueError):
            duration = 0.0

        # ---- Broadcast classification (the dashboard reads these exact keys) ----
        width = int(video_info.get("width") or 0)
        height = int(video_info.get("height") or 0)
        fo = str(video_info.get("field_order", "progressive")).lower()
        interlaced = fo in ("tt", "bb", "tb", "bt")
        if height >= 2000 or width >= 3000:
            definition = "Ultra HD (4K)"
        elif height >= 720 or width >= 1280:
            definition = "High Definition"
        elif height > 0:
            definition = "Standard Definition"
        else:
            definition = "Unknown"
        fps = round(float(video_info.get("fps") or 0), 3)
        scan_label = "Interlaced" if interlaced else "Progressive"
        scan_code = "i" if interlaced else "p"
        # 1080i50 etc: interlaced rate is quoted as fields/s
        shown_rate = fps * 2 if interlaced else fps
        broadcast_format = f"{height}{scan_code}{shown_rate:g}" if height else video_info.get("codec", "unknown")
        video_info.update({
            "resolution": f"{width}x{height}" if width and height else "",
            "definition": definition, "scan_type": scan_label, "frame_rate_fps": fps,
        })

        return {
            "file_info": {
                "name": file_path_obj.name,
                "path": str(file_path),
                "extension": file_path_obj.suffix,
                "size_mb": round(file_size_mb, 2)
            },
            "duration_sec": round(duration, 2),
            "duration_timecode": FFprobeMetadataExtractor.format_timecode(duration),
            "technology_definition": {
                "definition": definition,
                "scan_type": scan_label,
                "frame_rate_fps": fps,
                "broadcast_format": f"{broadcast_format} ({video_info.get('codec', '?')})",
            },
            "video": video_info,
            "audio": audio_info,
            "format": format_data.get("format_name", "unknown")
        }

    @staticmethod
    def format_timecode(seconds: float) -> str:
        seconds = max(0.0, float(seconds or 0))
        h, rem = divmod(seconds, 3600)
        m, sec = divmod(rem, 60)
        return f"{int(h):02d}:{int(m):02d}:{sec:05.2f}"
