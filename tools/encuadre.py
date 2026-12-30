#!/usr/bin/env python3
"""Ubica a la persona o la prenda dentro de cada foto de Shopify para que el catálogo la acomode a la izquierda.

La foto NO se edita ni se copia: solo se guarda en data/encuadre.json dónde está el sujeto.
  { "archivo_de_la_foto": [proporción ancho/alto x1000, x0, x1, y0, y1, fondo liso arriba 1/0, alto del fondo añadido o -1 si va pegada arriba, alto añadido abajo, línea del borde a ocultar] }   (posiciones en milésimas)
Si una foto todavía no está aquí, la página la muestra igual, centrada por defecto.

Uso: python tools/encuadre.py            procesa solo las fotos nuevas
     python tools/encuadre.py --todo     vuelve a medir todas
     python tools/encuadre.py --pendientes   cuántas faltan
     python tools/encuadre.py --parte 0/4 --salida x.json   (para repartir el trabajo)
"""
import argparse, io, json, os, sys, urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCH = os.path.join(RAIZ, "data", "encuadre.json")
SB = "https://gnlnvbwqfjhxjqgkxjii.supabase.co/rest/v1/catalogo_productos"
KEY = "sb_publishable_yvN7clQj1QH9Jyl5oQtXmA_K_O0ZLpT"  # llave pública, la misma de la página


def clave(url):
    return url.split("?")[0].rsplit("/", 1)[-1]


def fotos():
    out = {}
    for d in range(0, 20000, 1000):
        r = urllib.request.Request(f"{SB}?select=foto&activo=eq.true&order=id", headers={"apikey": KEY, "Range": f"{d}-{d+999}"})
        filas = json.load(urllib.request.urlopen(r, timeout=60))
        for f in filas:
            if f["foto"]:
                out[clave(f["foto"])] = f["foto"]
        if len(filas) < 1000:
            break
    return out


def fondo_liso(im):
    """1 si el borde de arriba es de un solo tono (estudio): ese fondo se puede prolongar sin que se note."""
    import numpy as np
    a = np.asarray(im.convert("RGB").resize((60, 90)), dtype=float)[:2].mean(0)
    base = a[:4].mean(0)
    lejos = np.abs(a - base).max(1) > 20
    return int(lejos.mean() < 0.55 and np.abs(a[-6:] - base).max() < 26)


def medir(im, sesion):
    import numpy as np
    from rembg import remove
    from scipy import ndimage as nd
    m = np.array(remove(im, session=sesion, only_mask=True, post_process_mask=False)) > 110
    H, W = m.shape
    lab, n = nd.label(nd.binary_opening(m, iterations=1))
    if not n:
        return None
    tam = nd.sum(m, lab, range(1, n + 1))
    mayor = tam.max()
    if mayor < 0.01 * H * W:
        return None
    grandes = [i + 1 for i in range(n) if tam[i] >= 0.35 * mayor]
    if len(grandes) >= 3:   # hoja con varias poses: se encuadra solo la principal
        usar = [int(np.argmax(tam)) + 1]
    else:
        usar = [i + 1 for i in range(n) if tam[i] >= 0.06 * mayor]
    s = np.isin(lab, usar)
    cx, cy = s.sum(0), s.sum(1)
    xs, ys = np.where(cx > max(2, 0.012 * H))[0], np.where(cy > max(2, 0.012 * W))[0]
    if not len(xs) or not len(ys):
        return None
    f = lambda v, t: int(round(1000 * v / t))
    return [f(W, H), f(xs[0], W), f(xs[-1] + 1, W), f(ys[0], H), f(ys[-1] + 1, H)]


ALTO, CABEZA = 162, 30   # medidas de la tarjeta en index/nuevo.html (función acomodo): deben coincidir


def acomodo(e):
    """Ancho de la foto en la tarjeta y a qué altura empieza (en centésimas del ancho de la tarjeta)."""
    a, x0, x1, y0, y1 = e[0] / 1000, e[1] / 1000, e[2] / 1000, e[3] / 1000, e[4] / 1000
    sw, sh = max(.12, x1 - x0), max(.2, y1 - y0)
    r, corte = sw * a / sh, y1 >= .985
    alto = min((59 if r > .62 else 54 if r > .5 else 50) / r, 163 - CABEZA) if corte else min(48 / r, 154 - CABEZA)
    H = alto / sh
    return H * a, CABEZA - y0 * H


def borde_abajo(im):
    """Milésimas del alto que ocupa una línea negra o blanca pegada al borde de abajo (error de exportación de la foto)."""
    import numpy as np
    a = np.asarray(im.convert("L"), dtype=float); h = len(a); m = a.mean(1); d = a.std(1)
    for n in range(1, max(3, int(h * .02))):
        liso = d[h - n:].max() < 14 and (m[h - n:].max() < 40 or m[h - n:].min() > 248)
        if liso and np.abs(a[h - n] - a[h - n - 3]).mean() > 35:
            return int(np.ceil(1000 * (n + 4) / h))
    return 0


def cargar_lama():
    import onnxruntime as ort
    global _lama
    if "_lama" not in globals():
        m = os.path.expanduser("~/.lama/lama.onnx")
        if not os.path.exists(m):
            os.makedirs(os.path.dirname(m), exist_ok=True)
            urllib.request.urlretrieve("https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx", m)
        op = ort.SessionOptions(); op.intra_op_num_threads = int(os.environ.get("HILOS", 0))
        _lama = ort.InferenceSession(m, op, providers=["CPUExecutionProvider"])
    return _lama

def prolongar(im, falta, abajo=False):
    """Continúa la foto hacia arriba (fondo) o hacia abajo (piso, o una bruma del mismo tono si la foto viene cortada).
    Devuelve solo el pedazo nuevo: la foto original no se toca. falta = alto que falta / ancho de la foto."""
    import numpy as np
    from PIL import Image
    modelo, w = cargar_lama(), 512
    hecho = im.convert("RGB").resize((w, round(im.height * w / im.width)), Image.LANCZOS)
    total, hizo = min(int(falta * w) + 12, 480), 0
    while hizo < total:   # por pasos cortos, para que salga natural
        ext = min(130 if abajo else 150, total - hizo)
        cv, mk = Image.new("RGB", (w, 512)), np.zeros((1, 1, 512, 512), "f4")
        if abajo:
            cv.paste(hecho.crop((0, hecho.height - (512 - ext), w, hecho.height)), (0, 0)); mk[:, :, 510 - ext:] = 1
        else:
            cv.paste(hecho.crop((0, 0, w, 512 - ext)), (0, ext)); mk[:, :, :ext + 2] = 1
        r = modelo.run(None, {"image": np.asarray(cv, "f4").transpose(2, 0, 1)[None] / 255, "mask": mk})[0][0].transpose(1, 2, 0)
        r = Image.fromarray((r * (255 if r.max() <= 2 else 1)).clip(0, 255).astype("uint8"))
        n = Image.new("RGB", (w, hecho.height + ext))
        if abajo:
            n.paste(hecho, (0, 0)); n.paste(r.crop((0, 512 - ext, w, 512)), (0, hecho.height))
        else:
            n.paste(hecho, (0, ext)); n.paste(r.crop((0, 0, w, ext)), (0, 0))
        hecho = n; hizo += ext
    h = hecho.height   # 4 px de traslape con la foto
    return hecho.crop((0, h - total - 4, w, h)) if abajo else hecho.crop((0, 0, w, total + 4))


def guardar(k, t, carpeta):
    d = os.path.join(RAIZ, "img", carpeta); os.makedirs(d, exist_ok=True)
    t.save(os.path.join(d, k + ".webp"), quality=80, method=6)
    return round(1000 * t.height / t.width)


def falta_abajo(e):
    W, y = acomodo(e)
    if len(e) > 6 and e[6] == -1:
        return 0
    f = ALTO - (y + W / (e[0] / 1000))
    return f / W if f > .5 and (e[4] >= 985 or not e[5]) else 0


def abajo(k, im, e):
    """Si la foto no llega hasta abajo, crea img/abajo/<foto>.webp y devuelve su alto (milésimas del ancho)."""
    f = falta_abajo(e)
    b = borde_abajo(im)
    if b:   # se ignora la línea para que no se prolongue
        im = im.crop((0, 0, im.width, round(im.height * (1 - b / 1000))))
    return guardar(k, prolongar(im, f, True), "abajo") if f else 0


def arriba(k, im, e):
    """Si a la foto le falta fondo arriba y el fondo no es liso, crea img/arriba/<foto>.webp y devuelve su alto (milésimas del ancho)."""
    W, y = acomodo(e)
    if e[5] or y < 1:
        return 0
    return guardar(k, prolongar(im, y / W), "arriba")


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--todo", action="store_true"); a.add_argument("--parte", default="0/1")
    a.add_argument("--salida"); a.add_argument("--modelo", default="isnet-general-use"); a.add_argument("--max", type=int, default=0)
    a.add_argument("--pendientes", action="store_true", help="solo dice cuántas fotos faltan (no necesita instalar nada)")
    o = a.parse_args()
    ya = json.load(open(ARCH)) if os.path.exists(ARCH) else {}
    fijo = json.load(open(os.path.join(RAIZ, "tools", "encuadre-fijo.json")))
    F = fotos()
    falta = sorted(k for k in F if o.todo or k not in ya)
    if o.pendientes:
        return print(len(falta))
    i, n = map(int, o.parte.split("/"))
    falta = falta[i::n][: o.max or None]
    nuevos = {}
    if falta:
        from PIL import Image
        from rembg import new_session
        ses = new_session(o.modelo)
        for k in falta:
            try:
                u = F[k]; u += ("&" if "?" in u else "?") + "width=480"
                im = Image.open(io.BytesIO(urllib.request.urlopen(u, timeout=60).read())).convert("RGBA")
                bg = Image.new("RGBA", im.size, "white"); bg.alpha_composite(im); im = bg.convert("RGB")
                r = fijo.get(k) or medir(im, ses) or [round(1000 * im.width / im.height), 200, 800, 50, 950]
                r = r + [fondo_liso(im)]
                r = r + [-1 if k in fijo["_arriba"] else arriba(k, im, r)]
                nuevos[k] = r + [abajo(k, im, r)] + ([borde_abajo(im)] if borde_abajo(im) else [])
            except Exception as e:
                print("no se pudo:", k, str(e)[:80], file=sys.stderr)
    if o.salida:
        json.dump(nuevos, open(o.salida, "w"))
    else:
        ya = {k: v for k, v in {**ya, **nuevos}.items() if k in F}
        json.dump(ya, open(ARCH, "w"), separators=(",", ":"), sort_keys=True)
    print("fotos medidas:", len(nuevos), "de", len(F))


if __name__ == "__main__":
    main()
