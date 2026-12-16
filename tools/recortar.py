"""Recorta (quita el fondo) las fotos de Shopify de los productos del catalogo.
Lee catalogo_productos (publico) y, por cada producto activo sin recorte vigente, guarda img/nuevos/<id>.webp
y actualiza data/recortes.json (tamano, si salen los pies y el contorno para ubicar al nino sin tapar el texto).
Uso:  python tools/recortar.py [--max N] [--todos] [id ...]
Necesita: pip install rembg onnxruntime pillow numpy requests scipy"""
import json, os, sys, io, requests
from PIL import Image
import numpy as np
from scipy import ndimage as ndi
from rembg import remove, new_session

VERSION = 2          # subir este numero fuerza a recortar de nuevo todo con el proceso mejorado
MODELO = "birefnet-general-lite"
SB = "https://gnlnvbwqfjhxjqgkxjii.supabase.co"
KEY = "sb_publishable_yvN7clQj1QH9Jyl5oQtXmA_K_O0ZLpT"  # publica por diseno
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(RAIZ, "img", "nuevos"); os.makedirs(OUT, exist_ok=True)
MAN = os.path.join(RAIZ, "data", "recortes.json")
BANDAS = 24

args = sys.argv[1:]
MAX = int(args[args.index("--max") + 1]) if "--max" in args else 10**9
if "--max" in args: del args[args.index("--max"):args.index("--max") + 2]
TODOS = "--todos" in args
PARCIAL = args[args.index("--parcial") + 1] if "--parcial" in args else None
if "--parcial" in args: del args[args.index("--parcial"):args.index("--parcial") + 2]
SHARD = tuple(int(x) for x in args[args.index("--shard") + 1].split("/")) if "--shard" in args else (0, 1)
if "--shard" in args: del args[args.index("--shard"):args.index("--shard") + 2]
FORZAR = set(a for a in args if not a.startswith("--"))


def procesar(im, sesion):
    o = remove(im, session=sesion)
    arr = np.array(o); a = arr[:, :, 3]
    m = a > 40
    # 1) borra manchas sueltas del fondo (bombillos, objetos): solo se queda con lo grande
    lab, n = ndi.label(m)
    if n > 1:
        areas = ndi.sum(m, lab, range(1, n + 1))
        grande = areas.max()
        keep = np.zeros(n + 1, bool)
        for i, ar in enumerate(areas, 1):
            if ar >= 0.02 * grande: keep[i] = True
        m = keep[lab]
        cerca = ndi.binary_dilation(m, iterations=6)
        a = np.where(cerca, a, 0).astype(np.uint8)
    # 2) rellena solo huecos pequenos (ojos, dientes); los espacios entre brazos y cintura se dejan abiertos
    orig = np.array(im.convert("RGB")).astype(int)
    huecos = ndi.binary_fill_holes(m) & ~m
    hl, hn = ndi.label(huecos)
    if hn:
        borde = np.concatenate([orig[0], orig[-1], orig[:, 0], orig[:, -1]])
        fondo = np.median(borde, axis=0)
        for i in range(1, hn + 1):
            zona = hl == i
            area = zona.sum()
            dist = np.linalg.norm(orig[zona].mean(axis=0) - fondo)
            if area < 450 or (area < 4000 and dist > 70):
                a[zona] = 255; m[zona] = True
    # 3) limpia el borde: el color del contorno se toma del interior (quita el halo del fondo en pelo y ropa)
    interior = ndi.binary_erosion(a > 235, iterations=2)
    if interior.any():
        dist, (iy, ix) = ndi.distance_transform_edt(~interior, return_indices=True)
        borde = (a < 250) & (a > 0) & (dist <= 8)
        rgb = arr[:, :, :3].copy()
        rgb[borde] = rgb[iy[borde], ix[borde]]
        arr[:, :, :3] = rgb
    arr[:, :, 3] = a
    o = Image.fromarray(arr, "RGBA")
    ys, xs = np.where(a > 40)
    corta = ys.max() >= a.shape[0] - 4
    o = o.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    if o.height > 1000: o = o.resize((round(o.width * 1000 / o.height), 1000), Image.LANCZOS)
    return o, (not corta)


def contorno(o):
    """Por franjas horizontales: donde empieza (izq) y termina (der) el nino, en milesimas del ancho."""
    a = np.array(o)[:, :, 3] > 40
    h, w = a.shape
    izq, der = [], []
    for k in range(BANDAS):
        fr = a[k * h // BANDAS:(k + 1) * h // BANDAS]
        cols = np.where(fr.any(axis=0))[0]
        if len(cols): izq.append(int(cols.min() * 1000 / w)); der.append(int((cols.max() + 1) * 1000 / w))
        else: izq.append(-1); der.append(-1)
    return izq, der


if __name__ == "__main__":
    r = requests.get(f"{SB}/rest/v1/catalogo_productos?select=id,foto&activo=eq.true&limit=2000",
                     headers={"apikey": KEY, "Authorization": f"Bearer {KEY}"}, timeout=30)
    r.raise_for_status(); prods = r.json()
    man = json.load(open(MAN)) if os.path.exists(MAN) else {}
    sesion = None; nuevos = 0; cambios = {}
    def falta(p):
        pid = p["id"]; f = os.path.join(OUT, pid + ".webp")
        if FORZAR: return pid in FORZAR
        return TODOS or not (os.path.exists(f) and man.get(pid, {}).get("v") == VERSION)
    pend = [p for p in prods if falta(p)]
    pend = pend[SHARD[0]::SHARD[1]][:MAX]
    for p in pend:
        pid = p["id"]; f = os.path.join(OUT, pid + ".webp")
        try:
            sesion = sesion or new_session(MODELO)
            url = p["foto"] + ("&" if "?" in p["foto"] else "?") + "width=1000"
            im = Image.open(io.BytesIO(requests.get(url, timeout=60).content)).convert("RGB")
            o, pies = procesar(im, sesion)
            o.save(f, "WEBP", quality=86, method=6)
            izq, der = contorno(o)
            man[pid] = cambios[pid] = {"w": o.width, "h": o.height, "pies": pies, "v": VERSION, "i": izq, "d": der}
            nuevos += 1
            print("ok", pid, o.size, flush=True)
        except Exception as e:
            print("FALLO", pid, e, file=sys.stderr, flush=True)
    json.dump(cambios if PARCIAL else man, open(PARCIAL or MAN, "w"), separators=(",", ":"), sort_keys=True)
    pendientes = sum(1 for p in prods if man.get(p["id"], {}).get("v") != VERSION)
    print("recortes nuevos:", nuevos, "total:", len(man), "quedan:", pendientes)
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"quedan={pendientes}\n")
