"""Recorta (quita el fondo) las fotos de Shopify de los productos nuevos.
Lee catalogo_productos (publico), y por cada producto activo sin recorte
guarda img/nuevos/<id>.webp (PNG transparente optimizado) y actualiza data/recortes.json.
Uso: python tools/recortar.py   (necesita: pip install rembg onnxruntime pillow numpy requests)"""
import json, os, sys, io, requests
from PIL import Image
import numpy as np
from rembg import remove, new_session

SB = "https://gnlnvbwqfjhxjqgkxjii.supabase.co"
KEY = "sb_publishable_yvN7clQj1QH9Jyl5oQtXmA_K_O0ZLpT"  # publica por diseno
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(RAIZ, "img", "nuevos"); os.makedirs(OUT, exist_ok=True)
MAN = os.path.join(RAIZ, "data", "recortes.json")

r = requests.get(f"{SB}/rest/v1/catalogo_productos?select=id,foto&activo=eq.true",
                 headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}, timeout=30)
r.raise_for_status(); prods = r.json()
man = json.load(open(MAN)) if os.path.exists(MAN) else {}
sesion = None; nuevos = 0
for p in prods:
    pid = p["id"]; f = os.path.join(OUT, pid + ".webp")
    if os.path.exists(f) and pid in man: continue
    try:
        sesion = sesion or new_session("isnet-general-use")
        url = p["foto"] + ("&" if "?" in p["foto"] else "?") + "width=1000"
        im = Image.open(io.BytesIO(requests.get(url, timeout=60).content)).convert("RGB")
        o = remove(im, session=sesion)
        a = np.array(o)[:, :, 3]
        ys, xs = np.where(a > 40)
        if len(xs) < 500: raise ValueError("recorte vacio")
        # si el sujeto toca el borde inferior/lateral, se conserva el borde (foto cortada en rodillas)
        o = o.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
        if o.height > 1000: o = o.resize((round(o.width * 1000 / o.height), 1000), Image.LANCZOS)
        o.save(f, "WEBP", quality=84, method=6)
        man[pid] = {"w": o.width, "h": o.height}; nuevos += 1
        print("ok", pid, o.size)
    except Exception as e:
        print("FALLO", pid, e, file=sys.stderr)
json.dump(man, open(MAN, "w"), indent=0, sort_keys=True)
print("recortes nuevos:", nuevos, "total:", len(man))
