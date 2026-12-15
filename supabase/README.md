# Base de datos del catálogo (Supabase)

Tablas en el proyecto de Supabase de publicidad, todas con prefijo `catalogo_` (separadas de las del panel):

- `catalogo_stock`: unidades por referencia y talla. La actualiza la sincronización con Effi.
- `catalogo_reservas`: prendas apartadas. Al agregar al pedido quedan apartadas 15 minutos; al enviar el pedido, 24 horas.
- `catalogo_eventos`: avisos en vivo (alguien está apartando, alguien está a punto de enviar, alguien acaba de pedir). Solo eventos reales.

La página solo usa la llave publicable y llama funciones (`catalogo_disponible`, `catalogo_reservar`, `catalogo_liberar`, `catalogo_enviando`, `catalogo_confirmar`, `catalogo_mis_reservas`). No puede leer ni escribir las tablas de stock y reservas directamente.
