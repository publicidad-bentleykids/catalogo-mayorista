"""Recorta (quita el fondo) las fotos de Shopify de los productos nuevos.
Lee catalogo_productos (publico), y por cada producto activo sin recorte
guarda img/nuevos/<id>.webp (PNG transparente optimizado) y actualiza data/recortes.json.
Uso: python tools/recortar.py   (necesita: pip install rembg onnxruntime pillow numpy requests)"""
import json, os, sys, io, requests
from PIL import Image
import numpy as np
from rembg import remove, new_session
from scipy import ndimage as ndi

SB = "https://gnlnvbwqfjhxjqgkxjii.supabase.co"
KEY = "sb_publishable_yvN7clQj1QH9Jyl5oQtXmA_K_O0ZLpT"  # publica por diseno
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(RAIZ, "img", "nuevos"); os.makedirs(OUT, exist_ok=True)
MAN = os.path.join(RAIZ, "data", "recortes.json")

r = requests.get(f"{SB}/rest/v1/catalogo_productos?select=id,foto&activo=eq.true",
                 headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}, timeout=30)
r.raise_for_status(); prods = r.json()
args = sys.argv[1:]
MAX = int(args[args.index('--max') + 1]) if '--max' in args else 10**9
if '--max' in args: del args[args.index('--max'):args.index('--max') + 2]
FORZAR = set(args) - {'--todos'}; TODOS = '--todos' in args
man = json.load(open(MAN)) if os.path.exists(MAN) else {}
sesion = None; nuevos = 0; quedan = 0
for p in prods:
    pid = p["id"]; f = os.path.join(OUT, pid + ".webp")
    if os.path.exists(f) and pid in man and pid not in FORZAR and not TODOS: continue
    if nuevos >= MAX: quedan += 1; continue
    try:
        sesion = sesion or new_session("isnet-general-use")
        url = p["foto"] + ("&" if "?" in p["foto"] else "?") + "width=1000"
        im = Image.open(io.BytesIO(requests.get(url, timeout=60).content)).convert("RGB")
        o = remove(im, session=sesion)
        arr = np.array(o); a = arr[:, :, 3]
        # tapa huecos que el modelo confunde con fondo (ojos, estampados claros): cierre + relleno
        m = a > 40
        pad = np.pad(m, 12)
        yy, xx = np.ogrid[-5:6, -5:6]; disco = (xx * xx + yy * yy) <= 25
        cerr = ndi.binary_closing(pad, structure=disco)
        cerr = ndi.binary_fill_holes(cerr)[12:-12, 12:-12]
        interior = ndi.binary_erosion(np.pad(cerr, 12), structure=disco, iterations=1)[12:-12, 12:-12]
        anade = (cerr & ~m) | (interior & (a < 255))
        a2 = a.copy(); a2[anade] = 255; arr[:, :, 3] = a2
        # los pixeles anadidos conservan el color original de la foto
        orig = np.array(im.convert("RGBA")); arr[anade, :3] = orig[anade, :3]
        o = Image.fromarray(arr, "RGBA"); a = a2
        ys, xs = np.where(a > 40)
        corta = ys.max() >= a.shape[0] - 4   # toca el borde inferior de la foto (prenda cortada)
        if len(xs) < 500: raise ValueError("recorte vacio")
        # si el sujeto toca el borde inferior/lateral, se conserva el borde (foto cortada en rodillas)
        o = o.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
        if o.height > 1000: o = o.resize((round(o.width * 1000 / o.height), 1000), Image.LANCZOS)
        o.save(f, "WEBP", quality=84, method=6)
        man[pid] = {"w": o.width, "h": o.height, "pies": not corta}; nuevos += 1
        print("ok", pid, o.size)
    except Exception as e:
        print("FALLO", pid, e, file=sys.stderr)
json.dump(man, open(MAN, "w"), indent=0, sort_keys=True)
print("recortes nuevos:", nuevos, "total:", len(man), "quedan:", quedan)
if os.environ.get("GITHUB_OUTPUT"):
    open(os.environ["GITHUB_OUTPUT"], "a").write(f"quedan={quedan}\n")
