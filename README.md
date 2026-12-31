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

- `nuevo.html` se edita directamente.
- `img/panel/<foto>.webp`: la imagen terminada de cada color, todas de 640 x 1486. El celular solo muestra esa imagen ya lista. Las arma `tools/panel.py`: ubica al niño, alinea las cabezas, completa el fondo de arriba y, si la foto viene cortada en la cintura, la lleva real hasta abajo.
- `data/panel.json`: qué imágenes ya están listas. Mientras una foto nueva no esté armada, se muestra la de Shopify.
- `tools/panel-fijo.json`: correcciones a mano (usar otra foto, usar solo un pedazo). `data/encuadre.json` y `tools/encuadre-fijo.json`: medidas de cada foto.
- Buscador: por prenda, color, talla o referencia; entiende plurales, tildes y errores de escritura (`buscar` en `nuevo.html`).
- Los colores rotan solos cada 3,5 segundos (`PASO`) en las tarjetas visibles; se detienen en la que el cliente toca. No rotan los colores con foto referencial.
- Reglas al armar una foto nueva: si es ropa y no se ve un niño, usa otra foto del mismo color solo si el parecido es alto (si hay duda, se queda la propia); si salen varios niños, se queda con uno; si es un objeto (peluche, bolso), nunca lo cambia por la foto de un niño y lo muestra completo. Si reemplazan una foto en Shopify con el mismo nombre, también se vuelve a armar.
- Automático: cada 5 minutos la función `catalogo-encuadre` de Supabase revisa si hay fotos nuevas y arranca `.github/workflows/encuadre.yml`, que las arma y publica.
- La portada y el encabezado son el mismo bloque (`#cab`): un solo logo, un solo carrito y un solo par de botones. Al entrar ocupa la pantalla (foto en `img/portada/`); al subir se encoge y queda fijo con Niños, Niñas y los filtros. Con `&g=nino` o `&g=nina` se entra directo al catálogo. El botón Dama está pendiente.
- Al aprobarlo: `nuevo.html` pasa a ser `index.html` y se apaga `recortes.yml`.
