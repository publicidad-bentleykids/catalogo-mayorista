// Sincroniza el inventario y el precio mayorista de Effi con el catálogo web.
// Solo LEE de Effi (llave de solo consulta). La llave sale del secreto EFFI_API_KEY_CATALOGO y nunca se imprime.
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const BASE = "https://effi.com.co/api";
const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase().replace(/\s+/g, " ").trim();
const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
const dormir = (ms: number) => new Promise((r) => setTimeout(r, ms));

class ErrEffi extends Error { constructor(public estado: number, m: string) { super(m); } }

async function effi(llave: string, recurso: string, params: Record<string, string | number>): Promise<any> {
  const url = `${BASE}/${recurso}?` + new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();
  for (let intento = 0; intento < 4; intento++) {
    let r: Response;
    try {
      r = await fetch(url, { headers: { Authorization: `Bearer ${llave}`, Accept: "application/json" }, signal: AbortSignal.timeout(25000) });
    } catch (_e) {
      if (intento === 3) throw new ErrEffi(0, "sin conexión con Effi");
      await dormir(1500 * (intento + 1)); continue;
    }
    if (r.status === 429) { const ra = Number(r.headers.get("retry-after") || 20); await dormir(Math.min(ra, 30) * 1000); continue; }
    if (r.status >= 500) { if (intento === 3) throw new ErrEffi(r.status, "Effi respondió " + r.status); await dormir(1500 * (intento + 1)); continue; }
    if (r.status === 401) throw new ErrEffi(401, "llave inválida o vencida");
    if (r.status === 403) throw new ErrEffi(403, "a la llave le falta un permiso");
    if (!r.ok) throw new ErrEffi(r.status, "Effi respondió " + r.status);
    return await r.json();
  }
  throw new ErrEffi(0, "Effi no respondió");
}

Deno.serve(async (req) => {
  const llave = Deno.env.get("EFFI_API_KEY_CATALOGO") ?? "";
  const url = new URL(req.url);
  const diag = url.searchParams.get("diag") === "1";

  if (!llave) return json({ ok: false, error: "falta_secreto", detalle: "No existe el secreto EFFI_API_KEY_CATALOGO en Supabase." }, 500);

  // Diagnóstico: comprueba la llave con una consulta mínima (no cambia nada)
  if (diag) {
    try {
      const j = await effi(llave, "articulo", { ventas: 1, pagina: 1, por_pagina: 1 });
      const x = (j.data || [])[0] || {};
      return json({ ok: true, secreto: "presente", effi: "responde", articulos_total: j?.paginacion?.total ?? null,
        trae_stock_bodegas: Array.isArray(x.lista_stock_bodegas ?? x.stock_bodegas), trae_precios: Array.isArray(x.lista_precios_venta),
        trae_costos: x.p_costo !== undefined });
    } catch (e) {
      return json({ ok: false, secreto: "presente", error: (e as ErrEffi).estado, detalle: (e as Error).message }, 502);
    }
  }

  // Máximo una sincronización cada 2 minutos, llame quien llame
  const { data: turno } = await sb.rpc("catalogo_sync_turno");
  if (!turno) return json({ ok: true, omitido: "ya se sincronizó hace menos de 2 minutos" });

  const t0 = Date.now();
  try {
    const { data: filas, error: e1 } = await sb.from("catalogo_stock").select("sku,talla,nombre");
    if (e1) throw new Error("no se pudo leer catalogo_stock");
    const { data: bod } = await sb.from("catalogo_bodegas").select("nombre,cuenta");
    const cuentan = new Set((bod || []).filter((b) => b.cuenta).map((b) => norm(b.nombre)));
    if (!cuentan.size) throw new Error("no hay bodegas marcadas como disponibles");

    const registrados = new Map<string, { talla: number; nombre: string }[]>();
    for (const f of filas || []) { const k = norm(f.sku); (registrados.get(k) ?? registrados.set(k, []).get(k)!).push({ talla: f.talla, nombre: f.nombre }); }
    // palabra clave de búsqueda por producto: CONJUNTO CORE NEGRO -> CORE
    const ruido = new Set(["CONJUNTO", "SET", "NINO", "NINA", "NIÑO", "NIÑA"]);
    const familias = new Map<string, string>();
    for (const sku of registrados.keys()) {
      const p = sku.split(" ").find((w) => !ruido.has(w) && w.length > 2);
      if (p) familias.set(p, p);
    }

    const hallado = new Map<string, { unidades: number; precio: number | null }>(); // "SKU|talla"
    let articulos = 0, peticiones = 0;
    for (const palabra of familias.keys()) {
      for (let pagina = 1; pagina <= 8; pagina++) {
        const j = await effi(llave, "articulo", { descripcion: palabra, ventas: 1, pagina, por_pagina: 100 });
        peticiones++;
        for (const a of j.data || []) {
          const m = String(a.descripcion || "").trim().match(/^(.*?)\s+T(\d+)$/);
          if (!m) continue;
          const sku = norm(m[1]), talla = Number(m[2]);
          if (!registrados.has(sku)) continue;
          articulos++;
          const bodegas = a.lista_stock_bodegas ?? a.stock_bodegas ?? [];
          let u = 0;
          for (const b of bodegas) if (cuentan.has(norm(String(b.nombre_bodega || "")))) u += Number(b.stock) || 0;
          let precio: number | null = null;
          const may = (a.lista_precios_venta || []).find((p: any) => norm(String(p.nombre_tarifa_precio || "")) === "MAYORISTA");
          if (may) {
            const base = Number(may.precio) || 0;
            const iva = (a.lista_impuestos || []).some((i: any) => /19/.test(String(i.etiqueta_impuesto || "")));
            if (base > 0) precio = Math.round((iva ? base * 1.19 : base) / 100) * 100;
          }
          const k = sku + "|" + talla;
          const prev = hallado.get(k);
          hallado.set(k, { unidades: Math.max(0, Math.round(u)) + (prev ? prev.unidades : 0), precio: precio ?? prev?.precio ?? null });
        }
        const tp = Number(j?.paginacion?.total_paginas || 1);
        if (pagina >= tp) break;
      }
    }
    if (!articulos) throw new Error("Effi no devolvió ningún artículo de los productos registrados");

    // Actualiza: lo que Effi trae, con su cantidad; lo registrado que Effi ya no trae, en 0
    const hoy = new Date().toISOString();
    const upserts: any[] = [];
    let nuevasTallas = 0, agotadas = 0;
    for (const [sku, tallas] of registrados) {
      const nombreSku = (filas || []).find((f) => norm(f.sku) === sku)!;
      const skuOriginal = (filas || []).find((f) => norm(f.sku) === sku)!.sku;
      const vistas = new Set<number>();
      for (const t of ["4", "6", "8", "10", "12", "14", "16"]) {
        const h = hallado.get(sku + "|" + t);
        if (!h) continue;
        vistas.add(Number(t));
        if (!tallas.some((x) => x.talla === Number(t)) && h.unidades > 0) nuevasTallas++;
        upserts.push({ sku: skuOriginal, talla: Number(t), nombre: tallas[0].nombre, unidades: h.unidades, precio: h.precio, actualizado: hoy });
      }
      for (const x of tallas) if (!vistas.has(x.talla)) { agotadas++; upserts.push({ sku: skuOriginal, talla: x.talla, nombre: x.nombre, unidades: 0, precio: null, actualizado: hoy }); }
      void nombreSku;
    }
    // no pisar un precio bueno con null
    const { data: previos } = await sb.from("catalogo_stock").select("sku,talla,precio");
    const pp = new Map((previos || []).map((p) => [p.sku + "|" + p.talla, p.precio]));
    for (const u of upserts) if (u.precio == null) u.precio = pp.get(u.sku + "|" + u.talla) ?? null;
    const { error: e2 } = await sb.from("catalogo_stock").upsert(upserts, { onConflict: "sku,talla" });
    if (e2) throw new Error("no se pudo guardar el inventario");

    const detalle = { productos: registrados.size, filas: upserts.length, articulos_effi: articulos, peticiones, tallas_nuevas: nuevasTallas, tallas_a_cero: agotadas, ms: Date.now() - t0 };
    await sb.from("catalogo_sync_estado").update({ ultimo_ok: hoy, resultado: "ok", detalle }).eq("id", 1);
    return json({ ok: true, ...detalle });
  } catch (e) {
    const msg = (e as Error).message;
    await sb.from("catalogo_sync_estado").update({ resultado: "error: " + msg.slice(0, 200), detalle: { estado: (e as ErrEffi).estado ?? null } }).eq("id", 1);
    return json({ ok: false, error: (e as ErrEffi).estado ?? null, detalle: msg }, 502);
  }
});
