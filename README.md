# Catálogo mayorista Bentley Kids

Página web del catálogo mayorista: https://publicidad-bentleykids.github.io/catalogo-mayorista/

## Qué hace

- Muestra las páginas del catálogo de Canva (niños y niñas) tal como están diseñadas.
- Debajo de cada página: tallas disponibles, precio mayorista (IVA incluido) y cantidades por talla.
- El cliente arma su pedido y lo envía por WhatsApp, lo copia o lo descarga en PDF.

## Archivos

| Archivo | Qué es |
|---|---|
| `index.html` | La página completa (diseño, carrito y pedido). |
| `data/catalogo.json` | Productos, tallas disponibles y precios. Es lo único que cambia en cada actualización. |
| `img/` | Portadas y páginas exportadas de Canva. |
| `.github/workflows/pages.yml` | Publica la página automáticamente en cada cambio a `main`. |

## Reglas

- Aquí no van costos, márgenes, ventas, IDs internos ni llaves de API.
- Las llaves (Effi) se guardan como secretos del repositorio, nunca en archivos.
- Estado actual: piloto con 27 productos e inventario del 2026-12-15. La actualización automática desde Effi queda pendiente.

## Productos nuevos (automático)
Cada hora `catalogo-nuevos` (Supabase) registra los productos de Shopify de los últimos 21 días.
Cada día `.github/workflows/recortes.yml` ejecuta `tools/recortar.py`: quita el fondo de la foto de Shopify, guarda `img/nuevos/<id>.webp`, actualiza `data/recortes.json` y republica la página. La página arma el diseño navideño (fondo verde, niño recortado, texto, tallas en vivo). Para cambiar de temporada solo se cambia el CSS de `.pv` en `index.html`. Se puede lanzar a mano en Actions → "Recortar productos nuevos".

## Rediseño (vista previa en `nuevo.html`)
Una sola tarjeta por producto: foto de Shopify sin editar a la izquierda, difuminado a negro, y a la derecha precio, colores, tallas con unidades disponibles y botón de carrito. Usa el mismo inventario, reservas y avisos que `index.html`.
- `data/encuadre.json`: dónde está el niño o la prenda en cada foto, para acomodarla. Lo actualiza `tools/encuadre.py` (`.github/workflows/encuadre.yml`, cada 5 minutos, solo fotos nuevas). Si una foto aún no está medida, se muestra centrada.
- `tools/encuadre-fijo.json`: correcciones a mano.
- Al aprobarlo: `nuevo.html` pasa a ser `index.html` y se apaga `recortes.yml`.
