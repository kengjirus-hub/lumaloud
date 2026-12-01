"""
QC Manager — คิวงานตรวจ QC, รายงาน, การแยกไฟล์ผ่าน/Error, Error Shots
ค่าพารามิเตอร์ทั้งหมดมาจาก qcsuite.settings.AppConfig (ที่เดียว)
"""
import os
import re
import time
import json
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Callable, List, Tuple
import logging
import shutil
import uuid

import av
import numpy as np

from qcsuite.engine.analyzer import (
    VideoAsset,
    AudioSampleNormalizer,
    NativeQCAnalyzer,
    MonoSumAccumulator,
    MasterDashboardReporter,
)
from qcsuite.engine.metadata import FFprobeMetadataExtractor
from qcsuite.engine.loudness import (TrackLoudnessMeter, audio_layout, build_alerts, downsample_timeline,
                                     layout_text, lin_to_db, silence_groups, silence_issues)
from qcsuite.engine.error_shots import extract_error_shots
from qcsuite.engine.metadata_rules import MetadataRules
from qcsuite.engine import qc_rules
from qcsuite.engine.phase import PhaseAccumulator, pair_label, resolve_pairs
from qcsuite.settings import AppConfig
from qcsuite.settings.parameters import PARAM_MAP
from qcsuite.services.sources import (OFFLINE_ID, ClaimStore, Workspace, node_id, online_workspaces,
                                      split_ref, valid_name)

log = logging.getLogger(__name__)


def audio_layout_alert(tracks: int, channels: int, layout: List[int],
                       want_tracks: Optional[int], want_channels: Optional[int]) -> Optional[Dict[str, Any]]:
    """เทียบจำนวน Audio Track (stream) และ Channel (รวมทุก track) กับที่ต้องมี — None = ตรง / ไม่บังคับ"""
    bad = []
    if want_tracks is not None and tracks != want_tracks:
        bad.append(f"Audio Track {tracks} (ต้องมี {want_tracks})")
    if want_channels is not None and channels != want_channels:
        bad.append(f"Channel รวม {channels} (ต้องมี {want_channels})")
    if not bad:
        return None
    return {
        "actual_tracks": tracks, "expected_tracks": want_tracks,
        "actual_channels": channels, "expected_channels": want_channels,
        "layout": layout,
        # คีย์เดิม (actual / expected) = ค่าที่ไม่ตรงตัวแรก — ระบบที่อ่านรายงานเดิมยังใช้ได้
        "actual": tracks if want_tracks is not None and tracks != want_tracks else channels,
        "expected": want_tracks if want_tracks is not None and tracks != want_tracks else want_channels,
        "message": (f"จำนวนเสียงไม่ตรง: {' · '.join(bad)} — ไฟล์มี {tracks} Audio Track "
                    f"({' + '.join(f'{n} ch' for n in layout) or 'ไม่มีเสียง'})"),
    }


class StreamableQCAnalyzer(NativeQCAnalyzer):
    """
    ขยายขีดความสามารถของ NativeQCAnalyzer ให้ส่ง Real-time Event Callbacks
    และรองรับการสั่ง Cancel กลางคัน + วัดความดังแบบ LUFS (EBU R128)
    """
    decode_threads: int = 0  # 0 = let FFmpeg decide

    def __init__(self, settings: Dict[str, Any]):
        super().__init__(
            luma_black_threshold=settings["luma_black_threshold"],
            min_black_pixel_ratio=settings["min_black_pixel_ratio"],
            temporal_drop_ratio=settings["temporal_drop_ratio"],
            expected_audio_tracks=settings["expected_audio_tracks"],
        )
        self.cfg = dict(settings)
        self.expected_audio_channels = settings.get("expected_audio_channels")

    def _buffer_samples(self, track_idx, track_report, ch_samples):
        self._mono.add(track_idx, ch_samples)

    def _record_audio_frame(self, frame, stream_index, audio_reports, stream_track_map, min_silence_duration):
        """sample peak + mono-sum + feed every channel to its ebur128 meter"""
        track_indices = stream_track_map.get(stream_index, [])
        if not track_indices:
            return
        for ti in track_indices:
            self._meters[ti].push(frame)
        samples = AudioSampleNormalizer.normalize(frame)
        if samples.size == 0:
            return
        t = float(frame.pts * audio_reports[track_indices[0]]["time_base"]) if frame.pts is not None else 0.0
        t_end = t + (frame.samples / frame.sample_rate if frame.sample_rate else 0.0)
        tp_max = self.cfg["true_peak_max_dbtp"]
        for ch_idx, ti in enumerate(track_indices):
            if ch_idx >= samples.shape[0]:
                break
            ch = samples[ch_idx]
            if ch.size == 0:
                continue
            peak = float(np.max(np.abs(ch)))
            r = audio_reports[ti]
            if peak > r["max_sample_peak"]:
                r["max_sample_peak"] = peak
            pdb = lin_to_db(peak)
            if pdb > tp_max:
                r["sp_overs"].append((round(t_end, 3), round(pdb, 2)))
            self._mono.add(ti, ch)
            phase = getattr(self, "_phase", None)
            if phase is not None:
                phase.add(ti, ch, frame.sample_rate)

    def run_qc_stream(
        self,
        asset: VideoAsset,
        min_silence_duration: float = 1.0,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        log_callback: Optional[Callable[[str, str], None]] = None,
        cancel_event: Optional[threading.Event] = None
    ) -> Dict[str, Any]:
        container = asset.get_container()
        video_stream = container.streams.video[0] if container.streams.video else None
        audio_streams = container.streams.audio
        # ขอบเขตการตรวจ (แอป Standalone ส่งมา — Server ไม่ตั้ง = ตรวจทุกอย่างเหมือนเดิม)
        #   _scope_video=False        -> ไม่ถอดรหัสภาพ (ไม่ตรวจจอดำ)
        #   _scope_audio_tracks=[1,3] -> ถอดรหัสเฉพาะ Audio Track ที่ 1 และ 3 (ลำดับ audio stream ของไฟล์) · [] = ไม่ตรวจเสียง
        scope_video = bool(self.cfg.get("_scope_video", True))
        sel_tracks = self.cfg.get("_scope_audio_tracks")

        if not video_stream and scope_video:
            container.close()
            raise ValueError("ไม่พบสัญญาณภาพ (Video Stream) ในไฟล์ดังกล่าว")

        try:
            if video_stream is not None:
                video_stream.thread_type = "AUTO"
                if self.decode_threads > 0:
                    video_stream.thread_count = self.decode_threads
        except Exception:
            pass

        fps = float(video_stream.average_rate) if video_stream is not None and video_stream.average_rate else 25.0
        frame_duration = 1.0 / fps
        duration_seconds = float(container.duration / av.time_base) if container.duration else 0.0
        
        if log_callback:
            log_callback("INFO", f"เปิด Container สำเร็จ: {asset.filename}")
            if video_stream is not None:
                log_callback("INFO", f"Video Stream: {video_stream.codec_context.name}, FPS: {fps:.2f}, ความยาว: {duration_seconds:.2f} วินาที"
                             + ("" if scope_video else " — ไม่ตรวจภาพ (ตามขอบเขตที่เลือก)"))
        
        video_frame_stats: List[Dict[str, Any]] = []
        audio_reports = {}
        stream_track_map = {}
        self._meters: Dict[int, TrackLoudnessMeter] = {}
        global_track_idx = 0
        for stream in audio_streams:
            num_ch = len(stream.layout.channels) if stream.layout and stream.layout.channels else (stream.channels or 1)
            ch_indices = []
            for ch in range(num_ch):
                audio_reports[global_track_idx] = {
                    "track_index": global_track_idx,
                    "stream_index": stream.index,
                    "channel_index": ch,
                    "max_sample_peak": 0.0,
                    "sp_overs": [],
                    "time_base": stream.time_base,
                }
                self._meters[global_track_idx] = TrackLoudnessMeter(stream, ch, global_track_idx)
                ch_indices.append(global_track_idx)
                global_track_idx += 1
            stream_track_map[stream.index] = ch_indices

        # ชื่อตำแหน่งจริง: Audio Track (stream) ที่ n + Channel ใน track นั้น — "A1 Ch3" / mono track = "A3"
        #   คำนวณจากทุก track ของไฟล์ก่อนกรอง -> ตรวจแค่ A3 ก็ยังชื่อ A3
        where = {ti: lbl["label"] for ti, lbl in audio_layout(list(audio_reports.values())).items()}
        self._where = where
        self._full_layout = None
        if sel_tracks is not None:
            self._full_layout = [len(stream_track_map[st.index]) for st in audio_streams]   # จำนวน channel ต่อ track ทั้งไฟล์
            keep = {int(n) for n in sel_tracks}
            skipped = [st for n, st in enumerate(audio_streams, 1) if n not in keep]
            audio_streams = [st for n, st in enumerate(audio_streams, 1) if n in keep]
            for st in skipped:
                for ti in stream_track_map.pop(st.index, []):
                    audio_reports.pop(ti, None)
                    self._meters.pop(ti, None)
            if log_callback:
                missing = sorted(n for n in keep if n > len(self._full_layout))
                log_callback("INFO", "ตรวจเฉพาะ Audio Track: " + (", ".join(f"A{n}" for n in sorted(keep) if n <= len(self._full_layout))
                                                                 or "ไม่ตรวจเสียง"))
                if missing:
                    log_callback("WARN", "ไม่มี Audio Track " + ", ".join(f"A{n}" for n in missing)
                                 + f" ในไฟล์ (มี {len(self._full_layout)} track)")
        if log_callback and audio_reports:
            log_callback("INFO", "Audio: " + layout_text(list(audio_reports.values())))
        self._mono = MonoSumAccumulator(global_track_idx)
        self._phase = None
        if self.cfg.get("phase_check_enabled", True):
            layouts = [(s.layout.name if s.layout else "") for s in audio_streams]
            pairs, warn = resolve_pairs(self.cfg.get("phase_pairs", "auto"),
                                        [stream_track_map[s.index] for s in audio_streams], layouts)
            if log_callback:
                if warn:
                    log_callback("WARN", f"Phase Check: {warn}")
                log_callback("INFO", "Phase Check: " + (", ".join(pair_label(where[a], where[b]) for a, b in pairs)
                                                        or "ไม่มีคู่ channel ให้ตรวจ"))
            if pairs:
                self._phase = PhaseAccumulator(pairs, self.cfg.get("phase_window_sec", 0.4),
                                               self.cfg.get("phase_min_level_dbfs", -45.0), labels=where)
        current_frame_count = 0
        last_reported_pct = -1
        start_wall_time = time.time()
        last_update_wall_time = start_wall_time
        last_frame_count_checkpoint = 0
        current_fps_speed = 0.0

        read_streams = ([video_stream] if scope_video and video_stream is not None else []) + list(audio_streams)
        if not read_streams:
            container.close()
            raise ValueError("ไม่มี stream ที่ต้องตรวจ (ปิดทั้งภาพและเสียง หรือไม่มี Audio Track ที่เลือกในไฟล์)")
        for packet in container.demux(*read_streams):
            if cancel_event and cancel_event.is_set():
                container.close()
                if log_callback:
                    log_callback("WARN", "การประมวลผลถูกยกเลิกโดยผู้ใช้ (Aborted by user)")
                raise InterruptedError("QC Process was cancelled by user")

            current_time = 0.0
            if packet.dts is not None and packet.stream.time_base and duration_seconds > 0:
                current_time = float(packet.dts * packet.stream.time_base)
                current_pct = min(int((current_time / duration_seconds) * 100), 100)
            else:
                current_pct = last_reported_pct if last_reported_pct >= 0 else 0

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

            now = time.time()
            if (now - last_update_wall_time >= 0.15) or (current_pct > last_reported_pct and current_pct % 2 == 0):
                time_delta = now - last_update_wall_time
                frames_delta = current_frame_count - last_frame_count_checkpoint
                if time_delta > 0:
                    current_fps_speed = round(frames_delta / time_delta, 1)
                
                last_update_wall_time = now
                last_frame_count_checkpoint = current_frame_count
                last_reported_pct = current_pct
                
                elapsed = now - start_wall_time
                eta = (elapsed / (current_pct / 100.0) - elapsed) if current_pct > 1 else 0.0

                live_lufs = {}
                for ti, m in self._meters.items():
                    lp = m.last
                    if lp:
                        live_lufs[ti] = {"m": round(lp[1], 1), "s": round(lp[2], 1),
                                         "i": round(m.integrated, 1), "t": lp[0], "w": self._where.get(ti, "")}

                if progress_callback:
                    progress_callback({
                        "progress": current_pct,
                        "stage": "Demuxing & Frame Analysis",
                        "current_time": round(current_time, 2),
                        "duration": round(duration_seconds, 2),
                        "frame_count": current_frame_count,
                        "fps": round(fps, 2),
                        "speed_fps": current_fps_speed,
                        "elapsed_sec": round(elapsed, 1),
                        "eta_sec": round(max(0.0, eta), 1),
                        "audio_lufs": live_lufs,
                        "latest_y_avg": video_frame_stats[-1]["y_avg"] if video_frame_stats else 0.0
                    })

        # Flush decoders
        if log_callback:
            log_callback("INFO", "กำลังระบาย Decoder Buffer (Flushing Decoder Buffer)...")
            
        for stream in read_streams:
            if cancel_event and cancel_event.is_set():
                container.close()
                raise InterruptedError("QC Process was cancelled by user")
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

        container.close()
        for m in self._meters.values():
            m.flush()

        if log_callback:
            log_callback("INFO", f"ถอดรหัสเสร็จสิ้น รวมทั้งสิ้น {len(video_frame_stats)} เฟรม กำลังวิเคราะห์สัญญาณเชิงลึก...")
            bad = [f"{self._where.get(m.track_index, m.track_index + 1)}: {m.error}" for m in self._meters.values() if m.error]
            if bad:
                log_callback("ERROR", "LUFS meter ใช้งานไม่ได้บาง channel: " + "; ".join(bad))

        if progress_callback:
            progress_callback({
                "progress": 95,
                "stage": "Consolidating Metrics & Artifacts",
                "current_time": round(duration_seconds, 2),
                "duration": round(duration_seconds, 2),
                "frame_count": current_frame_count,
                "fps": round(fps, 2),
                "speed_fps": 0.0,
                "elapsed_sec": round(time.time() - start_wall_time, 1),
                "eta_sec": 0.0,
                "audio_lufs": {},
                "latest_y_avg": 0.0
            })

        # เรียงลำดับเฟรมและวิเคราะห์ Black frames
        video_frame_stats.sort(key=lambda f: f["timestamp"])
        for idx, f in enumerate(video_frame_stats, start=1):
            f["frame_index"] = idx

        current_frame_count = len(video_frame_stats)
        detected_blacks = self._detect_black_frames(video_frame_stats)
        all_blacks = self._consolidate_black_frames(detected_blacks, frame_duration)
        min_black = float(self.cfg.get("min_black_duration", 0.0))
        consolidated_blacks = [b for b in all_blacks if b["duration"] >= min_black - 1e-6]
        ignored_blacks = len(all_blacks) - len(consolidated_blacks)

        total_duration = current_frame_count * frame_duration if current_frame_count > 0 else duration_seconds
        cfg = self.cfg
        final_audio, timeline_tracks = [], []
        for ti in sorted(audio_reports):
            r = audio_reports[ti]
            meter = self._meters[ti]
            lu = build_alerts(meter, cfg, r["sp_overs"])
            sp_db = lin_to_db(r["max_sample_peak"])
            final_audio.append({
                "track_index": ti,
                "stream_index": r["stream_index"],
                "channel_index": r["channel_index"],
                "label": self._where.get(ti, f"Ch{ti + 1}"),   # ตำแหน่งจริง เช่น "A1 Ch3" (Audio Track 1, channel 3)
                "max_peak_dbfs": round(sp_db, 2),          # sample peak (เก็บไว้เพื่อเทียบ)
                "is_peaking": sp_db >= 0.0,
                **lu,
            })
            tl = downsample_timeline(meter.points)
            tl["track_index"] = ti
            timeline_tracks.append(tl)

        voiced = [t for t in final_audio if not t["is_silent_track"]]
        has_low_vol = any(a["type"] == "TOO_LOW" for t in final_audio for a in t["volume_alerts"])
        has_high_vol = any(a["type"] == "TOO_LOUD" for t in final_audio for a in t["volume_alerts"])
        has_tp_over = any(t["true_peak_over"] for t in final_audio)
        has_loud_spec = any(not t["loudness_ok"] for t in voiced)
        # Track (T) = 1 channel — จัดกลุ่มตาม Audio Stream จริง: ทั้ง stream เงียบ vs บาง channel ว่าง
        silence = silence_groups(final_audio, asset.filename)
        silent_tracks = [n for g in silence if g["whole"] for n in g["tracks"]]
        silent_channels = [n for g in silence if not g["whole"] for n in g["tracks"]]
        has_silence = any(t["silence_periods"] for t in voiced)
        program_i = max((t["integrated_lufs"] for t in voiced), default=None)

        # Mono downmix peak (computed incrementally while decoding - no full-signal buffering)
        peak_abs = self._mono.finalize()
        mono_sum_peak_dbfs = round(float(20 * np.log10(peak_abs)) if peak_abs > 0 else -120.0, 2)
        mono_sum_would_clip = mono_sum_peak_dbfs >= 0.0

        # Phase / Polarity
        phase_check = self._phase.finalize(cfg) if self._phase is not None else {
            "enabled": bool(cfg.get("phase_check_enabled", True)), "pairs": []}
        inverted_pairs = [p["label"] for p in phase_check["pairs"] if p["polarity_inverted"]]
        oop_pairs = [p["label"] for p in phase_check["pairs"] if p["out_of_phase_periods"]]
        if log_callback and phase_check["pairs"]:
            def _fmt_pair(p):
                c = "—" if p["correlation"] is None else f"{p['correlation']:+.2f}"
                return f"{p['label']} {c} ({p['status']})"
            log_callback("INFO", "Phase Correlation: " + " | ".join(_fmt_pair(p) for p in phase_check["pairs"]))

        # Audio Track = stream ของไฟล์ · Channel = ช่องภายใน track (ตรงกับ ffprobe: stream / channels)
        layout = self._full_layout or [sum(1 for t in final_audio if t["stream_index"] == k)   # channel ต่อ track
                                       for k in sorted({t["stream_index"] for t in final_audio})]
        audio_track_alert = audio_layout_alert(len(layout), sum(layout), layout,
                                               self.expected_audio_tracks, self.expected_audio_channels)

        summary_status = {
            "has_black_frames": len(consolidated_blacks) > 0,
            "black_frame_count": len(consolidated_blacks),
            "min_black_duration": min_black,
            "has_audio_track_mismatch": audio_track_alert is not None,
            "has_low_volume_alert": has_low_vol,
            "has_high_volume_alert": has_high_vol,
            "has_true_peak_over": has_tp_over,
            "has_loudness_out_of_spec": has_loud_spec,
            "has_silence": has_silence,
            "silent_tracks": silent_tracks,            # T ของ stream ที่เงียบทั้ง stream
            "silent_channels": silent_channels,        # T ของ channel ที่ว่างใน stream ที่ยังมีเสียง
            "silence_groups": silence,                 # รายละเอียดตรวจย้อนได้ (stream / channel / peak / คำสั่ง ffmpeg)
            "program_integrated_lufs": program_i,
            "mono_sum_peak_dbfs": mono_sum_peak_dbfs,
            "mono_sum_would_clip": mono_sum_would_clip,
            "has_phase_inverted": bool(inverted_pairs),
            "has_out_of_phase": bool(oop_pairs),
            "phase_inverted_pairs": inverted_pairs,
            "out_of_phase_pairs": oop_pairs,
        }
        # Verdict ตามกฎ Pass/Fail ใน Settings (fail -> FAILED, warn -> WARNING, ignore -> ไม่นับ)
        verdict = qc_rules.apply(summary_status, qc_rules.rules_from(cfg))

        if log_callback:
            if ignored_blacks:
                log_callback("INFO", f"ข้ามจอดำที่สั้นกว่า {min_black:.2f}s จำนวน {ignored_blacks} ช่วง")
            loud_txt = " | ".join(
                f"{t['label']}: " + ("เงียบตลอดรายการ" if t["is_silent_track"] else
                                                  f"{t['integrated_lufs']} LUFS / TP {t['true_peak_dbtp']} dBTP")
                for t in final_audio)
            log_callback("INFO", f"Loudness (target {cfg['loudness_target_lufs']} ±{cfg['loudness_tolerance_lu']} LU): {loud_txt or '-'}")
            log_callback("SUCCESS", f"การวิเคราะห์เสร็จสมบูรณ์ 100%! พบจอดำ {len(consolidated_blacks)} ช่วง | Verdict: {verdict}")

        return {
            "metadata": {
                "filename": asset.filename,
                "duration": round(float(total_duration), 3),
                "total_frames": int(current_frame_count),
                "fps": round(float(fps), 2)
            },
            "loudness_standard": {
                "unit": "LUFS", "standard": "EBU R128 / ITU-R BS.1770-4",
                "target_lufs": cfg["loudness_target_lufs"], "tolerance_lu": cfg["loudness_tolerance_lu"],
                "true_peak_max_dbtp": cfg["true_peak_max_dbtp"],
                "short_term_high_lufs": cfg["short_term_high_lufs"],
                "short_term_low_lufs": cfg["short_term_low_lufs"],
                "silence_threshold_lufs": cfg["silence_threshold_lufs"],
            },
            "summary_status": summary_status,
            "black_periods": consolidated_blacks,
            "audio_tracks_stats": final_audio,
            "audio_track_alert": audio_track_alert,
            "loudness_timeline": {"interval_sec": 0.1, "tracks": timeline_tracks},
            "phase_check": phase_check,
        }


def _scope_text(scope: Optional[Dict[str, Any]]) -> Optional[str]:
    """ข้อความขอบเขตของงานตรวจบางส่วน (None = ตรวจทั้งหมด)"""
    if not scope:
        return None
    from qcsuite.engine import scope as sc
    return scope.get("text") or sc.describe(scope)


class QCDisabledError(RuntimeError):
    """Web App (QC_ROLE=web) ไม่ตรวจ QC เอง — Desktop App เป็นผู้ตรวจ"""

    def __init__(self):
        super().__init__("Web App ไม่ตรวจ QC เอง — ไฟล์ใน Input จะถูกตรวจโดย Desktop App อัตโนมัติ")


class QCManager:
    """
    Job-based QC manager.
    - many files can be queued; up to `max_workers` are analysed concurrently
    - every job owns its progress, cancel flag, settings snapshot and report
    - PASSED/WARNING files are sorted automatically, everything else waits for approval
    """

    ACTIVE = ("queued", "running")
    FINISHED = ("completed", "error", "cancelled")

    def __init__(self, config: AppConfig, notifier: Optional[Callable[..., None]] = None):
        self.config = config
        self.notifier = notifier            # notifier(event, **data) -> ส่ง Alert ให้ผู้ใช้
        # prefs_provider(user_id) -> ค่าส่วนตัวของผู้สั่งตรวจ (เช่น ความยาว Error Shot) — ตั้งโดย web app
        self.prefs_provider: Optional[Callable[[int], Dict[str, Any]]] = None
        self.workspace_dir = str(config.root)
        self.node = node_id(config.root / "data" / "state")
        self.claims = ClaimStore(self.node)
        self.claims.progress_provider = self._claim_progress
        self._apply_system_settings(initial=True)

        self.lock = threading.RLock()
        self.cpu_count = os.cpu_count() or 4
        self.max_workers = int(config["max_workers"])

        self.jobs: Dict[str, Dict[str, Any]] = {}
        self.job_order: List[str] = []
        self.logs: List[Dict[str, Any]] = []
        self._log_seq = 0
        self.last_finished_id: Optional[str] = None

        state_dir = config.root / "data" / "state"
        state_dir.mkdir(parents=True, exist_ok=True)
        self.disposition_file = str(state_dir / "disposition.json")
        self.disposition_history: List[Dict[str, Any]] = []
        self._reserved_reports: set = set()
        self.meta_rules = MetadataRules(config.root / "config" / "metadata_rules.yaml")
        self._load_disposition()
        self._migrate_legacy_pending()
        config.on_change(self._on_settings_changed)

    @property
    def settings(self) -> Dict[str, Any]:
        return self.config.qc_settings()

    def _apply_system_settings(self, initial: bool = False) -> None:
        c = self.config
        self.input_dir = str(c.path("input_dir"))
        self.output_dir = str(c.path("output_dir"))
        self.passed_dir = str(c.path("passed_dir"))
        self.failed_dir = str(c.path("failed_dir"))
        self.error_shots_dir = str(c.path("error_shots_dir"))
        self.transfer_mode = c["transfer_mode"]
        self.auto_sort = bool(c["auto_sort"])
        self.max_log_entries = int(c["max_log_entries"])
        for d in (self.input_dir, self.output_dir, self.passed_dir, self.failed_dir, self.error_shots_dir):
            os.makedirs(d, exist_ok=True)
        # แหล่งไฟล์: Offline (โฟลเดอร์ในเครื่องด้านบน) + Online (Mapping Path บน NAS)
        self.offline = Workspace(id=OFFLINE_ID, kind="offline", label="Offline", input=self.input_dir,
                                 output=self.output_dir, passed=self.passed_dir, failed=self.failed_dir,
                                 error_shots=self.error_shots_dir)
        # Web App: input_dir ฯลฯ ชี้ไปที่ Online Folder อยู่แล้ว -> ไม่เพิ่ม Mapping ซ้ำ (Mapping มีไว้แจกให้ Desktop)
        online = [] if c.is_web else online_workspaces(c["online_sources"])
        for ws in online:
            ws.ensure()
        self.workspaces: Dict[str, Workspace] = {OFFLINE_ID: self.offline, **{w.id: w for w in online}}

    # ------------------------------------------------------------------ sources (Offline / Online)
    def online_sources(self) -> List[Workspace]:
        return [w for w in self.workspaces.values() if w.is_online]

    def sources_status(self, with_paths: bool = False) -> List[Dict[str, Any]]:
        return [w.public(with_paths) for w in self.workspaces.values()]

    def resolve_ref(self, ref: str) -> Tuple[Workspace, str]:
        """"a.mxf" (Offline) | "QC_NAS/a.mxf" (Online) | path เต็มที่อยู่ใน Input ของแหล่งใดแหล่งหนึ่ง
        -> (workspace, ชื่อไฟล์) — ValueError ถ้าไม่ใช่ไฟล์ใน Input"""
        if ref and os.path.isabs(ref):
            for ws in self.workspaces.values():
                if ws.owns(ref) == "input":
                    return ws, os.path.basename(ref)
            raise ValueError("อนุญาตเฉพาะไฟล์ในโฟลเดอร์ Input")
        sid, name = split_ref(ref)
        ws = self.workspaces.get(sid)
        if not ws:
            raise ValueError(f"ไม่รู้จักแหล่งไฟล์ '{sid}'")
        if not valid_name(name):
            raise ValueError("อนุญาตเฉพาะไฟล์ในโฟลเดอร์ Input")
        return ws, name

    def ws_for_path(self, path: str) -> Workspace:
        for ws in self.workspaces.values():
            if ws.owns(path):
                return ws
        return self.offline

    def report_dirs(self) -> List[str]:
        out = []
        for ws in self.workspaces.values():
            if os.path.isdir(ws.output) and ws.output not in out:
                out.append(ws.output)
        return out

    @staticmethod
    def _inside(base: str, rel: str) -> Optional[str]:
        full = os.path.realpath(os.path.join(base, rel))
        return full if full.startswith(os.path.realpath(base) + os.sep) and os.path.isfile(full) else None

    def report_path(self, rel: str) -> Optional[str]:
        """รายงาน (ชื่อไฟล์ใน output/) จากทุกแหล่ง"""
        for d in self.report_dirs():
            p = self._inside(d, rel or "")
            if p:
                return p
        return None

    def shot_path(self, rel: str) -> Optional[str]:
        for ws in self.workspaces.values():
            p = self._inside(ws.error_shots, rel or "")
            if p:
                return p
        return None

    def _claim_progress(self, ref: str) -> Optional[Dict[str, Any]]:
        """ความคืบหน้าของงาน (ref) ที่เขียนลง claim บน NAS ให้ Web App แสดง"""
        with self.lock:
            j = next((j for j in self.jobs.values() if j.get("ref") == ref and j["status"] in self.ACTIVE), None)
            if not j:
                return None
            p = self._public(j)
        return {k: p.get(k) for k in ("status", "progress", "stage", "eta_sec", "elapsed_sec", "current_time",
                                      "duration", "queued_at", "started_at")} | {
            "submitted_by": (p.get("submitted_by") or {}).get("name")}

    def remote_jobs(self) -> List[Dict[str, Any]]:
        """Web App: งานที่ Desktop กำลังตรวจ (อ่านจาก claim ใน Input) — แสดงใน Monitoring"""
        out = []
        for ws in self.workspaces.values():
            for c in self.claims.active_claims(ws):
                if c.get("node") == self.node:
                    continue
                pr = c.get("progress") or {}
                node = c.get("node") or "?"
                key = f"remote:{ws.id}:{c['filename']}"
                t = pr.get("started_at") or c.get("time") or c["mtime"]
                out.append({
                    "id": key, "queued_at": t, "started_at": t,
                    "key": key, "job_id": None, "remote": True, "remote_node": node,
                    "filename": c["filename"], "status": "queued" if pr.get("status") == "queued" else "running",
                    "progress": int(pr.get("progress") or 0), "stage": pr.get("stage") or f"กำลังตรวจที่ {node}",
                    "eta_sec": pr.get("eta_sec") or 0, "current_time": pr.get("current_time") or 0,
                    "duration": pr.get("duration") or 0,
                    "time": t,
                    "submitted_by": {"id": None, "name": f"{pr.get('submitted_by') or c.get('by') or 'Desktop'} @ {node}"},
                    "updated": c["mtime"],
                })
        return out

    def _release_claim(self, job: Dict[str, Any]) -> None:
        ws = job.get("ws")
        if ws is not None and ws.is_online:
            self.claims.release(ws, job["filename"])

    def _on_settings_changed(self, applied: Dict[str, Any]) -> None:
        with self.lock:
            self._apply_system_settings()
            if "max_workers" in applied:
                self.max_workers = int(applied["max_workers"])
                self._dispatch_locked()

    def _notify(self, event: str, **data: Any) -> None:
        if self.notifier:
            try:
                self.notifier(event, **data)
            except Exception as e:
                log.error("notifier failed: %s", e)

    # ------------------------------------------------------------------ helpers
    def add_log(self, level: str, message: str, job_id: Optional[str] = None) -> None:
        with self.lock:
            self._log_seq += 1
            job = self.jobs.get(job_id) if job_id else None
            self.logs.append({
                "seq": self._log_seq,
                "timestamp": datetime.now().strftime("%H:%M:%S.%f")[:-3],
                "level": level,
                "message": message,
                "job_id": job_id,
                "filename": job["filename"] if job else None,
            })
            if len(self.logs) > self.max_log_entries * 1.5:
                self.logs = self.logs[-self.max_log_entries:]

    def logs_since(self, seq: int) -> List[Dict[str, Any]]:
        with self.lock:
            return [l for l in self.logs if l["seq"] > seq]

    def set_max_workers(self, n: int) -> int:
        self.config.update({"max_workers": n}, allow_advanced=True)
        return self.max_workers

    # ------------------------------------------------------------------ job queue
    def _public(self, j: Dict[str, Any]) -> Dict[str, Any]:
        p = j["progress"]
        done = j["status"] in self.FINISHED
        pct = 100 if j["status"] == "completed" else int(p.get("progress", 0))
        return {
            "id": j["id"], "filename": j["filename"], "status": j["status"],
            "source": j.get("source", OFFLINE_ID), "ref": j.get("ref", j["filename"]),
            "progress": pct, "stage": p.get("stage", ""),
            "elapsed_sec": p.get("elapsed_sec", 0) if not done else j.get("elapsed_sec", p.get("elapsed_sec", 0)),
            "eta_sec": p.get("eta_sec", 0) if j["status"] == "running" else 0,
            "speed_fps": p.get("speed_fps", 0), "frame_count": p.get("frame_count", 0),
            "current_time": p.get("current_time", 0), "duration": p.get("duration", 0),
            "latest_y_avg": p.get("latest_y_avg", 0),
            "audio_lufs": p.get("audio_lufs", {}) if j["status"] == "running" else {},
            "verdict": j.get("verdict"), "issues": j.get("issues", []),
            "issue_levels": j.get("issue_levels", []),
            "error": j.get("error"), "disposition": j.get("disposition"),
            "report_json": j.get("report_json"),
            "report_file": os.path.basename(j["report_json"]) if j.get("report_json") else None,
            "metadata_check": j.get("metadata_check"), "qc_mode": j.get("qc_mode"),
            "submitted_by": j.get("submitted_by"),
            "scope_text": _scope_text(j.get("scope")),
            "queued_at": j["queued_at"], "started_at": j.get("started_at"), "finished_at": j.get("finished_at"),
        }

    def list_jobs(self) -> List[Dict[str, Any]]:
        with self.lock:
            return [self._public(self.jobs[i]) for i in self.job_order if i in self.jobs]

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            j = self.jobs.get(job_id)
            return self._public(j) if j else None

    def enqueue(self, filename: str, custom_settings: Optional[Dict[str, Any]] = None,
                submitted_by: Optional[Dict[str, Any]] = None,
                scope: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """filename = ref ของไฟล์: "a.mxf" (Offline) หรือ "QC_NAS/a.mxf" (Online)
        scope = ขอบเขตการตรวจ (qcsuite/engine/scope.py) — None / ตรวจทั้งหมด = ปกติ
                ตรวจบางส่วน = ไม่แยกไฟล์ (ไฟล์อยู่ที่ Input เหมือนเดิม) เพราะยังไม่ได้ตรวจครบทุกหัวข้อ"""
        from qcsuite.engine import scope as sc
        scope = sc.clean(scope) if scope is not None else None
        if scope is not None and sc.is_full(scope):
            scope = None
        if self.config.is_web:
            raise QCDisabledError()
        ws, name = self.resolve_ref(filename)
        file_path = os.path.join(ws.input, name)
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File not found: {filename}")

        def busy() -> None:
            for j in self.jobs.values():
                if j["path"] == file_path and j["status"] in self.ACTIVE:
                    raise ValueError(f"{name} อยู่ในคิวหรือกำลังตรวจอยู่แล้ว")

        with self.lock:
            busy()
        claimed = False
        if ws.is_online:   # Online: จองไฟล์ก่อน (หลายเครื่องเฝ้าโฟลเดอร์เดียวกัน)
            self.claims.claim(ws, name, {"by": (submitted_by or {}).get("name")})
            claimed = True
            if not os.path.exists(file_path):          # เครื่องอื่นตรวจเสร็จและย้ายไปแล้ว
                self.claims.release(ws, name)
                raise FileNotFoundError(f"File not found: {filename}")
        try:
            with self.lock:
                busy()
                settings = self.config.coerce_qc({**self._personal_qc(submitted_by), **(custom_settings or {})})
                job = {
                    "id": uuid.uuid4().hex[:8],
                    "path": file_path,
                    "filename": name,
                    "source": ws.id,
                    "ref": ws.ref(name),
                    "ws": ws,
                    "status": "queued",
                    "settings": settings,
                    "cancel": threading.Event(),
                    "progress": {"progress": 0, "stage": "Queued", "audio_peaks": {}},
                    "queued_at": time.time(),
                    "issues": [],
                    "submitted_by": submitted_by or {"id": None, "name": "system"},
                    "scope": scope,
                }
                self.jobs[job["id"]] = job
                self.job_order.append(job["id"])
                self._trim_locked()
                self._dispatch_locked()
                pub = self._public(job)
        except Exception:
            if claimed:
                self.claims.release(ws, name)
            raise
        self.add_log("INFO", f"เข้าคิว: {job['ref']}" + (f" ({ws.label})" if ws.is_online else ""), job["id"])
        return pub

    def _personal_qc(self, submitted_by: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """ค่าส่วนตัว (scope qc) ของผู้สั่งตรวจ — ทับค่ากลางเฉพาะงานของคนนั้น"""
        uid = (submitted_by or {}).get("id")
        if not uid or not self.prefs_provider:
            return {}
        try:
            prefs = self.prefs_provider(uid) or {}
        except Exception as e:
            log.error("prefs_provider failed: %s", e)
            return {}
        return {k: v for k, v in prefs.items() if k in PARAM_MAP and PARAM_MAP[k].scope == "qc"
                and PARAM_MAP[k].level == "personal"}

    def enqueue_many(self, filenames: List[str], custom_settings: Optional[Dict[str, Any]] = None,
                     submitted_by: Optional[Dict[str, Any]] = None, scope: Optional[Dict[str, Any]] = None):
        jobs, errors = [], []
        for fn in filenames:
            try:
                jobs.append(self.enqueue(fn, custom_settings, submitted_by, scope))
            except Exception as e:
                errors.append({"filename": fn, "error": str(e)})
        return jobs, errors

    # legacy single-file API (used by Loop Monitor / old callers)
    def start_qc(self, filename: str, custom_settings: Optional[Dict[str, Any]] = None) -> bool:
        self.enqueue(filename, custom_settings)
        return True

    def _trim_locked(self, keep_finished: int = 60) -> None:
        finished = [i for i in self.job_order if self.jobs[i]["status"] in self.FINISHED]
        for i in finished[:-keep_finished] if len(finished) > keep_finished else []:
            self.jobs.pop(i, None)
            self.job_order.remove(i)

    def _dispatch_locked(self) -> None:
        running = sum(1 for j in self.jobs.values() if j["status"] == "running")
        for jid in list(self.job_order):
            if running >= self.max_workers:
                break
            j = self.jobs.get(jid)
            if j and j["status"] == "queued":
                j["status"] = "running"
                j["started_at"] = time.time()
                j["progress"]["stage"] = "Starting QC Engine..."
                threading.Thread(target=self._run_job, args=(jid,), daemon=True,
                                 name=f"qc-{jid}").start()
                running += 1

    def cancel_job(self, job_id: str) -> bool:
        with self.lock:
            j = self.jobs.get(job_id)
            if not j or j["status"] not in self.ACTIVE:
                return False
            if j["status"] == "queued":
                j["status"] = "cancelled"
                j["finished_at"] = time.time()
                j["progress"]["stage"] = "Cancelled"
                self.last_finished_id = job_id
                self._release_claim(j)
            else:
                j["cancel"].set()
        self.add_log("WARN", "ส่งสัญญาณยกเลิกการทำงาน", job_id)
        return True

    def cancel_all(self) -> int:
        with self.lock:
            ids = [i for i, j in self.jobs.items() if j["status"] in self.ACTIVE]
        return sum(1 for i in ids if self.cancel_job(i))

    def cancel_qc(self) -> bool:  # legacy
        return self.cancel_all() > 0

    def clear_finished(self) -> int:
        with self.lock:
            ids = [i for i in self.job_order if self.jobs[i]["status"] in self.FINISHED]
            for i in ids:
                self.jobs.pop(i, None)
                self.job_order.remove(i)
            return len(ids)

    def _run_job(self, jid: str) -> None:
        from qcsuite.engine import scope as sc
        with self.lock:
            job = self.jobs[jid]
            file_path, settings, cancel = job["path"], job["settings"], job["cancel"]
            scope = job.get("scope")
            ws: Workspace = job.get("ws") or self.offline
            threads = max(2, self.cpu_count // max(1, self.max_workers))
        log = lambda lvl, msg: self.add_log(lvl, msg, jid)
        try:
            log("INFO", f"เริ่มกระบวนการ QC: {job['filename']}")
            log("INFO", f"เกณฑ์: Luma={settings['luma_black_threshold']}, Black≥{settings['min_black_duration']}s, "
                        f"Loudness {settings['loudness_target_lufs']}±{settings['loudness_tolerance_lu']} LUFS, "
                        f"TP≤{settings['true_peak_max_dbtp']} dBTP")
            with self.lock:
                job["progress"].update(stage="Metadata Check", progress=1)
            tech_meta = self.get_technical_metadata(file_path)
            shot_kinds, decode = None, True
            if scope is not None:     # ตรวจบางส่วน: หัวข้อที่ไม่ตรวจ = ignore · ไม่ถอดรหัส stream ที่ไม่ได้เลือก
                settings, _r, shot_kinds, decode = sc.apply(settings, {}, scope)
                log("INFO", f"ขอบเขตการตรวจ: {sc.describe(scope)} — ตรวจบางส่วน ไฟล์จะไม่ถูกแยกไป passed / failed")

            # ---- 1) Metadata Pre-check (เร็ว: ffprobe อย่างเดียว) ----
            mc = self.meta_rules.check(tech_meta)
            if scope is not None and not scope["metadata"]:
                mc = dict(mc, enabled=False, violations=[], errors=0, warnings=0, passed=True)
            with self.lock:
                job["metadata_check"] = self._mc_summary(mc)
            for v in mc["violations"]:
                log("ERROR" if v["level"] == "error" else "WARN", f"Metadata: {v['message']}")
            rules = qc_rules.rules_from(settings)
            # metadata error หยุดตรวจเฉพาะเมื่อกฎ metadata = fail; on_pass=pass ข้ามภาพ/เสียงเฉพาะเมื่อ metadata ผ่านจริง
            metadata_only = (not decode) or (mc["enabled"] and (qc_rules.metadata_stops_qc(mc, rules)
                                                                or (mc["passed"] and mc["on_pass"] == "pass")))
            if mc["enabled"]:
                soft = not mc["passed"] and rules["metadata"] != "fail"
                log("SUCCESS" if mc["passed"] else ("WARN" if soft else "ERROR"),
                    f"Metadata Check {'ผ่าน' if mc['passed'] else 'ไม่ผ่าน'} ({mc['rules_count']} rules, "
                    f"error {mc['errors']}, warning {mc['warnings']})"
                    + (" — ข้ามการตรวจภาพ/เสียง" if metadata_only else "")
                    + (f" — กฎ Metadata = {rules['metadata']} → ตรวจภาพ/เสียงต่อ" if soft else ""))
            if cancel.is_set():
                raise InterruptedError()

            if metadata_only:
                results = self._metadata_only_results(job["filename"], tech_meta, mc, rules)
            else:
                # ---- 2) Full QC (ภาพ + เสียง) ----
                asset = VideoAsset(file_path)
                analyzer = StreamableQCAnalyzer(settings)
                analyzer.decode_threads = threads

                def on_progress(p):
                    with self.lock:
                        job["progress"] = p

                results = analyzer.run_qc_stream(
                    asset=asset, min_silence_duration=settings["min_silence_duration"],
                    progress_callback=on_progress, log_callback=lambda l, m: log(l, m),
                    cancel_event=cancel)
                results["qc_mode"] = "full"
                if mc["enabled"]:
                    results["metadata_check"] = mc
                    before = results["summary_status"]["verdict"]
                    after = qc_rules.apply(results["summary_status"], rules, mc)
                    if after != before:
                        log("INFO", f"รวมผล Metadata Check → Verdict: {after}")
            results["technical_metadata"] = tech_meta
            results["settings_used"] = {k: v for k, v in settings.items()}
            if scope is not None:
                results["scope"] = dict(scope, text=sc.describe(scope))
            results["source_path"] = file_path
            results["source"] = {"id": ws.id, "kind": ws.kind, "node": self.node}
            results["submitted_by"] = {k: (job.get("submitted_by") or {}).get(k) for k in ("id", "name")}
            with self.lock:
                job["qc_mode"] = results["qc_mode"]

            # ---- Sync Error Shots (ตัดก่อนย้ายไฟล์ เพื่อให้ต้นฉบับยังอยู่ที่เดิม)
            if not metadata_only and settings.get("error_shot_enabled") and results["summary_status"]["verdict"] != "PASSED":
                with self.lock:
                    job["progress"]["stage"] = "Cutting Error Shots"
                    job["progress"]["progress"] = 97
                try:
                    results["error_shots"] = extract_error_shots(
                        file_path, results, ws.error_shots,
                        pre=settings["error_shot_pre_roll"], post=settings["error_shot_post_roll"],
                        max_shots=int(settings["error_shot_max_clips"]), height=int(settings["error_shot_height"]),
                        log=lambda l, m: log(l, m), kinds=shot_kinds)
                except Exception as e:
                    log("ERROR", f"สร้าง Error Shots ไม่สำเร็จ: {e}")
                    results["error_shots"] = {"shots": [], "error": str(e)}

            rj = self._new_report_path(job["filename"], ws.output)
            rl = rj[:-len(".json")] + ".log"
            results["report_file"] = os.path.basename(rj)
            results["processing"] = self._processing_stats(job, file_path, results)
            MasterDashboardReporter.export_json(results, rj)
            MasterDashboardReporter.export_log(results, rl)
            results["report_files"] = {"json_file": os.path.basename(rj), "log_file": os.path.basename(rl),
                                       "json_path": rj, "log_path": rl}
            log("SUCCESS", f"บันทึกรายงาน: {os.path.basename(rj)}")

            verdict = results["summary_status"]["verdict"]
            items = self._collect_issue_items(results) if verdict not in ("PASSED",) else []
            issues = [i["text"] for i in items]
            if scope is not None:     # ตรวจไม่ครบทุกหัวข้อ -> ไม่ตัดสินแทนการตรวจเต็ม (ไฟล์อยู่ที่ Input)
                outcome = None
                log("INFO", "ตรวจบางส่วน — ไม่แยกไฟล์ (ไฟล์อยู่ที่ Input เหมือนเดิม)")
            else:
                outcome = self._sort_after_qc(file_path, verdict, issues or self._collect_issues(results), rj, jid, ws)
            with self.lock:
                now = time.time()
                job.update(status="completed", verdict=verdict, issues=issues,
                           issue_levels=[i["level"] for i in items], report_json=rj,
                           disposition=outcome, finished_at=now,
                           elapsed_sec=job["progress"].get("elapsed_sec") or round(now - job.get("started_at", now), 2))
                job["progress"]["progress"] = 100
                job["progress"]["stage"] = "Completed"
                self.last_finished_id = jid
            self._notify("metadata_failed" if metadata_only and not mc["passed"] else "qc_finished",
                         filename=job["filename"], verdict=verdict, issues=issues,
                         report=os.path.basename(rj), disposition=outcome, job_id=jid,
                         submitted_by=job.get("submitted_by"), qc_mode=results["qc_mode"])
        except InterruptedError:
            with self.lock:
                job.update(status="cancelled", finished_at=time.time())
                job["progress"]["stage"] = "Cancelled"
                self.last_finished_id = jid
            log("WARN", "การทำงานถูกยกเลิกแล้ว")
        except Exception as e:
            outcome, rj = None, None
            issue = f"ประมวลผลไม่สำเร็จ: {e}"
            try:   # รายงาน ERROR (ให้ Feed / Update / Force ใช้ได้แม้รีสตาร์ท)
                rj = self._new_report_path(job["filename"], ws.output)
                MasterDashboardReporter.export_json({
                    "qc_mode": "error", "report_file": os.path.basename(rj), "source_path": file_path,
                    "source": {"id": ws.id, "kind": ws.kind, "node": self.node},
                    "processing": self._processing_stats(job, file_path, {}),
                    "metadata": {"filename": job["filename"], "total_frames": 0, "fps": 0, "duration": 0},
                    "summary_status": {"verdict": "ERROR", "error": str(e)},
                    "black_periods": [], "audio_tracks_stats": [],
                    "submitted_by": {k: (job.get("submitted_by") or {}).get(k) for k in ("id", "name")}}, rj)
            except Exception as e2:
                rj = None
                log("ERROR", f"บันทึกรายงาน ERROR ไม่สำเร็จ: {e2}")
            try:
                outcome = self._sort_after_qc(file_path, "ERROR", [issue], rj, jid, ws)
            except Exception as e2:
                log("ERROR", f"แยกไฟล์ไม่สำเร็จ: {e2}")
            with self.lock:
                job.update(status="error", error=str(e), verdict="ERROR", issues=[issue], issue_levels=["fail"],
                           report_json=rj,
                           disposition=outcome, finished_at=time.time())
                job["progress"]["stage"] = "Error"
                self.last_finished_id = jid
            log("ERROR", f"เกิดข้อผิดพลาดในการประมวลผล: {e}")
            self._notify("qc_error", filename=job["filename"], error=str(e), job_id=jid, issues=[issue],
                         report=os.path.basename(rj) if rj else None, disposition=outcome,
                         submitted_by=job.get("submitted_by"))
        finally:
            self._release_claim(job)
            with self.lock:
                self._dispatch_locked()

    def _processing_stats(self, job: Dict[str, Any], file_path: str, results: Dict[str, Any]) -> Dict[str, Any]:
        """สถิติความเร็ว (ใช้ในหน้า Analytics): เวลาประมวลผล, ขนาดไฟล์, bytes/s, เร็วกว่าเวลาจริงกี่เท่า"""
        now = time.time()
        started = job.get("started_at") or now
        elapsed = max(0.001, now - started)
        try:
            size = os.path.getsize(file_path)
        except OSError:
            size = 0
        media = float((results.get("metadata") or {}).get("duration") or 0)
        return {"started_at": round(started, 3), "finished_at": round(now, 3), "elapsed_sec": round(elapsed, 3),
                "queue_wait_sec": round(max(0.0, started - job.get("queued_at", started)), 3),
                "size_bytes": size, "media_duration_sec": round(media, 3),
                "bytes_per_sec": round(size / elapsed, 1), "realtime_factor": round(media / elapsed, 2) if media else None,
                "qc_mode": results.get("qc_mode") or "error", "max_workers": self.max_workers}

    def _new_report_path(self, filename: str, out_dir: Optional[str] = None) -> str:
        """<stem>_<YYYYmmdd_HHMMSS>_qc_report.json ที่ยังไม่มี (Update ทันทีหลังตรวจ = วินาทีเดียวกันได้ -> เลื่อนวินาที)"""
        base = os.path.splitext(filename)[0]
        out_dir = out_dir or self.output_dir
        os.makedirs(out_dir, exist_ok=True)
        t = datetime.now()
        with self.lock:
            while True:
                rj = os.path.join(out_dir, f"{base}_{t:%Y%m%d_%H%M%S}_qc_report.json")
                if not os.path.exists(rj) and rj not in self._reserved_reports:
                    self._reserved_reports.add(rj)
                    return rj
                t += timedelta(seconds=1)

    @staticmethod
    def _mc_summary(mc: Dict[str, Any]) -> Dict[str, Any]:
        return {"enabled": mc["enabled"], "passed": mc["passed"], "rules_count": mc["rules_count"],
                "errors": mc["errors"], "warnings": mc["warnings"], "on_pass": mc["on_pass"],
                "messages": [v["message"] for v in mc["violations"]][:10]}

    @staticmethod
    def _metadata_only_results(filename: str, meta: Dict[str, Any], mc: Dict[str, Any],
                               rules: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """รายงานเมื่อจบที่ขั้น Metadata (ไม่ผ่าน หรือ on_pass=pass) — โครงเดียวกับรายงานเต็มเพื่อให้ UI/Log ใช้ได้"""
        video = (meta or {}).get("video") or {}
        summary = {"metadata_only": True, "metadata_errors": mc["errors"], "metadata_warnings": mc["warnings"]}
        qc_rules.apply(summary, rules or qc_rules.rules_from(None), mc)
        return {
            "qc_mode": "metadata_only",
            "metadata": {"filename": filename, "total_frames": 0, "fps": float(video.get("fps") or 0),
                         "duration": float((meta or {}).get("duration_sec") or 0)},
            "summary_status": summary,
            "metadata_check": mc,
            "black_periods": [], "audio_tracks_stats": [],
        }

    def get_job_result(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            j = self.jobs.get(job_id)
            path = j.get("report_json") if j else None
        if path and os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                rep = json.load(f)
            rep.setdefault("report_file", os.path.basename(path))
            return rep
        return None

    def get_state(self) -> Dict[str, Any]:
        """Aggregate state (legacy /api/status)."""
        with self.lock:
            jobs = [self.jobs[i] for i in self.job_order]
            running = [j for j in jobs if j["status"] == "running"]
            queued = [j for j in jobs if j["status"] == "queued"]
            last = self.jobs.get(self.last_finished_id) if self.last_finished_id else None
            if running:
                status, cur = "running", running[0]
            elif queued:
                status, cur = "running", queued[0]
            elif last:
                status, cur = last["status"], last
            else:
                status, cur = "idle", None
            return {
                "status": status,
                "current_file": cur["filename"] if cur else None,
                "progress_data": cur["progress"] if cur else {},
                "error_message": cur.get("error") if cur else None,
                "settings": dict(self.settings),
                "running": len(running), "queued": len(queued),
                "max_workers": self.max_workers,
                "has_result": bool(last and last.get("report_json")),
                "summary": None,
            }

    # ------------------------------------------------------------------ disposition
    _LEGACY_DIRS = ("input", "output", "passed", "failed", "error_shots")

    def _remap_legacy_path(self, path: str) -> str:
        """path ก่อนจัดระเบียบ (<root>/input/...) -> path ใหม่ตาม config (เช่น <root>/data/input/...)"""
        if not path or os.path.exists(path):
            return path
        root = os.path.realpath(self.workspace_dir)
        rp = os.path.realpath(path) if os.path.isabs(path) else path
        for d in self._LEGACY_DIRS:
            old = os.path.join(root, d) + os.sep
            if rp.startswith(old):
                new_base = {"input": self.input_dir, "output": self.output_dir, "passed": self.passed_dir,
                            "failed": self.failed_dir, "error_shots": self.error_shots_dir}[d]
                return os.path.join(new_base, rp[len(old):])
        return path

    def _load_disposition(self) -> None:
        try:
            with open(self.disposition_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            for p in data.get("pending", []):
                for k in ("source_path", "report_json"):
                    if p.get(k):
                        p[k] = self._remap_legacy_path(p[k])
            for h in data.get("history", []):
                if h.get("destination"):
                    h["destination"] = self._remap_legacy_path(h["destination"])
            self._legacy_pending = [p for p in data.get("pending", []) if os.path.exists(p.get("source_path", ""))]
            self.disposition_history = data.get("history", [])[-200:]
        except Exception:
            self._legacy_pending = []

    def _migrate_legacy_pending(self) -> None:
        """v3.0 เก็บไฟล์ไม่ผ่านไว้ "รอ Approve/Eject" ใน Input -> v3.1 แยกไป failed ทันที (ย้ายครั้งเดียวตอนเปิดระบบ)"""
        items, self._legacy_pending = getattr(self, "_legacy_pending", []), []
        if not items:
            return
        for p in items:
            try:
                dest = self._transfer(p["source_path"], self.failed_dir, force_move=True)
                self.disposition_history.append({
                    "filename": p["filename"], "verdict": p.get("verdict"), "action": "auto_failed",
                    "destination": dest, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "issues": p.get("issues", []), "by": "system (ย้ายจากคิวรอตัดสินใจเดิม)",
                    "report": os.path.basename(p.get("report_json") or "")})
                log.info("migrated pending %s -> %s", p["filename"], dest)
            except Exception as e:
                log.error("migrate pending %s failed: %s", p.get("filename"), e)
        self._save_disposition()

    def _save_disposition(self) -> None:
        tmp = self.disposition_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"history": self.disposition_history[-200:]}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.disposition_file)

    def get_disposition(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "history": list(reversed(self.disposition_history[-50:])),
                "passed_dir": self.passed_dir, "failed_dir": self.failed_dir,
                "transfer_mode": self.transfer_mode, "auto_sort": self.auto_sort,
            }

    def update_disposition_config(self, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """บันทึกผ่าน AppConfig (ที่เดียว) -> listener จะอัปเดต path ให้เอง"""
        keys = ("passed_dir", "failed_dir", "transfer_mode", "auto_sort")
        res = self.config.update({k: cfg[k] for k in keys if k in cfg and cfg[k] not in (None, "")},
                                 allow_advanced=True)
        out = self.get_disposition()
        out["rejected"] = res["rejected"]
        return out

    @staticmethod
    def _unique_dest(dest_dir: str, name: str) -> str:
        dest = os.path.join(dest_dir, name)
        if not os.path.exists(dest):
            return dest
        stem, ext = os.path.splitext(name)
        i = 1
        while os.path.exists(os.path.join(dest_dir, f"{stem}_{i}{ext}")):
            i += 1
        return os.path.join(dest_dir, f"{stem}_{i}{ext}")

    def _transfer(self, src: str, dest_dir: str, force_move: bool = False, dest_name: Optional[str] = None) -> str:
        """Move/copy media (+ .xmp sidecar) into dest_dir; return final path.
        force_move: ไฟล์ที่แยกไปแล้ว (passed/failed) ต้องย้ายเสมอ ไม่งั้นจะมีสำเนาสองที่"""
        os.makedirs(dest_dir, exist_ok=True)
        dest = self._unique_dest(dest_dir, dest_name or os.path.basename(src))
        op = shutil.move if (force_move or self.transfer_mode == "move") else shutil.copy2
        op(src, dest)
        sidecar = src + ".xmp"
        if os.path.exists(sidecar):
            try:
                op(sidecar, dest + ".xmp")
            except Exception:
                pass
        return dest

    def _record_history(self, entry: Dict[str, Any]) -> None:
        with self.lock:
            self.disposition_history.append(entry)
            self._save_disposition()

    @staticmethod
    def _same_dir(a: str, b: str) -> bool:
        return os.path.realpath(os.path.dirname(a)) == os.path.realpath(b)

    def _retire_old_failed(self, name: str, current: str, job_id: Optional[str] = None,
                           ws: Optional[Workspace] = None) -> None:
        """ไฟล์ชื่อเดียวกันที่ค้างใน failed/ (เวอร์ชันเก่า) -> failed/_replaced/ เมื่อมีเวอร์ชันใหม่ถูกตรวจแล้ว"""
        failed_dir = (ws or self.offline).failed
        old = os.path.join(failed_dir, name)
        if os.path.exists(old) and os.path.realpath(old) != os.path.realpath(current):
            dest = self._transfer(old, os.path.join(failed_dir, "_replaced"), force_move=True,
                                  dest_name=f"{os.path.splitext(name)[0]}_{datetime.now():%Y%m%d_%H%M%S}"
                                            f"{os.path.splitext(name)[1]}")
            self.add_log("INFO", f"เวอร์ชันเก่าใน failed/ ถูกเก็บไว้ที่ _replaced/: {os.path.basename(dest)}", job_id)

    def _sort_after_qc(self, file_path: str, verdict: str, issues: List[str],
                       report_json: Optional[str], job_id: Optional[str] = None,
                       ws: Optional[Workspace] = None) -> Optional[str]:
        """PASSED/WARNING -> passed_dir | อย่างอื่น (FAILED / ERROR) -> failed_dir ทันที  — คืน "passed" / "failed"
        ไฟล์ Online ย้าย (move) เสมอ: Input ของ Online เป็นคิวกลางของทุกเครื่อง ถ้าคัดลอกไว้ เครื่องอื่นจะตรวจซ้ำ"""
        if not self.auto_sort:
            return None
        ws = ws or self.ws_for_path(file_path)
        name = os.path.basename(file_path)
        ok = verdict in ("PASSED", "WARNING")
        try:
            self._retire_old_failed(name, file_path, job_id, ws)
            dest = self._transfer(file_path, ws.passed if ok else ws.failed, force_move=ws.is_online)
        except Exception as e:
            self.add_log("ERROR", f"ย้ายไฟล์ไม่สำเร็จ: {e}", job_id)
            return None
        self._record_history({"filename": name, "verdict": verdict, "action": "auto_passed" if ok else "auto_failed",
                              "destination": dest, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                              "issues": [] if verdict == "PASSED" else issues,
                              "report": os.path.basename(report_json or "")})
        if ok:
            self.add_log("SUCCESS", f"ผ่าน QC → เก็บที่ {dest}", job_id)
        else:
            self.add_log("WARN", f"ไม่ผ่าน ({verdict}) → แยกไป failed: {dest} — แก้ไฟล์แล้วกด Update เพื่อตรวจใหม่", job_id)
        return "passed" if ok else "failed"

    # ------------------------------------------------------------------ failed task actions: Update / Force
    def _task_report(self, filename: str) -> Optional[Dict[str, Any]]:
        path = self.latest_report_for(filename)
        if not path:
            return None
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        rep.setdefault("report_file", os.path.basename(path))
        return rep

    def task_state(self, filename: str) -> Dict[str, Any]:
        """สถานะปัจจุบันของไฟล์ (ใช้กับปุ่ม Update / Force)"""
        name = os.path.basename(filename or "")
        with self.lock:
            active = next((j["id"] for j in self.jobs.values() if j["filename"] == name and j["status"] in self.ACTIVE), None)
        rep = self._task_report(name)
        st = self._dispo_state(rep["report_file"] if rep else "", name)
        verdict = ((rep or {}).get("summary_status") or {}).get("verdict")
        failed = st["state"] == "failed" or (st["state"] in ("unsorted", "requeued") and verdict in ("FAILED", "ERROR"))
        return {**st, "filename": name, "verdict": verdict, "report_file": (rep or {}).get("report_file"),
                "active_job": active, "is_failed": bool(failed and not active)}

    def _current_file(self, name: str) -> Optional[str]:
        """ตำแหน่งไฟล์ล่าสุด: Input (เวอร์ชันแก้ไขใหม่มาก่อน) -> ปลายทางล่าสุดในประวัติ -> failed/"""
        with self.lock:
            hist = [h["destination"] for h in reversed(self.disposition_history)
                    if h.get("filename") == name and h.get("destination")]
        wss = list(self.workspaces.values())
        for c in [*(os.path.join(w.input, name) for w in wss), *hist, *(os.path.join(w.failed, name) for w in wss)]:
            if c and os.path.exists(c):
                return c
        return None

    def update_task(self, filename: str, submitted_by: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Update = แก้ไฟล์แล้ว -> ตรวจใหม่ทันที
        - มีไฟล์ชื่อเดียวกันใน Input (ส่งเวอร์ชันใหม่มา) -> ตรวจตัวนั้น (ตัวเก่าใน failed/ ย้ายไป _replaced/)
        - ไม่มี -> ย้ายไฟล์จาก failed/ กลับ Input แล้วตรวจ (กรณีแก้ไฟล์ในที่เดิม)"""
        st = self.task_state(filename)
        name = st["filename"]
        if st["active_job"]:
            raise ValueError(f"{name} กำลังตรวจอยู่แล้ว")
        if not st["is_failed"]:
            raise ValueError("Update ได้เฉพาะงานที่ไม่ผ่าน (Failed)")
        cur = self._current_file(name)
        if not cur:
            raise FileNotFoundError(f"หาไฟล์ {name} ไม่พบ (อาจถูกย้าย/ลบไปแล้ว)")
        ws = self.ws_for_path(cur)
        if not self._same_dir(cur, ws.input):
            cur = self._transfer(cur, ws.input, force_move=True)
        self._record_history({"filename": name, "verdict": st["verdict"], "action": "update",
                              "destination": cur, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                              "by": (submitted_by or {}).get("name")})
        if self.config.is_web:
            # ส่งกลับเข้า Input ให้ Desktop ตรวจ: แตะ mtime ให้ลายเซ็นไฟล์เปลี่ยน (Desktop จำว่าเคยตรวจ size:mtime เดิมแล้ว)
            os.utime(cur, None)
            self.add_log("INFO", f"Update: {name} → ส่งกลับ Input ให้ Desktop ตรวจใหม่ "
                                 f"(โดย {(submitted_by or {}).get('name', '-')})")
            return {"id": None, "filename": name, "status": "handed_off", "ref": name, "source": OFFLINE_ID}
        self.add_log("INFO", f"Update: {ws.ref(name)} → ตรวจใหม่ (โดย {(submitted_by or {}).get('name', '-')})")
        return self.enqueue(ws.ref(name), None, submitted_by)

    def force_task(self, filename: str, actor: Optional[str] = None, note: str = "") -> Dict[str, Any]:
        """Force = ส่งไฟล์ที่ไม่ผ่านเข้า passed โดยไม่ตรวจใหม่ (Administrator)"""
        st = self.task_state(filename)
        name = st["filename"]
        if st["active_job"]:
            raise ValueError(f"{name} กำลังตรวจอยู่ — รอให้เสร็จก่อน")
        if not st["is_failed"]:
            raise ValueError("Force ได้เฉพาะงานที่ไม่ผ่าน (Failed)")
        cur = self._current_file(name)
        if not cur:
            raise FileNotFoundError(f"หาไฟล์ {name} ไม่พบ (อาจถูกย้าย/ลบไปแล้ว)")
        ws = self.ws_for_path(cur)
        # จาก failed/ = ย้ายเสมอ, จาก Input = ตาม transfer_mode (Online = ย้ายเสมอ)
        moved = ws.is_online or not self._same_dir(cur, ws.input)
        dest = self._transfer(cur, ws.passed, force_move=moved)
        self._record_history({"filename": name, "verdict": st["verdict"], "action": "force_passed",
                              "destination": dest, "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                              "by": actor, "note": (note or "")[:300], "report": st.get("report_file")})
        self.add_log("WARN", f"Force: {name} → passed โดย {actor or '-'}{f' ({note})' if note else ''}: {dest}")
        return {"filename": name, "destination": dest, "report_file": st.get("report_file"), "state": self.task_state(name)}

    def locate_source(self, rep: Dict[str, Any]) -> Optional[str]:
        """หาไฟล์ต้นฉบับของรายงาน ไม่ว่าจะอยู่ input/ passed/ หรือ failed/"""
        name = rep.get("metadata", {}).get("filename") or ""
        candidates = []
        with self.lock:
            candidates += [h["destination"] for h in reversed(self.disposition_history)
                           if h.get("filename") == name and h.get("destination")]
        candidates.append(self._remap_legacy_path(rep.get("source_path") or ""))
        for w in self.workspaces.values():
            candidates += [os.path.join(w.input, name), os.path.join(w.passed, name), os.path.join(w.failed, name)]
        return next((c for c in candidates if c and os.path.exists(c)), None)

    def recut_error_shots(self, report_file: str, pre: float, post: float) -> Dict[str, Any]:
        """ตัด Error Shots ใหม่ด้วยช่วง pre/post ที่กำหนด แล้วบันทึกลงรายงานเดิม"""
        report_file = os.path.basename(report_file or "")
        rpath = self.report_path(report_file) if report_file else None
        if not rpath:
            raise FileNotFoundError("ไม่พบรายงาน")
        with open(rpath, "r", encoding="utf-8") as f:
            rep = json.load(f)
        src = self.locate_source(rep)
        if not src:
            raise FileNotFoundError("หาไฟล์ต้นฉบับไม่พบ (ถูกย้าย/ลบไปแล้ว)")
        pre = min(60.0, max(0.0, float(pre)))
        post = min(60.0, max(0.0, float(post)))
        cfg = self.config
        info = extract_error_shots(src, rep, self.ws_for_path(rpath).error_shots, pre=pre, post=post,
                                   max_shots=int(cfg["error_shot_max_clips"]), height=int(cfg["error_shot_height"]),
                                   log=lambda l, m: self.add_log(l, f"[{rep['metadata']['filename']}] {m}"))
        rep["error_shots"] = info
        tmp = rpath + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=4, ensure_ascii=False)
        os.replace(tmp, rpath)
        return info

    def disposition_for_report(self, report_file: str) -> Dict[str, Any]:
        report_file = os.path.basename(report_file or "")
        name = None
        try:
            with open(self.report_path(report_file) or "", "r", encoding="utf-8") as f:
                name = json.load(f).get("metadata", {}).get("filename")
        except Exception:
            pass
        return self._dispo_state(report_file, name)

    def _dispo_state(self, report_file: str, name: Optional[str]) -> Dict[str, Any]:
        with self.lock:
            h = next((h for h in reversed(self.disposition_history) if name and h.get("filename") == name), None)
        if h:
            dest = h["destination"]
            where = self.ws_for_path(dest).owns(dest)
            state = "passed" if where == "passed" else "requeued" if where == "input" else "failed"
            return {"state": state, "action": h.get("action"), "destination": dest, "exists": os.path.exists(dest),
                    "time": h.get("time"), "by": h.get("by"), "filename": name}
        return {"state": "unsorted", "filename": name}

    # ------------------------------------------------------------------ monitor feed
    def monitor_feed(self, limit: int = 100, since: Optional[float] = None, until: Optional[float] = None,
                     user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """รายการสำหรับหน้า Monitoring: งานที่กำลังทำ/รอคิว + ผลที่ทำเสร็จแล้ว (รวมรายงานเก่าบนดิสก์) ใหม่สุดก่อน
        ไฟล์เดียวกันที่ตรวจหลายรอบ (Update) -> รอบเก่าถูกทำเครื่องหมาย superseded"""
        limit = max(1, min(500, int(limit)))

        def keep(t: Optional[float], who: Optional[Dict[str, Any]]) -> bool:
            if since is not None and (t or 0) < since:
                return False
            if until is not None and (t or 0) > until:
                return False
            return user_id is None or (who or {}).get("id") == user_id

        jobs = list(reversed(self.list_jobs()))
        if self.config.is_web:          # งานที่ Desktop กำลังตรวจ (ผ่าน claim บน NAS)
            jobs = self.remote_jobs() + jobs
        reports = self.list_reports()
        # ใหม่สุดของแต่ละไฟล์ คิดจากทั้งหมดก่อนกรอง — กรองตามวันที่/ผู้ใช้แล้ว รอบเก่ายังถูกมองเป็นรอบเก่า (Update/Force ถูกต้อง)
        job_reports = {j["report_file"] for j in jobs if j.get("report_file")}
        # งานตรวจบางส่วนไม่นับเป็น "ผลล่าสุด" ของไฟล์ (ไม่ทำให้ผลตรวจเต็มกลายเป็นรอบเก่า)
        cands = [(j["filename"], j["status"] in self.ACTIVE, j.get("finished_at") or j.get("started_at") or j["queued_at"],
                  j["id"]) for j in jobs if not j.get("scope_text")]
        cands += [((r.get("metadata") or {}).get("filename") or r["filename"], False, r["timestamp"], "r:" + r["filename"])
                  for r in reports if r["filename"] not in job_reports and not r.get("partial")]
        newest: Dict[str, str] = {}
        for name, _, _, key in sorted(cands, key=lambda c: (not c[1], -(c[2] or 0))):
            newest.setdefault(name, key)

        items: List[Dict[str, Any]] = []
        seen_reports = set()
        for j in jobs:
            it = dict(j, key=j["id"], job_id=None if j.get("remote") else j["id"],
                      time=j.get("finished_at") or j.get("started_at") or j["queued_at"])
            if j.get("report_file"):
                seen_reports.add(j["report_file"])
            if keep(it["time"], j.get("submitted_by")):
                items.append(it)
        for r in reports:
            if len(items) >= limit:
                break
            if r["filename"] in seen_reports or not keep(r["timestamp"], r.get("submitted_by")):
                continue
            try:
                with open(r["path"], "r", encoding="utf-8") as f:
                    rep = json.load(f)
            except Exception:
                continue
            name = (rep.get("metadata") or {}).get("filename") or r["filename"]
            verdict = (rep.get("summary_status") or {}).get("verdict")
            mc = rep.get("metadata_check")
            iss = self._collect_issue_items(rep) if verdict and verdict != "PASSED" else []
            items.append({
                "key": "r:" + r["filename"], "job_id": None, "filename": name, "status": "completed",
                "verdict": verdict, "progress": 100, "stage": "Completed",
                "issues": [i["text"] for i in iss], "issue_levels": [i["level"] for i in iss],
                "report_file": r["filename"], "time": r["timestamp"], "submitted_by": rep.get("submitted_by"),
                "qc_mode": rep.get("qc_mode") or "full",
                "metadata_check": self._mc_summary(mc) if mc else None,
                "shots": len([s for s in (rep.get("error_shots") or {}).get("shots", []) if s.get("file")]),
                "scope_text": _scope_text(rep.get("scope")),
            })
        items.sort(key=lambda x: (x["status"] not in self.ACTIVE, -(x["time"] or 0)))
        items = items[:limit]
        for it in items:   # รายการใหม่สุดของแต่ละไฟล์ (ใหม่สุด / กำลังทำ) = ปัจจุบัน
            if it.get("scope_text"):          # ตรวจบางส่วน: ไม่แยกไฟล์ ไม่มี Update / Force
                it["superseded"] = False
                if it["status"] in self.FINISHED:
                    it["dispo"] = "partial"
                continue
            it["superseded"] = newest.get(it["filename"], it["key"]) != it["key"]
            if it["status"] in self.FINISHED:
                st = self._dispo_state(it.get("report_file") or "", it["filename"])
                it["dispo"] = "superseded" if it["superseded"] else st["state"]
                if not it["superseded"] and st.get("action") == "force_passed":
                    it["forced_by"] = st.get("by")
        return items

    @staticmethod
    def _collect_issue_items(results: Dict[str, Any]) -> List[Dict[str, str]]:
        """[{key, level: fail|warn, text}] ตามกฎ Pass/Fail ที่ใช้ตอนตรวจ — หัวข้อที่ตั้งเป็น ignore ไม่ถูกนับ
        เรียง fail ก่อน warn (ลำดับเดิมภายในระดับเดียวกัน)"""
        s = results.get("summary_status", {})
        raw: List[Tuple[str, str]] = []
        for v in (results.get("metadata_check") or {}).get("violations", []):
            err = v.get("level") == "error"
            raw.append(("metadata" if err else "metadata_warning",
                        f"Metadata{'' if err else ' (เตือน)'}: {v.get('message')}"))
        if s.get("has_black_frames"):
            raw.append(("black", f"พบจอดำ {s.get('black_frame_count', 0)} ช่วง"))
        groups = s.get("silence_groups")
        if groups is None and (s.get("silent_tracks") or s.get("silent_channels")):   # รายงานเก่า: คำนวณจาก stream/channel
            groups = silence_groups(results.get("audio_tracks_stats", []))
            s = dict(s, silent_tracks=[n for g in groups if g["whole"] for n in g["tracks"]],
                     silent_channels=[n for g in groups if not g["whole"] for n in g["tracks"]])
        raw += silence_issues(groups or [])
        if s.get("has_loudness_out_of_spec"):
            std = results.get("loudness_standard", {})
            lay = audio_layout(results.get("audio_tracks_stats", []))
            bad = [f"{t.get('label') or lay[t['track_index']]['label']} {t['integrated_lufs']}"
                   for t in results.get("audio_tracks_stats", [])
                   if not t.get("is_silent_track") and not t.get("loudness_ok", True)]
            raw.append(("loudness", f"Loudness ไม่ตรงเป้า {std.get('target_lufs')}±{std.get('tolerance_lu')} LUFS ({', '.join(bad)})"))
        if s.get("has_true_peak_over"):
            mx = max((t.get("true_peak_dbtp") or -120) for t in results.get("audio_tracks_stats", []))
            raw.append(("true_peak", f"True Peak เกิน ({mx} dBTP)"))
        if s.get("mono_sum_would_clip"):
            raw.append(("mono_clip", f"Mono Sum Clipping ({s.get('mono_sum_peak_dbfs')} dBFS)"))
        if s.get("error"):
            raw.append(("error", f"ประมวลผลไม่สำเร็จ: {s['error']}"))
        alert = results.get("audio_track_alert")
        if alert:
            raw.append(("track_mismatch", alert.get("message", "Audio track mismatch")))
        if s.get("has_high_volume_alert"):
            raw.append(("too_loud", "มีช่วงเสียงดังเกิน (Short-term)"))
        if s.get("has_low_volume_alert"):
            raw.append(("too_low", "มีช่วงเสียงเบาเกิน (Short-term)"))
        if s.get("has_silence"):
            raw.append(("silence", "มีช่วงเสียงเงียบ"))
        pairs = (results.get("phase_check") or {}).get("pairs", [])
        if s.get("has_phase_inverted"):
            inv = [f"{p['label']} corr {p['correlation']:+.2f}" for p in pairs if p.get("polarity_inverted")]
            raw.append(("phase_inverted", f"Polarity กลับเฟส (Inverted): {', '.join(inv)}"))
        if s.get("has_out_of_phase"):
            n = sum(len(p.get("out_of_phase_periods", [])) for p in pairs)
            raw.append(("phase_out", f"พบช่วงเฟสกลับ (Out of Phase) {n} ช่วง: {', '.join(s.get('out_of_phase_pairs', []))}"))
        # legacy (dBFS) reports
        if not raw and any(t.get("is_peaking") for t in results.get("audio_tracks_stats", [])):
            raw.append(("error", "เสียง Clipping (Peak ≥ 0 dBFS)"))
        items = []
        for key, text in raw:
            lvl = "fail" if key == "error" else qc_rules.level_of(s, key)
            if lvl != "ignore":
                items.append({"key": key, "level": lvl, "text": text})
        items.sort(key=lambda i: i["level"] != "fail")
        if not items and s.get("verdict") not in (None, "PASSED"):
            items.append({"key": "other", "level": "warn" if s.get("verdict") == "WARNING" else "fail",
                          "text": "พบความผิดปกติ"})
        return items

    @classmethod
    def _collect_issues(cls, results: Dict[str, Any]) -> List[str]:
        return [i["text"] for i in cls._collect_issue_items(results)] or ["พบความผิดปกติ"]

    # ------------------------------------------------------------------ files & reports
    def list_input_files(self) -> List[Dict[str, Any]]:
        """ไฟล์รอตรวจจากทุกแหล่ง (Offline ก่อน แล้ว Online ตามลำดับ Mapping) — key ของไฟล์คือ "ref"
        ไฟล์ Online ที่เครื่องอื่นกำลังตรวจ มี "claimed_by" = ชื่อเครื่องนั้น"""
        from .uploads import VIDEO_EXTS
        valid_exts = set(VIDEO_EXTS)
        files = []
        for order, ws in enumerate(self.workspaces.values()):
            if not ws.available():
                continue
            batch = []
            claims_here = ws.is_online or os.path.isdir(os.path.join(ws.input, ".qc-claims"))
            try:
                entries = list(os.scandir(ws.input))
            except OSError as e:
                log.warning("อ่าน %s ไม่ได้: %s", ws.input, e)
                continue
            for entry in entries:
                try:
                    if not (entry.is_file() and not entry.name.startswith(".")
                            and os.path.splitext(entry.name)[1].lower() in valid_exts):
                        continue
                    stat = entry.stat()
                except OSError:
                    continue
                f = {
                    "filename": entry.name, "ref": ws.ref(entry.name), "source": ws.id, "source_kind": ws.kind,
                    "path": entry.path,
                    "size_bytes": stat.st_size, "size_mb": round(stat.st_size / (1024 * 1024), 2),
                    "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                }
                if claims_here:     # Online (หรือ Web ที่ input = Online Folder): เครื่องไหนกำลังตรวจ
                    h = self.claims.holder(ws, entry.name)
                    if h and h.get("node") != self.node:
                        f["claimed_by"] = h.get("node")
                batch.append(f)
            batch.sort(key=lambda x: x["filename"].lower())
            files += batch
        return files

    def get_technical_metadata(self, file_path: str) -> Dict[str, Any]:
        try:
            if FFprobeMetadataExtractor:
                return FFprobeMetadataExtractor.extract_metadata(file_path)
            return {"error": "FFprobe metadata extractor not available"}
        except Exception as e:
            return {"error": str(e)}

    def list_reports(self) -> List[Dict[str, Any]]:
        reports = []
        for out_dir in self.report_dirs():
            try:
                entries = list(os.scandir(out_dir))
            except OSError:
                continue
            src = self.ws_for_path(os.path.join(out_dir, "x")).id
            for entry in entries:
                if entry.is_file() and entry.name.endswith("_qc_report.json"):
                    stat = entry.stat()
                    summary = meta = who = None
                    partial = False
                    try:
                        with open(entry.path, "r", encoding="utf-8") as f:
                            data = json.load(f)
                            summary, meta = data.get("summary_status"), data.get("metadata")
                            who = data.get("submitted_by")
                            partial = bool(data.get("scope"))
                    except Exception:
                        pass
                    reports.append({
                        "filename": entry.name, "path": entry.path,
                        "size_kb": round(stat.st_size / 1024, 1),
                        "created": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                        "timestamp": stat.st_mtime, "summary": summary, "metadata": meta,
                        "submitted_by": who, "source": src, "partial": partial,
                    })
        reports.sort(key=lambda x: x["timestamp"], reverse=True)
        return reports

    def latest_report_for(self, filename: str) -> Optional[str]:
        """Newest report whose name is EXACTLY <stem>_<date>_<time>_qc_report.json (no prefix collisions).
        ข้ามรายงานตรวจบางส่วน — Update / Force / สถานะไฟล์ อ้างอิงผลตรวจเต็มเท่านั้น"""
        stem = os.path.splitext(os.path.basename(filename))[0]
        pat = re.compile("^" + re.escape(stem) + r"_\d{8}_\d{6}_qc_report\.json$")
        for r in self.list_reports():
            if pat.match(r["filename"]) and not r.get("partial"):
                return r["path"]
        return None
