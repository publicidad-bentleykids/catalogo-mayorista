// Sincroniza el inventario y el precio mayorista de Effi con el catálogo web.
// Solo LEE de Effi (llave de solo consulta). La llave sale del secreto EFFI_API_KEY_CATALOGO y nunca se imprime.
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const BASE = "https://effi.com.co/api";
const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const norm = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toUpperCase().replace(/\s+/g, " ").trim();
const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
const dormir = (ms: number) => new Promise((r) => setTimeout(r, ms));
const TALLAS = [4, 6, 8, 10, 12, 14, 16];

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

// unidades de las bodegas que cuentan + precio mayorista con IVA
function leer(a: any, cuentan: Set<string>) {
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
  return { unidades: Math.max(0, Math.round(u)), precio };
}

Deno.serve(async (req) => {
  const bruta = Deno.env.get("EFFI_API_KEY_CATALOGO") ?? "";
  // Limpia errores comunes al pegar: espacios, saltos de línea, comillas o el prefijo "Bearer "
  const llave = bruta.trim().replace(/^["']+|["']+$/g, "").replace(/^Bearer\s+/i, "").trim();
  const url = new URL(req.url);
  const diag = url.searchParams.get("diag") === "1";

  if (!llave) return json({ ok: false, error: "falta_secreto", detalle: "No existe el secreto EFFI_API_KEY_CATALOGO en Supabase (o está vacío)." }, 500);

  // Diagnóstico: comprueba la llave con una consulta mínima (no cambia nada ni muestra la llave)
  if (diag) {
    try {
      const j = await effi(llave, "articulo", { ventas: 1, pagina: 1, por_pagina: 1 });
      const x = (j.data || [])[0] || {};
      return json({ ok: true, secreto: "presente", largo: llave.length, effi: "responde", articulos_total: j?.paginacion?.total ?? null,
        trae_stock_bodegas: Array.isArray(x.lista_stock_bodegas ?? x.stock_bodegas), trae_precios: Array.isArray(x.lista_precios_venta),
        trae_costos: x.p_costo !== undefined });
    } catch (e) {
      return json({ ok: false, secreto: "presente", largo: llave.length, error: (e as ErrEffi).estado, detalle: (e as Error).message }, 502);
    }
  }

  // Máximo una sincronización cada 2 minutos, llame quien llame
  const { data: turno } = await sb.rpc("catalogo_sync_turno");
  if (!turno) return json({ ok: true, omitido: "ya se sincronizó hace menos de 2 minutos" });

  const t0 = Date.now();
  try {
    const { data: filas, error: e1 } = await sb.from("catalogo_stock").select("sku,talla,nombre,ref,unidades,actualizado");
    if (e1) throw new Error("no se pudo leer catalogo_stock");
    const { data: bod } = await sb.from("catalogo_bodegas").select("nombre,cuenta");
    const cuentan = new Set((bod || []).filter((b) => b.cuenta).map((b) => norm(b.nombre)));
    if (!cuentan.size) throw new Error("no hay bodegas marcadas como disponibles");

    const hoy = new Date().toISOString();
    const upserts: any[] = [];
    let articulos = 0, peticiones = 0, nuevasTallas = 0, agotadas = 0;

    // Los productos vienen de Shopify. La referencia de Effi es igual al SKU de Shopify sin la talla:
    // p. ej. 2079CMT01T4 = referencia 2079CMT01 + talla 4. Cada pasada actualiza las referencias con la información MÁS VIEJA
    // (tandas de MAXIMO) para recorrer todo el catálogo sin pasar el límite de ~100 peticiones por minuto de Effi.
    const MAXIMO = Number(url.searchParams.get("max") || 60);
    const { data: activos } = await sb.from("catalogo_productos").select("ref").eq("activo", true);
    const activas = new Set((activos || []).map((a) => a.ref as string));
    const porRef = new Map<string, { nombre: string; viejo: string }>();
    for (const f of (filas || [])) {
      if (!f.ref || !activas.has(f.ref as string)) continue;
      const cur = porRef.get(f.ref as string), act = f.actualizado ? String(f.actualizado) : "";
      if (!cur) porRef.set(f.ref as string, { nombre: f.nombre, viejo: act });
      else if (act < cur.viejo) cur.viejo = act;
    }
    const tanda = [...porRef.entries()].sort((x, y) => x[1].viejo.localeCompare(y[1].viejo)).slice(0, MAXIMO);
    let refsConArticulo = 0;
    for (const [ref, info] of tanda) {
      const j = await effi(llave, "articulo", { referencia: ref + "%", ventas: 1, pagina: 1, por_pagina: 100 });
      peticiones++;
      const vistas = new Map<number, { unidades: number; precio: number | null }>();
      for (const a of j.data || []) {
        const m = String(a.referencia || "").trim().match(/^(.*?)T(\d+)$/);
        if (!m || m[1] !== ref) continue;
        articulos++;
        const t = Number(m[2]);
        const l = leer(a, cuentan);
        const prev = vistas.get(t);
        vistas.set(t, { unidades: l.unidades + (prev ? prev.unidades : 0), precio: l.precio ?? prev?.precio ?? null });
      }
      const propias = (filas || []).filter((f) => f.ref === ref);
      if (!vistas.size) { // Effi aún no tiene el artículo: no se cambia nada, solo se pasa al final de la fila
        for (const f of propias) upserts.push({ sku: ref, talla: f.talla, nombre: f.nombre, unidades: f.unidades, actualizado: hoy, ref });
        continue;
      }
      refsConArticulo++;
      const conocidas = new Set(propias.map((f) => f.talla));
      for (const t of TALLAS) {
        const h = vistas.get(t);
        if (h) { if (!conocidas.has(t) && h.unidades > 0) nuevasTallas++; upserts.push({ sku: ref, talla: t, nombre: info.nombre, unidades: h.unidades, precio: h.precio, actualizado: hoy, ref }); }
        else if (conocidas.has(t)) { agotadas++; upserts.push({ sku: ref, talla: t, nombre: info.nombre, unidades: 0, precio: null, actualizado: hoy, ref }); }
      }
      if (peticiones % 60 === 0) await dormir(30000);
    }

    // no pisar un precio bueno con null
    const { data: previos } = await sb.from("catalogo_stock").select("sku,talla,precio");
    const pp = new Map((previos || []).map((p) => [p.sku + "|" + p.talla, p.precio]));
    for (const u of upserts) if (u.precio == null) u.precio = pp.get(u.sku + "|" + u.talla) ?? null;
    if (upserts.length) {
      const { error: e2 } = await sb.from("catalogo_stock").upsert(upserts, { onConflict: "sku,talla" });
      if (e2) throw new Error("no se pudo guardar el inventario");
    }

    const detalle = { referencias_activas: porRef.size, en_esta_tanda: tanda.length, refs_con_articulo: refsConArticulo, filas: upserts.length, articulos_effi: articulos, peticiones, tallas_nuevas: nuevasTallas, tallas_a_cero: agotadas, ms: Date.now() - t0 };
    await sb.from("catalogo_sync_estado").update({ ultimo_ok: hoy, resultado: "ok", detalle }).eq("id", 1);
    return json({ ok: true, ...detalle });
  } catch (e) {
    const msg = (e as Error).message;
    await sb.from("catalogo_sync_estado").update({ resultado: "error: " + msg.slice(0, 200), detalle: { estado: (e as ErrEffi).estado ?? null } }).eq("id", 1);
    return json({ ok: false, error: (e as ErrEffi).estado ?? null, detalle: msg }, 502);
  }
});
