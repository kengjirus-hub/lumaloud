import os
import json
from collections import deque
from datetime import datetime
from typing import List, Dict, Any, Optional
import numpy as np

from .jsonsafe import json_safe
from tqdm import tqdm

# Use av_replacement instead of PyAV (no PyAV dependency)
import av


class VideoAsset:
    """จัดการการเปิดไฟล์และตรวจสอบความถูกต้องของ Container"""
    
    def __init__(self, file_path: str):
        self.file_path = file_path
        self._validate_file()
        
    def _validate_file(self) -> None:
        if not os.path.exists(self.file_path):
            raise FileNotFoundError(f"ไม่พบไฟล์วิดีโอ: {self.file_path}")
            
    def get_container(self) -> av.container.InputContainer:
        return av.open(self.file_path)
        
    @property
    def filename(self) -> str:
        return os.path.basename(self.file_path)


class AudioSampleNormalizer:
    """แปลง Raw Audio Frame ของรูปแบบ PCM แบบต่างๆ ให้เป็น Float Range [-1.0, +1.0] ในรูป 2D array (channels, samples)"""

    @staticmethod
    def normalize(frame: av.AudioFrame) -> np.ndarray:
        num_channels = len(frame.layout.channels) if frame.layout and frame.layout.channels else 1
        num_samples = frame.samples
        raw = frame.to_ndarray()

        if frame.format.is_planar:
            samples_2d = raw.astype(np.float32)
            if samples_2d.ndim == 1:
                samples_2d = samples_2d.reshape(1, -1)
        else:
            raw_flat = raw.flatten()
            if num_channels > 1 and raw_flat.size == num_channels * num_samples:
                samples_2d = raw_flat.reshape(num_samples, num_channels).T.astype(np.float32)
            else:
                samples_2d = raw.astype(np.float32)
                if samples_2d.ndim == 1:
                    samples_2d = samples_2d.reshape(1, -1)

        fmt_name = frame.format.name.lower()
        if 's16' in fmt_name:
            return samples_2d / 32768.0
        elif 's32' in fmt_name or 's24' in fmt_name:
            return samples_2d / 2147483648.0
        elif 'u8' in fmt_name:
            return (samples_2d - 128.0) / 128.0
        elif 'flt' in fmt_name or 'dbl' in fmt_name:
            return samples_2d
        
        return samples_2d / 32768.0


class MonoSumAccumulator:
    """Streaming equivalent of: stack all tracks (truncated to the shortest) -> sum -> peak.
    Tracks are aligned by sample index; only un-summed leftovers stay in memory, so RAM stays
    O(seconds) instead of O(file length)."""

    FORCE_FLUSH_SAMPLES = 48000 * 10

    def __init__(self, n_tracks: int):
        self.n = n_tracks
        self.bufs = [deque() for _ in range(n_tracks)]
        self.avail = [0] * n_tracks
        self.seen = [False] * n_tracks
        self.peak = 0.0
        self.total_samples = 0

    def add(self, idx: int, arr: np.ndarray) -> None:
        if arr.size == 0 or idx >= self.n:
            return
        self.bufs[idx].append(arr)
        self.avail[idx] += arr.size
        self.seen[idx] = True
        self._flush()

    def finalize(self) -> float:
        self._flush(force=True)
        return self.peak

    def _flush(self, force: bool = False) -> None:
        active = [i for i in range(self.n) if self.seen[i]]
        if not active:
            return
        n = min(self.avail[i] for i in active)
        if not force:
            if len(active) < self.n and max(self.avail) < self.FORCE_FLUSH_SAMPLES:
                return  # wait a little for tracks that have not delivered data yet
            if n < 2048 and max(self.avail) < self.FORCE_FLUSH_SAMPLES:
                return
        if n <= 0:
            return
        acc = None
        for i in active:
            take, need, b = [], n, self.bufs[i]
            while need > 0:
                a = b[0]
                if a.size <= need:
                    take.append(a)
                    b.popleft()
                    need -= a.size
                else:
                    take.append(a[:need])
                    b[0] = a[need:]
                    need = 0
            seg = take[0] if len(take) == 1 else np.concatenate(take)
            acc = seg.astype(np.float32) if acc is None else acc + seg
            self.avail[i] -= n
        self.peak = max(self.peak, float(np.max(np.abs(acc))))
        self.total_samples += n


class NativeQCAnalyzer:
    """Core Engine วิเคราะห์คุณภาพสัญญาณภาพและเสียงตามเกณฑ์ Broadcast Standard"""

    def __init__(self, luma_black_threshold: float = 45.0, min_black_pixel_ratio: float = 0.90,
                 temporal_drop_ratio: float = 0.40, noise_floor_dbfs: float = -60.0,
                 expected_audio_tracks: Optional[int] = None,
                 audio_low_threshold_dbfs: float = -30.0,
                 audio_high_threshold_dbfs: float = -18.0):
        self.luma_black_threshold = luma_black_threshold
        self.min_black_pixel_ratio = min_black_pixel_ratio
        self.temporal_drop_ratio = temporal_drop_ratio
        
        self.noise_floor_dbfs = noise_floor_dbfs
        self.expected_audio_tracks = expected_audio_tracks
        self.audio_low_threshold_dbfs = audio_low_threshold_dbfs
        self.audio_high_threshold_dbfs = audio_high_threshold_dbfs

    # Planar/semi-planar formats whose plane 0 is the luma (Y) plane -> readable with zero conversion
    _FAST_Y8 = {"yuv420p", "yuvj420p", "yuv422p", "yuvj422p", "yuv444p", "yuvj444p",
                "yuv410p", "yuv411p", "yuvj411p", "yuv440p", "yuvj440p", "nv12", "nv21",
                "yuva420p", "yuva422p", "yuva444p"}
    _LUT_CACHE: Dict[Any, np.ndarray] = {}

    @staticmethod
    def _build_lut(fmt: str, color_range: int, bits: int, full: bool) -> np.ndarray:
        """Ask libswscale itself what 'gray' value each luma code maps to (exact for every format/range).
        Falls back to the analytic formula if a synthetic frame cannot be built."""
        n = 1 << bits
        try:
            fr = av.VideoFrame(n, 2, fmt)
            fr.colorspace = 1
            try:
                fr.color_range = color_range
            except Exception:
                pass
            pl = fr.planes[0]
            ls = pl.line_size
            dt = np.uint8 if bits == 8 else np.uint16
            buf = np.zeros((2, ls // np.dtype(dt).itemsize), dtype=dt)
            buf[:, :n] = np.arange(n, dtype=dt)
            pl.update(buf.tobytes()[: pl.buffer_size])
            for extra in fr.planes[1:]:   # neutral chroma
                mid = (1 << (bits - 1))
                arr = np.full(extra.buffer_size // np.dtype(dt).itemsize, mid, dtype=dt)
                extra.update(arr.tobytes())
            g = fr.reformat(format="gray").to_ndarray()
            lut = g[0, :n].astype(np.float64)
            if lut.size == n:
                return lut
        except Exception:
            pass
        codes = np.arange(n, dtype=np.float64)
        if full:
            v = codes * 255.0 / (n - 1)
        else:
            v = (codes - (16 << (bits - 8))) * 255.0 / (219 << (bits - 8))
        return np.clip(np.rint(v), 0, 255)

    @staticmethod
    def _luma_hist(frame: av.VideoFrame):
        """Histogram of the luma plane + the LUT mapping each code value to the 0-255 'gray' value
        that swscale (reformat(format='gray')) would have produced. Exact, one cheap pass, no conversion.
        Returns None for formats we don't handle (caller falls back to the generic converter)."""
        fmt = frame.format.name
        plane = frame.planes[0]
        w, h, ls = plane.width, plane.height, plane.line_size
        full = fmt.startswith("yuvj") or int(frame.color_range) == 2 or fmt == "gray"
        if fmt in NativeQCAnalyzer._FAST_Y8:
            bits = 8
            y = np.frombuffer(plane, dtype=np.uint8, count=ls * h).reshape(h, ls)[:, :w]
        elif fmt.startswith("yuv") and ("10le" in fmt or "12le" in fmt):
            bits = 10 if "10le" in fmt else 12
            y = np.frombuffer(plane, dtype=np.uint16, count=(ls // 2) * h).reshape(h, ls // 2)[:, :w]
        elif fmt == "gray":
            bits = 8
            y = np.frombuffer(plane, dtype=np.uint8, count=ls * h).reshape(h, ls)[:, :w]
        else:
            return None
        key = (fmt, int(frame.color_range))
        lut = NativeQCAnalyzer._LUT_CACHE.get(key)
        if lut is None:
            lut = NativeQCAnalyzer._build_lut(fmt, int(frame.color_range), bits, full)
            NativeQCAnalyzer._LUT_CACHE[key] = lut
        # bincount needs a contiguous 1-D array; the ravel copy is a single fast memcpy
        hist = np.bincount(np.ascontiguousarray(y).ravel(), minlength=1 << bits)
        return hist, lut, w * h

    def _record_video_frame(self, frame: av.VideoFrame, video_stream, frame_duration: float,
                             fallback_index: int) -> Optional[Dict[str, Any]]:
        try:
            pts_time = float(frame.pts * video_stream.time_base) if frame.pts is not None else (fallback_index * frame_duration)
            res = self._luma_hist(frame)
            if res is not None:
                hist, lut, n = res
                black_pixels = int(hist[lut <= self.luma_black_threshold].sum())
                black_ratio = black_pixels / n
                y_avg = float((hist * lut).sum()) / n
            else:  # generic path (rgb, packed yuv ...) - identical to the original behaviour
                y_plane = frame.reformat(format='gray').to_ndarray()
                black_ratio = float(np.count_nonzero(y_plane <= self.luma_black_threshold) / y_plane.size)
                y_avg = float(np.mean(y_plane))
        except Exception:
            return None

        return {
            "timestamp": float(pts_time),
            "y_avg": float(y_avg),
            "black_ratio": float(black_ratio)
        }

    def _buffer_samples(self, track_idx: int, track_report: Dict[str, Any], ch_samples: np.ndarray) -> None:
        """Hook: base class keeps whole signal in memory (offline use). Streaming subclass overrides."""
        track_report["sample_buffer"].append(ch_samples)

    def _record_audio_frame(self, frame: av.AudioFrame, stream_index: int,
                             audio_reports: Dict[int, Dict[str, Any]],
                             stream_track_map: Dict[int, List[int]],
                             min_silence_duration: float) -> None:
        track_indices = stream_track_map.get(stream_index, [])
        if not track_indices:
            return

        samples = AudioSampleNormalizer.normalize(frame)
        if samples.size == 0:
            return

        pts_time_a = float(frame.pts * audio_reports[track_indices[0]]["time_base"]) if frame.pts is not None else 0.0

        for ch_idx, track_idx in enumerate(track_indices):
            if ch_idx >= samples.shape[0]:
                break
            track_report = audio_reports.get(track_idx)
            if not track_report:
                continue

            ch_samples = samples[ch_idx]
            if ch_samples.size == 0:
                continue

            max_sample = float(np.max(np.abs(ch_samples)))
            peak_dbfs = float(20 * np.log10(max_sample)) if max_sample > 0 else -120.0

            self._buffer_samples(track_idx, track_report, ch_samples)

            if peak_dbfs > track_report["max_peak_dbfs"]:
                track_report["max_peak_dbfs"] = peak_dbfs

            is_silence = peak_dbfs <= self.noise_floor_dbfs
            is_too_low = (not is_silence) and (peak_dbfs < self.audio_low_threshold_dbfs)
            is_too_loud = peak_dbfs > self.audio_high_threshold_dbfs

            if is_too_low or is_too_loud:
                alert_type = "TOO_LOUD" if is_too_loud else "TOO_LOW"
                last_alerts = track_report["volume_alerts"]
                
                if last_alerts and last_alerts[-1]["type"] == alert_type and (pts_time_a - last_alerts[-1]["end"]) < 0.5:
                    last_alerts[-1]["end"] = round(pts_time_a, 3)
                    last_alerts[-1]["duration"] = round(pts_time_a - last_alerts[-1]["start"], 3)
                    if peak_dbfs > last_alerts[-1]["peak_dbfs"]:
                        last_alerts[-1]["peak_dbfs"] = round(peak_dbfs, 2)
                else:
                    track_report["volume_alerts"].append({
                        "type": alert_type,
                        "start": round(pts_time_a, 3),
                        "end": round(pts_time_a, 3),
                        "duration": 0.0,
                        "peak_dbfs": round(peak_dbfs, 2)
                    })

            if is_silence:
                if "current_silence_start" not in track_report:
                    track_report["current_silence_start"] = pts_time_a
            else:
                if "current_silence_start" in track_report:
                    s_start = track_report.pop("current_silence_start")
                    duration = pts_time_a - s_start
                    if duration >= min_silence_duration:
                        track_report["silence_periods"].append({
                            "start": round(float(s_start), 3),
                            "end": round(float(pts_time_a), 3),
                            "duration": round(float(duration), 3)
                        })

    def run_qc(self, asset: VideoAsset, min_silence_duration: float = 1.0) -> Dict[str, Any]:
        container = asset.get_container()
        video_stream = container.streams.video[0] if container.streams.video else None
        audio_streams = container.streams.audio
        
        if not video_stream:
            raise ValueError("ไม่พบสัญญาณภาพ (Video Stream) ในไฟล์ดังกล่าว")
            
        fps = float(video_stream.average_rate)
        frame_duration = 1.0 / fps
        duration_seconds = float(container.duration / av.time_base) if container.duration else 0.0
        
        video_frame_stats: List[Dict[str, Any]] = []
        audio_reports = {}
        stream_track_map = {}
        global_track_idx = 0
        for stream in audio_streams:
            num_ch = len(stream.layout.channels) if stream.layout and stream.layout.channels else (stream.channels or 1)
            ch_indices = []
            for ch in range(num_ch):
                audio_reports[global_track_idx] = {
                    "track_index": global_track_idx,
                    "stream_index": stream.index,
                    "channel_index": ch,
                    "max_peak_dbfs": -120.0,
                    "silence_periods": [],
                    "volume_alerts": [],
                    "time_base": stream.time_base,
                    "sample_buffer": []
                }
                ch_indices.append(global_track_idx)
                global_track_idx += 1
            stream_track_map[stream.index] = ch_indices

        current_frame_count = 0
        last_reported_pct = 0
        
        with tqdm(total=100, desc="🔍 Processing QC", bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}% [{elapsed}<{remaining}]") as pbar:
            for packet in container.demux():
                if packet.dts is not None and packet.stream.time_base and duration_seconds > 0:
                    current_time = float(packet.dts * packet.stream.time_base)
                    current_pct = min(int((current_time / duration_seconds) * 100), 100)
                    if current_pct > last_reported_pct:
                        pbar.update(current_pct - last_reported_pct)
                        last_reported_pct = current_pct

                try:
                    frames = packet.decode()
                except Exception:
                    continue

                for frame in frames:
                    if isinstance(frame, av.VideoFrame):
                        current_frame_count += 1
                        stat = self._record_video_frame(frame, video_stream, frame_duration, current_frame_count)
                        if stat:
                            video_frame_stats.append(stat)
                    elif isinstance(frame, av.AudioFrame):
                        self._record_audio_frame(frame, packet.stream.index, audio_reports, stream_track_map, min_silence_duration)

            # Flush Decoders
            for stream in list(container.streams.video) + list(container.streams.audio):
                try:
                    leftover_frames = stream.codec_context.decode(None)
                except Exception:
                    leftover_frames = []

                for frame in leftover_frames:
                    if isinstance(frame, av.VideoFrame):
                        current_frame_count += 1
                        stat = self._record_video_frame(frame, video_stream, frame_duration, current_frame_count)
                        if stat:
                            video_frame_stats.append(stat)
                    elif isinstance(frame, av.AudioFrame):
                        self._record_audio_frame(frame, stream.index, audio_reports, stream_track_map, min_silence_duration)

            if last_reported_pct < 100:
                pbar.update(100 - last_reported_pct)
                                            
        container.close()

        video_frame_stats.sort(key=lambda f: f["timestamp"])
        for idx, f in enumerate(video_frame_stats, start=1):
            f["frame_index"] = idx

        current_frame_count = len(video_frame_stats)
        detected_blacks = self._detect_black_frames(video_frame_stats)
        consolidated_blacks = self._consolidate_black_frames(detected_blacks, frame_duration)
        
        final_audio = []
        total_duration = current_frame_count * frame_duration if current_frame_count > 0 else duration_seconds
        has_low_vol = False
        has_high_vol = False

        for stream_idx, r in audio_reports.items():
            peak_dbfs = float(r["max_peak_dbfs"])
            if "current_silence_start" in r:
                s_start = r.pop("current_silence_start")
                if total_duration - s_start >= min_silence_duration:
                    r["silence_periods"].append({
                        "start": round(float(s_start), 3),
                        "end": round(float(total_duration), 3),
                        "duration": round(float(total_duration - s_start), 3)
                    })

            for va in r["volume_alerts"]:
                if va["type"] == "TOO_LOW":
                    has_low_vol = True
                elif va["type"] == "TOO_LOUD":
                    has_high_vol = True

            final_audio.append({
                "track_index": int(r["track_index"]),
                "max_peak_dbfs": round(peak_dbfs, 2),
                "is_peaking": peak_dbfs >= 0.0,
                "silence_periods": r["silence_periods"],
                "volume_alerts": r["volume_alerts"]
            })

        # --- Actual Mono Downmix Peak ---
        # Sum samples จริงๆ ของทุก track → วัด peak ของสัญญาณรวม
        track_arrays = []
        for r in audio_reports.values():
            buf = r.pop("sample_buffer", [])
            if buf:
                full_signal = np.concatenate(buf)
                track_arrays.append(full_signal)

        if track_arrays:
            min_len = min(len(a) for a in track_arrays)
            stacked = np.stack([a[:min_len] for a in track_arrays], axis=0)  # (tracks, samples)
            mono_sum = np.sum(stacked, axis=0)                               # sum ทุก track
            peak_abs = float(np.max(np.abs(mono_sum)))
            mono_sum_peak_dbfs = round(float(20 * np.log10(peak_abs)) if peak_abs > 0 else -120.0, 2)
        else:
            mono_sum_peak_dbfs = -120.0
        mono_sum_would_clip = mono_sum_peak_dbfs >= 0.0

        actual_track_count = len(final_audio)
        audio_track_alert = None
        if self.expected_audio_tracks is not None and actual_track_count != self.expected_audio_tracks:
            audio_track_alert = {
                "expected": self.expected_audio_tracks,
                "actual": actual_track_count,
                "missing": max(0, self.expected_audio_tracks - actual_track_count),
                "extra": max(0, actual_track_count - self.expected_audio_tracks),
                "message": f"พบ Audio Track จริง {actual_track_count} tracks ไม่ตรงกับ Metadata ที่คาดหวัง ({self.expected_audio_tracks} tracks)"
            }

        return {
            "metadata": {
                "filename": asset.filename,
                "duration": round(float(total_duration), 3),
                "total_frames": int(current_frame_count),
                "fps": round(float(fps), 2)
            },
            "summary_status": {
                "has_black_frames": len(consolidated_blacks) > 0,
                "has_audio_track_mismatch": audio_track_alert is not None,
                "has_low_volume_alert": has_low_vol,
                "has_high_volume_alert": has_high_vol,
                "mono_sum_peak_dbfs": mono_sum_peak_dbfs,
                "mono_sum_would_clip": mono_sum_would_clip
            },
            "black_periods": consolidated_blacks,
            "audio_tracks_stats": final_audio,
            "audio_track_alert": audio_track_alert
        }

    def _detect_black_frames(self, video_frames: List[Dict[str, Any]], neighbor_radius: int = 2) -> List[Dict[str, Any]]:
        n = len(video_frames)
        detected = []

        for i in range(n):
            curr = video_frames[i]
            neighbor_values = []
            for offset in range(1, neighbor_radius + 1):
                if i - offset >= 0:
                    neighbor_values.append(video_frames[i - offset]["y_avg"])
                if i + offset < n:
                    neighbor_values.append(video_frames[i + offset]["y_avg"])

            is_black_dense = curr["black_ratio"] >= self.min_black_pixel_ratio
            is_luma_drop = False

            if neighbor_values:
                baseline_y = float(np.median(neighbor_values))
                if baseline_y > self.luma_black_threshold:
                    is_luma_drop = curr["y_avg"] <= baseline_y * (1 - self.temporal_drop_ratio)

            if is_luma_drop or is_black_dense:
                frame_type = "Black Frame (V-Shape Drop)" if is_luma_drop else "Black Frame (Dense Pixels)"
                detected.append({
                    "frame_index": int(curr["frame_index"]),
                    "timestamp": round(float(curr["timestamp"]), 3),
                    "y_avg": round(float(curr["y_avg"]), 2),
                    "type": frame_type
                })

        return detected

    def _consolidate_black_frames(self, frames: List[Dict], frame_dur: float) -> List[Dict]:
        if not frames: 
            return []
            
        frames = sorted(frames, key=lambda x: x["timestamp"])
        periods = []
        start_frame = frames[0]
        prev_frame = frames[0]
        
        for current_frame in frames[1:]:
            if current_frame["timestamp"] - prev_frame["timestamp"] <= (frame_dur * 1.5):
                prev_frame = current_frame
            else:
                periods.append({
                    "start": round(float(start_frame["timestamp"]), 3),
                    "end": round(float(prev_frame["timestamp"] + frame_dur), 3),
                    "duration": round(float((prev_frame["timestamp"] + frame_dur) - start_frame["timestamp"]), 3),
                    "type": start_frame.get("type", "Detected Issue")
                })
                start_frame = current_frame
                prev_frame = current_frame
                
        periods.append({
            "start": round(float(start_frame["timestamp"]), 3),
            "end": round(float(prev_frame["timestamp"] + frame_dur), 3),
            "duration": round(float((prev_frame["timestamp"] + frame_dur) - start_frame["timestamp"]), 3),
            "type": start_frame.get("type", "Detected Issue")
        })
        return periods


class MasterDashboardReporter:
    """รายงานผลออกทาง Console, JSON และ LOG"""

    @staticmethod
    def _to_timecode(seconds: float) -> str:
        hrs, remainder = divmod(int(seconds), 3600)
        mins, secs = divmod(remainder, 60)
        msecs = int(round((seconds % 1) * 1000))
        return f"{hrs:02d}:{mins:02d}:{secs:02d}.{msecs:03d}"

    @classmethod
    def export_json(cls, results: Dict[str, Any], output_path: str) -> None:
        try:
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(json_safe(results), f, indent=4, ensure_ascii=False, allow_nan=False)
            print(f"💾 [JSON EXPORTER] สรุปผลสำเร็จ: {output_path}")
        except Exception as e:
            print(f"❌ [JSON EXPORTER] Error: {e}")

    @classmethod
    def _build_log_lines(cls, results: Dict[str, Any]) -> List[str]:
        meta = results["metadata"]
        summary = results.get("summary_status", {})
        blacks = results.get("black_periods", [])
        audio = results["audio_tracks_stats"]
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        lines = [
            "═" * 75,
            "📊 NATIVE QC MASTER REPORT (EBU R128 / LUFS)",
            f"🕐 Generated   : {ts}",
            "═" * 75,
            f"📁 File Name   : {meta['filename']}",
            f"🎞️  Total Frames : {meta['total_frames']} เฟรม (@ {meta['fps']:.2f} fps)",
            f"⏱️  Video Length : {meta['duration']:.2f} วินาที",
            "═" * 75,
        ]
        mc = results.get("metadata_check")
        if mc:
            lines.append(f"🧾 [METADATA CHECK] {'✅ PASSED' if mc.get('passed') else '🚨 FAILED'} "
                         f"({mc.get('rules_count', 0)} rules, error {mc.get('errors', 0)}, warning {mc.get('warnings', 0)})")
            for v in mc.get("violations", []):
                lines.append(f"  {'🚨' if v.get('level') == 'error' else '⚠️ '} {v.get('message')}")
            if results.get("qc_mode") == "metadata_only":
                lines += ["  (จบที่ขั้น Metadata — ไม่ได้ตรวจภาพ/เสียง)", "═" * 75]
                return lines
            lines.append("═" * 75)
        lines += [
            "📌 [EXECUTIVE SUMMARY]",
            f"  • Status จอดำ/Gap      : {'🚨 DETECTED' if summary.get('has_black_frames') else '✅ PASSED'}",
            f"  • Audio Track / Ch   : {'🚨 MISMATCH' if summary.get('has_audio_track_mismatch') else '✅ PASSED'}",
            f"  • Low Volume Alert    : {'🚨 DETECTED' if summary.get('has_low_volume_alert') else '✅ PASSED'}",
            f"  • High Volume Alert   : {'🚨 DETECTED' if summary.get('has_high_volume_alert') else '✅ PASSED'}",
            f"  • Mono Sum Peak       : {summary.get('mono_sum_peak_dbfs', -120.0):.2f} dBFS  {'🚨 WOULD CLIP' if summary.get('mono_sum_would_clip') else '✅ SAFE'}",
        ]
        for p in (results.get("phase_check") or {}).get("pairs", []):
            c = "—" if p.get("correlation") is None else f"{p['correlation']:+.2f}"
            mark = {"inverted": "🚨 INVERTED", "out_of_phase": f"⚠️  OUT OF PHASE {len(p.get('out_of_phase_periods', []))} ช่วง",
                    "no_signal": "— ไม่มีสัญญาณ"}.get(p.get("status"), "✅ OK")
            lines.append(f"  • Phase {p.get('label', ''):<13}: corr {c}  {mark}")
        if "rule_failed" in summary:   # กฎ Pass/Fail ที่ใช้ตัดสิน (Settings → กฎตัดสิน Pass / Fail)
            fmt = lambda ks: ", ".join(ks) or "-"
            lines += [
                f"  • Verdict             : {summary.get('verdict')}",
                f"    - Fail (Focus)      : {fmt(summary.get('rule_failed', []))}",
                f"    - Warning           : {fmt(summary.get('rule_warned', []))}",
                f"    - Ignored           : {fmt(summary.get('rule_ignored', []))}",
            ]
        lines += [
            "═" * 75,
            "🎬 [VIDEO RESULT]"
        ]

        if not blacks:
            lines.append("  ✅ PASSED: ไม่พบจุดจอดำหรือเฟรมเสียหาย")
        else:
            lines.append(f"  🚨 DETECTED: พบความผิดปกติ {len(blacks)} ช่วง:")
            for idx, p in enumerate(blacks, 1):
                lines.append(f"    [{idx}] ⏱️ {cls._to_timecode(p['start'])} -> {cls._to_timecode(p['end'])} ({p['duration']:.3f}s) -> {p['type']}")
        lines.append("═" * 75)

        lines.append("🎵 [AUDIO RESULT — LOUDNESS ต่อ Channel (EBU R128 / LUFS)]")
        std = results.get("loudness_standard")
        if std:
            lines.append(f"  Target: {std['target_lufs']} ±{std['tolerance_lu']} LUFS | True Peak ≤ {std['true_peak_max_dbtp']} dBTP")
        # ตำแหน่งจริง: Audio Track (stream) + Channel ใน track — ตรวจย้อนด้วย ffprobe (stream #index) ได้
        from .loudness import audio_layout, describe_silence, layout_text
        lay = audio_layout(audio)
        where = lambda t: f"{lay[t['track_index']]['label']} (stream #{lay[t['track_index']]['stream_index']})"
        if audio:
            lines.append(f"  Audio: {layout_text(audio)}")
        for g in (summary.get("silence_groups") or []):
            lines.append(f"  🔇 {describe_silence(g)}")
            lines.append(f"     ตรวจซ้ำ: {g.get('verify_cmd', '')}")
        for trk in audio:
            if "integrated_lufs" in trk:
                if trk.get("is_silent_track"):
                    pk = trk.get("max_peak_dbfs", -120.0)
                    lines.append(f"  {where(trk)}: 🔇 ไม่มีสัญญาณเสียงตลอดรายการ "
                                 f"({'digital silence' if pk <= -119.9 else f'peak {pk:.2f} dBFS, < -70 LUFS'})")
                    continue
                ok = "✅ OK" if trk.get("loudness_ok") else "🚨 OUT OF SPEC"
                tp = trk.get("true_peak_dbtp")
                tp_s = f"{tp:.2f} dBTP" if tp is not None else "-"
                lines.append(f"  {where(trk)}: I = {trk['integrated_lufs']:.1f} LUFS [{ok}] | LRA {trk.get('lra_lu', 0):.1f} LU | "
                             f"TP {tp_s}{' 🔴' if trk.get('true_peak_over') else ''}")
            else:
                peak_status = "🔴 CLIP/PEAKING" if trk["is_peaking"] else "✅ OK"
                lines.append(f"  {where(trk)}: Peak = {trk['max_peak_dbfs']:.2f} dBFS  [{peak_status}]")

            v_alerts = trk.get("volume_alerts", [])
            if v_alerts:
                lines.append(f"    ⚠️  Alerts ({len(v_alerts)} ช่วง):")
                names = {"TOO_LOUD": "🔊 ดังเกิน", "TOO_LOW": "🔉 เบาเกิน", "TRUE_PEAK": "📈 True Peak เกิน"}
                for va in v_alerts:
                    lvl = va.get("level", va.get("peak_dbfs"))
                    unit = va.get("unit", "dBFS")
                    lines.append(f"      [{va['type']}] {names.get(va['type'], va['type'])}: {cls._to_timecode(va['start'])} -> "
                                 f"{cls._to_timecode(va['end'])} ({va['duration']:.3f}s) | {lvl} {unit}")
            else:
                lines.append("    ✅ ระดับเสียงผ่านเกณฑ์มาตรฐาน")

            silences = trk.get("silence_periods", [])
            if silences:
                lines.append(f"    🔕 Silence Periods ({len(silences)} ช่วง):")
                for sp in silences:
                    lines.append(f"      {cls._to_timecode(sp['start'])} -> {cls._to_timecode(sp['end'])} ({sp['duration']:.2f}s)")
        lines.append("═" * 75)
        return lines

    @classmethod
    def export_log(cls, results: Dict[str, Any], output_path: str) -> None:
        lines = cls._build_log_lines(results)
        try:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write("\n".join(lines) + "\n")
            print(f"📋 [LOG EXPORTER] บันทึก Log เรียบร้อย: {output_path}")
        except Exception as e:
            print(f"❌ [LOG EXPORTER] Error: {e}")

    @classmethod
    def show(cls, results: Dict[str, Any]) -> None:
        print("\n" + "\n".join(cls._build_log_lines(results)) + "\n")

if __name__ == "__main__":
    # 📌 1. กำหนด Path ของไฟล์วิดีโอ และ Path สำหรับออกรายงาน
    VIDEO_PATH = "./input/video.mxf"  # เปลี่ยนเป็น Path ไฟล์ของคุณ (.mxf, .mp4, .mov)
    JSON_OUTPUT = "qc_report.json"
    LOG_OUTPUT  = "qc_report.log"

    try:
        # 📌 2. โหลด Video Asset
        asset = VideoAsset(VIDEO_PATH)

        # 📌 3. กำหนดเกณฑ์วัดมาตรฐาน Broadcast QC Engine
        qc_engine = NativeQCAnalyzer(
            luma_black_threshold=45.0,         # ค่าความสว่าง Y-Plane ที่ถือว่าจอดำ (0-255)
            min_black_pixel_ratio=0.90,        # สัดส่วน พิกเซลดำต่อเฟรม (90% ขึ้นไปถือเป็นจอดำ)
            temporal_drop_ratio=0.40,          # เปอร์เซ็นต์การดรอปของความสว่างเทียบกับเฟรมข้างเคียง
            noise_floor_dbfs=-60.0,            # ระดับ Noise Floor (ต่ำกว่านี้ถือเป็น Silence/เสียงเงียบ)
            expected_audio_tracks=4,           # จำนวน Track เสียงที่คาดหวังตาม Spec
            audio_low_threshold_dbfs=-30.0,    # เกณฑ์เสียงเบาเกินไป (ต่ำกว่า -30 dBFS)
            audio_high_threshold_dbfs=-18.0    # เกณฑ์เสียงดังเกินไป (สูงกว่า -18 dBFS)
        )

        # 📌 4. สั่งประมวลผล QC
        report_results = qc_engine.run_qc(asset, min_silence_duration=1.0)

        # 📌 5. แสดงผลลัพธ์และส่งออกรายงาน
        MasterDashboardReporter.show(report_results)                # แสดงผลบน Terminal
        MasterDashboardReporter.export_json(report_results, JSON_OUTPUT) # บันทึกไฟล์ JSON
        MasterDashboardReporter.export_log(report_results, LOG_OUTPUT)   # บันทึกไฟล์ Log Text

    except Exception as e:
        print(f"❌ ระบบทำงานขัดข้อง: {e}")