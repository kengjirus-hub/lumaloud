"""
Input Sources — Offline Folder (ในเครื่อง) + Online Folder (NAS / Share ที่หลายเครื่องใช้ร่วมกัน)

Offline : input_dir / output_dir / passed_dir / failed_dir / error_shots_dir เดิม (เฉพาะเครื่องนี้)
Online  : Administrator เพิ่ม Mapping Path ใน Settings -> "online_sources" บรรทัดละ 1 รายการ

    <ID> | <path บน macOS> | <path บน Windows> | <path บน Linux>
    QC_NAS | /Volumes/QC_NAS | \\\\nas01\\QC_NAS | /mnt/qc_nas
    ARCHIVE | /Volumes/Archive/qc                  (ใส่ path เดียว = ใช้กับทุก OS)

  path ที่ map คือ "root" ของ Online workspace ซึ่งมีโฟลเดอร์ย่อยมาตรฐาน
    <root>/input  <root>/output  <root>/passed  <root>/failed  <root>/error_shots
  (Web App ตั้ง input_dir ฯลฯ ของตัวเองให้ชี้ไปที่โฟลเดอร์เดียวกันนี้ -> ไฟล์ที่อัปโหลดจาก Web เข้า <root>/input
   และ Web เห็นรายงาน/ผลการแยกไฟล์ที่ Desktop เขียนกลับมา)

อ้างอิงไฟล์ (ref): Offline = "<ชื่อไฟล์>" (เหมือนเดิม) · Online = "<ID>/<ชื่อไฟล์>"
  ชื่อไฟล์มี "/" ไม่ได้ทั้งบน macOS และ Windows จึงแยกได้ชัดเจน

Claim lock (กันหลายเครื่องตรวจไฟล์ Online ซ้ำกัน):
  <root>/input/.qc-claims/<ชื่อไฟล์>.lock สร้างแบบ O_CREAT|O_EXCL (atomic บน SMB/NFS)
  เครื่องที่สร้างได้ก่อน = ผู้ตรวจ · ระหว่างตรวจ touch ทุก 30 วิ · lock ที่ไม่ถูก touch เกิน 10 นาที = ค้าง (เครื่องดับ)
  เครื่องอื่นยึดต่อได้
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

ONLINE_POLL_SECONDS = 60          # Auto mode เช็ค Online Folder ทุก 1 นาทีเสมอ
CLAIM_DIRNAME = ".qc-claims"
CLAIM_STALE_SECONDS = 600
CLAIM_HEARTBEAT_SECONDS = 10      # ต่ออายุ + เขียนความคืบหน้าให้ Web App เห็น
LAYOUT = ("input", "output", "passed", "failed", "error_shots")
OFFLINE_ID = "offline"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
OS_COLUMNS = ("mac", "windows", "linux")


def os_key() -> str:
    if sys.platform == "darwin":
        return "mac"
    if os.name == "nt":
        return "windows"
    return "linux"


# ---------------------------------------------------------------------- mapping
def parse_mappings(text: Any) -> List[Dict[str, Any]]:
    """ข้อความใน Settings -> [{"id", "paths": {mac, windows, linux}}] — ValueError ถ้ารูปแบบผิด"""
    out, seen = [], set()
    for n, raw in enumerate(str(text or "").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        sid, cols = parts[0], parts[1:]
        if not ID_RE.match(sid):
            raise ValueError(f"บรรทัด {n}: ID '{sid}' ต้องเป็น A-Z a-z 0-9 _ - (ยาวไม่เกิน 32 ตัว)")
        if sid.lower() == OFFLINE_ID or sid.lower() in seen:
            raise ValueError(f"บรรทัด {n}: ID '{sid}' ซ้ำหรือเป็นคำสงวน")
        if not cols or not any(cols) or len(cols) > len(OS_COLUMNS):
            raise ValueError(f"บรรทัด {n}: รูปแบบต้องเป็น ID | macOS path | Windows path | Linux path")
        if len(cols) == 1:
            cols = cols * len(OS_COLUMNS)
        paths = {k: (cols[i] if i < len(cols) else "") for i, k in enumerate(OS_COLUMNS)}
        seen.add(sid.lower())
        out.append({"id": sid, "paths": paths})
    return out


def validate_mappings(text: Any) -> None:
    parse_mappings(text)


# ---------------------------------------------------------------------- workspace
@dataclass
class Workspace:
    id: str
    kind: str                      # offline | online
    label: str
    input: str
    output: str
    passed: str
    failed: str
    error_shots: str
    root: Optional[str] = None     # online: path ที่ map ไว้ (ต้อง mount อยู่)

    @property
    def is_online(self) -> bool:
        return self.kind == "online"

    def dirs(self) -> Dict[str, str]:
        return {k: getattr(self, k) for k in LAYOUT}

    def available(self) -> bool:
        return os.path.isdir(self.input)

    def ensure(self) -> None:
        """offline: สร้างทุกโฟลเดอร์ | online: สร้างโฟลเดอร์ย่อยเฉพาะเมื่อ root ถูก mount อยู่
        (ห้ามสร้าง root เอง — share หลุดแล้วจะได้โฟลเดอร์ปลอมบนเครื่อง ไฟล์จะไปผิดที่)"""
        if self.is_online and not (self.root and os.path.isdir(self.root)):
            return
        for d in self.dirs().values():
            try:
                os.makedirs(d, exist_ok=True)
            except OSError as e:
                log.warning("สร้างโฟลเดอร์ %s ไม่ได้: %s", d, e)

    def owns(self, path: str) -> Optional[str]:
        """path อยู่ในโฟลเดอร์ไหนของ workspace นี้ (เทียบ parent โดยตรง) -> ชื่อโฟลเดอร์ | None"""
        parent = os.path.realpath(os.path.dirname(path))
        for k, d in self.dirs().items():
            if os.path.realpath(d) == parent:
                return k
        return None

    def ref(self, name: str) -> str:
        return name if not self.is_online else f"{self.id}/{name}"

    @property
    def poll_seconds(self) -> Optional[int]:
        return ONLINE_POLL_SECONDS if self.is_online else None

    def public(self, with_paths: bool) -> Dict[str, Any]:
        d = {"id": self.id, "kind": self.kind, "label": self.label, "available": self.available(),
             "poll_seconds": self.poll_seconds}
        if with_paths:
            d.update(root=self.root, input=self.input)
        return d


def online_workspaces(text: Any) -> List[Workspace]:
    """Mapping สำหรับ OS ของเครื่องนี้ (รายการที่ไม่มี path ของ OS นี้ถูกข้าม)"""
    try:
        items = parse_mappings(text)
    except ValueError as e:
        log.error("online_sources ไม่ถูกต้อง: %s", e)
        return []
    out, key = [], os_key()
    for it in items:
        root = it["paths"].get(key) or ""
        if not root:
            continue
        root = os.path.expanduser(root)
        out.append(Workspace(id=it["id"], kind="online", label=f"Online · {it['id']}", root=root,
                             **{k: os.path.join(root, k) for k in LAYOUT}))
    return out


def split_ref(ref: str) -> Tuple[str, str]:
    """"QC_NAS/a.mxf" -> ("QC_NAS", "a.mxf") | "a.mxf" -> ("offline", "a.mxf")"""
    ref = (ref or "").replace("\\", "/")
    if "/" in ref:
        sid, name = ref.split("/", 1)
        return sid, name
    return OFFLINE_ID, ref


def valid_name(name: str) -> bool:
    return bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name \
        and not name.startswith(".")


# ---------------------------------------------------------------------- node id
def node_id(state_dir: Path) -> str:
    """ชื่อเครื่อง + รหัสสุ่มที่จำไว้ (เครื่องชื่อซ้ำกันก็แยกออก)"""
    f = Path(state_dir) / "node_id"
    try:
        nid = f.read_text(encoding="utf-8").strip()
        if nid:
            return nid
    except OSError:
        pass
    host = re.sub(r"[^A-Za-z0-9_-]", "-", socket.gethostname().split(".")[0])[:40] or "node"
    nid = f"{host}-{uuid.uuid4().hex[:6]}"
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(nid, encoding="utf-8")
    except OSError as e:
        log.warning("บันทึก node_id ไม่ได้: %s", e)
    return nid


# ---------------------------------------------------------------------- claim lock
class ClaimError(RuntimeError):
    def __init__(self, name: str, holder: Optional[Dict[str, Any]]):
        self.holder = holder or {}
        who = self.holder.get("node") or "เครื่องอื่น"
        super().__init__(f"{name} กำลังถูกตรวจโดย {who}")


@dataclass
class ClaimStore:
    node: str
    _held: Dict[str, str] = field(default_factory=dict)       # lock path -> ref
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _thread: Optional[threading.Thread] = None
    # ref -> {"progress", "stage", ...} ของงานที่กำลังตรวจ (QCManager ตั้งให้) | None = แค่ต่ออายุ
    progress_provider: Optional[Callable[[str], Optional[Dict[str, Any]]]] = None

    @staticmethod
    def lock_path(ws: Workspace, name: str) -> str:
        return os.path.join(ws.input, CLAIM_DIRNAME, name + ".lock")

    @staticmethod
    def _read(path: str) -> Dict[str, Any]:
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f) or {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _stale(path: str) -> bool:
        try:
            return time.time() - os.path.getmtime(path) > CLAIM_STALE_SECONDS
        except OSError:
            return False

    def holder(self, ws: Workspace, name: str) -> Optional[Dict[str, Any]]:
        """เจ้าของ lock ที่ยังไม่ค้าง (รวมเครื่องนี้) | None = ว่าง"""
        p = self.lock_path(ws, name)
        if not os.path.exists(p) or self._stale(p):
            return None
        return self._read(p) or {"node": "?"}

    def claim(self, ws: Workspace, name: str, info: Optional[Dict[str, Any]] = None) -> None:
        p = self.lock_path(ws, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        body = json.dumps({"node": self.node, "pid": os.getpid(), "time": time.time(),
                           **(info or {})}, ensure_ascii=False).encode("utf-8")
        for attempt in (1, 2):
            try:
                fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                if attempt == 1 and self._stale(p):
                    # ยึด lock ค้าง: rename สำเร็จได้แค่เครื่องเดียว (ไฟล์ต้นทางหายไปแล้วสำหรับเครื่องอื่น)
                    try:
                        os.replace(p, f"{p}.stale-{uuid.uuid4().hex[:6]}")
                        old = [f for f in os.listdir(os.path.dirname(p)) if f.startswith(os.path.basename(p) + ".stale-")]
                        for f in old:
                            try:
                                os.remove(os.path.join(os.path.dirname(p), f))
                            except OSError:
                                pass
                        log.warning("ยึด claim ค้างของ %s", name)
                    except OSError:
                        pass
                    continue
                raise ClaimError(name, self._read(p))
            with os.fdopen(fd, "wb") as f:
                f.write(body)
            with self._lock:
                self._held[p] = ws.ref(name)
            self._start_heartbeat()
            return
        raise ClaimError(name, self._read(p))

    def release(self, ws: Workspace, name: str) -> None:
        p = self.lock_path(ws, name)
        with self._lock:
            mine = self._held.pop(p, None) is not None
        if mine:
            try:
                os.remove(p)
            except OSError:
                pass

    def release_all(self) -> int:
        """ปิดโปรแกรม: คืนทุก claim ที่ถืออยู่ (เครื่องอื่นจะได้ตรวจต่อทันที ไม่ต้องรอ 10 นาที)"""
        with self._lock:
            paths, self._held = list(self._held), {}
        for p in paths:
            try:
                os.remove(p)
            except OSError:
                pass
        return len(paths)

    def held(self) -> List[str]:
        with self._lock:
            return list(self._held.values())

    def _start_heartbeat(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._beat, daemon=True, name="claim-heartbeat")
            self._thread.start()

    def _beat(self) -> None:
        while True:
            time.sleep(CLAIM_HEARTBEAT_SECONDS)
            self.beat_once()

    def beat_once(self) -> None:
        """ต่ออายุทุก claim + เขียนความคืบหน้าล่าสุดลงไฟล์ lock (Web App อ่านไปแสดงใน Monitoring)"""
        with self._lock:
            held = dict(self._held)
        for p, ref in held.items():
            prog = None
            if self.progress_provider:
                try:
                    prog = self.progress_provider(ref)
                except Exception:
                    prog = None
            try:
                if prog is None:
                    os.utime(p, None)
                    continue
                body = {**self._read(p), "node": self.node, "progress": prog, "beat": time.time()}
                tmp = f"{p}.tmp-{uuid.uuid4().hex[:6]}"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(body, f, ensure_ascii=False)
                with self._lock:            # ระหว่างนั้นถูก release ไปแล้ว -> อย่าสร้าง lock กลับขึ้นมา
                    if p in self._held:
                        os.replace(tmp, p)
                        tmp = None
                if tmp:
                    os.remove(tmp)
            except OSError as e:
                log.warning("ต่ออายุ claim %s ไม่ได้: %s", p, e)

    def active_claims(self, ws: Workspace) -> List[Dict[str, Any]]:
        """claim ที่ยังไม่ค้างใน Online/Input นี้ (ทุกเครื่อง) -> [{"filename", "node", "progress", ...}]"""
        d = os.path.join(ws.input, CLAIM_DIRNAME)
        out = []
        try:
            names = os.listdir(d)
        except OSError:
            return out
        for n in names:
            if not n.endswith(".lock"):
                continue
            p = os.path.join(d, n)
            if self._stale(p):
                continue
            info = self._read(p)
            try:
                info["mtime"] = os.path.getmtime(p)
            except OSError:
                continue
            info["filename"] = n[:-len(".lock")]
            out.append(info)
        return out
