"""V3 核心回归：schema v3、原图/缩略图/背景图、质量评分、语义搜图、统计聚合。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="wic_v3_test_")))

from PIL import Image, ImageDraw  # noqa: E402

from webcrawler.crawler.parser import analyze_structure, extract_images  # noqa: E402
from webcrawler.db import Database  # noqa: E402
from webcrawler.services import semantic  # noqa: E402

passed = failed = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed, failed
    if cond:
        passed += 1
        print(f"PASS  {name}")
    else:
        failed += 1
        print(f"FAIL  {name} {detail}")


def make_image(path: Path, color, size=(2000, 1200)) -> None:
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    d.rectangle([120, 160, size[0] - 120, size[1] - 160], outline=(255, 255, 255), width=12)
    d.line([0, 0, size[0], size[1]], fill=(0, 0, 0), width=5)
    im.save(path)


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="wic_v3_db_"))
    db = Database(tmp / "crawler.db")
    cols = {r[1] for r in db._conn.execute("PRAGMA table_info(images)")}
    for name in ("original_url", "thumb_url", "domain", "quality_score", "blur_score",
                 "is_hd", "embedding", "collected_at", "content_type", "meta"):
        check(f"schema 列 {name}", name in cols)
    check("schema 版本=3", db._conn.execute("PRAGMA user_version").fetchone()[0] == 3)

    html = """<html><body>
    <img src="https://cdn.test/a-300x200.jpg" data-original="https://cdn.test/a.jpg" alt="蓝色汽车">
    <img srcset="https://cdn.test/b-800.jpg 800w, https://cdn.test/b.jpg 1600w" src="https://cdn.test/b-800.jpg">
    <div style="background-image:url('https://cdn.test/bg.jpg')"></div>
    </body></html>"""
    cands = extract_images(html, "https://shop.test/page")
    by_thumb = {c.thumb_url: c for c in cands if c.thumb_url}
    check("解析原图优先", any(c.original_url == "https://cdn.test/a.jpg" for c in cands))
    check("原图-缩略图关联", any(c.thumb_url == "https://cdn.test/a-300x200.jpg" and c.original_url == "https://cdn.test/a.jpg" for c in cands))
    check("srcset 最大候选", any(c.original_url == "https://cdn.test/b.jpg" for c in cands))
    check("背景图识别", any(c.url == "https://cdn.test/bg.jpg" for c in cands))
    report = analyze_structure(html, "https://shop.test/page").report()
    check("结构报告原图计数", int(report.get("original_count") or 0) >= 3, str(report))
    check("结构报告缩略图计数", int(report.get("thumb_count") or 0) >= 2, str(report))
    check("结构报告背景图计数", int(report.get("background_count") or 0) >= 1, str(report))

    blue = tmp / "blue_car.png"
    red = tmp / "red_flower.png"
    make_image(blue, (30, 80, 210))
    make_image(red, (210, 40, 40), (640, 480))
    qb = semantic.quality_metrics(blue)
    check("质量评分范围", 0 < qb["score"] <= 100, str(qb))
    check("高清判定", qb["is_hd"] is True, str(qb))
    emb = semantic.visual_embedding(blue)
    check("视觉向量维度", emb is not None and len(emb) == semantic.DIM * 4, str(len(emb or b"")))

    task = db.create_task("V3 测试", ["https://shop.test/page"], {}, str(tmp / "out"), 0)
    db.add_images(task, [
        {"url": "https://cdn.test/a.jpg", "original_url": "https://cdn.test/a.jpg", "page_url": "https://shop.test/page",
         "fmt": "jpg", "width": 2000, "height": 1200, "status": "pending"},
        {"url": "https://cdn.test/red.jpg", "original_url": "https://cdn.test/red.jpg", "page_url": "https://shop.test/page",
         "fmt": "jpg", "width": 640, "height": 480, "status": "pending"},
    ])
    rows = db.list_images(task_id=task)
    check("任务图片入库", len(rows) == 2)
    for row, path, cat, kw in ((rows[0], blue, "商品", "蓝色，汽车，高清"),
                               (rows[1], red, "风景", "红色，花朵")):
        st = path.stat()
        db.update_image(int(row["id"]), path=str(path), size=st.st_size, status="done", sha1=f"sha{row['id']}")
        db.update_image_ai(int(row["id"]), cat, kw, f"{cat}图片，关键词：{kw}", 0.8)
        m = semantic.quality_metrics(path)
        db.update_quality(int(row["id"]), m["score"], m["blur"], int(m["is_hd"]))
        db.set_embedding(int(row["id"]), semantic.visual_embedding(path))

    res = semantic.search(db, "蓝色汽车", {}, limit=10)
    check("语义搜索命中蓝色汽车", bool(res) and res[0].get("ai_category") == "商品", str([(r.get("ai_category"), r.get("_score")) for r in res]))
    res2 = semantic.search(db, "红色花朵", {}, limit=10)
    check("语义搜索命中红色花朵", bool(res2) and res2[0].get("ai_category") == "风景")
    check("按分类筛选", len(db.search_images(category="商品", status="done")) == 1)
    check("仅高清筛选", len(db.search_images(hd_only=True, status="done")) == 1)
    check("关键词搜索", len(db.search_images(keyword="汽车", status="done")) == 1)
    t = db.v3_totals()
    check("网站统计", t.get("sites") == 1, str(t))
    check("高清统计", t.get("hd") == 1, str(t))
    check("分类计数", any(r.get("cat") == "商品" for r in db.category_counts()))
    check("站点聚合", db.site_counts()[0].get("c") == 2, str(db.site_counts()))
    db.close()
    print(f"\nV3 TESTS: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
