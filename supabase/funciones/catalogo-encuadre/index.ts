// Cada 5 minutos (cron de Supabase): si hay fotos nuevas de Shopify sin armar, arranca el proceso de GitHub que deja
// lista la imagen de cada una (tools/panel.py). Si no hay nada nuevo, no hace nada. El token sale del secreto GITHUB_TOKEN_CATALOGO y nunca se muestra.
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const REPO = "publicidad-bentleykids/catalogo-mayorista", FLUJO = "encuadre.yml";
const sb = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, { auth: { persistSession: false } });
const json = (o: unknown, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
const clave = (u: string) => u.split("?")[0].split("/").pop()!;

Deno.serve(async () => {
  try {
    const fotos = new Set<string>();
    for (let d = 0; d < 20000; d += 1000) {
      const { data, error } = await sb.from("catalogo_productos").select("foto").eq("activo", true).order("id").range(d, d + 999);
      if (error) throw new Error("no se pudieron leer los productos");
      for (const f of data || []) if (f.foto) fotos.add(clave(f.foto));
      if (!data || data.length < 1000) break;
    }
    // Shopify cambia ?v= cuando reemplazan una foto conservando el nombre: esa también se vuelve a armar
    const version = new Map<string, string>();
    for (let p = 1; p <= 8; p++) {
      const t = await fetch(`https://kidsbentley.com/products.json?limit=250&page=${p}`, { signal: AbortSignal.timeout(25000) });
      if (!t.ok) break;
      const l = (await t.json()).products ?? [];
      for (const x of l) for (const i of x.images ?? []) version.set(clave(i.src), i.src.split("?v=")[1]?.split("&")[0] ?? "");
      if (l.length < 250) break;
    }
    const r = await fetch(`https://raw.githubusercontent.com/${REPO}/main/data/panel.json`, { signal: AbortSignal.timeout(15000) });
    if (!r.ok) throw new Error("no se pudo leer panel.json");
    const medidas = await r.json();
    const faltan = [...fotos].filter((k) => !(k in medidas) || (medidas[k].length > 3 && version.get(k) && medidas[k][3] !== version.get(k))).length;
    if (!faltan) return json({ ok: true, faltan: 0 });

    const token = (Deno.env.get("GITHUB_TOKEN_CATALOGO") ?? "").trim();
    if (!token) return json({ ok: false, faltan, error: "falta_secreto" });
    const h = { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "User-Agent": "catalogo", "X-GitHub-Api-Version": "2022-11-28" };
    const base = `https://api.github.com/repos/${REPO}/actions/workflows/${FLUJO}`;
    for (const e of ["in_progress", "queued"]) {
      const q = await fetch(`${base}/runs?status=${e}&per_page=1`, { headers: h });
      if (q.ok && (await q.json()).total_count > 0) return json({ ok: true, faltan, ya_corriendo: true });
    }
    const x = await fetch(`${base}/dispatches`, { method: "POST", headers: h, body: JSON.stringify({ ref: "main" }) });
    return json({ ok: x.status === 204, faltan, github: x.status });
  } catch (e) {
    return json({ ok: false, detalle: (e as Error).message }, 502);
  }
});
