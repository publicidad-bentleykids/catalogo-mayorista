#!/usr/bin/env python3
"""Arma la imagen terminada de cada color: img/panel/<foto>.webp, TODAS del mismo tamaño (640 x 1486).

El celular solo muestra una imagen ya lista: no hay difuminados ni pedazos que cada navegador dibuje distinto.
Pasos por foto: 1) si no se ve la cara del niño, busca en Shopify otra foto del mismo color donde sí se vea;
2) ubica al niño; 3) lo acomoda (misma línea de cabeza para todas); 4) continúa el fondo donde haga falta.
La lista de imágenes listas queda en data/panel.json. Las correcciones a mano van en tools/panel-fijo.json.

Uso: python tools/panel.py --pendientes   cuántas faltan (no necesita instalar nada)
     python tools/panel.py                arma las que faltan
     python tools/panel.py --todo [--parte 0/4 --salida x.json]
"""
import argparse, hashlib, io, json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import encuadre as enc

RAIZ = enc.RAIZ
LISTA, FIJO, MED = (os.path.join(RAIZ, *p) for p in (("data", "panel.json"), ("tools", "panel-fijo.json"), ("data", "encuadre.json")))
PW, PH, U = 640, 1486, 640 / 62      # 62 x 144 centésimas del ancho de la tarjeta
EJE, CABEZA, ALTO = 26.5, 19, 144
VER = "c"                            # cambiarla obliga a rearmar todo


def bajar(url, ancho=1000):
    from PIL import Image
    if url.startswith("img/"):           # foto preparada a mano (img/fuente)
        return Image.open(os.path.join(RAIZ, url)).convert("RGB")
    f = os.path.join(os.environ.get("FOTOS", "/tmp/fotos-panel"), hashlib.md5(f"{url}|{ancho}".encode()).hexdigest())
    if not os.path.exists(f):
        os.makedirs(os.path.dirname(f), exist_ok=True)
        b = urllib.request.urlopen(url + ("&" if "?" in url else "?") + f"width={ancho}", timeout=60).read()
        open(f, "wb").write(b)
    im = Image.open(f).convert("RGBA")
    bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im)
    return bg.convert("RGB")


# ---------- ¿se ve la cara? ----------
def caras(im):
    """[(x0, x1, y0, y1)] en proporción de la foto."""
    import cv2, numpy as np
    global _det
    if "_det" not in globals():
        m = os.path.expanduser("~/.lama/yunet.onnx")
        if not os.path.exists(m):
            os.makedirs(os.path.dirname(m), exist_ok=True)
            urllib.request.urlretrieve("https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx", m)
        _det = cv2.FaceDetectorYN.create(m, "", (320, 320), .6)
    a = np.asarray(im.resize((480, round(im.height * 480 / im.width))))[:, :, ::-1].copy()
    h, w = a.shape[:2]; _det.setInputSize((w, h)); f = _det.detect(a)[1]
    return [] if f is None else [(x[0] / w, (x[0] + x[2]) / w, x[1] / h, (x[1] + x[3]) / h) for x in f]


def tonos(im, ses):
    """Histograma de color de la persona o prenda (sin el fondo)."""
    import cv2, numpy as np
    from rembg import remove
    im = im.resize((240, round(im.height * 240 / im.width)))
    m = (np.array(remove(im, session=ses, only_mask=True)) > 128).astype("uint8")
    lab = cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2LAB)
    h = cv2.calcHist([lab], [0, 1, 2], m, [8, 16, 16], [0, 256] * 3)
    return cv2.GaussianBlur(h.reshape(8, -1), (3, 1), 0) / max(1, h.sum())


PRENDAS = ("abrigo", "blazer", "blusa", "buzo", "camibus", "camis", "chaleco", "chaqueta", "conjunto", "falda", "pantal", "vestido", "jean", "hoodie", "short", "pijama", "gorr")


def tienda():
    out = []
    for pg in range(1, 9):
        j = json.load(urllib.request.urlopen(f"https://kidsbentley.com/products.json?limit=250&page={pg}", timeout=60))["products"]
        out += j
        if len(j) < 250:
            break
    return out


def producto(url, prods):
    k = enc.clave(url)
    return next((p for p in prods if any(enc.clave(i["src"]) == k for i in p["images"])), None)


def es_objeto(p):
    """Peluches, bolsos, bicicletas...: lo que se vende es el objeto, no lo que lleva puesto el niño."""
    if not p:
        return False
    t = (p.get("product_type", "") + " " + p["title"]).lower()
    return not any(x in t for x in PRENDAS)


def version(url):
    """Shopify cambia ?v= cuando reemplazan una foto conservando el nombre."""
    return url.split("?v=")[1].split("&")[0] if "?v=" in url else ""


def un_nino(im, c):
    """Foto con varios niños: se queda con el de la cara más grande, cortando en la mitad entre las caras."""
    c = sorted(c, key=lambda x: x[0]); g = max(range(len(c)), key=lambda i: c[i][3] - c[i][2]); m = [(x[0] + x[1]) / 2 for x in c]
    x0 = (m[g - 1] + m[g]) / 2 if g else 0
    x1 = (m[g] + m[g + 1]) / 2 if g < len(c) - 1 else 1
    return im.crop((int(x0 * im.width), 0, int(x1 * im.width), im.height))


def mejor_foto(url, prods, ses):
    """Si en la foto del color no se ve la cara, devuelve otra del mismo producto y color donde sí se vea UN niño."""
    import numpy as np
    k, p = enc.clave(url), producto(url, prods)
    if not p:
        return None
    pos = next(n for n, i in enumerate(p["images"]) if enc.clave(i["src"]) == k)
    base, mejor = tonos(bajar(url, 480), ses), (0.0, None)
    for n, i in enumerate(p["images"]):
        if n == pos or i["variant_ids"] or abs(n - pos) > 4:
            continue            # las fotos asociadas a otro color no sirven
        im = bajar(i["src"], 480)
        if len(caras(im)) != 1:
            continue
        s = float(np.minimum(base, tonos(im, ses)).sum()) - .02 * abs(n - pos)
        if s > mejor[0]:
            mejor = (s, i["src"])
    print("   parecido", round(mejor[0], 2), enc.clave(mejor[1] or "ninguna"), file=sys.stderr)
    return mejor[1] if mejor[0] >= .60 else None      # si hay duda del color, se queda la foto propia del color


# ---------- armado ----------
def difuminar(a, s):
    import cv2
    return a if s < .6 else cv2.GaussianBlur(a, (0, 0), s, borderType=cv2.BORDER_REPLICATE)


def continuar(borde, n, w, cabeza=False):
    """n filas nuevas a partir de las filas del borde: mismo color al inicio y cada vez más suave."""
    import numpy as np
    fila = borde.mean(0, keepdims=True)
    if cabeza:   # la cabeza toca el borde: se usa el fondo de los lados
        t = np.linspace(0, 1, w)[None, :, None]; q = max(4, w // 14)
        fila = fila[:, :q].mean(1, keepdims=True) * (1 - t) + fila[:, -q:].mean(1, keepdims=True) * t
    niveles = [difuminar(np.repeat(fila, 5, 0), s)[2] for s in (w * .008, w * .03, w * .09, w * .22)]
    x = np.clip(np.arange(n) / (w * .5), 0, 1) * 3
    i = np.minimum(x.astype(int), 2); f = (x - i)[:, None, None]
    N = np.stack(niveles)
    return N[i] * (1 - f) + N[i + 1] * f


def igualar(t, tono, y, w):
    """Conserva el detalle que dibuja la IA, pero con los tonos reales de la foto (la IA tiende a irse a gris)."""
    import numpy as np
    q = np.clip(y / .12, 0, 1)[:, None, None]
    return t + (difuminar(np.ascontiguousarray(tono, dtype="float32"), w * .1) - difuminar(np.ascontiguousarray(t, dtype="float32"), w * .1)) * q


def suave(x):
    return x * x * (3 - 2 * x)


def armar(im, e, k, tope=False, sin_ia=False, centro=False, baja=0):
    """im: foto; e: medida [as, x0, x1, y0, y1, liso]. Devuelve la imagen terminada de 640 x 1486."""
    import numpy as np
    from PIL import Image
    a, x0, x1, y0, y1 = e[0] / 1000, e[1] / 1000, e[2] / 1000, e[3] / 1000, e[4] / 1000
    sw, sh = max(.12, x1 - x0), max(.2, y1 - y0)
    r, corte, cab = sw * a / sh, y1 >= .985, 0 if tope else CABEZA
    if corte and not tope:     # la foto real llega hasta abajo; si el niño sale muy de cerca, la cabeza baja un poco
        cab = min(33, max(CABEZA, ALTO - 58 / r))
    alto = ALTO + .5 - cab if corte else min(49 / r, 139 - cab)
    if centro:                 # prenda sola o de cuerpo corto: más grande y a media altura
        alto = min(56 / r, 118); cab = (ALTO - alto) * .45 + baja
    elif tope and not corte:
        alto = min(56 / r, 139)
    if not corte and not tope and not centro and alto < 88:   # sentado o de cuerpo corto: baja un poco para no dejar vacío
        cab += (88 - alto) * .45
    H = alto / sh; W = H * a
    Y = 0 if tope else cab - y0 * H
    X = EJE - (x0 + x1) / 2 * W
    if not e[5]:
        X = min(0, X)
    w, h = max(8, round(W * U)), max(8, round(H * U)); X, Y = round(X * U), round(Y * U)
    b = enc.borde_abajo(im)
    f = np.asarray(im.resize((w, h), Image.LANCZOS), dtype="float32")
    if b:
        h = int(h * (1 - b / 1000)); f = f[:h]
    f = f.copy(); partes = [f]
    # --- hacia arriba
    if Y > 0:
        n, toca = Y, e[3] < 30
        fila = f[3:12].mean(0)                       # fondo real justo en la unión
        ok = np.ones(w, bool)
        if toca:                                     # donde está el cabello se usa el fondo de los lados
            q = max(4, w // 14); t = np.linspace(0, 1, w)[:, None]
            lados = np.median(fila[:q], 0) * (1 - t) + np.median(fila[-q:], 0) * t
            a0, a1 = max(0, int(e[1] / 1000 * w) - 6), int(e[2] / 1000 * w) + 6
            raro = np.abs(fila - lados).max(1) > 34; raro[:a0] = False; raro[a1:] = False
            raro = np.convolve(raro, np.ones(max(9, w // 24)), "same") > 0
            ok = ~raro if (~raro).sum() > w * .12 else np.r_[np.ones(q, bool), np.zeros(w - 2 * q, bool), np.ones(q, bool)]
        def rellenar(v):
            x = np.arange(w); return np.stack([np.interp(x, x[ok], v[ok, c]) for c in range(3)], 1)
        base = rellenar(fila); arriba = continuar(np.repeat(base[None], 7, 0), n, w)[::-1]
        if not e[5] and not sin_ia:
            t = np.asarray(enc.prolongar(im, n / w).resize((w, max(1, round(w * (n / w + 16 / 512)))), Image.LANCZOS), dtype="float32")[:n]
            if len(t) == n:
                y = np.arange(n)[::-1] / w
                d = rellenar(fila - t[-9:].mean(0))   # diferencia de tono en la unión: se corrige y se va suavizando
                t = t + continuar(np.repeat(d[None], 7, 0), n, w)[::-1]
                t = igualar(t, arriba, y, w)
                m = suave(np.clip((y - .2) / .7, 0, 1))[:, None, None] * .8   # cerca de la foto manda la IA; lejos, el tono del fondo
                arriba = t * (1 - m) + arriba * m
        L = min(h, max(12, int(w * .05)))             # la foto entra suave, solo sobre el fondo
        g = np.repeat(arriba[-1][None], L, 0); p = suave(np.arange(L) / L)[:, None, None]
        q = np.exp(-(np.abs(f[:L] - g).max(2, keepdims=True) / 26) ** 2) * (1 - p)
        f[:L] = f[:L] * (1 - q) + g * q
        partes.insert(0, arriba)
    # --- hacia abajo
    falta = PH - (Y + h)
    if falta > 0:
        abajo = continuar(f[-9:-2], falta, w)
        if corte:              # bruma pareja del tono de la foto
            tono = difuminar(np.repeat(f[-max(6, h // 40):].mean(0, keepdims=True), 5, 0), w * .28)[2][None]
            q = suave(np.clip(np.arange(falta) / (w * .22), 0, 1))[:, None, None]
            abajo = abajo * (1 - q) + tono * q
        if (corte or not e[5]) and not sin_ia:
            n = min(falta, int(w * .32))
            t = enc.prolongar(im.crop((0, 0, im.width, round(im.height * (1 - b / 1000)))), n / w, True)
            t = np.asarray(t.resize((w, round(t.height * w / t.width)), Image.LANCZOS), dtype="float32")[round(4 * w / 512):][:n]
            n = len(t); y = np.arange(n) / w
            t = igualar(t, abajo[:n], y, w)
            m = suave(np.clip((y - .03) / .28, 0, 1))[:, None, None]
            abajo[:n] = t * (1 - m) + abajo[:n] * m
        partes.append(abajo)
    col = np.concatenate(partes)
    y0c = max(0, Y); col = col[max(0, -Y) if Y < 0 else 0:][:PH]
    if len(col) < PH:
        col = np.concatenate([col, np.repeat(col[-1:], PH - len(col), 0)])
    # --- hacia los lados
    if X > 0:
        col = np.concatenate([continuar(col[:, :3].transpose(1, 0, 2), X, PH).transpose(1, 0, 2)[:, ::-1], col], 1); X = 0
    col = col[:, -X:][:, :PW]
    if col.shape[1] < PW:
        q = PW - col.shape[1]
        col = np.concatenate([col, continuar(col[:, -3:].transpose(1, 0, 2), q, PH).transpose(1, 0, 2)], 1)
    g = np.random.default_rng(7).normal(0, .9, col.shape[:2])[:, :, None]      # grano mínimo: evita franjas en los degradados
    return Image.fromarray((col + g).clip(0, 255).astype("uint8"))


def main():
    a = argparse.ArgumentParser()
    for x in ("--todo", "--pendientes"):
        a.add_argument(x, action="store_true")
    a.add_argument("--parte", default="0/1"); a.add_argument("--salida"); a.add_argument("--max", type=int, default=0); a.add_argument("--solo", default="")
    o = a.parse_args()
    ya = json.load(open(LISTA)) if os.path.exists(LISTA) else {}
    med = json.load(open(MED)) if os.path.exists(MED) else {}
    fijo = json.load(open(FIJO)) if os.path.exists(FIJO) else {}
    mfijo = json.load(open(os.path.join(RAIZ, "tools", "encuadre-fijo.json")))
    prods = tienda()
    ver = {enc.clave(i["src"]): version(i["src"]) for p in prods for i in p["images"]}
    F = {k: u.split("?")[0] + (f"?v={ver[k]}" if ver.get(k) else "") for k, u in enc.fotos().items()}
    falta = sorted(k for k in F if o.todo or k not in ya or ya[k][0] != VER or (len(ya[k]) > 3 and version(F[k]) and ya[k][3] != version(F[k])))
    if o.solo:
        falta = [k for k in json.load(open(o.solo)) if k in F] if o.solo.endswith(".json") else [k for k in sorted(F) if any(s in k for s in o.solo.split(","))]
    if o.pendientes:
        return print(len(falta))
    i, n = map(int, o.parte.split("/")); falta = falta[i::n][: o.max or None]
    nuevos, nmed, ses = {}, {}, None
    d = os.path.join(RAIZ, "img", "panel"); os.makedirs(d, exist_ok=True)
    for k in falta:
        try:
            fx = fijo.get(k, {})
            if fx.get("v", version(F[k])) != version(F[k]):
                fx = {}                      # reemplazaron la foto en Shopify: la corrección a mano era de la anterior
            nueva = k in ya and len(ya[k]) > 3 and ya[k][3] != version(F[k])     # misma foto por nombre, pero distinta: se mide otra vez
            objeto = es_objeto(producto(F[k], prods)); url = fx.get("foto", F[k]); im = bajar(url)
            c = caras(im); recorte = False
            if not fx and not objeto and len(c) != 1:
                if ses is None:
                    from rembg import new_session
                    ses = new_session("isnet-general-use")
                otra = mejor_foto(url, prods, ses)
                if otra:
                    url = otra; im = bajar(url); c = caras(im)
                elif len(c) > 1:
                    im = un_nino(im, c); c = caras(im); recorte = True
            if "caja" in fx:
                q = fx["caja"]; im = im.crop((int(q[0] * im.width), int(q[1] * im.height), int(q[2] * im.width), int(q[3] * im.height))); c = caras(im)
            igual = url == F[k] and "caja" not in fx and not recorte
            e = fx.get("medida") or (mfijo.get(k) if igual and not nueva else None) or (med[k][:5] if igual and k in med and not nueva else None)
            if not e:
                if ses is None:
                    from rembg import new_session
                    ses = new_session("isnet-general-use")
                e = enc.medir(im.resize((480, round(im.height * 480 / im.width))), ses) or [round(1000 * im.width / im.height), 200, 800, 50, 950]
            if igual:
                nmed[k] = list(e[:5])
            if objeto and c:                 # un niño sostiene el objeto: se muestra la foto completa para que el objeto nunca quede por fuera
                e = [round(1000 * im.width / im.height), 0, 1000, 0, 1000]
            e = list(e[:5]) + [enc.fondo_liso(im)]
            persona = c or fx.get("persona") or e[3] > 25
            p = armar(im, e, k, tope=fx.get("tope") or not c and ( (e[3] <= 6 and e[4] < 985)), centro=bool(fx.get("centro")) or objeto or (not c and e[3] > 6 and e[4] < 985), baja=fx.get("baja", 0))
            p.save(os.path.join(d, k + ".webp"), quality=80, method=6)
            nuevos[k] = [VER, hashlib.md5(p.tobytes()).hexdigest()[:6], len(c), version(F[k])]
            print("ok", k, e, "caras", len(c), "" if igual else "otra foto", flush=True)
        except Exception as x:
            print("no se pudo:", k, repr(x)[:160], file=sys.stderr)
            nuevos[k] = ["x", "", 0, version(F[k])]      # queda anotada (se muestra la de Shopify) y se reintenta en la próxima corrida
    if o.salida:
        json.dump([nuevos, nmed], open(o.salida, "w"))
    else:
        guardar(nuevos, nmed, F)
    print("imágenes armadas:", sum(1 for v in nuevos.values() if v[1]), "de", len(F))


def guardar(nuevos, nmed, F):
    ya = json.load(open(LISTA)) if os.path.exists(LISTA) else {}
    med = json.load(open(MED)) if os.path.exists(MED) else {}
    ya = {k: v for k, v in {**ya, **nuevos}.items() if k in F}; med = {k: v[:5] for k, v in {**med, **nmed}.items() if k in F}
    json.dump(ya, open(LISTA, "w"), separators=(",", ":"), sort_keys=True); json.dump(med, open(MED, "w"), separators=(",", ":"), sort_keys=True)


if __name__ == "__main__":
    main()
