/* App del celular de SC Móvil Tec.
 * El PC es la única base: aquí solo se piden respuestas ya calculadas y se manda lo que se registra.
 * Sin conexión se ve lo último que llegó (guardado en el celular), pero vender o registrar necesita al PC.
 * Cada escritura lleva un uid: si la señal falla y se reintenta, el PC no la registra dos veces. */
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const dinero = (n) => (n == null ? "—" : (n < 0 ? "−$" : "$") + Math.abs(Math.round(Number(n) || 0)).toLocaleString("es-CO"));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const horaTxt = (iso) => new Date(iso).toLocaleTimeString("es-CO", { hour: "numeric", minute: "2-digit" });
const fechaTxt = (iso) => { const [a, m, d] = String(iso).slice(0, 10).split("-").map(Number); return new Date(a, m - 1, d).toLocaleDateString("es-CO", { weekday: "short", day: "numeric", month: "short" }); };
const nuevoUid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2, 12)).replace(/[^A-Za-z0-9_-]/g, "");

// pestañas: icono y color de su sección, los mismos del menú del PC (iconos.js viene del PC)
const PESTANA = {
  hoy: ["house", "Hoy"], vender: ["zap", "Vender"], registrar: ["package-plus", "Registrar"], avisos: ["bell", "Avisos"], mas: ["layout-grid", "Más"],
  mes: ["chart-column", "El mes"], facturas: ["truck", "Facturas"], deudas: ["wallet", "Deudas"],
};
Object.assign(ICONOS, {   // Lucide (ISC), los que el PC no trae
  "bell": '<path d="M10.268 21a2 2 0 0 0 3.464 0"/><path d="M3.262 15.326A1 1 0 0 0 4 17h16a1 1 0 0 0 .74-1.673C19.41 13.956 18 12.499 18 8A6 6 0 0 0 6 8c0 4.499-1.411 5.956-2.738 7.326"/>',
  "layout-grid": '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
  "party-popper": '<path d="M5.8 11.3 2 22l10.7-3.79"/><path d="M4 3h.01"/><path d="M22 8h.01"/><path d="M15 2h.01"/><path d="M22 20h.01"/><path d="m22 2-2.24.75a2.9 2.9 0 0 0-1.96 3.12c.1.86-.57 1.63-1.45 1.63h-.38c-.86 0-1.6.6-1.76 1.44L14 10"/><path d="m22 13-.82-.33c-.86-.34-1.82.2-1.98 1.11c-.11.7-.72 1.22-1.43 1.22H17"/><path d="m11 2 .33.82c.34.86-.2 1.82-1.11 1.98C9.52 4.9 9 5.52 9 6.23V7"/><path d="M11 13c1.93 1.93 2.83 4.17 2 5-.83.83-3.07-.07-5-2-1.93-1.93-2.83-4.17-2-5 .83-.83 3.07.07 5 2Z"/>',
});

// tema: el que eligió el PC (botón Tema); si todavía no se sabe, el del celular (claro u oscuro)
const TEMAS_CEL = { claro: "light", oscuro: "dark", medianoche: "dark", grafito: "dark", arena: "light", menta: "light", light: "light", dark: "dark" };
function temaCelular(id, suave = false) {
  const viejo = { dark: "oscuro", light: "claro" }[id];
  let t = viejo || id;
  if (!TEMAS_CEL[t]) t = matchMedia("(prefers-color-scheme: dark)").matches ? "oscuro" : "claro";
  const raiz = document.documentElement;
  if (raiz.dataset.paleta === t) return;
  if (suave) { raiz.classList.add("cambiando-tema"); setTimeout(() => raiz.classList.remove("cambiando-tema"), 450); }
  raiz.dataset.theme = TEMAS_CEL[t];
  raiz.dataset.paleta = t;
  if (id) localStorage.setItem("sc.tema", t);
  const color = getComputedStyle(raiz).getPropertyValue("--superficie").trim();
  if (color) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", color);
}
temaCelular(localStorage.getItem("sc.tema") || "");
const S = {
  token: localStorage.getItem("sc.token") || "",
  yo: JSON.parse(localStorage.getItem("sc.yo") || "null"),
  tab: "hoy", enLinea: null /* null = todavía no se sabe */, visto: null, escribiendo: 0, nuevaVersion: false, base: "", carro: [], metodo: "", version: null, pedidoVisto: "",
  fotos: new Map(),
};

// ------------------------------------------------------------------ conexión con el PC
function direccionesPosibles() {
  // primero la dirección por la que se abrió; si no responde y es la del local, la de Tailscale (HTTP → HTTPS sí se puede)
  const d = S.yo?.direcciones || {};
  const lista = [S.base || location.origin];
  if (location.protocol === "http:" && d.lejos && !lista.includes(d.lejos)) lista.push(d.lejos);
  if (location.protocol === "http:" && d.local && !lista.includes(d.local)) lista.push(d.local);
  return lista;
}

async function pedir(ruta, { metodo = "GET", cuerpo, tipo, uid, espera = 9000 } = {}) {
  let ultimoError;
  for (const base of direccionesPosibles()) {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), espera);
    try {
      const h = { Authorization: "Bearer " + S.token };
      if (tipo) h["Content-Type"] = tipo;
      if (uid) h["X-Uid"] = uid;
      const r = await fetch(base + ruta, { method: metodo, headers: h, body: cuerpo, signal: ctl.signal, cache: "no-store" });
      clearTimeout(t);
      S.base = base; S.contacto = Date.now();
      const d = await r.json().catch(() => ({ ok: false, error: "Respuesta inválida del PC" }));
      if (r.status === 401 && d.emparejar) { desemparejar(d.error); throw Object.assign(new Error(d.error), { manejado: true }); }
      ponerEnLinea(true);
      if (!r.ok) return { ok: false, ...d, status: r.status };
      return d;
    } catch (e) {
      clearTimeout(t);
      if (e.manejado) throw e;
      ultimoError = e;
    }
  }
  ponerEnLinea(false);
  throw Object.assign(new Error("Sin conexión con el PC"), { sinRed: true, causa: ultimoError });
}

/** GET que guarda lo último en el celular. Sin conexión devuelve lo guardado (y la hora en que se vio).
 * Al abrir (o si ya se sabe que no hay conexión) lo guardado sale AL INSTANTE y se pide al PC por detrás:
 * si el PC está dormido o lejos, no se queda la pantalla esperando. */
async function leer(ruta) {
  const clave = "sc.v." + ruta;
  const g0 = S.enLinea !== true && JSON.parse(localStorage.getItem(clave) || "null");
  if (g0) {
    if (S.enLinea === false) { S.visto = Math.min(S.visto || g0.t, g0.t); pintarRed(); }
    pedir(ruta).then((d) => {
      if (d.ok === false) return;
      localStorage.setItem(clave, JSON.stringify({ t: Date.now(), d }));
      refrescarVista();
    }).catch(() => {});
    return { d: g0.d, t: g0.t, fresco: false };
  }
  try {
    const d = await pedir(ruta);
    if (d.ok === false) throw Object.assign(new Error(d.error), { respuesta: d });
    localStorage.setItem(clave, JSON.stringify({ t: Date.now(), d }));
    return { d, t: Date.now(), fresco: true };
  } catch (e) {
    if (!e.sinRed) throw e;
    const g = JSON.parse(localStorage.getItem(clave) || "null");
    if (g) { S.visto = Math.min(S.visto || g.t, g.t); pintarRed(); }
    return g ? { d: g.d, t: g.t, fresco: false } : null;
  }
}

/** Escritura: siempre con uid; el mismo uid en el reintento → el PC devuelve la misma respuesta. */
async function escribir(ruta, datos, uid = nuevoUid()) {
  S.escribiendo++;
  try { return await escribirYa(ruta, datos, uid); } finally { S.escribiendo--; recargarSiSePuede(); }
}
async function escribirYa(ruta, datos, uid) {
  // si hace rato no se sabe del PC (pudo dormirse), se pregunta rápido antes de mandar la venta
  if (S.enLinea !== true || Date.now() - (S.contacto || 0) > 7000) await pedir("/api/v1/pulso", { espera: 5000 }).catch(() => {});
  if (!S.enLinea) return { ok: false, error: "Sin conexión con el PC: vender o registrar necesita conexión. Revisa el Wi-Fi o Tailscale." };
  const intentar = () => datos instanceof Blob
    ? pedir(ruta, { metodo: "POST", cuerpo: datos, tipo: "image/jpeg", uid, espera: 30000 })
    : pedir(ruta, { metodo: "POST", cuerpo: JSON.stringify({ ...datos, uid }), tipo: "application/json", uid, espera: 20000 });
  try { return await intentar(); } catch (e) {
    if (!e.sinRed) return { ok: false, error: e.message };
    try { return await intentar(); }   // un reintento con el mismo uid: si la primera sí llegó, no se duplica
    catch { return { ok: false, error: "Se cortó la conexión con el PC. Revisa en «Hoy» si quedó registrada antes de repetirla." }; }
  }
}

function ponerEnLinea(si) {
  if (S.enLinea === si) return;
  const volvio = si && S.enLinea === false;
  S.enLinea = si;
  if (si) S.visto = null;
  pintarRed();
  if (volvio) refrescarVista();   // el PC despertó: lo nuevo aparece solo, sin volver a escanear nada
}

/** Vuelve a pintar la pestaña con lo nuevo, solo si es de mirar (no borra lo que se está escribiendo). */
function refrescarVista() {
  clearTimeout(refrescarVista.t);
  refrescarVista.t = setTimeout(() => {
    if (!S.yo || $("#app").hidden || !$("#hoja").hidden) return;
    if (!["hoy", "avisos", "mes", "facturas", "deudas"].includes(S.tab)) return;
    ({ hoy: vistaHoy, avisos: vistaAvisos, mes: vistaMes, facturas: vistaFacturas, deudas: vistaDeudas }[S.tab])();
  }, 80);
}

/** Versión nueva de la app (la bajó el service worker): se recarga solo cuando no se está vendiendo ni
 * escribiendo nada. El carrito queda guardado en el celular, así que no se pierde. */
function recargarSiSePuede() {
  if (!S.nuevaVersion || S.escribiendo || !$("#hoja").hidden) return;
  if (document.activeElement?.matches?.("input, textarea, select") && !document.hidden) return;
  location.reload();
}

function pintarRed() {
  const chip = $("#cab-red");
  const lejos = S.yo?.donde === "lejos" || location.protocol === "https:" && S.yo?.donde !== "local";
  chip.className = "chip-red" + (S.enLinea === null ? " espera" : !S.enLinea ? " off" : lejos ? " lejos" : "");
  chip.textContent = S.enLinea === null ? "Conectando…" : !S.enLinea ? "Sin conexión" : lejos ? "A distancia" : "En el local";
  $("#sin-red").hidden = S.enLinea !== false;
  $("#sin-red").textContent = S.visto ? `Sin conexión · visto a las ${horaTxt(S.visto)} · Se puede mirar; para vender o registrar hace falta conexión.`
    : "Sin conexión con el PC: ves lo último guardado. Para vender o registrar hace falta conexión. Revisa que el PC esté prendido y con la app abierta.";
  $$(".necesita-red").forEach((b) => (b.disabled = !S.enLinea));
}

// ------------------------------------------------------------------ emparejar
function desemparejar(motivo) {
  localStorage.removeItem("sc.token"); localStorage.removeItem("sc.yo");
  S.token = ""; S.yo = null;
  $("#app").hidden = true; $("#emparejar").hidden = false;
  $("#par-codigo").value = "";
  $("#par-msg").textContent = motivo || "";
}

/** POST para emparejar, con tiempo límite: si la dirección del QR no llega al PC (otro Wi-Fi, Tailscale apagado),
 * se avisa en 15 s en vez de quedarse «Conectando…» para siempre. */
async function postJSON(ruta, datos) {
  const ctl = new AbortController(), t = setTimeout(() => ctl.abort(), 15000);
  try { return await (await fetch(ruta, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos), signal: ctl.signal })).json(); }
  finally { clearTimeout(t); }
}

/** Canjea el código. Si este celular ya tenía llave, la manda: el PC lo reconoce y no queda repetido.
 * Si no la tiene (borraron los datos del navegador, otra dirección…), pregunta si ya estaba conectado. */
async function emparejar(codigo, dispositivo) {
  codigo = String(codigo || "").replace(/\D/g, "");
  if (codigo.length !== 6) { $("#par-msg").textContent = "El código tiene 6 números."; return; }
  $("#par-ok").disabled = true; $("#par-msg").textContent = "Conectando…"; $("#par-elegir").hidden = true;
  try {
    const anterior = S.token || "";
    if (!anterior && dispositivo === undefined) {
      const e = await postJSON("/api/v1/emparejar/elegir", { codigo });
      if (!e.ok) { $("#par-msg").textContent = e.error; return; }
      if (e.celulares.length) return elegirCelular(codigo, e);
    }
    const r = await postJSON("/api/v1/emparejar", { codigo, anterior, dispositivo: dispositivo || null });
    if (!r.ok) { $("#par-msg").textContent = r.error; return; }
    S.token = r.token; localStorage.setItem("sc.token", r.token);
    localStorage.removeItem("sc.yo"); S.yo = null; $("#par-msg").textContent = "";   // nombre y rol pueden haber cambiado: se piden de nuevo
    await arrancar();
    aviso(r.reanudado ? `✓ Listo, ${r.dispositivo.nombre}: este celular sigue conectado como ${r.dispositivo.rol_txt}`
      : `✓ Listo, ${r.dispositivo.nombre}: este celular quedó conectado como ${r.dispositivo.rol_txt}`);
  } catch {
    $("#par-msg").textContent = location.protocol === "https:"
      ? "No se pudo hablar con el PC. Revisa que Tailscale esté prendido en este celular y que la app esté abierta en el PC."
      : "No se pudo hablar con el PC. Este código es para el Wi-Fi de la tienda: conéctate a ese Wi-Fi, o en el PC marca «Este celular tiene Tailscale» y escanea de nuevo.";
  }
  finally { $("#par-ok").disabled = false; }
}

function elegirCelular(codigo, e) {
  $("#par-msg").textContent = "";
  const caja = $("#par-elegir");
  caja.innerHTML = `<p><b>¿Este celular ya estaba conectado?</b></p>
    <p class="sub">Si es uno de estos, elígelo: sigue siendo el mismo, con lo que ya registró.</p>
    ${e.celulares.map((c) => `<button class="sec grande" data-disp="${c.id}">Sí, es el de <b>${esc(c.nombre)}</b> · ${esc(c.rol_txt)}${c.ultimo_uso ? `<span class="meta">Usado ${esc(fechaTxt(c.ultimo_uso))}</span>` : ""}</button>`).join("")}
    <button class="grande" data-disp="0">No, es un celular nuevo (${esc(e.nombre)})</button>`;
  caja.hidden = false;
  caja.onclick = (ev) => {
    const b = ev.target.closest("button[data-disp]"); if (!b) return;
    caja.hidden = true;
    emparejar(codigo, +b.dataset.disp || 0);
  };
}

// ------------------------------------------------------------------ arranque y pestañas
async function arrancar() {
  $("#emparejar").hidden = true;
  if (S.yo) pintarApp();   // con lo guardado, al instante: no se espera al PC (puede estar dormido)
  let r;
  try { r = await pedir("/api/v1/yo", { espera: 8000 }); } catch (e) { if (e.manejado) return; r = null; }
  if (r && r.ok !== false) {
    const cambio = JSON.stringify(r) !== JSON.stringify(S.yo);
    S.yo = r; localStorage.setItem("sc.yo", JSON.stringify(r));
    if (cambio || $("#app").hidden) pintarApp();
    ofrecerDireccionSegura();
    return;
  }
  if (!S.yo) desemparejar("No se pudo hablar con el PC. Vuelve a intentarlo en el Wi-Fi de la tienda.");
}

function pintarApp() {
  if (S.yo?.tema) temaCelular(S.yo.tema);
  $("#app").hidden = false;
  $("#cab-negocio").textContent = S.yo.negocio || "SC Móvil Tec";
  $("#cab-quien").textContent = `${S.yo.nombre} · ${S.yo.rol_txt}`;
  pintarPestanas();
  pintarRed();
  abrirDesdeEnlace() || irA(S.tab);
}

function pestanasDeAbajo() {
  const p = S.yo?.pestanas || [];
  const abajo = ["hoy", "vender", "registrar", "avisos"].filter((x) => p.includes(x));
  if (p.some((x) => ["mes", "facturas", "deudas"].includes(x))) abajo.push("mas");
  return abajo;
}

function pintarPestanas() {
  $("#pestanas").innerHTML = pestanasDeAbajo().map((k) =>
    `<button data-tab="${k}" data-sec="${k}"><span class="ic">${ico(PESTANA[k][0])}</span>${PESTANA[k][1]}${k === "avisos" ? '<span class="badge" id="badge-avisos" hidden></span>' : ""}</button>`).join("");
}

function irA(tab) {
  if (!(S.yo?.pestanas || []).includes(tab) && tab !== "mas") tab = "hoy";
  S.tab = tab;
  const grupo = ["mes", "facturas", "deudas"].includes(tab) ? "mas" : tab;
  $$("#pestanas button").forEach((b) => b.classList.toggle("activo", b.dataset.tab === grupo));
  $("#carro-barra").hidden = tab !== "vender" || !S.carro.length;
  scrollTo(0, 0);
  const v = $("#vista");   // la página entra suave, como en el PC
  v.classList.remove("entra"); void v.offsetWidth; v.classList.add("entra");
  clearTimeout(irA.t); irA.t = setTimeout(() => v.classList.remove("entra"), 1400);
  ({ hoy: vistaHoy, vender: vistaVender, registrar: vistaRegistrar, avisos: vistaAvisos, mas: vistaMas, mes: vistaMes, facturas: vistaFacturas, deudas: vistaDeudas }[tab])();
}

function aviso(t, mal = false) {
  const m = $("#msg");
  m.textContent = String(t).replace(/^✓\s*/, ""); m.className = "ver" + (mal ? " mal" : "");
  clearTimeout(aviso.t); aviso.t = setTimeout(() => (m.className = ""), mal ? 5200 : 3000);
}

const cargando = () => ($("#vista").innerHTML = '<p class="vacio">Cargando…</p>');
const sinDatos = () => ($("#vista").innerHTML = '<p class="vacio">Sin conexión con el PC y todavía no hay nada guardado en este celular.</p>');
const pie = (r) => (r && !r.fresco ? `<p class="meta">Guardado en el celular · visto a las ${horaTxt(r.t)}</p>` : "");

// fotos: se piden con la llave del celular (no van en el enlace)
async function foto(nombre) {
  if (!nombre) return null;
  if (S.fotos.has(nombre)) return S.fotos.get(nombre);
  for (const base of direccionesPosibles()) {
    try {
      const r = await fetch(`${base}/fotos/${encodeURIComponent(nombre)}`, { headers: { Authorization: "Bearer " + S.token } });
      if (!r.ok) return null;
      const url = URL.createObjectURL(await r.blob());
      S.fotos.set(nombre, url);
      return url;
    } catch { /* siguiente dirección */ }
  }
  return null;
}
function cargarFotos(raiz = $("#vista")) {
  $$("img[data-foto]", raiz).forEach(async (img) => { const u = await foto(img.dataset.foto); if (u) img.src = u; });
}
// sin foto: el icono del tipo de producto (el que tiene en el PC, o uno sugerido por el nombre)
const iconoTipo = (icono, tipo) => ico(icono || iconoSugerido(tipo || "") || "package");
const fotoHTML = (nombre, icono, tipo) => (nombre ? `<img class="foto" data-foto="${esc(nombre)}" alt="">` : `<span class="foto-vacia" title="Sin foto">${iconoTipo(icono, tipo)}</span>`);

// ------------------------------------------------------------------ HOY
async function vistaHoy() {
  cargando();
  const r = await leer("/api/v1/hoy").catch((e) => (aviso(e.message, true), null));
  if (S.tab !== "hoy") return;
  if (!r) return sinDatos();
  const h = r.d, dueno = S.yo.rol === "dueno";
  $("#vista").innerHTML = `
    <div class="tarjeta principal"><span class="meta">Vendido hoy · ${esc(fechaTxt(h.fecha))}</span>
      <div class="grande-num">${dinero(h.vendido)}</div><span class="meta">${h.ventas} venta${h.ventas === 1 ? "" : "s"}</span>
      <div class="chips">${h.por_metodo.map((m) => `<span class="chip ${m.sobrante ? "con-sob" : ""}">${esc(m.metodo)} <b>${dinero(m.total)}</b>${
        m.sobrante && m.sobrante !== m.total ? `<small>incluye sobrante ${dinero(m.sobrante)}</small>` : ""}</span>`).join("") || '<span class="meta">Todavía no hay ventas hoy.</span>'}</div>
      ${h.sobrante ? `<span class="meta sob-nota">Incluye sobrante ${dinero(h.sobrante)}</span>` : ""}</div>
    <div class="kpis">
      ${dueno ? `<div class="kpi"><span>Ganancia</span><b class="ok-t">${dinero(h.ganancia)}</b></div>` : ""}
      <div class="kpi"><span>Gastos</span><b>${dinero(h.gastos)}</b></div>
      <div class="kpi"><span>Queda (vendido − gastos)</span><b>${dinero(h.queda)}</b></div>
      <div class="kpi"><span>Efectivo en caja</span><b>${dinero(h.efectivo_caja)}</b></div>
      ${h.sobrante ? `<div class="kpi"><span>Sobrante</span><b class="ok-t">+${dinero(h.sobrante)}</b><small>${[h.sobrante_efectivo && `${dinero(h.sobrante_efectivo)} efectivo`, h.sobrante_cuenta && `${dinero(h.sobrante_cuenta)} cuenta`].filter(Boolean).join(" · ")}</small></div>` : ""}
      ${h.caja != null ? `<div class="kpi"><span>Caja (anotada)</span><b>${dinero(h.caja)}</b><small>${h.caja === h.efectivo_caja ? "cuadra ✓" : h.caja > h.efectivo_caja ? `sobran ${dinero(h.caja - h.efectivo_caja)}` : `faltan ${dinero(h.efectivo_caja - h.caja)}`}</small></div>` : ""}
    </div>
    ${h.gastos_lista.length ? `<h3>Gastos de hoy</h3><ul class="lista">${h.gastos_lista.map((g) => `<li><div class="n"><b>${esc(g.concepto)}</b><span>${esc(g.metodo)}</span></div><div class="der">${dinero(g.monto)}</div></li>`).join("")}</ul>` : ""}
    <h3>Últimas ventas</h3>
    <ul class="lista" id="hoy-ventas">${h.ultimas.map((v) => ventaHTML(v)).join("") || '<li class="vacio">Sin ventas todavía.</li>'}</ul>
    ${pie(r)}`;
  S.ultimas = h.ultimas;
}

function ventaHTML(v) {
  const falta = !v.anulada && !v.comprobante && !["Efectivo", "Apartado"].includes(v.metodo);
  return `<li style="${v.anulada ? "opacity:.5" : ""}"><div class="n"><b>${dinero(v.total)} · ${esc(v.metodo)}${v.anulada ? " · anulada" : ""}</b>
    <span class="venta-it">${esc(v.items.join(", "))}</span><span><span class="quien">${esc(v.quien || "PC")}</span> · ${horaTxt(v.fecha)}</span></div>
    ${falta ? `<button class="sec necesita-red" data-comp="${esc(v.clave)}">${ico("camera")} Comprobante</button>` : v.comprobante ? `<span class="ok-t" title="Con comprobante">${ico("check")}</span>` : ""}</li>`;
}

// ------------------------------------------------------------------ VENDER
async function vistaVender() {
  $("#vista").innerHTML = `
    <div class="buscar"><input type="search" id="v-q" placeholder="Buscar: vidrio a12, estuche g22…" autocomplete="off" enterkeyhint="search"></div>
    <ul class="lista" id="v-lista"><li class="vacio">Cargando…</li></ul>`;
  $("#v-q").addEventListener("input", () => { clearTimeout(vistaVender.t); vistaVender.t = setTimeout(buscarVender, 220); });
  buscarVender();
}

async function buscarVender() {
  const q = $("#v-q")?.value || "";
  const r = await leer("/api/v1/productos?q=" + encodeURIComponent(q)).catch(() => null);
  if (S.tab !== "vender" || !$("#v-lista")) return;
  S.productos = r?.d.productos || [];
  $("#v-lista").innerHTML = S.productos.map((p, i) => {
    const agotado = p.stock != null && p.stock < 1;
    return `<li class="tocable" data-i="${i}" style="${agotado ? "opacity:.55" : ""}">${p.origen === "principal" ? fotoHTML(p.foto, p.icono, p.tipo || p.nombre) : `<span class="foto-vacia nuevo" title="Producto nuevo">${ico(iconoSugerido(p.nombre) || "brillos")}</span>`}
      <div class="n"><b>${esc(p.nombre)}</b><span>${p.stock == null ? (p.nuevo ? "Producto nuevo" : "Sin control de stock") : agotado ? "Agotado" : `Quedan ${p.stock}`}${p.ubicacion ? " · " + esc(p.ubicacion) : ""}</span></div>
      <div class="der"><b>${dinero(p.precio)}</b></div></li>`;
  }).join("") || `<li class="vacio">${r ? "No hay productos con eso." : "Sin conexión y sin productos guardados."}</li>`;
  if (r && !r.fresco) $("#v-lista").insertAdjacentHTML("beforeend", `<li class="vacio">Guardado a las ${horaTxt(r.t)}: para vender hace falta conexión.</li>`);
  cargarFotos($("#v-lista"));
}

function agregarAlCarro(p) {
  if (p.stock != null && p.stock < 1) return aviso(`«${p.nombre}» está agotado`, true);
  const ya = S.carro.find((x) => x.origen === p.origen && x.id === p.id);
  if (ya) {
    if (p.stock != null && ya.cantidad >= p.stock) return aviso(p.stock === 1 ? "Solo queda 1" : `Solo quedan ${p.stock}`, true);
    ya.cantidad++;
  } else S.carro.push({ origen: p.origen, id: p.id, nombre: p.nombre, precio: p.precio, cantidad: 1, stock: p.stock });
  pintarCarro();
  aviso(`+ ${p.nombre}`);
}

const totalCarro = () => S.carro.reduce((s, x) => s + x.precio * x.cantidad, 0);
function pintarCarro() {
  const n = S.carro.reduce((s, x) => s + x.cantidad, 0);
  $("#carro-n").textContent = `${n} producto${n === 1 ? "" : "s"}`;
  $("#carro-total").textContent = dinero(totalCarro());
  $("#carro-barra").hidden = S.tab !== "vender" || !n;
  localStorage.setItem("sc.carro", JSON.stringify(S.carro));
}

function hojaCobrar() {
  const metodos = [...(S.yo.metodos?.fijos || ["Efectivo", "Nequi", "Nu", "Bancolombia"]), ...(S.yo.metodos?.otros || []).slice(0, 4)];
  abrirHoja(`<h2>Cobrar</h2>
    <ul class="lista" id="c-lineas"></ul>
    <label>¿Cómo pagó?</label><div class="metodos">${metodos.map((m) => `<button data-met="${esc(m)}" class="${S.metodo === m ? "activo" : ""}">${esc(m)}</button>`).join("")}</div>
    <label for="c-desc">Descuento (opcional)</label><input id="c-desc" inputmode="numeric" placeholder="$0">
    <div class="tarjeta"><span class="meta">Total</span><div class="grande-num" id="c-total"></div></div>
    <button class="grande necesita-red" id="c-vender">Vender</button>
    <button class="sec grande" style="margin-top:8px" id="c-vaciar">Vaciar carrito</button>`);
  const lineas = (S.lineasCobro = () => {
    $("#c-lineas").innerHTML = S.carro.map((x, i) => `<li class="${x.stock != null && x.stock < x.cantidad ? "agotado" : ""}"><div class="n"><b>${esc(x.nombre)}</b>
      <span class="${x.stock != null && x.stock < x.cantidad ? "mal-t" : ""}">${x.stock == null ? "" : x.stock < 1 ? "Ya no queda: quítalo" : x.stock < x.cantidad ? `Solo ${x.stock === 1 ? "queda 1" : `quedan ${x.stock}`}` : `Quedan ${x.stock}`}</span></div>
      <div class="cant"><button class="sec" data-menos="${i}">−</button><b>${x.cantidad}</b><button class="sec" data-mas="${i}">+</button>
      <input inputmode="numeric" data-precio="${i}" value="${x.precio}" aria-label="Precio"></div></li>`).join("");
    const desc = Number(String($("#c-desc").value).replace(/\D/g, "")) || 0;
    $("#c-total").textContent = dinero(totalCarro() - desc);
  });
  lineas();
  $("#hoja").oninput = (e) => {
    const i = e.target.dataset.precio;
    if (i != null) { S.carro[i].precio = Number(String(e.target.value).replace(/\D/g, "")) || 0; pintarCarro(); }
    const desc = Number(String($("#c-desc").value).replace(/\D/g, "")) || 0;
    $("#c-total").textContent = dinero(totalCarro() - desc);
  };
  $("#hoja").onclick = async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.met) { S.metodo = b.dataset.met; $$("[data-met]").forEach((x) => x.classList.toggle("activo", x === b)); }
    if (b.dataset.menos != null) { const x = S.carro[b.dataset.menos]; if (--x.cantidad < 1) S.carro.splice(b.dataset.menos, 1); pintarCarro(); if (!S.carro.length) return cerrarHoja(); lineas(); }
    if (b.dataset.mas != null) { const x = S.carro[b.dataset.mas]; if (x.stock != null && x.cantidad >= x.stock) return aviso(x.stock === 1 ? "Solo queda 1" : `Solo quedan ${x.stock}`, true); x.cantidad++; pintarCarro(); lineas(); }
    if (b.id === "c-vaciar") { S.carro = []; pintarCarro(); cerrarHoja(); }
    if (b.id === "c-vender") vender(b);
  };
  pintarRed();
}

async function vender(boton) {
  if (!S.metodo) return aviso("Elige cómo pagó", true);
  boton.disabled = true; boton.textContent = "Registrando…";
  const uid = S.uidVenta || (S.uidVenta = nuevoUid());   // si se reintenta esta misma venta, mismo uid
  const descuento = Number(String($("#c-desc").value).replace(/\D/g, "")) || 0;
  const r = await escribir("/api/v1/vender", { items: S.carro.map(({ origen, id, precio, cantidad }) => ({ origen, id, precio, cantidad })), metodo: S.metodo, descuento }, uid);
  boton.disabled = false; boton.textContent = "Vender";
  if (!r.ok) {
    if (r.quedan != null || /queda/.test(r.error || "")) {   // el stock cambió: la próxima es otra venta, con el stock al día
      S.uidVenta = null;
      await buscarVender();
      for (const x of S.carro) { const p = (S.productos || []).find((y) => y.origen === x.origen && y.id === x.id); if (p) x.stock = p.stock; }
      if (S.lineasCobro && $("#c-lineas")) S.lineasCobro();
    }
    return aviso(r.error, true);
  }
  S.uidVenta = null;
  const metodo = S.metodo;
  S.carro = []; S.metodo = ""; pintarCarro();
  if (metodo !== "Efectivo") {
    abrirHoja(`<h2><span class="ok-t">${ico("check")}</span> Vendido ${dinero(r.total)}</h2><p>Pagó con <b>${esc(metodo)}</b>. ¿Le tomas foto al comprobante?</p>
      <div class="fila2"><button id="vc-foto">${ico("camera")} Tomar foto</button><button class="sec" id="vc-no">Ahora no</button></div>`);
    $("#vc-foto").onclick = () => tomarFoto({ titulo: `Comprobante · ${dinero(r.total)} · ${metodo}`, ruta: `/api/v1/comprobante?o=rapido&id=${r.id}`, grande: true });
    $("#vc-no").onclick = cerrarHoja;
  } else { cerrarHoja(); aviso(`✓ Vendido ${dinero(r.total)}`); }
  buscarVender();
}

// ------------------------------------------------------------------ REGISTRAR PRODUCTO
async function vistaRegistrar(modo = S.modoReg || "nuevo") {
  S.modoReg = modo;
  const dueno = S.yo.rol === "dueno";
  $("#vista").innerHTML = `<div class="seg"><button data-modo="nuevo" class="${modo === "nuevo" ? "activo" : ""}">Producto nuevo</button>
    <button data-modo="foto" class="${modo === "foto" ? "activo" : ""}">Ponerle foto a uno</button></div>
    ${modo === "nuevo" ? `
      <div class="tarjeta" style="text-align:center"><img id="r-prev" class="prev" hidden alt=""><button class="sec grande" id="r-foto">${ico("camera")} Tomar foto del producto</button></div>
      <label for="r-tipo">Qué es *</label><input id="r-tipo" placeholder="Vidrio antiespía, Estuche silicón…" autocomplete="off">
      <label for="r-refs">Para qué celulares (opcional)</label><input id="r-refs" placeholder="A15, A16, Redmi 13" autocomplete="off">
      <div class="fila2"><div><label for="r-precio">Precio de venta</label><input id="r-precio" inputmode="numeric" placeholder="$0"></div>
        <div><label for="r-cant">Cuántos hay</label><input id="r-cant" inputmode="numeric" placeholder="0"></div></div>
      ${dueno ? '<label for="r-costo">Costo (lo que te costó, opcional)</label><input id="r-costo" inputmode="numeric" placeholder="$0">' : ""}
      <button class="grande necesita-red" id="r-ok" style="margin-top:16px">Registrar producto</button>
      <p class="meta">Queda en el inventario del PC a tu nombre. Si no pones cuántos hay, queda sin stock.</p>`
    : `<div class="buscar"><input type="search" id="r-q" placeholder="Buscar el producto…" autocomplete="off"></div><ul class="lista" id="r-lista"></ul>`}`;
  $$("[data-modo]").forEach((b) => (b.onclick = () => vistaRegistrar(b.dataset.modo)));
  if (modo === "nuevo") {
    $("#r-foto").onclick = () => elegirFoto(1280).then((blob) => { if (!blob) return; S.fotoNueva = blob; $("#r-prev").src = URL.createObjectURL(blob); $("#r-prev").hidden = false; $("#r-foto").innerHTML = ico("camera") + " Repetir foto"; });
    $("#r-ok").onclick = registrarProducto;
  } else {
    $("#r-q").addEventListener("input", () => { clearTimeout(vistaRegistrar.t); vistaRegistrar.t = setTimeout(buscarParaFoto, 220); });
    buscarParaFoto();
  }
  pintarRed();
}

async function registrarProducto() {
  const tipo = $("#r-tipo").value.trim();
  if (!tipo) { $("#r-tipo").focus(); return aviso("Escribe qué es el producto", true); }
  const num = (s) => String($(s)?.value || "").replace(/\D/g, "");
  const b = $("#r-ok"); b.disabled = true; b.textContent = "Registrando…";
  const uid = S.uidProd || (S.uidProd = nuevoUid());
  const r = await escribir("/api/v1/producto", { tipo, refs: $("#r-refs").value.split(",").map((x) => x.trim()).filter(Boolean),
    precio: num("#r-precio"), cantidad: num("#r-cant"), costo: num("#r-costo") }, uid);
  b.disabled = false; b.textContent = "Registrar producto";
  if (!r.ok) { if (!/conexión/i.test(r.error)) S.uidProd = null; return aviso(r.error, true); }
  S.uidProd = null;
  if (S.fotoNueva) {
    const f = await escribir(`/api/v1/foto?id=${r.id}`, S.fotoNueva);
    if (!f.ok) aviso(`Producto registrado, pero la foto no llegó: ${f.error}. Súbela en «Ponerle foto a uno».`, true);
  }
  S.fotoNueva = null;
  aviso(`✓ «${r.nombre}» registrado en el PC`);
  vistaRegistrar("nuevo");
}

async function buscarParaFoto() {
  const r = await leer("/api/v1/productos?q=" + encodeURIComponent($("#r-q")?.value || "")).catch(() => null);
  if (!$("#r-lista")) return;
  const ps = (r?.d.productos || []).filter((p) => p.origen === "principal");
  S.paraFoto = ps;
  $("#r-lista").innerHTML = ps.map((p, i) => `<li>${fotoHTML(p.foto, p.icono, p.tipo || p.nombre)}<div class="n"><b>${esc(p.nombre)}</b><span>${p.foto ? "Ya tiene foto" : "Sin foto"}</span></div>
    <button class="${p.foto ? "sec" : ""} necesita-red" data-pf="${i}">${ico("camera")} ${p.foto ? "Cambiar" : "Foto"}</button></li>`).join("") || '<li class="vacio">No hay productos con eso.</li>';
  cargarFotos($("#r-lista"));
  pintarRed();
}

// ------------------------------------------------------------------ EL MES (dueño)
async function vistaMes() {
  cargando();
  const r = await leer("/api/v1/mes").catch((e) => (aviso(e.message, true), null));
  if (S.tab !== "mes") return;
  if (!r) return sinDatos();
  const m = r.d;
  const max = Math.max(1, ...m.dias.map((d) => Math.max(d.plan, d.vendido)));
  const w = 100 / m.dias.length;
  const barras = m.dias.map((d, i) => {
    const hv = (d.vendido / max) * 130, hp = (d.plan / max) * 130;
    return `<rect x="${i * w + w * 0.15}" y="${140 - hp}" width="${w * 0.7}" height="${hp}" rx="1" fill="currentColor" opacity=".13"/>
      <rect x="${i * w + w * 0.15}" y="${140 - hv}" width="${w * 0.7}" height="${hv}" rx="1" fill="var(--a)"/>`;
  }).join("");
  $("#vista").innerHTML = `
    <div class="tarjeta"><span class="meta">${esc(m.etiqueta)} · meta ${dinero(m.meta)}</span>
      <div class="grande-num">${dinero(m.vendido)}</div>
      <div class="barra-av"><i style="width:${Math.min(100, m.avance)}%"></i></div>
      <span class="meta">${m.avance}% de la meta · faltan ${dinero(m.falta)}</span></div>
    <div class="kpis">
      <div class="kpi"><span>Ganancia</span><b class="ok-t">${dinero(m.ganancia)}</b>${m.margen != null ? `<span>${m.margen}% de margen</span>` : ""}</div>
      <div class="kpi"><span>Hay que vender por día</span><b>${dinero(m.por_dia_necesario)}</b><span>${m.dias_restantes} días quedan</span></div>
      <div class="kpi"><span>Ritmo: promedio por día</span><b>${dinero(m.promedio_dia)}</b></div>
      <div class="kpi"><span>Si sigues así, cierras en</span><b>${dinero(m.proyeccion)}</b></div>
    </div>
    <div class="tarjeta"><b>Cada día</b> <span class="meta">· azul lo vendido, gris lo que tocaba</span>
      <svg class="grafica" viewBox="0 0 100 140" preserveAspectRatio="none" role="img" aria-label="Ventas de cada día del mes">${barras}</svg></div>
    ${m.consejos.map((c) => `<div class="tarjeta"><b>${esc(c.t)}</b><p class="meta" style="margin:4px 0 0">${esc(c.d)}</p></div>`).join("")}
    ${pie(r)}`;
}

// ------------------------------------------------------------------ FACTURAS Y PROVEEDORES (dueño)
async function vistaFacturas() {
  cargando();
  const r = await leer("/api/v1/facturas").catch((e) => (aviso(e.message, true), null));
  if (S.tab !== "facturas") return;
  if (!r) return sinDatos();
  const f = r.d;
  S.facturas = f;
  const cuando = (dias) => (dias < 0 ? `<span class="estado vencida">venció hace ${-dias} día${dias === -1 ? "" : "s"}</span>` : dias === 0 ? '<span class="estado pronto">vence hoy</span>'
    : dias <= 3 ? `<span class="estado pronto">vence en ${dias} día${dias === 1 ? "" : "s"}</span>` : `<span class="estado al_dia">en ${dias} días</span>`);
  $("#vista").innerHTML = `
    <div class="kpis"><div class="kpi"><span>Se les debe</span><b>${dinero(f.debe_total)}</b></div>
      <div class="kpi"><span>Vencido</span><b class="${f.vencido ? "mal-t" : ""}">${dinero(f.vencido)}</b></div>
      <div class="kpi"><span>Compras de ${esc(f.etiqueta)}</span><b>${dinero(f.invertido)}</b></div></div>
    ${f.grupos.map((g) => `<div class="tarjeta"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><b>${esc(g.proveedor)}</b>${cuando(g.dias)}</div>
      <span class="meta">Pagar hasta el ${esc(fechaTxt(g.fecha_pago))} · ${dinero(g.total)}</span>
      <ul class="lista">${g.facturas.map((x) => `<li><div class="n"><b>${esc(x.descripcion)}</b><span>${esc(fechaTxt(x.fecha))}${x.numero ? " · #" + esc(x.numero) : ""} · debe ${dinero(x.debe)}</span></div>
        <div style="display:flex;gap:6px">${x.foto ? `<button class="sec" data-verfoto="${esc(x.foto)}" aria-label="Ver foto">${ico("image")}</button>` : `<button class="sec necesita-red" data-ffoto="${x.id}" aria-label="Tomar foto">${ico("camera")}</button>`}
        <button class="necesita-red" data-fpagar="${x.id}">Pagar</button></div></li>`).join("")}</ul></div>`).join("") || '<p class="vacio">No se le debe nada a ningún proveedor.</p>'}
    ${f.recientes.length ? `<h3>Facturas de ${esc(f.etiqueta)}</h3><ul class="lista">${f.recientes.map((x) => `<li><div class="n"><b>${esc(x.proveedor)} · ${dinero(x.total)}</b><span>${esc(x.descripcion)} · ${esc(fechaTxt(x.fecha))}</span></div>
      ${x.foto ? `<button class="sec" data-verfoto="${esc(x.foto)}" aria-label="Ver foto">${ico("image")}</button>` : `<button class="sec necesita-red" data-ffoto="${x.id}" aria-label="Tomar foto">${ico("camera")}</button>`}</li>`).join("")}</ul>` : ""}
    ${pie(r)}`;
  pintarRed();
}

function hojaPagarFactura(id) {
  const x = S.facturas.grupos.flatMap((g) => g.facturas.map((f) => ({ ...f, proveedor: g.proveedor }))).find((f) => f.id === id);
  if (!x) return;
  hojaPago(`Pagar a ${x.proveedor}`, `${x.descripcion} · debe ${dinero(x.debe)}`, x.debe, false, async (monto, metodo, _foto, uid) => {
    const r = await escribir("/api/v1/pagar-factura", { id, monto: monto === x.debe ? null : monto, metodo }, uid);
    if (r.ok) { aviso(`✓ Pago de ${dinero(r.pagado)} registrado`); vistaFacturas(); }
    return r;
  });
}

// ------------------------------------------------------------------ DEUDAS Y GASTOS FIJOS (dueño)
async function vistaDeudas() {
  cargando();
  const r = await leer("/api/v1/deudas").catch((e) => (aviso(e.message, true), null));
  if (S.tab !== "deudas") return;
  if (!r) return sinDatos();
  const ahora = Date.now();
  const deudas = r.d.deudas.map(deudaDeLaBase);
  const plan = planDePago(deudas, ahora);
  const [a, mm] = r.d.mes.desde.split("-").map(Number);
  const pagadas = pagadoEntre(deudas, new Date(a, mm - 1, 1).getTime(), new Date(a, mm, 1).getTime());
  const queda = r.d.mes.vendido - r.d.mes.mercancia - r.d.mes.gastos - pagadas;
  const c = consejoDeudas(plan, queda);
  S.deudas = deudas;
  const orden = { vencida: 0, pronto: 1, al_dia: 2, pagada: 3, pausada: 4 };
  const lista = deudas.map((d) => ({ d, e: estadoDeuda(d, ahora) })).sort((x, y) => orden[x.e.estado] - orden[y.e.estado] || (x.e.vence || Infinity) - (y.e.vence || Infinity));
  const nombreEstado = (e) => ({ vencida: "Vencida", pronto: e.dias === 0 ? "Vence hoy" : `En ${e.dias} día${e.dias === 1 ? "" : "s"}`, al_dia: "Al día", pagada: "Pagada", pausada: "Pausada" }[e.estado]);
  $("#vista").innerHTML = `
    <div class="tarjeta"><span class="meta">Para pagar lo de los próximos 30 días</span>
      <div class="grande-num">${c.alcanza ? '<span class="ok-t">Alcanza ✓</span>' : dinero(c.metaDia) + '<span class="meta" style="font-size:16px"> por día</span>'}</div>
      <span class="meta">${c.faltaVencido ? `<b class="mal-t">Paga ya lo vencido: ${dinero(plan.vencido)}.</b> ` : ""}Total por pagar: ${dinero(plan.total)} · este mes te queda ${dinero(queda)}</span></div>
    <ul class="lista">${lista.map(({ d, e }) => `<li><div class="n"><b>${esc(d.nombre)}</b>
      <span><span class="estado ${e.estado}">${nombreEstado(e)}</span> ${e.falta ? `· falta ${dinero(e.falta)}` : ""}${e.vence ? " · " + new Date(e.vence).toLocaleDateString("es-CO", { day: "numeric", month: "short" }) : ""}</span></div>
      ${e.falta ? `<button class="necesita-red" data-dpagar="${d.id}">Pagar</button>` : ""}</li>`).join("") || '<li class="vacio">No hay deudas ni gastos fijos anotados. Se anotan en el PC.</li>'}</ul>
    ${pie(r)}`;
  pintarRed();
}

function hojaPagarDeuda(id) {
  const d = S.deudas.find((x) => x.id === id);
  const e = d && estadoDeuda(d);
  if (!e?.falta) return;
  hojaPago(`Pagar «${d.nombre}»`, `${e.periodo === "unica" ? "Pago único" : "Mes " + e.periodo} · falta ${dinero(e.falta)}`, e.falta, true, async (monto, metodo, fotoB64, uid) => {
    const r = await escribir("/api/v1/pagar-deuda", { id, monto, periodo: e.periodo, metodo, foto: fotoB64 || "" }, uid);
    if (r.ok) { aviso(r.abono ? `✓ Abono de ${dinero(r.monto)} · faltan ${dinero(r.falta)}` : `✓ Pago de ${dinero(r.monto)} registrado`); vistaDeudas(); }
    return r;
  });
}

/** Hoja para registrar un pago (factura o deuda): monto, método y, si aplica, foto del comprobante. */
function hojaPago(titulo, sub, monto, conFoto, guardar) {
  let metodo = "Efectivo", fotoB64 = "";
  const uid = nuevoUid();
  const metodos = S.yo.metodos?.fijos || ["Efectivo", "Nequi", "Nu", "Bancolombia"];
  abrirHoja(`<h2>${esc(titulo)}</h2><p class="meta">${esc(sub)}</p>
    <label for="p-monto">Cuánto pagas</label><input id="p-monto" inputmode="numeric" value="${Math.round(monto)}">
    <label>Con qué</label><div class="metodos">${metodos.map((m) => `<button data-pm="${esc(m)}" class="${m === metodo ? "activo" : ""}">${esc(m)}</button>`).join("")}</div>
    ${conFoto ? '<img id="p-prev" class="prev" hidden alt=""><button class="sec grande" id="p-foto" style="margin-top:12px">${ico("camera")} Foto del comprobante (opcional)</button>' : ""}
    <button class="grande necesita-red" id="p-ok" style="margin-top:14px">Registrar pago</button>`);
  $("#hoja").onclick = async (ev) => {
    const b = ev.target.closest("button"); if (!b) return;
    if (b.dataset.pm) { metodo = b.dataset.pm; $$("[data-pm]").forEach((x) => x.classList.toggle("activo", x === b)); }
    if (b.id === "p-foto") {
      const blob = await elegirFoto(1600); if (!blob) return;
      fotoB64 = await new Promise((ok) => { const fr = new FileReader(); fr.onload = () => ok(fr.result); fr.readAsDataURL(blob); });
      $("#p-prev").src = URL.createObjectURL(blob); $("#p-prev").hidden = false; b.innerHTML = ico("camera") + " Repetir foto";
    }
    if (b.id === "p-ok") {
      const v = Number(String($("#p-monto").value).replace(/\D/g, ""));
      if (!v) return aviso("Escribe cuánto pagas", true);
      b.disabled = true; b.textContent = "Registrando…";
      const r = await guardar(v, metodo, fotoB64, uid);
      b.disabled = false; b.textContent = "Registrar pago";
      if (r.ok) cerrarHoja(); else aviso(r.error, true);
    }
  };
  pintarRed();
}

// ------------------------------------------------------------------ AVISOS
async function vistaAvisos() {
  cargando();
  const r = await leer("/api/v1/avisos").catch((e) => (aviso(e.message, true), null));
  if (S.tab !== "avisos") return;
  if (!r) return sinDatos();
  const a = r.d, items = [];
  if (a.proveedores?.length) items.push(`<h3>Proveedores por pagar</h3><ul class="lista">${a.proveedores.map((g) => `<li><div class="n"><b>${esc(g.proveedor)}</b><span>${g.dias < 0 ? `venció hace ${-g.dias} días` : g.dias === 0 ? "vence hoy" : "vence mañana"}</span></div><div class="der">${dinero(g.total)}</div></li>`).join("")}</ul>`);
  if (a.deudas_fijas) {
    const ds = a.deudas_fijas.map(deudaDeLaBase).map((d) => ({ d, e: estadoDeuda(d) })).filter(({ e }) => ["vencida", "pronto"].includes(e.estado));
    if (ds.length) items.push(`<h3>Deudas y gastos fijos</h3><ul class="lista">${ds.map(({ d, e }) => `<li class="tocable" data-ir="deudas"><div class="n"><b>${esc(d.nombre)}</b><span><span class="estado ${e.estado}">${e.estado === "vencida" ? "Vencida" : e.dias === 0 ? "Vence hoy" : `En ${e.dias} días`}</span></span></div><div class="der">${dinero(e.falta)}</div></li>`).join("")}</ul>`);
  }
  if (a.bajo_stock.length) items.push(`<h3>Se está acabando</h3><ul class="lista">${a.bajo_stock.map((p) => `<li><div class="n"><b>${esc(p.nombre)}</b><span>Mínimo ${p.stock_min}</span></div><div class="der"><b class="${p.stock < 1 ? "mal-t" : "av-t"}">${p.stock < 1 ? "Agotado" : `Quedan ${p.stock}`}</b></div></li>`).join("")}</ul>`);
  if (a.conseguir.length) items.push(`<h3>Productos por conseguir</h3><ul class="lista">${a.conseguir.map((x) => `<li><div class="n"><b>${esc(x.texto)}</b><span>${esc(x.nota || "")}</span></div></li>`).join("")}</ul>`);
  if (a.nuevos) items.push(`<div class="tarjeta alerta aviso-fila"><span class="ic">${ico("brillos")}</span><div>Hay <b>${a.nuevos}</b> producto${a.nuevos === 1 ? "" : "s"} nuevo${a.nuevos === 1 ? "" : "s"} vendido${a.nuevos === 1 ? "" : "s"} o registrado${a.nuevos === 1 ? "" : "s"} que falta pasar al inventario en el PC.</div></div>`);
  if (a.por_descontar) items.push(`<div class="tarjeta info aviso-fila"><span class="ic">${ico("package")}</span><div>Falta descontar del stock <b>${a.por_descontar}</b> unidad${a.por_descontar === 1 ? "" : "es"} vendida${a.por_descontar === 1 ? "" : "s"} (se hace en el PC).</div></div>`);
  $("#vista").innerHTML = (items.join("") || `<p class="vacio"><span class="ok-t">${ico("check")}</span> Todo en orden: no hay avisos.</p>`) + pie(r);
  const n = (a.proveedores?.length || 0) + a.bajo_stock.filter((p) => p.stock < 1).length;
  const badge = $("#badge-avisos"); if (badge) { badge.textContent = n; badge.hidden = !n; }
}

// ------------------------------------------------------------------ MÁS (dueño) y ESTE CELULAR
function vistaMas() {
  const p = S.yo.pestanas;
  $("#vista").innerHTML = `<h2>Más</h2><ul class="lista">
    ${["mes", "facturas", "deudas"].filter((k) => p.includes(k)).map((k) => `<li class="tocable" data-ir="${k}"><span class="foto-vacia" data-sec="${k}">${ico(PESTANA[k][0])}</span><div class="n"><b>${k === "facturas" ? "Facturas y proveedores" : k === "deudas" ? "Deudas y gastos fijos" : "El mes"}</b>
      <span>${{ mes: "Meta, avance, ganancia y ritmo", facturas: "Qué se debe y cuándo vence", deudas: "Arriendo, servicios, préstamos" }[k]}</span></div><span>›</span></li>`).join("")}
    <li class="tocable" id="mas-cel"><span class="foto-vacia" data-sec="cel">${ico("smartphone")}</span><div class="n"><b>Este celular</b><span>Conexión, usar de lejos, instalar</span></div><span>›</span></li></ul>`;
  $("#mas-cel").onclick = hojaEsteCelular;
}

function hojaEsteCelular() {
  const d = S.yo.direcciones || {};
  const aqui = location.origin;
  abrirHoja(`<h2>Este celular</h2>
    <p><b>${esc(S.yo.nombre)}</b> · ${esc(S.yo.rol_txt)}<br><span class="meta">Conectado a ${esc(S.yo.negocio)} · versión ${esc(S.yo.version)}</span></p>
    <div class="tarjeta"><b>Usar de lejos</b><p class="meta" style="margin:4px 0 8px">${d.lejos
      ? (aqui === d.lejos ? "Estás usando la dirección de lejos (Tailscale). Funciona también en la tienda." : "Con la app <b>Tailscale</b> prendida en este celular, abre la dirección de lejos una vez y agrégala a la pantalla de inicio.")
      : "Todavía no está lista: el PC necesita Tailscale. Pídeselo al dueño (en el PC: Celulares → De lejos)."}</p>
      ${d.lejos && aqui !== d.lejos ? `<a href="${esc(d.lejos)}/m#llave=${encodeURIComponent(S.token)}"><button class="grande">Abrir la dirección de lejos</button></a>` : ""}</div>
    <div class="tarjeta"><b>Instalar en la pantalla de inicio</b><p class="meta" style="margin:4px 0 0">iPhone: botón Compartir → «Agregar a inicio». Android: menú ⋮ → «Instalar app» o «Agregar a la pantalla principal».</p></div>
    <button class="sec grande" id="ec-cerrar">Cerrar</button>`);
  $("#ec-cerrar").onclick = cerrarHoja;
}

// ------------------------------------------------------------------ hojas, fotos y enlaces
function abrirHoja(html) {
  $("#hoja").innerHTML = html; $("#hoja").onclick = null; $("#hoja").oninput = null;
  $("#hoja").hidden = false; $("#hoja-fondo").hidden = false;
}
function cerrarHoja() { $("#hoja").hidden = true; $("#hoja-fondo").hidden = true; $("#hoja").innerHTML = ""; }

// Reduce la foto en el celular para que viaje rápido (y quede por debajo de 2 MB).
async function reducirFoto(file, maximo) {
  const bmp = await createImageBitmap(file);
  const k = Math.min(1, maximo / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  let blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.85));
  if (blob.size > 1.8 * 1024 * 1024) blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.6));
  return blob;
}

function elegirFoto(maximo = 1280) {
  return new Promise((ok) => {
    const inp = $("#camara");
    inp.value = "";
    inp.onchange = async () => {
      const f = inp.files[0];
      if (!f) return ok(null);
      try { ok(await reducirFoto(f, maximo)); } catch { aviso("No se pudo leer la foto", true); ok(null); }
    };
    inp.click();
  });
}

/** Toma una foto y la sube a `ruta` (comprobante o producto), mostrando la vista previa antes de enviar. */
async function tomarFoto({ titulo, ruta, grande = false, alTerminar }) {
  const blob = await elegirFoto(grande ? 1800 : 1280);
  if (!blob) return;
  const uid = nuevoUid();
  abrirHoja(`<h2>${esc(titulo)}</h2><img class="prev" src="${URL.createObjectURL(blob)}" alt="">
    <div class="fila2"><button class="sec" id="tf-otra">Repetir</button><button class="necesita-red" id="tf-ok">Enviar al PC</button></div>`);
  $("#tf-otra").onclick = () => tomarFoto({ titulo, ruta, grande, alTerminar });
  $("#tf-ok").onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Enviando…";
    const r = await escribir(ruta, blob, uid);
    e.target.disabled = false; e.target.textContent = "Enviar al PC";
    if (!r.ok) return aviso(r.error, true);
    cerrarHoja(); aviso("✓ Foto enviada al PC");
    alTerminar ? alTerminar() : S.tab === "hoy" && vistaHoy();
  };
  pintarRed();
}

function verFoto(nombre) {
  abrirHoja(`<img class="prev" data-foto="${esc(nombre)}" alt="" style="max-height:75vh"><button class="sec grande" id="vf-cerrar">Cerrar</button>`);
  cargarFotos($("#hoja"));
  $("#vf-cerrar").onclick = cerrarHoja;
}

/** Enlaces que trae el QR: #par=código, #foto=producto, #comp=venta, #llave=token (abrir de lejos). */
function abrirDesdeEnlace() {
  const h = new URLSearchParams(location.hash.slice(1));
  if (!h.toString()) return false;
  history.replaceState(null, "", location.pathname);   // recargar no lo repite y la llave no queda a la vista
  if (h.get("foto")) {
    irA("registrar");
    tomarFoto({ titulo: "Foto del producto", ruta: `/api/v1/foto?id=${+h.get("foto")}`, alTerminar: () => vistaRegistrar("foto") });
    return true;
  }
  const comp = h.get("comp");
  if (comp && /^(rapido|principal)-\d+$/.test(comp)) {
    const [o, id] = comp.split("-");
    irA("hoy");
    tomarFoto({ titulo: `Comprobante de la venta #${id}`, ruta: `/api/v1/comprobante?o=${o}&id=${id}`, grande: true });
    return true;
  }
  return false;
}

// pulso: ventas nuevas y el comprobante que pide el PC
async function pulso() {
  if (!S.token || document.hidden) return;
  try {
    const p = await pedir("/api/v1/pulso", { espera: 6000 });
    if (S.version !== null && p.version !== S.version && S.tab === "hoy") vistaHoy();
    S.version = p.version;
    if (p.tema) temaCelular(p.tema, true);   // si cambian el tema en el PC, el celular lo sigue
    mostrarPedido(p.pedido);
    if (p.app && S.yo && p.app !== S.yo.version) registrarSW.reg?.update().catch(() => {});   // el PC se actualizó
    recargarSiSePuede();
  } catch { /* sin conexión: ya se avisa arriba */ }
}

function mostrarPedido(p) {
  if (!p || p.n === S.pedidoVisto) { $("#pedido").hidden = true; return; }
  $("#pedido-det").textContent = `${p.origen === "rapido" ? "Venta" : "Venta"} #${p.id} · ${dinero(p.total)} · ${p.metodo}`;
  $("#pedido").hidden = false;
  $("#pedido-si").onclick = () => { S.pedidoVisto = p.n; $("#pedido").hidden = true; tomarFoto({ titulo: `Comprobante · ${dinero(p.total)} · ${p.metodo}`, ruta: `/api/v1/comprobante?o=${p.origen}&id=${p.id}`, grande: true }); };
  $("#pedido-no").onclick = () => { S.pedidoVisto = p.n; $("#pedido").hidden = true; };
}

// ------------------------------------------------------------------ eventos
$("#pestanas").addEventListener("click", (e) => { const b = e.target.closest("button[data-tab]"); if (b) irA(b.dataset.tab); });
$("#vista").addEventListener("click", (e) => {
  const li = e.target.closest("[data-ir]"); if (li) return irA(li.dataset.ir);
  const b = e.target.closest("button");
  if (b?.dataset.comp) {
    const v = (S.ultimas || []).find((x) => x.clave === b.dataset.comp);
    if (v) tomarFoto({ titulo: `Comprobante · ${dinero(v.total)} · ${v.metodo}`, ruta: `/api/v1/comprobante?o=${v.origen}&id=${v.id}`, grande: true });
    return;
  }
  if (b?.dataset.pf != null) { const p = S.paraFoto[b.dataset.pf]; return tomarFoto({ titulo: p.nombre, ruta: `/api/v1/foto?id=${p.id}`, alTerminar: buscarParaFoto }); }
  if (b?.dataset.fpagar) return hojaPagarFactura(+b.dataset.fpagar);
  if (b?.dataset.ffoto) return tomarFoto({ titulo: "Foto de la factura", ruta: `/api/v1/factura-foto?id=${b.dataset.ffoto}`, grande: true, alTerminar: vistaFacturas });
  if (b?.dataset.verfoto) return verFoto(b.dataset.verfoto);
  if (b?.dataset.dpagar) return hojaPagarDeuda(+b.dataset.dpagar);
  const p = e.target.closest("#v-lista li[data-i]");
  if (p) agregarAlCarro(S.productos[+p.dataset.i]);
});
$("#carro-abrir").onclick = hojaCobrar;
// onda al tocar un botón, como en el PC
document.addEventListener("pointerdown", (e) => {
  const b = e.target.closest("button"); if (!b || b.disabled) return;
  const r = b.getBoundingClientRect(), d = Math.max(r.width, r.height), o = document.createElement("span");
  o.className = "onda"; o.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
  b.appendChild(o); setTimeout(() => o.remove(), 650);
});
$("#hoja-fondo").onclick = cerrarHoja;
$("#cab-red").onclick = () => { if (S.yo) hojaEsteCelular(); };
$("#par-ok").onclick = () => emparejar($("#par-codigo").value);
$("#par-codigo").addEventListener("keydown", (e) => e.key === "Enter" && emparejar(e.target.value));
window.addEventListener("online", pulso);
window.addEventListener("hashchange", () => {   // un QR nuevo con la página ya abierta
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("par")) { history.replaceState(null, "", location.pathname); $("#par-codigo").value = h.get("par"); emparejar(h.get("par")); }
  else if (S.token) abrirDesdeEnlace();
});
document.addEventListener("visibilitychange", () => { if (!document.hidden) { pulso(); if (S.tab === "hoy") vistaHoy(); } });
setInterval(pulso, 5000);

/** Guarda la app en el celular (solo en la dirección segura, https). Si llega una versión nueva, se recarga
 * cuando no se está vendiendo ni escribiendo. */
function registrarSW() {
  if (!("serviceWorker" in navigator) || !window.isSecureContext) return;
  const habiaUna = !!navigator.serviceWorker.controller;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!habiaUna) return;   // la primera vez solo se guardó la app: no hace falta recargar
    S.nuevaVersion = true;
    recargarSiSePuede();
  });
  navigator.serviceWorker.register("/sw.js").then((reg) => { registrarSW.reg = reg; }).catch(() => {});
}

/** Abierta por el Wi-Fi (http), la app no puede abrir sin el PC. Si este celular llega a la dirección de
 * Tailscale (https, no cambia), se ofrece pasarse a ella: allá abre siempre, aunque el PC esté apagado. */
async function ofrecerDireccionSegura() {
  const lejos = S.yo?.direcciones?.lejos;
  if (location.protocol !== "http:" || !lejos || localStorage.getItem("sc.segura.no") === new Date().toDateString()) return;
  const ctl = new AbortController(); setTimeout(() => ctl.abort(), 4000);
  const llega = await fetch(lejos + "/api/v1/hola", { signal: ctl.signal, cache: "no-store" }).then((r) => r.ok).catch(() => false);
  if (!llega) return;
  const b = $("#segura");
  b.innerHTML = `<b>Que la app abra aunque el PC esté apagado</b><span>Este celular tiene Tailscale: usa la dirección segura, que sirve en la tienda y de lejos.</span>
    <div class="fila2"><button id="segura-si">Cambiar</button><button class="sec" id="segura-no">Ahora no</button></div>`;
  b.hidden = false;
  $("#segura-si").onclick = () => { location.href = `${lejos}/m#llave=${encodeURIComponent(S.token)}`; };
  $("#segura-no").onclick = () => { localStorage.setItem("sc.segura.no", new Date().toDateString()); b.hidden = true; };
}

(async function inicio() {
  registrarSW();   // primero: también la primera vez (al emparejar), para que la próxima abra sin el PC
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("llave")) {   // vino desde «Abrir la dirección de lejos»: la llave pasa a esta dirección
    S.token = h.get("llave"); localStorage.setItem("sc.token", S.token);
    history.replaceState(null, "", location.pathname);
  }
  try { S.carro = JSON.parse(localStorage.getItem("sc.carro") || "[]"); } catch { S.carro = []; }
  if (h.get("par")) {   // código nuevo: (re)conecta este celular aunque ya tuviera una llave
    history.replaceState(null, "", location.pathname);
    $("#emparejar").hidden = false; $("#par-codigo").value = h.get("par");
    return emparejar(h.get("par"));
  }
  if (!S.token) { $("#emparejar").hidden = false; return; }
  await arrancar();
  pintarCarro();
  pulso();
})();
