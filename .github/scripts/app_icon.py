"""Icône de l'appli Grimoire Lorcana (grimoire doré + étoile sur ciel de nuit).

Génère, à partir de .github/icon/{fg,bg,mono}.png (1024 px), toutes les tailles Android :
icône adaptative (fond + premier plan + monochrome pour les icônes à thème) et icônes classiques
carrée arrondie / ronde pour les anciens Android. Utilisé par android.yml après « npx cap add android ».
"""
import pathlib, sys
from PIL import Image, ImageDraw

res = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "android/app/src/main/res")
src = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else ".github/icon")
fg, bg, mono = (Image.open(src / f"{n}.png").convert("RGBA") for n in ("fg", "bg", "mono"))
full = bg.copy(); full.alpha_composite(fg)
# zone visible d'une icône adaptative : 72 dp sur 108
v0, v1 = round(1024 * 18 / 108), round(1024 * 90 / 108)
visible = full.crop((v0, v0, v1, v1))

def shaped(size, round_):
    im = visible.resize((size, size), Image.LANCZOS)
    m = Image.new("L", (size * 4, size * 4), 0); d = ImageDraw.Draw(m)
    if round_: d.ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    else: d.rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius=size * 4 * 0.22, fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0)); out.paste(im, (0, 0), m.resize((size, size), Image.LANCZOS))
    return out

# anciennes icônes du modèle Capacitor (png ou webp) : retirées pour éviter les doublons de ressources
for old in res.glob("mipmap-*/ic_launcher*.*"):
    old.unlink()
for name, f in {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}.items():
    d = res / f"mipmap-{name}"; d.mkdir(parents=True, exist_ok=True)
    a = round(108 * f); l = round(48 * f)
    fg.resize((a, a), Image.LANCZOS).save(d / "gl_icon_fg.png", optimize=True)
    bg.convert("RGB").resize((a, a), Image.LANCZOS).save(d / "gl_icon_bg.png", optimize=True)
    mono.resize((a, a), Image.LANCZOS).save(d / "gl_icon_mono.png", optimize=True)
    fg.resize((a, a), Image.LANCZOS).save(d / "ic_launcher_foreground.png", optimize=True)
    shaped(l, False).save(d / "ic_launcher.png", optimize=True)
    shaped(l, True).save(d / "ic_launcher_round.png", optimize=True)

xml = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@mipmap/gl_icon_bg"/>
    <foreground android:drawable="@mipmap/gl_icon_fg"/>
    <monochrome android:drawable="@mipmap/gl_icon_mono"/>
</adaptive-icon>
"""
a26 = res / "mipmap-anydpi-v26"; a26.mkdir(parents=True, exist_ok=True)
for n in ("ic_launcher.xml", "ic_launcher_round.xml"):
    (a26 / n).write_text(xml, encoding="utf-8")
print("Icône de l'appli installée :", sorted(p.name for p in (res / "mipmap-xxxhdpi").iterdir()))
