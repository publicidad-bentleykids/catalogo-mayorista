# Base de datos del catálogo (Supabase)

Tablas en el proyecto de Supabase de publicidad, todas con prefijo `catalogo_` (separadas de las del panel):

- `catalogo_stock`: unidades por referencia y talla. La actualiza la sincronización con Effi.
- `catalogo_reservas`: prendas apartadas. Al agregar al pedido quedan apartadas 15 minutos; al enviar el pedido, 24 horas.
- `catalogo_eventos`: avisos en vivo (alguien está apartando, alguien está a punto de enviar, alguien acaba de pedir). Solo eventos reales.

La página solo usa la llave publicable y llama funciones (`catalogo_disponible`, `catalogo_reservar`, `catalogo_liberar`, `catalogo_enviando`, `catalogo_confirmar`, `catalogo_mis_reservas`). No puede leer ni escribir las tablas de stock y reservas directamente.

## Sincronización con Effi
- La función `catalogo-sync` (copia de referencia en `supabase/funciones/catalogo-sync/`) lee de Effi el inventario y el precio mayorista de los productos registrados en `catalogo_stock` y los guarda. Solo lee; usa el secreto `EFFI_API_KEY_CATALOGO` (llave de solo consulta, vence a los 360 días).
- Solo cuentan las bodegas marcadas en `catalogo_bodegas` (por defecto: Bodega Principal, Neos piso 6, Alistamiento, locales y Ferias; no cuentan corte, satélites ni devoluciones).
- Corre como máximo una vez cada 2 minutos, llame quien llame. La página lee el resultado cada 30 segundos.
- `?diag=1` comprueba que el secreto exista y que Effi responda, sin mostrar la llave.
