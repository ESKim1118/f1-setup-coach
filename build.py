"""실행 파일과 배포용 압축 만들기: python build.py 결과폴더 (pyinstaller, pillow 필요)
시작 셋업(starts.json)과 예전 기록(mybest.json)은 넣지 않는다. 쓰려면 '내 기록' 폴더에 둔다."""
import os, shutil, subprocess, sys, zipfile
from PIL import Image, ImageDraw
out = os.path.abspath(sys.argv[1]); here = os.path.dirname(os.path.abspath(__file__)); os.makedirs(out, exist_ok=True); NAME = "F1 셋업 코치"
im = Image.new("RGBA", (256, 256)); d = ImageDraw.Draw(im)
d.rounded_rectangle((0, 0, 255, 255), 56, fill="#191919")
d.line([(48, 168), (96, 168), (120, 88), (152, 200), (176, 128), (208, 128)], fill="#338ced", width=21, joint="curve")
for x, y in ((48, 168), (208, 128)): d.ellipse((x - 10, y - 10, x + 10, y + 10), fill="#338ced")
ico = os.path.join(out, "icon.ico"); im.save(ico, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
S = os.pathsep
subprocess.check_call([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--noconsole", "--log-level", "WARN", "--name", NAME, "--icon", ico,
    "--add-data", os.path.join(here, "web") + S + "web", *[x for f in sorted(os.listdir(os.path.join(here, "data"))) if f in ("corners.json", "roads.json") or f.startswith("car") for x in ("--add-data", os.path.join(here, "data", f) + S + "data")],
    "--exclude-module", "tkinter", "--exclude-module", "PIL", "--distpath", os.path.join(out, "dist"), "--workpath", os.path.join(out, "work"), "--specpath", out, os.path.join(here, "main.py")])
app = os.path.join(out, "dist", NAME)
with open(os.path.join(here, "설명서.txt"), encoding="utf-8") as f, open(os.path.join(app, "설명서.txt"), "w", encoding="utf-8-sig", newline="\r\n") as g: g.write(f.read())
lic = os.path.join(sys.base_prefix, "LICENSE.txt")
if os.path.isfile(lic): shutil.copy(lic, os.path.join(app, "_internal", "Python-LICENSE.txt"))
z = os.path.join(out, "F1-Setup-Coach.zip")
with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as f:
    for r, _, fs in os.walk(app):
        for n in sorted(fs): p = os.path.join(r, n); f.write(p, os.path.join(NAME, os.path.relpath(p, app)))
print(z, os.path.getsize(z))
