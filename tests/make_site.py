"""生成本地测试站点：多种图片引用方式 + 分页 + 懒加载 + 失效链接。"""
from __future__ import annotations

import os
import random
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent / "site"
IMGS = ROOT / "images"


def make_img(name: str, size=(640, 480), fmt="JPEG", color=None, text=""):
    color = color or (random.randint(30, 220), random.randint(30, 220), random.randint(30, 220))
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    if text:
        d.text((10, 10), text, fill=(255, 255, 255))
    d.rectangle([0, 0, size[0] - 1, size[1] - 1], outline=(255, 255, 255))
    im.save(IMGS / name, fmt)


def build():
    IMGS.mkdir(parents=True, exist_ok=True)
    make_img("photo1.jpg", (1280, 720), text="photo1")
    make_img("photo2.png", (800, 600), "PNG", text="photo2")
    make_img("photo3.webp", (1024, 768), "WEBP", text="photo3")
    make_img("icon.gif", (64, 64), "GIF", text="gif")
    make_img("big.bmp", (1200, 900), "BMP", text="bmp")
    make_img("tiny.png", (8, 8), "PNG")
    # 内容重复图（与 photo1 完全相同的字节，不同文件名）
    import shutil

    shutil.copyfile(IMGS / "photo1.jpg", IMGS / "photo1_copy.jpg")
    (IMGS / "vector.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200">'
        '<rect width="300" height="200" fill="#4f8cff"/></svg>',
        encoding="utf-8",
    )

    index = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>本地测试图库 · 第 1 页</title>
<base href="http://127.0.0.1:8765/">
<link rel="stylesheet" href="style.css">
<style>.bg { background-image: url('images/photo3.webp'); }</style>
</head><body>
<h1>测试图库</h1>
<img src="images/photo1.jpg" alt="第一张 1280x720">
<img data-src="images/photo2.png" src="images/placeholder.gif" alt="懒加载图 800x600">
<img srcset="images/photo1.jpg 1x, images/photo2.png 2x" src="images/photo1.jpg" alt="srcset">
<img src="images/photo1_copy.jpg" alt="重复内容图">
<img src="images/icon.gif" width="64" height="64" alt="小图标">
<img src="images/big.bmp" alt="大图">
<img src="images/tiny.png" alt="极小图">
<img src="images/vector.svg" alt="SVG 矢量图">
<img src="images/not-exist.jpg" alt="失效链接">
<img src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" alt="占位">
<div class="bg" style="height:200px">CSS 背景图</div>
<a href="page2.html">下一页</a>
<a href="about.html">关于</a>
</body></html>
"""
    page2 = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>第 2 页</title></head>
<body>
<img src="images/photo2.png" alt="重复 URL">
<img data-original="images/photo3.webp" alt="data-original 懒加载">
<img src="https://example.com/remote.jpg" alt="外域图片">
<a href="page3.html">下一页</a>
</body></html>
"""
    page3 = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>第 3 页</title></head>
<body><img src="images/big.bmp" alt="末页"></body></html>
"""
    about = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>关于</title></head>
<body><img src="images/vector.svg" alt="about"></body></html>"""
    (ROOT / "index.html").write_text(index, encoding="utf-8")
    (ROOT / "page2.html").write_text(page2, encoding="utf-8")
    (ROOT / "page3.html").write_text(page3, encoding="utf-8")
    (ROOT / "about.html").write_text(about, encoding="utf-8")
    (ROOT / "style.css").write_text(
        "body{background:#111;color:#eee}.hero{background-image:url(images/photo1.jpg)}",
        encoding="utf-8",
    )
    (ROOT / "robots.txt").write_text("User-agent: *\nDisallow: /private/\n", encoding="utf-8")
    print("site built:", ROOT)


if __name__ == "__main__":
    build()
