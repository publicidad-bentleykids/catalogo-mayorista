"""Recorta (quita el fondo) las fotos de Shopify de los productos del catalogo.
Lee catalogo_productos (publico) y, por cada producto activo sin recorte vigente, guarda img/nuevos/<id>.webp
y actualiza data/recortes.json (tamano, si salen los pies y el contorno para ubicar al nino sin tapar el texto).
Uso:  python tools/recortar.py [--max N] [--todos] [id ...]
Necesita: pip install rembg onnxruntime pillow numpy requests scipy"""
import json, os, sys, io, requests
from PIL import Image, ImageDraw
import numpy as np
from scipy import ndimage as ndi
from rembg import remove, new_session

VERSION = 6          # subir este numero fuerza a recortar de nuevo todo con el proceso mejorado
MODELO = "birefnet-general-lite"
SB = "https://gnlnvbwqfjhxjqgkxjii.supabase.co"
KEY = "sb_publishable_yvN7clQj1QH9Jyl5oQtXmA_K_O0ZLpT"  # publica por diseno
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(RAIZ, "img", "nuevos"); os.makedirs(OUT, exist_ok=True)
MAN = os.path.join(RAIZ, "data", "recortes.json")
BANDAS = 24
REM_MAX = 0.004   # si el modelo de personas quitaria mas de esto, puede estar cortando un bolso u objeto: se deja el recorte original
AJ = os.path.join(RAIZ, "tools", "ajustes.json")   # arreglos manuales por imagen: {"id": {"borrar":[{"poly":[[x%,y%],..],"modo":"todo|claro|oscuro|color","rgb":[r,g,b],"tol":70}], "foto":"url"}}
AJUSTES = json.load(open(AJ)) if os.path.exists(AJ) else {}

args = sys.argv[1:]
MAX = int(args[args.index("--max") + 1]) if "--max" in args else 10**9
if "--max" in args: del args[args.index("--max"):args.index("--max") + 2]
TODOS = "--todos" in args
PARCIAL = args[args.index("--parcial") + 1] if "--parcial" in args else None
if "--parcial" in args: del args[args.index("--parcial"):args.index("--parcial") + 2]
SHARD = tuple(int(x) for x in args[args.index("--shard") + 1].split("/")) if "--shard" in args else (0, 1)
if "--shard" in args: del args[args.index("--shard"):args.index("--shard") + 2]
FORZAR = set(a for a in args if not a.startswith("--"))


_HS = None


def procesar(im, sesion, persona=None):
    """persona=None: automatico. Se cruza el recorte con un modelo que solo reconoce personas (quita lamparas, muebles,
    manchas del fondo) SOLO si casi nada del recorte queda fuera de la persona; si hay bolsos, raquetas o muebles de por
    medio se deja el recorte original y se anota en 'extra' para revisarlo."""
    o = remove(im, session=sesion)
    global _HS
    if _HS is None: _HS = new_session('u2net_human_seg')
    hs = _HS
    hm = np.array(remove(im, session=hs, only_mask=True)) > 100
    a_ = np.array(o)[:, :, 3] > 40
    fuera = a_ & ~ndi.binary_dilation(hm, iterations=40)
    extra = float(fuera.sum()) / max(1, int(a_.sum()))
    # fraccion del recorte que el modelo de personas QUITARIA (bolsos, sillas, lamparas, y tambien cabello fino)
    rem = float((a_ & ~ndi.binary_dilation(hm, iterations=7)).sum()) / max(1, int(a_.sum()))
    usar = persona if persona is not None else (rem < REM_MAX and hm.sum() > 0.02 * hm.size)
    if usar:
        hmask = ndi.gaussian_filter(ndi.binary_dilation(hm, iterations=7).astype(float), 2)
        arr0 = np.array(o); arr0[:, :, 3] = (arr0[:, :, 3].astype(float) * np.clip(hmask * 1.6, 0, 1)).astype(np.uint8)
        o = Image.fromarray(arr0, 'RGBA')
    procesar.info = {"extra": round(extra, 4), "rem": round(rem, 4), "persona": bool(usar), **({"hoja": True} if getattr(procesar, "hoja", False) else {})}
    arr = np.array(o); a = arr[:, :, 3]
    m = a > 40
    # foto tipo collage (3 o mas cuerpos separados de tamano parecido): no sirve para el catalogo, la pagina la oculta
    _l, _n = ndi.label(m)
    if _n >= 3:
        _ar = np.array(ndi.sum(m, _l, range(1, _n + 1)))
        procesar.hoja = int((_ar >= 0.08 * _ar.max()).sum()) >= 3
    else: procesar.hoja = False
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
        # paleta de la pared: colores de lo que quedo FUERA del nino (transparente y no encerrado)
        fuera_ = ~ndi.binary_fill_holes(m)
        pts = orig[fuera_]
        if len(pts) > 6000: pts = pts[np.random.default_rng(1).choice(len(pts), 6000, replace=False)]
        cent = pts[np.random.default_rng(2).choice(len(pts), 5, replace=False)].astype(float) if len(pts) >= 5 else pts.astype(float)
        for _ in range(8):   # k-means sencillo
            asig = np.argmin(((pts[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
            for k in range(len(cent)):
                if (asig == k).any(): cent[k] = pts[asig == k].mean(axis=0)
        for i in range(1, hn + 1):
            zona = hl == i
            area = int(zona.sum())
            col = orig[zona].mean(axis=0)
            dpared = float(np.min(np.linalg.norm(cent - col, axis=1)))
            sd = float(orig[zona].std(axis=0).mean())
            # se rellena (es parte del nino: ojo, dientes, estampado) solo si es muy pequeno o NO se parece a la pared;
            # los espacios entre brazos, cintura y bolsos (pared) se dejan transparentes
            if area < 120 or (area < 4000 and dpared > 38 and sd > 6):
                a[zona] = 255; m[zona] = True
    # 2b) zonas semitransparentes DENTRO del cuerpo u objeto (oso del buzo, orejeras, vasos): se vuelven opacas.
    #     Los espacios de pared (brazos, bolsos) siguen transparentes porque el modelo los deja en ~0.
    sil = ndi.binary_fill_holes(a > 90)
    dentro = ndi.binary_erosion(sil, iterations=3)
    a[dentro & (a > 90) & (a < 255)] = 255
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


def aplicar_ajustes(o, aj):
    """Borra zonas puntuales (lamparas, restos de fondo, tintes) definidas a mano en porcentajes de la imagen ya recortada."""
    if not aj or not aj.get("borrar"): return o
    arr = np.array(o.convert("RGBA")); h, w = arr.shape[:2]
    lum = arr[:, :, :3].astype(float) @ np.array([0.299, 0.587, 0.114])
    for z in aj["borrar"]:
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).polygon([(x * w / 100, y * h / 100) for x, y in z["poly"]], fill=255)
        zona = np.array(m) > 0
        modo = z.get("modo", "todo")
        if modo == "claro": zona &= lum > z.get("umbral", 110)
        elif modo == "oscuro": zona &= lum < z.get("umbral", 90)
        elif modo == "color":
            d = np.linalg.norm(arr[:, :, :3].astype(float) - np.array(z["rgb"], float), axis=2)
            zona &= d < z.get("tol", 70)
        arr[zona, 3] = 0
    a = arr[:, :, 3]
    lab, n = ndi.label(a > 40)                     # vuelve a quitar manchitas sueltas que hayan quedado
    if n > 1:
        areas = ndi.sum(a > 40, lab, range(1, n + 1)); keep = np.zeros(n + 1, bool)
        for i, ar in enumerate(areas, 1): keep[i] = ar >= 0.02 * areas.max()
        arr[~keep[lab], 3] = 0
    ys, xs = np.where(arr[:, :, 3] > 40)
    return Image.fromarray(arr, "RGBA").crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))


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
    if "--solo-ajustes" in sys.argv:   # reaplica los ajustes a recortes ya hechos (sin volver a quitar el fondo)
        man = json.load(open(MAN))
        for pid in [a for a in sys.argv[1:] if not a.startswith("--")] or list(AJUSTES):
            f = os.path.join(OUT, pid + ".webp")
            if not os.path.exists(f) or not AJUSTES.get(pid, {}).get("borrar"): continue
            o = aplicar_ajustes(Image.open(f).convert("RGBA"), AJUSTES[pid]); o.save(f, "WEBP", quality=86, method=6)
            izq, der = contorno(o); man[pid].update({"w": o.width, "h": o.height, "i": izq, "d": der}); print("ajustado", pid, o.size)
        json.dump(man, open(MAN, "w"), separators=(",", ":"), sort_keys=True); sys.exit(0)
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
            foto = AJUSTES.get(pid, {}).get("foto") or p["foto"]
            url = foto + ("&" if "?" in foto else "?") + "width=1000"
            im = Image.open(io.BytesIO(requests.get(url, timeout=60).content)).convert("RGB")
            caja = AJUSTES.get(pid, {}).get("caja")   # fotos tipo hoja de varias poses: se usa una sola (fracciones x0,y0,x1,y1)
            if caja:
                W_, H_ = im.size; im = im.crop((int(caja[0] * W_), int(caja[1] * H_), int(caja[2] * W_), int(caja[3] * H_)))
            o, pies = procesar(im, sesion, AJUSTES.get(pid, {}).get('persona'))
            if "--medir" in sys.argv: print("MEDIDA", pid, procesar.info); continue
            o = aplicar_ajustes(o, AJUSTES.get(pid))
            o.save(f, "WEBP", quality=86, method=6)
            izq, der = contorno(o)
            procesar.info.pop("hoja", None) if AJUSTES.get(pid, {}).get("no_hoja") else None
            man[pid] = cambios[pid] = {"w": o.width, "h": o.height, "pies": pies, "v": VERSION, "i": izq, "d": der, **procesar.info}
            nuevos += 1
            print("ok", pid, o.size, flush=True)
        except Exception as e:
            print("FALLO", pid, e, file=sys.stderr, flush=True)
    json.dump(cambios if PARCIAL else man, open(PARCIAL or MAN, "w"), separators=(",", ":"), sort_keys=True)
    pendientes = sum(1 for p in prods if man.get(p["id"], {}).get("v") != VERSION)
    print("recortes nuevos:", nuevos, "total:", len(man), "quedan:", pendientes)
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(f"quedan={pendientes}\n")
