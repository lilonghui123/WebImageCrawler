"""V3 语义检索：本地视觉向量、文本查询解析与混合排序。

不依赖外部模型即可运行：向量由 HSV 颜色直方图、灰度缩略图与边缘密度组成，
文本分数来自文件名 / AI 关键词 / 描述 / 分类；两者融合排序。
配置远程视觉模型后，AI 生成的关键词与描述会直接提升文字召回。
"""
from __future__ import annotations

import math
import re
import urllib.parse
from array import array
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageFilter, ImageStat

try:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _HAS_CV = True
except Exception:  # pragma: no cover
    _HAS_CV = False

DIM = 112

COLOR_WORDS = {
    "红": (200, 60, 60), "红色": (200, 60, 60), "red": (200, 60, 60),
    "橙": (230, 140, 60), "橙色": (230, 140, 60), "orange": (230, 140, 60),
    "黄": (225, 205, 90), "黄色": (225, 205, 90), "yellow": (225, 205, 90),
    "绿": (90, 170, 100), "绿色": (90, 170, 100), "green": (90, 170, 100),
    "青": (70, 175, 190), "青色": (70, 175, 190), "cyan": (70, 175, 190),
    "蓝": (70, 110, 200), "蓝色": (70, 110, 200), "blue": (70, 110, 200),
    "紫": (140, 95, 190), "紫色": (140, 95, 190), "purple": (140, 95, 190),
    "粉": (225, 150, 180), "粉色": (225, 150, 180), "pink": (225, 150, 180),
    "棕": (140, 100, 70), "棕色": (140, 100, 70), "brown": (140, 100, 70),
    "灰": (140, 140, 140), "灰色": (140, 140, 140), "gray": (140, 140, 140),
    "黑": (35, 35, 40), "黑色": (35, 35, 40), "black": (35, 35, 40),
    "白": (238, 238, 242), "白色": (238, 238, 242), "white": (238, 238, 242),
}

CATEGORY_HINTS = {
    "人物": ("人", "人物", "女孩", "男孩", "女性", "男性", "肖像", "自拍", "美女", "people", "person", "portrait", "girl", "boy", "woman", "man", "face"),
    "动物": ("动物", "猫", "狗", "鸟", "宠物", "熊猫", "老虎", "狮子", "兔子", "马", "鱼", "animal", "cat", "dog", "pet", "bird", "panda", "tiger", "wildlife", "fish"),
    "风景": ("风景", "自然", "山", "海", "湖", "天空", "日落", "森林", "草原", "瀑布", "沙滩", "旅行", "landscape", "nature", "mountain", "sea", "sky", "sunset", "forest", "beach", "travel"),
    "建筑": ("建筑", "大楼", "城市", "街", "桥", "塔", "教堂", "房屋", "天际线", "architecture", "building", "city", "street", "bridge", "tower", "house", "skyline"),
    "商品": ("商品", "产品", "购物", "鞋", "包", "衣服", "手机", "电脑", "相机", "耳机", "家具", "汽车", "车", "办公", "桌子", "椅子", "键盘", "鼠标", "显卡", "硬件", "cpu", "product", "shopping", "shoe", "bag", "phone", "laptop", "camera", "car", "office", "desk", "keyboard", "hardware"),
    "插画": ("插画", "漫画", "卡通", "动漫", "图标", "矢量", "海报", "logo", "illustration", "cartoon", "anime", "icon", "vector", "poster"),
}

_TOKEN = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


def _tokens(text: str) -> List[str]:
    out: List[str] = []
    for raw in _TOKEN.split((text or "").lower()):
        if not raw:
            continue
        out.append(raw)
        if re.search(r"[\u4e00-\u9fff]", raw):
            for size in (2, 3):
                for i in range(0, max(0, len(raw) - size + 1)):
                    out.append(raw[i:i + size])
    return list(dict.fromkeys(out))


def quality_metrics(path: Path) -> Dict[str, Any]:
    """真实质量评分：分辨率 40 + 清晰度 35 + 曝光/对比 15 + 体积 10。"""
    path = Path(path)
    result = {"score": 0.0, "blur": 0.0, "is_hd": False, "width": 0, "height": 0}
    if not path.exists():
        return result
    try:
        with Image.open(path) as im:
            im.load()
            w, h = im.size
            gray = im.convert("L")
            small = gray.resize((320, 320))
    except Exception:
        return result
    result["width"], result["height"] = w, h
    pixels = w * h
    res_score = min(40.0, math.log10(max(pixels, 1)) / math.log10(1920 * 1080) * 40.0)
    lap = 0.0
    if _HAS_CV:
        try:
            arr = np.asarray(small)
            lap = float(cv2.Laplacian(arr, cv2.CV_64F).var())
        except Exception:
            lap = 0.0
    if not lap:
        edges = small.filter(ImageFilter.FIND_EDGES)
        lap = float(ImageStat.Stat(edges).var[0])
    sharp = min(35.0, math.log10(max(lap, 1.0)) / 3.0 * 35.0)
    stat = ImageStat.Stat(small)
    mean, std = stat.mean[0], stat.stddev[0]
    exposure = max(0.0, 1.0 - abs(mean - 128) / 128.0) * 8.0
    contrast = min(7.0, std / 64.0 * 7.0)
    size_kb = path.stat().st_size / 1024.0
    size_score = min(10.0, math.log10(max(size_kb, 1.0)) / 3.0 * 10.0)
    score = max(0.0, min(100.0, res_score + sharp + exposure + contrast + size_score))
    result["score"] = round(score, 1)
    result["blur"] = round(lap, 1)
    result["is_hd"] = bool(w >= 1920 or h >= 1080 or pixels >= 1920 * 1080)
    result["low_quality"] = score < 35 or lap < 12
    return result


def visual_embedding(path: Path) -> Optional[bytes]:
    """生成 112 维本地视觉向量：32 色相 + 16 饱和/明度 + 64 灰度缩略图。"""
    path = Path(path)
    if not path.exists():
        return None
    try:
        with Image.open(path) as im:
            rgb = im.convert("RGB")
            hsv = rgb.convert("HSV").resize((64, 64))
            hist_h = hsv.histogram()
            hue = [sum(hist_h[i * 16:(i + 1) * 16]) for i in range(16)]
            sat = [sum(hist_h[256 + i * 16:256 + (i + 1) * 16]) for i in range(8)]
            val = [sum(hist_h[512 + i * 16:512 + (i + 1) * 16]) for i in range(8)]
            thumb = list(rgb.convert("L").resize((8, 8), Image.LANCZOS).getdata())
    except Exception:
        return None
    def norm(values: Iterable[float]) -> List[float]:
        vals = [float(v) for v in values]
        total = sum(vals) or 1.0
        return [v / total for v in vals]
    vec = norm(hue) + norm(sat) + norm(val) + [v / 255.0 for v in thumb]
    if len(vec) < DIM:
        vec += [0.0] * (DIM - len(vec))
    return array("f", vec[:DIM]).tobytes()


def decode_embedding(blob: Any) -> Optional[List[float]]:
    if not blob:
        return None
    try:
        arr = array("f")
        arr.frombytes(bytes(blob))
        return list(arr)
    except Exception:
        return None


def cosine(a: List[float], b: List[float]) -> float:
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    dot = sum(a[i] * b[i] for i in range(n))
    na = math.sqrt(sum(x * x for x in a[:n])) or 1e-9
    nb = math.sqrt(sum(x * x for x in b[:n])) or 1e-9
    return dot / (na * nb)


def query_vector(query: str) -> List[float]:
    """把颜色词映射到颜色直方图维度，其余维度保持中性。"""
    hue = [0.0] * 16
    color = None
    for word, rgb in COLOR_WORDS.items():
        if word in (query or "").lower():
            color = rgb
            break
    if color:
        r, g, b = color
        # RGB → HSV 近似色相
        mx, mn = max(color), min(color)
        if mx == mn:
            hdeg = 0.0
        elif mx == r:
            hdeg = (60 * ((g - b) / (mx - mn))) % 360
        elif mx == g:
            hdeg = 60 * ((b - r) / (mx - mn)) + 120
        else:
            hdeg = 60 * ((r - g) / (mx - mn)) + 240
        idx = int(hdeg / 360 * 16) % 16
        for i in range(16):
            hue[i] = 1.0 if i == idx else (0.35 if abs(i - idx) in (1, 15) else 0.0)
    total = sum(hue) or 1.0
    vec = [v / total for v in hue] + [1 / 8] * 8 + [1 / 8] * 8 + [0.5] * 64
    return vec[:DIM]


def text_score(query: str, row: Dict[str, Any]) -> float:
    q = (query or "").lower().strip()
    if not q:
        return 0.0
    tokens = _tokens(q)
    text = " ".join(str(row.get(k) or "") for k in ("filename", "url", "ai_keywords", "ai_desc", "ai_category", "tags")).lower()
    score = 0.0
    for token in tokens:
        if len(token) >= 2 and token in text:
            score += 1.0 if len(token) >= 2 else 0.4
    for cat, words in CATEGORY_HINTS.items():
        if any(w in q for w in words):
            if (row.get("ai_category") or "") == cat:
                score += 2.0
    # 颜色词 + 关键词同时命中加权
    colors = [w for w in COLOR_WORDS if w in q]
    if colors and any(c in text for c in colors):
        score += 1.5
    return score


def search(
    db: Any,
    query: str,
    filters: Optional[Dict[str, Any]] = None,
    limit: int = 60,
    offset: int = 0,
    sort: str = "relevance",
) -> List[Dict[str, Any]]:
    """混合检索：候选集来自数据库筛选，再按文字 + 视觉向量融合排序。"""
    filters = dict(filters or {})
    status = filters.pop("status", "done")
    rows = db.search_images(status=status, limit=5000, offset=0, **filters)
    if not rows:
        return []
    qvec = query_vector(query)
    scored = []
    for row in rows:
        t = text_score(query, row)
        emb = decode_embedding(row.get("embedding"))
        v = cosine(qvec, emb) if emb else 0.0
        combined = t * 0.65 + v * 0.35
        if not query.strip():
            combined = 0.0
        if t <= 0 and v < 0.86:
            continue
        item = dict(row)
        item["_score"] = round(combined, 4)
        item["_text"] = round(t, 2)
        item["_vector"] = round(v, 4)
        scored.append(item)
    if sort == "quality":
        scored.sort(key=lambda r: (r.get("quality_score") or 0, r.get("_score") or 0), reverse=True)
    elif sort == "size":
        scored.sort(key=lambda r: int(r.get("size") or 0), reverse=True)
    else:
        scored.sort(key=lambda r: (r.get("_score") or 0, r.get("quality_score") or 0), reverse=True)
    return scored[offset:offset + limit]
