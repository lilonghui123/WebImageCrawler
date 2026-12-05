"""图片分析服务：感知哈希、质量检测、本地/远程分类、批量转换与压缩。

本地分类是真实可运行的规则引擎（文件名/URL 语义 + 图像统计 + OpenCV 人脸检测），
远程 AI 走 OpenAI 兼容的视觉接口；远程不可用时自动回退本地，绝不会伪造结果。
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import mimetypes
import re
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from PIL import Image, ImageFilter, ImageStat, UnidentifiedImageError

try:  # OpenCV 为可选增强：没有也不影响基础分类
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    _HAS_CV = True
except Exception:  # pragma: no cover
    _HAS_CV = False

CATEGORIES = ["人物", "动物", "风景", "建筑", "商品", "插画", "其他"]

# 语义词典：命中文件名 / URL / alt / 标题即加分
CATEGORY_WORDS: Dict[str, Tuple[str, ...]] = {
    "人物": ("人", "人物", "模特", "女孩", "男孩", "女性", "男性", "肖像", "自拍", "美女", "帅哥",
           "people", "person", "model", "portrait", "girl", "boy", "woman", "man", "face", "selfie", "avatar"),
    "动物": ("动物", "猫", "狗", "鸟", "宠物", "熊猫", "老虎", "狮子", "兔子", "马", "鱼", "昆虫",
           "animal", "cat", "dog", "pet", "bird", "panda", "tiger", "wildlife", "fish", "horse"),
    "风景": ("风景", "自然", "山", "海", "湖", "天空", "日落", "日出", "森林", "草原", "瀑布", "沙滩", "旅行",
           "landscape", "nature", "mountain", "sea", "ocean", "sky", "sunset", "forest", "beach", "travel", "scenery"),
    "建筑": ("建筑", "大楼", "城市", "街", "桥", "塔", "教堂", "室内", "房屋", "天际线",
           "architecture", "building", "city", "street", "bridge", "tower", "interior", "house", "skyline"),
    "商品": ("商品", "产品", "购物", "鞋", "包", "衣服", "手机", "电脑", "相机", "耳机", "家具", "化妆品",
           "汽车", "车", "办公", "桌子", "椅子", "键盘", "鼠标", "显卡", "硬件", "cpu", "显示器",
           "product", "shopping", "shoe", "bag", "clothes", "phone", "laptop", "camera", "headphone", "furniture", "sku", "goods",
           "car", "office", "desk", "keyboard", "mouse", "hardware", "gpu"),
    "插画": ("插画", "漫画", "卡通", "动漫", "图标", "矢量", "海报", "logo", "标志",
           "illustration", "cartoon", "anime", "icon", "vector", "poster", "logo", "clipart"),
}

AD_WORDS = ("ad", "ads", "advert", "banner", "promo", "sponsor", "popup", "广告", "推广", "banner_")
THUMB_WORDS = ("thumb", "thumbnail", "small", "mini", "avatar", "logo", "icon", "sprite", "缩略", "小图")

COLOR_NAMES = (
    ("红", (200, 60, 60)), ("橙", (230, 140, 60)), ("黄", (225, 205, 90)),
    ("绿", (90, 170, 100)), ("青", (70, 175, 190)), ("蓝", (70, 110, 200)),
    ("紫", (140, 95, 190)), ("粉", (225, 150, 180)), ("棕", (140, 100, 70)),
    ("灰", (140, 140, 140)), ("黑", (35, 35, 40)), ("白", (238, 238, 242)),
)

_TOKEN_SPLIT = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")
_CJK = re.compile(r"[\u4e00-\u9fff]")


# ---------------------------------------------------------------- 工具
def _tokens(*texts: str) -> List[str]:
    out: List[str] = []
    for text in texts:
        for raw in _TOKEN_SPLIT.split(urllib.parse.unquote(text or "")):
            raw = raw.strip().lower()
            if not raw:
                continue
            if _CJK.search(raw):
                # 中文按 2~4 字滑窗切分，便于命中词典
                if 2 <= len(raw) <= 4:
                    out.append(raw)
                for size in (2, 3, 4):
                    for i in range(0, max(0, len(raw) - size + 1)):
                        out.append(raw[i:i + size])
            elif len(raw) >= 2 and not raw.isdigit():
                out.append(raw)
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def human_bytes(num: float) -> str:
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return f"{num:.1f} GB"


def _dominant_color(im: Image.Image) -> Tuple[str, str]:
    small = im.convert("RGB").resize((48, 48))
    stat = ImageStat.Stat(small)
    rgb = tuple(int(v) for v in stat.mean[:3])
    best = min(COLOR_NAMES, key=lambda kv: sum((a - b) ** 2 for a, b in zip(kv[1], rgb)))
    return best[0], "#%02x%02x%02x" % rgb


def dhash(path: Path, size: int = 8) -> str:
    """差异哈希：缩放到 (size+1)x size 灰度后比较相邻像素。"""
    try:
        with Image.open(path) as im:
            im = im.convert("L").resize((size + 1, size), Image.LANCZOS)
            pixels = list(im.getdata())
    except Exception:
        return ""
    bits = 0
    idx = 0
    for row in range(size):
        base = row * (size + 1)
        for col in range(size):
            left = pixels[base + col]
            right = pixels[base + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
            idx += 1
    return f"{bits:0{size * size // 4}x}"


def hamming(a: str, b: str) -> int:
    if not a or not b or len(a) != len(b):
        return 64
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 64


def file_sha1(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


def ad_like(url: str, width: int = 0, height: int = 0) -> bool:
    text = (url or "").lower()
    if any(w in text for w in AD_WORDS):
        return True
    if width and height and width <= 120 and height <= 90:
        return True
    if width and height and (width / max(height, 1) > 8 or height / max(width, 1) > 8):
        return True
    return False


# ---------------------------------------------------------------- 质量检测
def inspect_image(path: Path) -> Dict[str, Any]:
    """完整解码校验图片，返回尺寸/格式/质量标记；损坏或截断返回 corrupt=True。"""
    path = Path(path)
    info: Dict[str, Any] = {
        "exists": path.exists(), "size": 0, "width": 0, "height": 0,
        "fmt": "", "corrupt": False, "flags": [], "error": "",
    }
    if not path.exists():
        info["corrupt"] = True
        info["error"] = "文件不存在"
        return info
    info["size"] = path.stat().st_size
    info["fmt"] = path.suffix.lower().lstrip(".")
    if info["fmt"] == "svg":
        try:
            head = path.read_text(errors="ignore")[:4096].lower()
            if "<svg" not in head:
                info["corrupt"] = True
                info["error"] = "不是有效 SVG"
        except Exception as exc:
            info["corrupt"] = True
            info["error"] = str(exc)
        return info
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            im.load()  # 触发完整解码，能发现截断
            info["width"], info["height"] = im.size
            info["fmt"] = (im.format or info["fmt"]).lower()
            if info["fmt"] == "jpeg":
                info["fmt"] = "jpg"
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        info["corrupt"] = True
        info["error"] = str(exc)[:200]
    w, h = info["width"], info["height"]
    flags: List[str] = []
    if w and h:
        if max(w, h) <= 200 or (w <= 320 and h <= 320 and info["size"] < 40 * 1024):
            flags.append("缩略图")
        if w * h < 300 * 300:
            flags.append("低分辨率")
        if w * h >= 1920 * 1080:
            flags.append("高清")
        if w > h * 1.2:
            flags.append("横图")
        elif h > w * 1.2:
            flags.append("竖图")
        else:
            flags.append("方图")
    if info["size"] < 10 * 1024 and "缩略图" not in flags:
        flags.append("小文件")
    info["flags"] = flags
    return info


# ---------------------------------------------------------------- 分类
@dataclass
class Analysis:
    category: str = "其他"
    keywords: List[str] = field(default_factory=list)
    description: str = ""
    score: float = 0.0
    phash: str = ""
    source: str = "local"      # local / remote
    width: int = 0
    height: int = 0
    fmt: str = ""
    flags: List[str] = field(default_factory=list)


class LocalClassifier:
    """不依赖网络的规则分类：语义词典 + 颜色/边缘/人脸统计。"""

    def __init__(self) -> None:
        self._face = None
        if _HAS_CV:
            try:
                xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
                if xml.exists():
                    self._face = cv2.CascadeClassifier(str(xml))
            except Exception:
                self._face = None

    def analyze(self, path: Path, url: str = "", alt: str = "") -> Analysis:
        path = Path(path)
        res = Analysis()
        if not path.exists():
            res.description = "文件不存在"
            return res
        tokens = _tokens(url, alt, path.stem, path.parent.name)
        blob = " ".join([url or "", alt or "", path.stem, path.parent.name]).lower()
        scores: Dict[str, float] = {c: 0.0 for c in CATEGORIES}
        hits: Dict[str, List[str]] = {c: [] for c in CATEGORIES}
        for cat, words in CATEGORY_WORDS.items():
            for w in words:
                hit = w in tokens or (_CJK.search(w) is not None and w in blob)
                if hit:
                    scores[cat] += 3.0
                    if w not in hits[cat]:
                        hits[cat].append(w)

        color_name, color_hex = ("灰", "#808080")
        edge = skin = border_std = 0.0
        try:
            with Image.open(path) as im:
                res.width, res.height = im.size
                res.fmt = (im.format or "").lower()
                rgb = im.convert("RGB")
                color_name, color_hex = _dominant_color(rgb)
                gray = rgb.convert("L").resize((256, 256))
                stat = ImageStat.Stat(gray)
                edge_img = gray.filter(ImageFilter.FIND_EDGES)
                edge = ImageStat.Stat(edge_img).mean[0] / 255.0
                border = gray.crop((0, 0, 256, 12))
                border_std = ImageStat.Stat(border).stddev[0]
                hsv = rgb.convert("HSV").resize((128, 128))
                sat = ImageStat.Stat(hsv).mean[1] / 255.0
                # 肤色像素占比（简化 YCbCr 阈值）
                small = rgb.resize((96, 96))
                px = list(small.getdata())
                skin = sum(1 for r, g, b in px if r > 95 and g > 40 and b > 20
                           and max(r, g, b) - min(r, g, b) > 15 and abs(r - g) > 15 and r > g and r > b) / len(px)
                if self._face is not None and _HAS_CV:
                    arr = np.array(gray)
                    faces = self._face.detectMultiScale(arr, scaleFactor=1.15, minNeighbors=5, minSize=(24, 24))
                    if len(faces):
                        scores["人物"] += 2.5 + min(len(faces), 3) * 0.5
                        hits["人物"].append(f"{len(faces)} 张人脸")
                if skin > 0.18:
                    scores["人物"] += 1.2
                if res.width and res.height and res.height > res.width * 1.3 and skin > 0.1:
                    scores["人物"] += 0.5
                if border_std < 14 and 0.03 < edge < 0.22:
                    scores["商品"] += 1.0
                if sat > 0.45 and color_name in ("绿", "蓝", "青") and edge > 0.1:
                    scores["风景"] += 0.8
                if edge > 0.25:
                    scores["建筑"] += 0.5
                if res.fmt in ("svg",) or "logo" in tokens or "icon" in tokens:
                    scores["插画"] += 2.0
        except Exception as exc:
            res.description = f"读取图片失败：{exc}"
            return res

        best_cat, best_score = "其他", 0.0
        for cat, s in scores.items():
            if s > best_score:
                best_cat, best_score = cat, s
        if best_score <= 0:
            best_cat = "其他"
        confidence = 0.35 if best_score <= 1 else min(0.92, 0.4 + best_score * 0.09)

        keywords: List[str] = []
        for word in hits.get(best_cat, []):
            if word not in keywords and (len(word) > 1 or _CJK.search(word)):
                keywords.append(word)
        for cat, words in hits.items():
            if cat != best_cat:
                for word in words[:2]:
                    if word not in keywords and (len(word) > 1 or _CJK.search(word)):
                        keywords.append(word)
        extra = [t for t in tokens if 2 <= len(t) <= 8 and t.isascii() and t.isalpha()]
        for t in extra[:4]:
            if t not in keywords and t not in CATEGORY_WORDS:
                keywords.append(t)
        keywords = keywords[:8]
        if color_name not in keywords:
            keywords.append(color_name + "色")
        if not keywords:
            keywords = [best_cat, color_name]

        orient = "横图" if res.width > res.height * 1.2 else ("竖图" if res.height > res.width * 1.2 else "方图")
        tier = "高清" if res.width * res.height >= 1920 * 1080 else ("低清" if res.width * res.height < 640 * 480 else "标清")
        res.category = best_cat
        res.keywords = keywords
        res.score = round(confidence, 2)
        res.description = (
            f"{best_cat}类图片，{res.width}×{res.height}（{orient}·{tier}），以{color_name}色为主"
            + (f"，特征：{'、'.join(keywords[:4])}" if keywords else "")
        )
        res.phash = dhash(path)
        res.flags = []
        if res.width and res.height:
            if res.width * res.height < 300 * 300:
                res.flags.append("低分辨率")
            elif res.width * res.height >= 1920 * 1080:
                res.flags.append("高清")
        return res


class RemoteClassifier:
    """OpenAI 兼容视觉接口；失败返回 None 由调用方回退本地。"""

    def __init__(self, base: str, key: str, model: str, timeout: int = 25) -> None:
        self.base = (base or "").rstrip("/")
        self.key = key or ""
        self.model = model or "gpt-4o-mini"
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base and self.key)

    def analyze(self, path: Path, url: str = "", alt: str = "") -> Optional[Analysis]:
        if not self.configured or not Path(path).exists():
            return None
        try:
            mime = mimetypes.guess_type(str(path))[0] or "image/jpeg"
            data = base64.b64encode(Path(path).read_bytes()).decode()
            prompt = (
                "你是图片分类器。只输出 JSON：{\"category\":\"人物/动物/风景/建筑/商品/插画/其他之一\","
                "\"keywords\":[\"3-6个中文关键词\"],\"description\":\"一句中文描述\"}"
            )
            payload = {
                "model": self.model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": "你只输出严格 JSON，不要额外文字。"},
                    {"role": "user", "content": [
                        {"type": "text", "text": prompt + (f"\n参考文本：{alt or url}" if (alt or url) else "")},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
                    ]},
                ],
            }
            resp = requests.post(
                f"{self.base}/chat/completions",
                headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
                json=payload,
                timeout=self.timeout,
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"]
            text = text.strip().strip("`")
            if text.startswith("json"):
                text = text[4:].strip()
            obj = json.loads(text)
            cat = str(obj.get("category") or "其他")
            if cat not in CATEGORIES:
                cat = "其他"
            kws = [str(k) for k in (obj.get("keywords") or [])][:8]
            res = Analysis(
                category=cat,
                keywords=kws,
                description=str(obj.get("description") or "")[:200],
                score=0.9,
                phash=dhash(path),
                source="remote",
            )
            try:
                with Image.open(path) as im:
                    res.width, res.height = im.size
                    res.fmt = (im.format or "").lower()
            except Exception:
                pass
            return res
        except Exception:
            return None


class ImageAnalyzer:
    """对外统一入口：按配置选远程或本地，远程失败自动回退。"""

    def __init__(self, config: Any) -> None:
        self.config = config
        self.local = LocalClassifier()
        self.remote = RemoteClassifier(
            str(config.get("ai_api_base") or ""),
            str(config.get("ai_api_key") or ""),
            str(config.get("ai_model") or "gpt-4o-mini"),
            int(config.get("ai_timeout") or 25),
        )

    @property
    def remote_ready(self) -> bool:
        return self.remote.configured and bool(self.config.get("ai_enabled", False))

    def analyze(self, path: Path, url: str = "", alt: str = "") -> Analysis:
        if self.remote_ready:
            res = self.remote.analyze(Path(path), url, alt)
            if res is not None:
                return res
        return self.local.analyze(Path(path), url, alt)


# ---------------------------------------------------------------- 相似度 / 去重
def group_similar(rows: List[Dict[str, Any]], threshold: int = 6) -> List[List[Dict[str, Any]]]:
    """按哈希分组，返回相似组（组内 >=2 张）。使用并查集。"""
    items = [r for r in rows if r.get("phash")]
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if hamming(items[i]["phash"], items[j]["phash"]) <= threshold:
                union(i, j)
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for i, item in enumerate(items):
        groups.setdefault(find(i), []).append(item)
    return [g for g in groups.values() if len(g) > 1]


def best_of(group: List[Dict[str, Any]]) -> Dict[str, Any]:
    """保留分辨率最高、体积最大的一张，其余视为重复。"""
    return max(group, key=lambda r: (int(r.get("width") or 0) * int(r.get("height") or 0), int(r.get("size") or 0)))


# ---------------------------------------------------------------- 批量处理
def convert_image(src: Path, dest_dir: Path, fmt: str = "webp", quality: int = 88) -> Optional[Path]:
    fmt = fmt.lower()
    src = Path(src)
    if src.suffix.lower().lstrip(".") == fmt:
        return None
    if src.suffix.lower() == ".svg":
        return None
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{src.stem}.{fmt}"
    try:
        with Image.open(src) as im:
            if fmt in ("jpg", "jpeg") and im.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
                im = bg
            elif im.mode == "P":
                im = im.convert("RGBA" if fmt in ("png", "webp") else "RGB")
            if fmt == "webp":
                im.save(dest, "WEBP", quality=quality, method=4)
            elif fmt in ("jpg", "jpeg"):
                im.save(dest, "JPEG", quality=quality, optimize=True, progressive=True)
            elif fmt == "png":
                im.save(dest, "PNG", optimize=True, compress_level=7)
            else:
                im.save(dest, fmt.upper())
        return dest
    except Exception:
        return None


def compress_image(src: Path, dest_dir: Path, quality: int = 80, max_side: int = 2560) -> Optional[Path]:
    src = Path(src)
    if src.suffix.lower() == ".svg":
        return None
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    fmt = src.suffix.lower().lstrip(".") or "jpg"
    if fmt == "jpeg":
        fmt = "jpg"
    dest = dest_dir / f"{src.stem}_compressed.{fmt}"
    try:
        with Image.open(src) as im:
            w, h = im.size
            if max_side and max(w, h) > max_side:
                scale = max_side / max(w, h)
                im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
            if fmt in ("jpg", "webp"):
                if im.mode != "RGB":
                    im = im.convert("RGB")
                im.save(dest, "JPEG" if fmt == "jpg" else "WEBP", quality=quality, optimize=True)
            elif fmt == "png":
                im.save(dest, "PNG", optimize=True, compress_level=9)
            else:
                return None
        return dest
    except Exception:
        return None


def rename_target(row: Dict[str, Any], template: str, index: int, ext: str = "") -> str:
    """按模板生成文件名，支持 {name} {index} {date} {site} {width} {height} {category} {ext}。"""
    path = Path(row.get("path") or "")
    ext = (ext or path.suffix.lstrip(".") or row.get("fmt") or "jpg").lower()
    site = ""
    try:
        site = urllib.parse.urlsplit(row.get("page_url") or row.get("url") or "").netloc
    except Exception:
        pass
    values = {
        "name": path.stem or "image",
        "index": f"{index:03d}",
        "date": (row.get("created_at") or "")[:10] or "0000-00-00",
        "site": re.sub(r"[^0-9A-Za-z.\-]+", "_", site) or "site",
        "width": str(row.get("width") or 0),
        "height": str(row.get("height") or 0),
        "category": row.get("ai_category") or "未分类",
        "ext": ext,
    }
    name = template or "{name}"
    for k, v in values.items():
        name = name.replace("{" + k + "}", v)
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" .")
    if not name:
        name = values["name"]
    if not name.lower().endswith("." + ext):
        name = f"{name}.{ext}"
    return name
