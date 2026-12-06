"""图像分析服务测试：哈希、质量、分类回退、相似分组、转换/压缩/重命名。"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "src"))

from PIL import Image, ImageDraw  # noqa: E402

from webcrawler.services import analysis  # noqa: E402


def check(name: str, ok: bool) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        raise SystemExit(1)


def make_image(path: Path, color=(40, 120, 200), size=(1200, 800)) -> Path:
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    d.rectangle([size[0] // 4, size[1] // 4, size[0] * 3 // 4, size[1] * 3 // 4], fill=(240, 240, 240))
    d.ellipse([size[0] // 3, size[1] // 3, size[0] * 2 // 3, size[1] * 2 // 3], fill=(200, 60, 60))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)
    return path


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wic_analysis_"))
    a = make_image(tmp / "cat_photo.jpg")
    b = tmp / "cat_photo_copy.jpg"
    shutil.copyfile(a, b)

    h1, h2 = analysis.dhash(a), analysis.dhash(b)
    check("dhash 长度", len(h1) == 16)
    check("同图哈希距离 0", analysis.hamming(h1, h2) == 0)
    striped = Image.new("RGB", (900, 600), (250, 250, 250))
    sd = ImageDraw.Draw(striped)
    for x in range(0, 900, 40):
        sd.rectangle([x, 0, x + 18, 600], fill=(20, 20, 20))
    striped.save(tmp / "stripes.png")
    check("不同图距离 > 0", analysis.hamming(h1, analysis.dhash(tmp / "stripes.png")) > 0)

    info = analysis.inspect_image(a)
    check("检测尺寸", info["width"] == 1200 and info["height"] == 800)
    check("横图标记", "横图" in info["flags"])
    bad = tmp / "broken.jpg"
    bad.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 100)
    check("损坏检测", analysis.inspect_image(bad)["corrupt"])

    clf = analysis.LocalClassifier()
    res = clf.analyze(a, url="https://site.com/cat/photo.jpg", alt="可爱的猫")
    check("语义分类为动物", res.category == "动物")
    check("关键词含猫", any("猫" in k for k in res.keywords))
    check("置信度", 0.0 < res.score <= 1.0)
    check("描述非空", bool(res.description))
    check("哈希写入", len(res.phash) == 16)

    res2 = clf.analyze(make_image(tmp / "product_shoe.jpg"), url="https://shop.com/product/shoe.jpg")
    check("商品图分类", res2.category in ("商品", "其他"))

    class FakeCfg:
        def get(self, k, d=None):
            return d

    analyzer = analysis.ImageAnalyzer(FakeCfg())
    fb = analyzer.analyze(a, url="https://site.com/cat.jpg")
    check("无远程配置时回退本地", fb.source == "local")

    groups = analysis.group_similar(
        [{"id": 1, "phash": h1, "width": 1200, "height": 800, "size": 100},
         {"id": 2, "phash": h2, "width": 600, "height": 400, "size": 50},
         {"id": 3, "phash": analysis.dhash(tmp / "stripes.png"),
          "width": 400, "height": 400, "size": 10}]
    )
    check("相似组识别", len(groups) == 1 and len(groups[0]) == 2)
    check("保留高清", analysis.best_of(groups[0])["id"] == 1)

    webp = analysis.convert_image(a, tmp / "conv", "webp", 85)
    check("转 WEBP", webp is not None and webp.exists())
    comp = analysis.compress_image(a, tmp / "comp", quality=60, max_side=600)
    check("压缩生成", comp is not None and comp.exists())
    with Image.open(comp) as im:
        check("压缩缩小尺寸", max(im.size) == 600)
    check("压缩后更小", comp.stat().st_size < a.stat().st_size)

    name = analysis.rename_target(
        {"path": str(a), "page_url": "https://shop.example.com/list", "width": 1200,
         "height": 800, "category": "", "ai_category": "动物", "fmt": "jpg"},
        "{site}_{category}_{width}x{height}_{index}", 7,
    )
    check("模板重命名", name == "shop.example.com_动物_1200x800_007.jpg")

    check("广告识别", analysis.ad_like("https://a.com/banner/ad_300x250.jpg", 300, 250))
    check("正常图不误判", not analysis.ad_like("https://a.com/gallery/photo1.jpg", 1200, 800))

    print("ANALYSIS TESTS PASSED")


if __name__ == "__main__":
    main()
