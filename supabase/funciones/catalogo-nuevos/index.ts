// Registra los productos publicados de la tienda (Shopify) en el catálogo web: una página por color. La web marca como "nuevos" los creados hace poco (campo creado).
// Lee solo la lista pública de productos de kidsbentley.com (no usa llaves). Cada color de un producto es una página.
// El inventario y el precio mayorista de cada página los trae después catalogo-sync desde Effi (la referencia de Effi = SKU de Shopify).
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const TIENDA = "https://kidsbentley.com";
const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
const quitaTildes = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "");
const slug = (s: string) => quitaTildes(s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const bonito = (s: string) => s.toLowerCase().replace(/(^|\s)(\S)/g, (_m, a, b) => a + b.toUpperCase());
const texto = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();

Deno.serve(async (req) => {
  const url = new URL(req.url);
  const dias = Math.min(3650, Math.max(1, Number(url.searchParams.get("dias") || 3650)));
  const { data: turno } = await sb.rpc("catalogo_turno", { p_id: 2, p_segundos: 300 });
  if (!turno && url.searchParams.get("forzar") !== "1") return json({ ok: true, omitido: "ya se revisó hace menos de 5 minutos" });

  try {
    const desde = Date.now() - dias * 86400000;
    const productos: any[] = [];
    for (let pagina = 1; pagina <= 8; pagina++) {
      const r = await fetch(`${TIENDA}/products.json?limit=250&page=${pagina}`, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(25000) });
      if (!r.ok) throw new Error("la tienda respondió " + r.status);
      const j = await r.json();
      if (!j.products?.length) break;
      productos.push(...j.products);
      if (j.products.length < 250) break;
    }
    if (!productos.length) throw new Error("la tienda no devolvió productos");

    const { data: existentes } = await sb.from("catalogo_productos").select("id,frase,tela");
    const previos = new Map((existentes || []).map((e) => [e.id, e]));
    const paginas: any[] = [], filasStock: any[] = [];
    const vigentes = new Set<string>();

    for (const p of productos) {
      if (new Date(p.created_at).getTime() < desde) continue;
      const tags: string[] = (Array.isArray(p.tags) ? p.tags : String(p.tags || "").split(",")).map((t: string) => t.trim().toLowerCase());
      const nina = tags.includes("genero:nina") || tags.includes("para:nina"), nino = tags.includes("genero:nino") || tags.includes("para:nino");
      const genero = nina && nino ? "ambos" : nina ? "nina" : nino ? "nino" : "ambos";
      const opts: { name: string; position: number }[] = p.options || [];
      const posColor = opts.find((o) => /color/i.test(o.name))?.position;
      const grupos = new Map<string, any[]>();
      for (const v of p.variants || []) {
        const c = posColor ? String(v["option" + posColor] || "").trim() : "";
        (grupos.get(c) ?? grupos.set(c, []).get(c)!).push(v);
      }
      const cuerpo = texto(String(p.body_html || ""));
      const tela = cuerpo.match(/\btela\s+(?:en\s+)?[^.,;:\n]{3,40}/i)?.[0]?.trim() ?? null;
      for (const [color, vars] of grupos) {
        // referencia de Effi = SKU de Shopify sin la talla
        const cuenta = new Map<string, number>();
        const tallas: { ref: string; talla: number }[] = [];
        for (const v of vars) {
          const m = String(v.sku || "").trim().match(/^(.+?)T(\d+)$/);
          if (!m) continue;
          const talla = Number(m[2]);
          if (talla < 4 || talla > 16) continue;
          cuenta.set(m[1], (cuenta.get(m[1]) || 0) + 1);
          tallas.push({ ref: m[1], talla });
        }
        if (!cuenta.size) continue;
        const ref = [...cuenta.entries()].sort((a, b) => b[1] - a[1])[0][0];
        const ids = new Set(vars.map((v) => v.id));
        const img = (p.images || []).find((i: any) => (i.variant_ids || []).some((x: number) => ids.has(x))) || (p.images || [])[0];
        if (!img?.src) continue;
        const id = `${p.handle}--${slug(color) || "unico"}`;
        vigentes.add(id);
        const titulo = bonito(String(p.title || "").trim());
        const prev = previos.get(id);
        paginas.push({ id, handle: p.handle, titulo, color: bonito(color), genero, categoria: p.product_type ? bonito(String(p.product_type).trim()) : null, foto: String(img.src).split("?")[0], ref,
          frase: prev?.frase ?? null, tela: prev?.tela ?? tela, creado: p.created_at, actualizado: new Date().toISOString(), activo: true });
        for (const t of new Set(tallas.filter((x) => x.ref === ref).map((x) => x.talla)))
          filasStock.push({ sku: ref, talla: t, nombre: `${titulo} ${bonito(color)}`.trim(), unidades: 0, ref });
      }
    }

    if (paginas.length) {
      const { error } = await sb.from("catalogo_productos").upsert(paginas, { onConflict: "id" });
      if (error) throw new Error("no se pudieron guardar los productos: " + error.message);
      // tallas nuevas se registran en 0; las que ya existen no se tocan (el inventario lo pone catalogo-sync)
      const { error: e2 } = await sb.from("catalogo_stock").upsert(filasStock, { onConflict: "sku,talla", ignoreDuplicates: true });
      if (e2) throw new Error("no se pudo registrar el inventario: " + e2.message);
    }
    // lo que ya no está publicado o salió de la ventana de "nuevos" deja de mostrarse en esta sección
    const { data: activos } = await sb.from("catalogo_productos").select("id").eq("activo", true);
    const baja = (activos || []).map((a) => a.id).filter((id) => !vigentes.has(id));
    if (baja.length) await sb.from("catalogo_productos").update({ activo: false }).in("id", baja);

    return json({ ok: true, revisados: productos.length, paginas: paginas.length, filas_inventario: filasStock.length, dados_de_baja: baja.length, dias });
  } catch (e) {
    return json({ ok: false, detalle: (e as Error).message }, 502);
  }
});
