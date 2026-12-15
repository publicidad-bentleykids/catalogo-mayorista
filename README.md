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
