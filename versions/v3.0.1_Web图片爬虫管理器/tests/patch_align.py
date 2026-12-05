import re
import pathlib

files = [
    "src/webcrawler/ui/pages/home.py",
    "src/webcrawler/ui/pages/crawl.py",
    "src/webcrawler/ui/pages/tasks.py",
    "src/webcrawler/ui/pages/manage.py",
    "src/webcrawler/ui/pages/history.py",
]
for f in files:
    p = pathlib.Path(f)
    s = p.read_text(encoding="utf-8")
    if "setDefaultAlignment" in s:
        print("skip", f)
        continue
    m = re.search(r"setHorizontalHeaderLabels\(\[[^\]]*\]\)\n", s)
    if not m:
        print("no match", f)
        continue
    ins = m.group(0) + "        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)\n"
    s = s[: m.start()] + ins + s[m.end():]
    p.write_text(s, encoding="utf-8")
    print("patched", f)
