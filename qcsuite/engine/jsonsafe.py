"""JSON มาตรฐานไม่มี NaN / Infinity — browser (JSON.parse) อ่านไม่ได้ -> แปลงเป็น null ก่อนเขียน/ส่ง"""
import math
from typing import Any

import numpy as np


def json_safe(o: Any) -> Any:
    """คืนสำเนาที่ NaN / ±Infinity -> None และ numpy scalar -> ชนิด Python (ใช้กับรายงานและทุก response ของ API)"""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: json_safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [json_safe(v) for v in o]
    if isinstance(o, np.generic):
        return json_safe(o.item())
    return o
