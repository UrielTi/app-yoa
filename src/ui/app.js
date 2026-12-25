/* Inventario — interfaz reactiva.
 * Un pequeño "store": cada cambio de datos llama a refrescar(), que vuelve a
 * pedir la info al backend y re-pinta la vista actual. Los buscadores filtran
 * mientras escribes.
 *
 * Modelo: TIPO de producto ("Vidrio antiespía") → PRODUCTOS, cada uno con las
 * REFERENCIAS que le sirven (A12, G22…), su stock y su precio. */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const dinero = (n) => "$" + Number(n || 0).toLocaleString("es-CO", { maximumFractionDigits: 2 });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fechaCorta = (iso) => new Date(iso).toLocaleString("es-CO", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const hoyISO = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const norm = (s) => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
let api;

// ------------------------------------------------------------------ estado
const estado = {
  vista: "inicio",
  productos: [],
  tipos: [],
  refs: [],
  qProd: "",
  qHist: "",
  regPeriodo: "mes",
  regFecha: null,
  qReg: "",
  carrito: [], // {id, nombre, cantidad, precio, stock}
  fichaId: null,
  metodo: null, // método de pago elegido para la venta en curso
  periodo: "dia",
  fechaRef: hoyISO(),
};

function aviso(msg, mal = false) {
  const a = $("#aviso");
  a.textContent = msg;
  a.className = "ver" + (mal ? " mal" : "");
  clearTimeout(aviso.t);
  aviso.t = setTimeout(() => (a.className = ""), 2600);
}

/* Preferencias guardadas por el backend (sobreviven al cerrar la app). */
const pref = (k) => estado.prefs?.[k] ?? null;
function ponerPref(k, v) {
  estado.prefs = { ...estado.prefs };
  if (v === null || v === undefined) delete estado.prefs[k]; else estado.prefs[k] = v;
  api.guardar_preferencia(k, v ?? null);
}

function debounce(fn, ms = 150) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

/* Subraya en `texto` las partes que coinciden con las palabras buscadas
 * (sin importar mayúsculas ni tildes). Devuelve HTML seguro. */
function resaltar(texto, q) {
  texto = String(texto ?? "");
  const tokens = norm(q).split(/\s+/).filter(Boolean);
  if (!tokens.length) return esc(texto);
  const chars = [...texto];
  let plano = "";
  const mapa = [];
  chars.forEach((c, i) => { for (const ch of norm(c)) { plano += ch; mapa.push(i); } });
  const marca = new Array(chars.length).fill(false);
  for (const t of tokens) {
    for (let k = plano.indexOf(t); k !== -1; k = plano.indexOf(t, k + 1)) {
      // igual que el buscador: al inicio de una palabra, y los números completos («17» no en «170»)
      if (k > 0 && /[a-z0-9]/.test(plano[k - 1])) continue;
      if (/\d$/.test(t) && /\d/.test(plano[k + t.length] || "")) continue;
      for (let j = k; j < k + t.length; j++) marca[mapa[j]] = true;
    }
  }
  let out = "", dentro = false;
  chars.forEach((c, i) => {
    if (marca[i] !== dentro) { out += marca[i] ? '<u class="hl">' : "</u>"; dentro = marca[i]; }
    out += esc(c);
  });
  return out + (dentro ? "</u>" : "");
}

const fotoHTML = (p) => p.foto && estado.movil?.ok
  ? `<img class="thumb" src="${estado.movil.base}/fotos/${p.foto}?t=${estado.movil.token}" alt="${esc((p.tipo || p.nombre || "") + (p.refs?.length ? " · " + p.refs.join(", ") : ""))}">`
  : '<div class="thumb vacia"></div>';

const dispHTML = (p) => p.stock <= 0 ? `<span class="disp no">Agotado</span>`
  : p.stock <= p.stock_min ? `<span class="disp poco">Quedan ${p.stock}</span>`
  : `<span class="disp si">${p.stock} disponibles</span>`;

/* Ubicación física: letra = columna (izq. a der.), número = piso (1 arriba). Ej.: B2, H9. */
// «B2» = mesa (columna B, piso 2) · «#1-A1» = vitrina 1, columna A, piso 1
function partesUbic(u = "") {
  const m = /^(?:#(\d+)-)?([A-Z]+)(\d+)$/.exec(u) || [];
  return { vitrina: m[1] || "", pos: (m[2] || "") + (m[3] || ""), col: m[2] || "", piso: m[3] || "" };
}
const tituloUbic = (u) => { const x = partesUbic(u); return `${x.vitrina ? `Vitrina ${x.vitrina}, ` : ""}columna ${x.col}, piso ${x.piso}`; };
const ubicTexto = (u, q = "") => { const x = partesUbic(u); return x.vitrina ? `<b class="vit">#${x.vitrina}</b>-${resaltar(x.pos, q)}` : resaltar(u, q); };
const ubicHTML = (p, q = "") => p.ubicacion
  ? `<span class="ubic" title="Ubicación: ${esc(tituloUbic(p.ubicacion))}">${ico("map-pin")} ${ubicTexto(p.ubicacion, q)}</span>`
  : `<span class="ubic vacia" title="Sin ubicación asignada">${ico("map-pin")} —</span>`;

const refsHTML = (p, q = "", sep = " · ") =>
  p.refs.length ? p.refs.map((r) => resaltar(r, q)).join(sep) : '<i class="meta">sin referencias</i>';

/* Agrupa productos por tipo conservando el orden (el backend ya los ordena por tipo). */
// Icono del tipo de producto: el elegido, o uno sugerido por el nombre, o una caja genérica.
const tipoIco = (icono, nombre, clase = "tipo") => ico(icono || iconoSugerido(nombre) || "package", clase);

// Pone el icono de Lucide en los elementos estáticos con data-ico="nombre".
function ponerIconos(raiz = document) {
  raiz.querySelectorAll("[data-ico]").forEach((el) => {
    if (!el.querySelector(":scope > svg.ico")) el.insertAdjacentHTML("afterbegin", ico(el.dataset.ico));
  });
}

/* Selector de icono para un tipo: botón con el icono actual que abre una cuadrícula. */
function selectorIcono(contenedor, inicial, alCambiar) {
  let valor = inicial || "";
  contenedor.innerHTML = `<button type="button" class="btn-icono" title="Elegir icono del tipo"></button>
    <div class="paleta" hidden>
      <div class="paleta-grid">${CATALOGO_TIPOS.map(([k, n]) => `<button type="button" data-k="${k}" title="${esc(n)}">${ico(k)}</button>`).join("")}</div>
      <div class="paleta-pie"><span class="meta" data-nombre>Elige un icono</span><button type="button" class="link" data-k="">Sin icono</button></div>
    </div>`;
  const btn = contenedor.querySelector(".btn-icono"), pal = contenedor.querySelector(".paleta");
  (contenedor.closest(".campo") || contenedor).appendChild(pal); // se despliega debajo del campo, sin recortarse
  const pintar = () => {
    btn.innerHTML = valor ? ico(valor) : ico("smile-plus");
    btn.classList.toggle("vacio", !valor);
    btn.title = valor ? `Icono: ${NOMBRE_ICONO[valor] || valor} (clic para cambiar)` : "Elegir icono del tipo";
    pal.querySelectorAll("[data-k]").forEach((b) => b.classList.toggle("activo", b.dataset.k === valor && !!valor));
  };
  btn.onclick = () => { pal.hidden = !pal.hidden; };
  pal.addEventListener("mouseover", (e) => {
    const b = e.target.closest("[data-k]");
    if (b) pal.querySelector("[data-nombre]").textContent = b.dataset.k ? NOMBRE_ICONO[b.dataset.k] : "Sin icono";
  });
  pal.addEventListener("click", (e) => {
    const b = e.target.closest("[data-k]");
    if (!b) return;
    valor = b.dataset.k; pal.hidden = true; pintar(); alCambiar?.(valor, true);
  });
  pintar();
  return { get valor() { return valor; }, poner(v) { valor = v || ""; pintar(); } };
}

function agrupar(ps) {
  const grupos = new Map();
  for (const p of ps) {
    if (!grupos.has(p.tipo_id)) grupos.set(p.tipo_id, { tipo: p.tipo, icono: p.icono, categoria: p.categoria, items: [] });
    grupos.get(p.tipo_id).items.push(p);
  }
  return [...grupos.values()];
}

/* Listas para autocompletar: tipos, categorías y referencias ya usadas. */
async function cargarListas() {
  const [tipos, refs, metodos] = await Promise.all([api.listar_tipos(), api.listar_referencias(), api.metodos_pago()]);
  $("#lista-metodos").innerHTML = metodos.otros.map((m) => `<option value="${esc(m)}">`).join("");
  estado.tipos = tipos;
  estado.refs = refs;
  const opts = (xs) => xs.map((x) => `<option value="${esc(x)}">`).join("");
  $("#lista-tipos").innerHTML = opts(tipos.map((t) => t.nombre));
  $("#lista-cats").innerHTML = opts([...new Set(tipos.map((t) => t.categoria).filter(Boolean))]);
  $("#lista-refs").innerHTML = opts(refs);
}

/* Editor de etiquetas de referencias: chips con ✕ y un campo "+ añadir referencia".
 * `agregar`/`quitar` (opcionales) guardan en el backend; sin ellos solo edita la lista local. */
function chipEditor(el, refs, { agregar, quitar } = {}) {
  const pintar = () => {
    el.innerHTML = refs.map((r, i) =>
      `<span class="chip-ref">${esc(r)}<button type="button" data-q="${i}" title="Quitar ${esc(r)}">${ico("x")}</button></span>`).join("") +
      `<input class="nueva-ref" list="lista-refs" placeholder="+ añadir referencia" autocomplete="off">`;
  };
  const anadir = async (inp) => {
    const v = inp.value.trim().replace(/\s+/g, " ");
    if (!v) return;
    if (refs.some((r) => norm(r) === norm(v))) { inp.value = ""; return; }
    // usa la forma ya existente si coincide (A12 en vez de a12)
    const canon = estado.refs.find((r) => norm(r) === norm(v)) || v;
    const r = agregar ? await agregar(canon) : { ok: true };
    if (r && r.ok === false) return aviso(r.error, true);
    refs.push(canon);
    pintar();
    el.querySelector(".nueva-ref").focus();
  };
  el.onkeydown = (e) => {
    const inp = e.target.closest(".nueva-ref");
    if (inp && (e.key === "Enter" || e.key === ",")) { e.preventDefault(); anadir(inp); }
  };
  el.onchange = (e) => { const inp = e.target.closest(".nueva-ref"); if (inp) anadir(inp); };
  el.onclick = async (e) => {
    const b = e.target.closest("[data-q]");
    if (!b) return;
    const i = +b.dataset.q;
    const r = quitar ? await quitar(refs[i]) : { ok: true };
    if (r && r.ok === false) return aviso(r.error, true);
    refs.splice(i, 1);
    pintar();
  };
  pintar();
  return { pendiente: () => el.querySelector(".nueva-ref")?.value.trim().replace(/\s+/g, " ") || "" };
}

// ------------------------------------------------------------------ navegación
function irA(vista) {
  estado.vista = vista;
  $$(".nav button[data-vista]").forEach((b) => b.classList.toggle("activo", b.dataset.vista === vista));
  $$(".vista").forEach((v) => v.classList.toggle("activa", v.id === "v-" + vista));
  refrescar();
  const foco = { inventario: "#buscar-prod", ventas: "#buscar-venta", rapido: R.tab === "inicio" ? "#r-buscar" : null, anotaciones: "#an-buscar" }[vista];
  if (foco) $(foco).focus();
}

/* ---------- Día nuevo: si la app quedó abierta de un día para otro, pide actualizar antes de seguir
 * vendiendo, para no registrar las ventas de hoy en la pantalla de ayer. */
const diaLocal = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
const DIA_CARGA = diaLocal();
const fechaDiaNuevo = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long" });
function avisarDiaNuevo() {
  if (diaLocal() === DIA_CARGA) return false;
  const d = $("#modal-dia-nuevo");
  if (!d.open) {
    $("#dia-nuevo-txt").textContent = `Hoy es ${fechaDiaNuevo(diaLocal())}.`;
    $("#dia-nuevo-antes").textContent = fechaDiaNuevo(DIA_CARGA);
    $("#dia-nuevo-carro").hidden = !((R.modo === "hoy" ? R.carrito : R.carritos.hoy).length || estado.carrito?.length);
    document.querySelectorAll("dialog[open]").forEach((x) => x.close());   // que quede encima de todo
    d.showModal();
  }
  return true;
}
function actualizarDiaNuevo() {
  try {   // el carrito sobrevive a la recarga
    sessionStorage.setItem("carritos", JSON.stringify({ rapido: R.modo === "hoy" ? R.carrito : R.carritos.hoy, ventas: estado.carrito || [] }));
  } catch { /* sin almacenamiento: se recarga igual */ }
  location.reload();
}
function recuperarCarritos() {
  let c = null;
  try { c = JSON.parse(sessionStorage.getItem("carritos") || "null"); sessionStorage.removeItem("carritos"); } catch { c = null; }
  if (!c) return;
  if (c.rapido?.length) { R.carritos.hoy = c.rapido; if (R.modo === "hoy") R.carrito = c.rapido; }
  if (c.ventas?.length) estado.carrito = c.ventas;
  if (c.rapido?.length || c.ventas?.length) aviso("Día nuevo: la app se actualizó y el carrito se conservó");
}

async function refrescar() {
  const tareas = { inicio: pintarInicio, inventario: pintarInventario, registros: pintarRegistros, ventas: pintarVentas, reportes: pintarReportes, rapido: pintarRapido,
    proveedores: pintarProveedores, anotaciones: pintarAnotaciones, deudas: pintarDeudas };
  cargarListas();
  actualizarPendientes();
  await tareas[estado.vista]();
  if (["inicio", "ventas", "rapido"].includes(estado.vista)) pintarApartados();
}

// ------------------------------------------------------------------ INICIO
async function pintarInicio() {
  const t = await api.tablero();
  $("#hoy").textContent = new Date().toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const k = (titulo, v, d) => `<div class="tarjeta"><div class="t">${titulo}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
  // lo de Rápido (aún sin pasar) también cuenta: es plata que ya entró hoy
  const rp = t.rapido, total = t.dia.total + rp.total, ganancia = t.dia.ganancia + rp.ganancia;
  const gs = t.gastos.total;
  $("#kpis").innerHTML =
    k("Ventas de hoy", dinero(total), `${t.dia.ventas + rp.ventas} ventas · ${t.dia.unidades + rp.unidades} unidades` +
      (rp.total ? `<br><span class="txt-rapido">${dinero(rp.total)} en Rápido</span>` : "")) +
    k("Ganancia de hoy", dinero(ganancia), (total ? `margen ${Math.round((ganancia / total) * 100)}%` : "—") +
      (rp.sin_costo ? `<br><span class="meta">sin contar ${rp.sin_costo} de Rápido sin precio proveedor</span>` : "")) +
    k("Gastos de hoy", gs ? "−" + dinero(gs) : dinero(0), `queda ${dinero(total - gs)} de lo vendido · <button class="link" id="ini-gastos">Anotar gasto</button>`) +
    k("Invertido en inventario", dinero(t.invertido), `${t.unidades} unidades · valdría ${dinero(t.a_precio)} vendido`);
  $("#ini-gastos").onclick = () => abrirGastos();
  pintarAvisosInicio(t);
  $("#recordatorios").innerHTML = t.recordatorios.length
    ? t.recordatorios.map((r) => `<li><span>${esc(r.texto)}${r.nota ? `<br><span class="meta">${esc(r.nota)}</span>` : ""}</span>
        <span class="acc"><button class="link" data-rec-reg="${r.id}" title="Ya llegó: registrarlo en el inventario">Registrar</button><button class="link peligro" data-rec-x="${r.id}" title="Descartar">${ico("x")}</button></span></li>`).join("")
    : `<li class="meta">Nada pendiente</li>`;
  estado.recordatorios = t.recordatorios;
  $("#bajo-stock").innerHTML = t.bajo_stock.length
    ? t.bajo_stock.map((p) => `<li><span>${esc(p.nombre)}</span><span class="stock-bajo">${p.stock} / mín ${p.stock_min}</span></li>`).join("")
    : `<li class="meta">Todo en orden ✓</li>`;
  const hoy = hoyISO();
  const ult = (await api.ventas_todas("", 60)).filter((v) => !v.anulada && v.fecha.startsWith(hoy));
  $("#ultimas-ventas").innerHTML = ult.length
    ? ult.slice(0, 10).map((v) => `<li class="${v.origen === "rapido" ? "de-rapido" : ""}"><span>${esc(v.items.map((i) => i.nombre).join(", "))}<br><span class="meta">${fechaCorta(v.fecha)} · ${esc(v.metodo_pago || "Efectivo")}${v.origen === "rapido" ? ` · <span class="txt-rapido">${ico("zap")} Rápido</span>` : ""}</span></span><strong>${dinero(v.total)}</strong></li>`).join("")
    : `<li class="meta">Aún no hay ventas hoy</li>`;
  await pintarFicha();
}

/* --- buscador de disponibilidad con desplegable agrupado por tipo --- */
let opcionesInicio = [];
let selInicio = 0;

function resaltarBotones(si) {
  $("#ini-registrar").classList.toggle("resaltar", si);
  $("#ini-recordar").classList.toggle("resaltar", si);
}

async function buscarEnInicio() {
  const inp = $("#buscar-inicio"), d = $("#desp-inicio");
  const q = inp.value.trim();
  resaltarBotones(false);
  if (!q) { d.hidden = true; opcionesInicio = []; return; }
  const ps = await api.listar_productos(q);
  if (q !== inp.value.trim()) return; // llegó una búsqueda más nueva
  const grupos = agrupar(ps);
  opcionesInicio = grupos.flatMap((g) => g.items);
  selInicio = 0;
  if (!ps.length) {
    const recs = await api.listar_recordatorios(q);
    resaltarBotones(true);
    d.innerHTML = `<div class="no-hay"><span><b>«${esc(q)}»</b> no está en el inventario.
      ${recs.length ? `<br>Ya tienes un recordatorio: ${recs.map((r) => esc(r.texto)).join(", ")}` : ""}</span>
      <button class="primario" data-ini="registrar">${ico("plus")} Registrar producto</button>
      <button data-ini="recordar">${ico("bell-plus")} Recordar conseguirlo</button></div>`;
  } else {
    let i = 0;
    d.innerHTML = grupos.map((g) => `
      <div class="grupo">
        <div class="grupo-tipo">${tipoIco(g.icono, g.tipo)}${resaltar(g.tipo, q)}${g.categoria ? ` <span class="chip">${esc(g.categoria)}</span>` : ""}</div>
        ${g.items.map((p) => `
          <div class="opcion ${i === selInicio ? "sel" : ""}" data-i="${i++}">
            <div class="refs">${refsHTML(p, q)}</div>
            ${ubicHTML(p, q)}
            ${dispHTML(p)}
            <span class="precio-peq">${dinero(p.precio)}</span>
          </div>`).join("")}
      </div>`).join("");
  }
  d.hidden = false;
  anotacionesEnBusqueda(q, d);   // «el vidrio del A15 le sirve al A16»: lo anotado sobre lo que se busca
}

function moverSeleccion(delta) {
  if (!opcionesInicio.length) return;
  selInicio = (selInicio + delta + opcionesInicio.length) % opcionesInicio.length;
  $$("#desp-inicio .opcion").forEach((el) => {
    const si = +el.dataset.i === selInicio;
    el.classList.toggle("sel", si);
    if (si) el.scrollIntoView({ block: "nearest" });
  });
}

function elegirProducto(p) {
  if (!p) return;
  estado.fichaId = p.id;
  $("#desp-inicio").hidden = true;
  pintarFicha();
}

/* --- ficha del producto elegido: info, referencias editables y acciones --- */
async function pintarFicha() {
  const caja = $("#ficha-inicio");
  const p = estado.fichaId && (await api.listar_productos("")).find((x) => x.id === estado.fichaId);
  if (!p) { estado.fichaId = null; caja.innerHTML = ""; return; }
  estado.ficha = p;
  resaltarBotones(false);
  caja.innerHTML = `
    <div class="ficha">
      ${fotoHTML(p)}
      <div>
        <div class="tit">${tipoIco(p.icono, p.tipo, "tipo grande")}<h3>${esc(p.tipo)}</h3>${p.categoria ? `<span class="chip">${esc(p.categoria)}</span>` : ""}
          <span class="codigo" title="Código automático (no editable)">${esc(p.codigo || "")}</span></div>
        <div class="etq">Sirve para — escribe y pulsa Enter para añadir otra referencia</div>
        <div class="chips" id="ficha-refs"></div>
      </div>
      <div class="lado">
        ${p.ubicacion
          ? `<div class="ubic grande" title="${esc(tituloUbic(p.ubicacion))}">${ico("map-pin")} ${ubicTexto(p.ubicacion)}${p.categoria ? `<small>${esc(p.categoria)}</small>` : ""}</div>`
          : `<button class="link" data-f="editar">${ico("map-pin")} Asignar ubicación</button>`}
        ${dispHTML(p)}
        <span class="precio">${dinero(p.precio)}</span>
        <div class="botones">
          <button class="primario" data-f="vender" ${p.stock <= 0 ? "disabled" : ""}>Vender</button>
          <button data-f="stock">+ Stock</button>
          <button data-f="editar">Editar</button>
          <button class="link" data-f="cerrar" title="Cerrar">${ico("x")}</button>
        </div>
      </div>
    </div>`;
  chipEditor($("#ficha-refs"), [...p.refs], {
    agregar: (r) => api.agregar_referencia(p.id, r).then((x) => {
      if (x.ok) { aviso(`Referencia «${r}» añadida`); cargarListas(); revisarUnificar(p.id, p.nombre_completo, x.unificar, false); }
      return x;
    }),
    quitar: (r) => api.quitar_referencia(p.id, r),
  });
}

function formRecordatorio(texto = "") {
  modal("Recordatorio: producto por conseguir",
    campo("texto", "Producto / referencia *", texto, "text", "required") +
    campo("nota", "Nota", "", "text", 'placeholder="Quién lo pidió, teléfono, proveedor…"'),
    (d) => { const r = api.crear_recordatorio(d.texto, d.nota); r.then((x) => x.ok && aviso("Recordatorio guardado")); return r; },
    "Guardar recordatorio");
}

/* Si lo buscado empieza con un tipo existente ("vidrio antiespía a12"), separa
 * el tipo y deja el resto como referencia para el producto nuevo. */
function separarConsulta(q) {
  const nq = norm(q);
  const t = [...estado.tipos].sort((a, b) => b.nombre.length - a.nombre.length)
    .find((t) => nq === norm(t.nombre) || nq.startsWith(norm(t.nombre) + " "));
  if (!t) return { tipo: q, refs: [] };
  const resto = q.slice(t.nombre.length).trim();
  const canon = estado.refs.find((r) => norm(r) === norm(resto));
  return { tipo: t.nombre, categoria: t.categoria, refs: resto ? [canon || resto] : [] };
}

// ------------------------------------------------------------------ INVENTARIO (agrupado por tipo)
async function pintarInventario() {
  const q = estado.qProd.trim();
  const [ps, tipos] = await Promise.all([api.listar_productos(q), api.listar_tipos()]);
  estado.productos = ps;
  estado.tipos = tipos;
  const porTipo = new Map();
  ps.forEach((p) => { if (!porTipo.has(p.tipo_id)) porTipo.set(p.tipo_id, []); porTipo.get(p.tipo_id).push(p); });
  const visibles = tipos.filter((t) => porTipo.has(t.id) || !q || norm(t.nombre).includes(norm(q)));
  const fila = (p) => `
    <tr>
      <td>${fotoHTML(p)}</td>
      <td><div class="chips peq">${p.refs.length ? p.refs.map((r) => `<span class="chip-ref">${resaltar(r, q)}</span>`).join("") : '<span class="meta">—</span>'}</div></td>
      <td>${ubicHTML(p, q)}</td>
      <td><span class="codigo">${resaltar(p.codigo || "", q)}</span></td>
      <td class="n">${dinero(p.costo)}</td>
      <td class="n">${dinero(p.precio)}</td>
      <td class="n ${p.stock <= p.stock_min ? "stock-bajo" : ""}">${p.stock}</td>
      <td class="acc">
        <button class="link" data-acc="entrada" data-id="${p.id}" title="Registrar entrada de mercancía">${ico("package-plus")} Stock</button>
        <button class="link solo-ico" data-acc="editar" data-id="${p.id}" title="Editar">${ico("pencil")}</button>
        <button class="link peligro solo-ico" data-acc="borrar" data-id="${p.id}" title="Eliminar">${ico("trash-2")}</button>
      </td>
    </tr>`;
  $("#inv-grupos").innerHTML = visibles.map((t) => {
    const items = porTipo.get(t.id) || [];
    return `
      <div class="panel grupo-inv">
        <div class="grupo-cab">
          ${tipoIco(t.icono, t.nombre)}<b>${resaltar(t.nombre, q)}</b>${t.categoria ? `<span class="chip">${esc(t.categoria)}</span>` : ""}
          <span class="meta">${t.productos} producto${t.productos === 1 ? "" : "s"} · ${t.stock} und.</span>
          <button class="link" data-t="add" data-id="${t.id}">${ico("plus")} Producto</button>
          <button class="link" data-t="editar" data-id="${t.id}">${ico("pencil")} Editar tipo</button>
          ${t.productos ? "" : `<button class="link peligro" data-t="borrar" data-id="${t.id}">${ico("trash-2")} Eliminar</button>`}
        </div>
        ${items.length ? `<table>
          <thead><tr><th class="foto-col"></th><th>Sirve para</th><th>Ubicación</th><th>Código</th><th class="n">Costo</th><th class="n">Precio</th><th class="n">Stock</th><th></th></tr></thead>
          <tbody>${items.map(fila).join("")}</tbody></table>`
        : `<p class="vacio">${q ? "Ningún producto de este tipo coincide." : "Sin productos. Usa «+ Producto»."}</p>`}
      </div>`;
  }).join("");
  $("#prod-vacio").hidden = visibles.length > 0;
  $("#prod-vacio").textContent = q ? `Sin resultados para «${q}».` : "Aún no hay productos. Crea un tipo (ej.: Vidrio antiespía) y luego sus productos.";
}

function modal(titulo, camposHTML, onOk, textoOk = "Guardar", opciones = {}) {
  const dlg = $("#modal");
  $("#modal-titulo").textContent = titulo;
  $("#modal-campos").innerHTML = camposHTML;
  $("#modal-error").textContent = "";
  $("#modal-ok").textContent = textoOk;
  const fotoBtn = $("#modal-foto-btn");
  fotoBtn.hidden = !opciones.textoFoto;
  fotoBtn.lastChild.textContent = opciones.textoFoto || "";
  const form = $("#form-modal");
  form.onsubmit = async (e) => {
    const accion = e.submitter?.value;
    if (accion !== "ok" && accion !== "foto") return;
    e.preventDefault();
    const datos = Object.fromEntries(new FormData(form));
    const r = await onOk(datos, accion);
    if (r && !r.ok) { $("#modal-error").textContent = r.error; return; }
    dlg.close();
    refrescar();
  };
  dlg.showModal();
  dlg.querySelector("input:not([disabled])")?.focus();
}

const campo = (name, label, v = "", tipo = "text", extra = "") =>
  `<div class="campo"><label>${label}</label><input name="${name}" type="${tipo}" value="${esc(v)}" ${extra}></div>`;

function formProducto(p = {}, alGuardar) {
  const nuevo = !p.id;
  const refs = [...(p.refs || [])];
  modal(nuevo ? "Nuevo producto" : "Editar producto",
    `<div class="campo"><label>Tipo de producto * <span class="meta">— toca el icono para elegirlo</span></label>
      <div class="tipo-con-icono"><div class="sel-icono" id="form-icono"></div>
      <input name="tipo" value="${esc(p.tipo ?? "")}" required list="lista-tipos" placeholder="Ej.: Vidrio antiespía" autocomplete="off"></div></div>` +
    `<div class="campo"><label>Sirve para (referencias) — Enter para añadir</label><div class="chips en-form" id="form-refs"></div></div>` +
    `<div class="campo"><label>Ubicación</label><div class="ubic-campos">
        <span class="vit-campo" title="Número de vitrina. Déjalo vacío si está en la mesa">#<input name="vitrina" type="number" min="1" step="1" value="${esc(partesUbic(p.ubicacion).vitrina)}" placeholder="vitrina"></span>
        <input name="ubicacion" class="mayus" maxlength="5" value="${esc(partesUbic(p.ubicacion).pos || p.ubicacion || "")}" placeholder="Ej.: B2, H9" autocomplete="off"></div></div>` +
    `<p class="meta ayuda">Letra = columna de izquierda a derecha (A es la primera). Número = piso, 1 arriba y hacia abajo. Si está en una vitrina, escribe su número en <b class="vit">#</b> → queda <b class="vit">#1</b>-A1.</p>` +
    `<div class="campo"><label>Código (automático)</label><input value="${esc(p.codigo || "Se genera al guardar")}" disabled></div>` +
    `<div class="campos2">${campo("costo", "Costo unitario (proveedor)", p.costo ?? "", "number", 'step="any" min="0"')}${campo("precio", "Precio de venta", p.precio ?? "", "number", 'step="any" min="0"')}</div>` +
    `<div class="campos2">${nuevo ? campo("stock", "Stock inicial *", p.stock || "", "number", 'step="1" min="1" required placeholder="¿Cuántas hay?"') : ""}${campo("stock_min", "Alerta de stock mínimo", p.stock_min ?? 0, "number", 'step="1" min="0"')}</div>`,
    (d, accion) => {
      const pend = editor.pendiente(); // referencia escrita sin pulsar Enter
      if (pend && !refs.some((r) => norm(r) === norm(pend))) refs.push(pend);
      const vit = String(d.vitrina || "").trim(), pos = String(d.ubicacion || "").trim();
      if (vit && !pos) return Promise.resolve({ ok: false, error: "Escribe en qué parte de la vitrina está (columna + piso), ej.: A1" });
      d.ubicacion = vit ? `#${vit}-${pos}` : pos;
      delete d.vitrina;
      if (nuevo && !(parseInt(d.stock, 10) >= 1)) return Promise.resolve({ ok: false, error: "Escribe cuántas unidades hay (stock inicial)" });
      d.icono = icono.valor;
      const r = api.guardar_producto({ ...d, refs, id: p.id });
      r.then((x) => {
        if (!x.ok) return;
        aviso(nuevo ? "Producto creado" : "Producto actualizado");
        alGuardar?.(x);
        // ¿ya se vendía en Rápido? exigir unificarlo para no tener dos productos iguales
        if (x.unificar?.length) setTimeout(() => revisarUnificar(x.id, nombreConRefs(d.tipo, refs), x.unificar, nuevo), 0);
        // después de cerrar el formulario: QR que abre este producto en el celular
        if (accion === "foto") setTimeout(() => pedirFotoProducto(x.id, nombreConRefs(d.tipo, refs)), 0);
      });
      return r;
    }, "Guardar", { textoFoto: nuevo ? "Registrar y tomar foto" : "Guardar y tomar foto" });
  const editor = chipEditor($("#form-refs"), refs);
  // icono del tipo: el que ya tiene; si no, uno sugerido por el nombre hasta que elijas otro
  const tipoInp = $("#form-modal [name=tipo]");
  const delTipo = (nombre) => estado.tipos.find((t) => norm(t.nombre) === norm(nombre));
  let elegidoAMano = false;
  const icono = selectorIcono($("#form-icono"), delTipo(p.tipo)?.icono || p.icono || iconoSugerido(p.tipo || ""), () => (elegidoAMano = true));
  tipoInp.addEventListener("input", () => {
    if (elegidoAMano) return;
    const t = delTipo(tipoInp.value);
    icono.poner(t?.icono || iconoSugerido(tipoInp.value));
  });
}

const nombreConRefs = (tipo, refs) => (refs.length ? `${tipo} · ${refs.join(", ")}` : tipo);

/* QR que abre en el celular la cámara para ESTE producto; se cierra solo al llegar la foto. */
async function pedirFotoProducto(pid, nombre) {
  const m = await api.info_movil(pid);
  if (!m.ok) return aviso(m.error, true);
  estado.esperandoFoto = pid;
  $("#qrp-titulo").textContent = "Toma la foto con el celular";
  $("#qrp-sub").textContent = nombre;
  $("#qrp-qr").innerHTML = m.qr;
  $("#qrp-url").textContent = m.url;
  $("#modal-qr-prod").showModal();
}

function formTipo(t = {}) {
  modal(t.id ? "Editar tipo de producto" : "Nuevo tipo de producto",
    `<div class="campo"><label>Nombre del tipo * <span class="meta">— toca el icono para elegirlo</span></label>
      <div class="tipo-con-icono"><div class="sel-icono" id="form-icono"></div>
      <input name="nombre" value="${esc(t.nombre ?? "")}" required placeholder="Ej.: Vidrio antiespía, Estuche silicón" autocomplete="off"></div></div>` +
    (t.id && t.productos ? `<p class="meta">El nuevo nombre se aplicará a sus ${t.productos} producto(s).</p>` : ""),
    (d) => { const r = api.guardar_tipo({ ...d, icono: icono.valor, id: t.id }); r.then((x) => x.ok && aviso(t.id ? "Tipo actualizado" : "Tipo creado")); return r; });
  let elegidoAMano = !!t.icono;
  const icono = selectorIcono($("#form-icono"), t.icono || iconoSugerido(t.nombre || ""), () => (elegidoAMano = true));
  $("#form-modal [name=nombre]").addEventListener("input", (e) => { if (!elegidoAMano) icono.poner(iconoSugerido(e.target.value)); });
}

function formEntrada(p) {
  modal(`Entrada de stock — ${p.nombre_completo || p.nombre}`,
    `<p class="meta">Stock actual: <strong>${p.stock}</strong>. Usa un número negativo para ajustes (merma, pérdida).</p>` +
    `<div class="campos2">${campo("cantidad", "Cantidad", "", "number", 'step="1" required')}${campo("costo", "Costo unitario (proveedor)", p.costo, "number", 'step="any" min="0"')}</div>` +
    campo("nota", "Nota", "", "text", 'placeholder="Proveedor, factura…"'),
    (d) => { const r = api.entrada_stock(p.id, d.cantidad, d.costo, d.nota); r.then((x) => x.ok && aviso("Stock actualizado")); return r; },
    "Registrar");
}

// ------------------------------------------------------------------ REGISTROS (historial de mercancía)
const MOVIMIENTO = {
  nuevo: ["Nuevo", "mov-nuevo", "Producto registrado por primera vez"],
  reposicion: ["Reposición", "mov-repo", "Entrada de más unidades de un producto que ya existía"],
  ajuste: ["Ajuste", "mov-ajuste", "Salida por merma, pérdida o corrección"],
};
const pct = (n) => `${Math.round(n)}%`;
const claseMargen = (m) => (m < 30 ? "margen bajo" : m < 50 ? "margen medio" : "margen alto");

function fechaLarga(iso) {
  const d = new Date(iso + "T12:00:00");
  const ayerD = new Date(); ayerD.setDate(ayerD.getDate() - 1);
  const ayer = `${ayerD.getFullYear()}-${String(ayerD.getMonth() + 1).padStart(2, "0")}-${String(ayerD.getDate()).padStart(2, "0")}`;
  const txt = d.toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  return iso === hoyISO() ? `Hoy · ${txt}` : iso === ayer ? `Ayer · ${txt}` : txt[0].toUpperCase() + txt.slice(1);
}

async function pintarRegistros() {
  estado.regFecha = estado.regFecha || hoyISO();
  estado.regVer = estado.regVer || "todo";
  const turno = (estado.regTurno = (estado.regTurno || 0) + 1);
  const r = await api.bitacora(estado.regPeriodo, estado.regFecha, estado.qReg);
  if (turno !== estado.regTurno) return;
  const t = r.totales, ver = estado.regVer, q = estado.qReg.trim();
  $("#reg-etiqueta").textContent = r.etiqueta;
  const k = (titulo, v, d = "", cls = "") => `<div class="tarjeta ${cls}"><div class="t">${titulo}</div><div class="v">${v}</div>${d ? `<div class="d">${d}</div>` : ""}</div>`;
  $("#reg-kpis").innerHTML =
    k("Vendido", dinero(t.total), `${t.n_ventas} venta${t.n_ventas === 1 ? "" : "s"} · ${t.de_rapido} en Vender${t.de_ventas ? ` · ${t.de_ventas} en Ventas` : ""}`) +
    k("Gastos", t.gastado ? "−" + dinero(t.gastado) : dinero(0), `queda ${dinero(t.queda)}`, "") +
    k("Mercancía que entró", dinero(t.invertido), `${t.unidades} und. · ${t.nuevos} nuevos · ${t.reposiciones} reposiciones`) +
    k("Registrados en Vender", t.registrados, "productos nuevos sin pasar o ya pasados") +
    k("Comprobantes", t.comprobantes, `${t.cambios} cambio${t.cambios === 1 ? "" : "s"} anotado${t.cambios === 1 ? "" : "s"}`);
  const mostrar = (x) => ver === "todo" || ver === x;
  const hora = (f) => (f ? new Date(f).toLocaleTimeString("es-CO", { hour: "numeric", minute: "2-digit" }) : "");
  const bloque = (clave, titulo, icono, n, html) => (mostrar(clave) && n ? `<div class="reg-bloque"><h3>${ico(icono)} ${titulo} <span class="meta">· ${n}</span></h3>${html}</div>` : "");
  const origenTxt = (v) => v.origen === "rapido"
    ? `<span class="chip-origen rapido">${ico("zap")} Vender${v.pasada ? ` · pasada a Ventas #${v.pasada}` : ""}</span>`
    : `<span class="chip-origen ventas">${ico("shopping-cart")} Ventas</span>`;
  const compBtn = (v) => (v.comprobante
    ? `<button class="ver-comp" data-r-comp="${esc(v.comprobante)}" data-vid="${v.id}" data-tit="Comprobante de la venta ${v.origen === "rapido" ? "de Vender" : ""} #${v.id}">${ico("paperclip")} Comprobante · subido ${fechaCorta(v.comprobante_hora) === fechaCorta(v.fecha) ? hora(v.comprobante_hora) : `${fechaCorta(v.comprobante_hora)} ${hora(v.comprobante_hora)}`}</button>`
    : !v.anulada && !["Efectivo", "Apartado"].includes(v.metodo_pago) ? `<span class="falta-comp">${ico("camera")} Falta comprobante</span>` : "");
  const dias = r.dias.filter((d) => ver === "todo" || (d[ver] || []).length);
  $("#reg-dias").innerHTML = dias.length ? dias.map((d) => {
    const ventas = bloque("ventas", "Ventas", "receipt", d.ventas.length, `<ul class="reg-lista">${d.ventas.map((v) => `
      <li class="${v.anulada ? "anulada" : ""} ${v.origen === "rapido" ? "de-rapido" : ""}">
        <span class="reg-hora">${hora(v.fecha)}</span>
        <span class="reg-cuerpo">
          <span>${v.items.map((i) => `${i.cantidad}× ${resaltar(i.nombre, q)}`).join(" · ")}${v.nota ? ` <span class="meta">· ${esc(v.nota)}</span>` : ""}</span>
          <span class="meta">${origenTxt(v)} #${v.id} · ${esc(v.metodo_pago)}${v.descuento ? ` · descuento ${dinero(v.descuento)}` : ""}${v.anulada ? " · <b class='error-txt'>anulada</b>" : ""} ${compBtn(v)}</span>
        </span>
        <strong>${dinero(v.total)}</strong>
      </li>`).join("")}</ul>`);
    const ingresos = bloque("ingresos", "Mercancía que entró al inventario", "package", d.ingresos.length, `
      <table class="tabla-reg">
        <thead><tr><th>Hora</th><th>Producto</th><th>Movimiento</th><th class="n">Und.</th><th class="n">Costo u.</th>
          <th class="n">Precio u.</th><th class="n">Invertido</th><th class="n">Margen</th></tr></thead>
        <tbody>${d.ingresos.map((f) => {
          const [nom, cls, tip] = MOVIMIENTO[f.movimiento];
          return `<tr class="${f.activo ? "" : "archivado"}">
            <td class="meta">${f.fecha.slice(11, 16)}</td>
            <td><span class="con-ico">${tipoIco(f.icono, f.tipo_producto)}<span>${resaltar(f.producto, q)}
              <br><span class="meta"><span class="codigo">${resaltar(f.codigo, q)}</span>${f.nota && !["Stock inicial", "Entrada"].includes(f.nota) ? ` · ${esc(f.nota)}` : ""}${f.activo ? "" : " · eliminado"}</span></span></span></td>
            <td><span class="mov ${cls}" title="${tip}">${nom}</span></td>
            <td class="n">${f.cantidad > 0 ? "+" : ""}${f.cantidad}</td>
            <td class="n">${dinero(f.costo_unit)}</td>
            <td class="n">${dinero(f.precio_unit)}</td>
            <td class="n">${f.cantidad > 0 ? dinero(f.inversion) : "—"}</td>
            <td class="n"><span class="${claseMargen(f.margen_pct)}">${f.precio_unit ? pct(f.margen_pct) : "—"}</span></td>
          </tr>`;
        }).join("")}</tbody>
      </table>`);
    const registrados = bloque("registrados", "Productos registrados en Vender", "zap", d.registrados.length, `<ul class="reg-lista">${d.registrados.map((p) => `
      <li><span class="reg-hora">${hora(p.fecha)}</span>
        <span class="reg-cuerpo"><span>${resaltar(p.nombre, q)}</span>
          <span class="meta">${p.costo ? `proveedor ${dinero(p.costo)} · ` : ""}${p.pasado ? "ya pasó al inventario" : "<span class='aviso-txt'>aún en Vender (sin stock)</span>"}</span></span>
        <strong>${dinero(p.precio)}</strong></li>`).join("")}</ul>`);
    const comprobantes = bloque("comprobantes", "Comprobantes subidos", "paperclip", d.comprobantes.length, `<ul class="reg-lista">${d.comprobantes.map((c) => `
      <li><span class="reg-hora">${hora(c.hora)}</span>
        <span class="reg-cuerpo"><span>Venta ${c.origen === "rapido" ? "de Vender" : "de Ventas"} #${c.venta} · ${esc(c.metodo_pago)}</span>
          <span class="meta">subido el ${fechaCorta(c.hora)} a las ${hora(c.hora)}</span></span>
        <span><button class="ver-comp" data-r-comp="${esc(c.comprobante)}" data-vid="${c.venta}" data-tit="Comprobante de la venta #${c.venta}">${ico("paperclip")} Ver</button> <strong>${dinero(c.total)}</strong></span></li>`).join("")}</ul>`);
    const gastos = bloque("gastos", "Gastos", "wallet", d.gastos.length, `<ul class="reg-lista">${d.gastos.map((g) => `
      <li><span class="reg-hora">${hora(g.fecha)}</span><span class="reg-cuerpo"><span>${esc(g.concepto)}</span><span class="meta">${esc(g.metodo)}</span></span>
        <strong class="error-txt">−${dinero(g.monto)}</strong></li>`).join("")}</ul>`);
    const abonos = mostrar("ventas") && d.abonos.length ? `<div class="reg-bloque"><h3>${ico("bookmark")} Abonos de apartados <span class="meta">· ${d.abonos.length}</span></h3><ul class="reg-lista">${d.abonos.map((b) => `
      <li><span class="reg-hora">${hora(b.fecha)}</span><span class="reg-cuerpo"><span>${esc(b.cliente || "Apartado")}</span><span class="meta">${esc(b.metodo)}</span></span><strong>${dinero(b.monto)}</strong></li>`).join("")}</ul></div>` : "";
    const cambios = bloque("cambios", "Cambios", "pencil", d.cambios.length, `<ul class="reg-lista">${d.cambios.map((c) => `
      <li><span class="reg-hora">${hora(c.fecha)}</span><span class="reg-cuerpo"><span>${esc(c.texto)}</span>
        <span class="meta">${{ cambio: "Edición", anulada: "Venta anulada", eliminado: "Eliminado", gasto: "Gasto borrado", deuda: "Deudas" }[c.tipo] || esc(c.tipo)}${c.origen === "rapido" ? ` · ${ico("zap")} Vender` : c.origen === "ventas" ? " · Ventas" : ""}</span></span></li>`).join("")}</ul>`);
    return `
    <div class="panel dia-reg">
      <div class="dia-cab">
        <b>${fechaLarga(d.fecha)}</b>
        <button class="link" data-reg-anadir="${d.fecha}">${ico("plus")} Añadir a este día</button>
      </div>
      <div class="dia-cols reg-cols">
        <div><span>Ventas</span><b>${d.n_ventas}</b></div>
        <div><span>Efectivo</span><b>${dinero(d.efectivo)}</b></div>
        <div><span>Transferencias</span><b>${dinero(d.transferencias)}</b></div>
        <div><span>Total vendido</span><b>${dinero(d.total)}</b></div>
        <div class="gasto ${d.gastado ? "" : "sin"}"><span>Gastos</span><b>${d.gastado ? "−" : ""}${dinero(d.gastado)}</b></div>
        <div class="tot"><span>Queda del día</span><b>${dinero(d.queda)}</b></div>
        <div><span>Mercancía</span><b>${dinero(d.invertido)}</b></div>
      </div>
      ${ventas}${abonos}${ingresos}${registrados}${comprobantes}${gastos}${cambios}
    </div>`;
  }).join("")
    : `<div class="panel"><p class="vacio">${q ? "Nada coincide con la búsqueda." : "No hay registros en este periodo."}</p></div>`;
  ponerIconos($("#reg-dias"));
}

// ------------------------------------------------------------------ VENTAS
let sugeridos = [];
let selSug = 0;
let qVenta = "";

async function buscarParaVenta() {
  qVenta = $("#buscar-venta").value.trim();
  sugeridos = qVenta ? agrupar(await api.listar_productos(qVenta)).flatMap((g) => g.items).slice(0, 10) : [];
  selSug = 0;
  pintarSugerencias();
}

function pintarSugerencias() {
  $("#sugerencias").innerHTML = sugeridos.map((p, i) => `
    <li data-i="${i}" class="${i === selSug ? "sel" : ""} ${p.stock <= 0 ? "agotado" : ""}">
      <span class="con-ico">${tipoIco(p.icono, p.tipo)}<span><b>${resaltar(p.tipo, qVenta)}</b><br><span class="meta">${refsHTML(p, qVenta)}</span></span></span>
      <span class="meta">${ubicHTML(p, qVenta)} ${p.stock > 0 ? `${p.stock} disp. · ${dinero(p.precio)}` : "Agotado"}</span>
    </li>`).join("");
}

function agregarAlCarrito(p) {
  if (!p || p.stock <= 0) return aviso("Producto agotado", true);
  const nombre = p.nombre_completo || p.nombre;
  const ya = estado.carrito.find((x) => x.id === p.id);
  if (ya) {
    if (ya.cantidad >= p.stock) return aviso(`Solo hay ${p.stock} de «${nombre}»`, true);
    ya.cantidad++;
  } else estado.carrito.push({ id: p.id, nombre, cantidad: 1, precio: p.precio, stock: p.stock, icono: p.icono, tipo: p.tipo });
  $("#buscar-venta").value = "";
  sugeridos = [];
  pintarSugerencias();
  pintarCarrito();
  $("#buscar-venta").focus();
}

function pintarCarrito() {
  $("#carrito").innerHTML = estado.carrito.map((it, i) => `
    <tr>
      <td><span class="con-ico">${tipoIco(it.icono, it.tipo || it.nombre)}${esc(it.nombre)}</span></td>
      <td class="n"><input type="number" min="1" max="${it.stock}" step="1" value="${it.cantidad}" data-i="${i}" data-k="cantidad"></td>
      <td class="n"><input class="precio" type="number" min="0" step="any" value="${it.precio}" data-i="${i}" data-k="precio"></td>
      <td class="n">${dinero(it.cantidad * it.precio)}</td>
      <td class="acc"><button class="link peligro" data-quitar="${i}" title="Quitar">${ico("x")}</button></td>
    </tr>`).join("");
  $("#carrito-vacio").hidden = estado.carrito.length > 0;
  pintarTotal();
}

function totales() {
  const subtotal = estado.carrito.reduce((s, it) => s + it.cantidad * it.precio, 0);
  const descuento = $("#desc-campo").hidden ? 0 : Math.max(0, parseFloat($("#desc-monto").value) || 0);
  return { subtotal, descuento, total: subtotal - descuento };
}

function pintarTotal() {
  const t = totales();
  $("#desglose").hidden = !t.descuento;
  $("#subtotal-venta").textContent = dinero(t.subtotal);
  $("#desc-venta").textContent = "−" + dinero(t.descuento);
  $("#total-venta").textContent = dinero(t.total);
  $("#total-venta").classList.toggle("mal", t.descuento > 0 && t.total <= 0);
}

function mostrarDescuento(si) {
  $("#desc-campo").hidden = !si;
  $("#abrir-desc").hidden = si;
  if (si) $("#desc-monto").focus(); else $("#desc-monto").value = "";
  pintarTotal();
}

async function pintarVentas() {
  pintarCarrito();
  pintarBadgeGastos("#badge-gastos");
  const ventas = await api.ventas_todas(estado.qHist, 200);
  // las de Rápido (aún en su base) se ven en naranja, con sus propios botones
  const rapida = (v) => rVentaHTML(v, true).replace('<li class="', '<li class="de-rapido ')
    .replace('<span class="meta">#', `<span class="txt-rapido">${ico("zap")} Rápido</span> <span class="meta">#`);
  $("#historial").innerHTML = ventas.length ? ventas.map((v) => v.origen === "rapido" ? rapida(v) : `
    <li class="${v.anulada ? "anulada" : ""}">
      <div class="fila"><span><span class="meta">#${v.id} · ${fechaCorta(v.fecha)}</span>${v.rapido_id ? ` <span class="chip rapido" title="Vino del modo Rápido (venta rápida #${v.rapido_id})">${ico("zap")} Rápido</span>` : ""}</span>
        <span><strong>${dinero(v.total)}</strong>${v.anulada ? ' <span class="chip">anulada</span>' : ` <button class="link peligro" data-anular="${v.id}" title="Anular y devolver stock">Anular</button>`}</span></div>
      <div>${v.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}`).join(" · ")}</div>
      ${v.descuento > 0 ? `<div class="meta">Descuento −${dinero(v.descuento)} (antes ${dinero(v.total + v.descuento)})</div>` : ""}
      <div class="fila"><span class="chip-metodo">${esc(v.metodo_pago || "Efectivo")}</span>
        ${v.comprobante ? `<button class="ver-comp" data-comp="${esc(v.comprobante)}" data-vid="${v.id}">${ico("paperclip")} Ver comprobante</button>`
          : (!v.anulada && !["Efectivo", "Apartado"].includes(v.metodo_pago || "Efectivo")) ? `<span class="falta-comp" title="Tómale foto desde el celular: pestaña Ventas">${ico("camera")} Falta comprobante</span>` : ""}</div>
      ${v.nota ? `<div class="meta">${esc(v.nota)}</div>` : ""}
    </li>`).join("") : `<li class="meta">${estado.qHist ? "Sin resultados" : "Aún no hay ventas"}</li>`;
}

function elegirMetodo(m) {
  estado.metodo = m;
  $$("#metodos button").forEach((b) => b.classList.toggle("activo", b.dataset.m === m));
  $("#metodos").classList.remove("falta");
  $("#metodo-otro").hidden = m !== "otra";
  if (m === "otra") $("#metodo-otro").focus(); else $("#metodo-otro").value = "";
}

// Después de una venta por transferencia: foto del comprobante (opcional) desde el celular.
// La PC avisa al celular que tenga la app abierta (sin escanear) y también ofrece el QR directo a esa venta.
function pedirComprobante(id, total, metodo, origen = "principal") {
  estado.pedido = { origen, id };
  api.pedir_comprobante(origen, id);
  $("#foto-titulo").textContent = `${origen === "rapido" ? "Venta rápida" : "Venta"} #${id} · ${dinero(total)} · ${metodo}`;
  $("#foto-qr").hidden = true;
  $("#foto-ver-qr").hidden = false;
  $("#modal-foto").showModal();
}

async function mostrarQR(destino) {
  const m = estado.movil?.ok ? estado.movil : (estado.movil = await api.info_movil());
  if (!m.ok) { aviso(m.error, true); return false; }
  destino.querySelector(".qr").innerHTML = m.qr;
  destino.querySelector(".url").textContent = m.url;
  return true;
}

function venderDesdeInicio(p) {
  if (!p || p.stock <= 0) return aviso("Producto agotado", true);
  irA("rapido");
  if (R.tab !== "inicio") rTab("inicio");
  rAgregar({ origen: "principal", id: p.id, nombre: p.nombre_completo || p.nombre, precio: p.precio, stock: p.stock });
}

async function cobrar() {
  if (avisarDiaNuevo()) return;
  if (!estado.carrito.length) return aviso("Agrega productos a la venta", true);
  const metodo = estado.metodo === "otra" ? $("#metodo-otro").value.trim() : estado.metodo;
  if (!metodo) {
    $("#metodos").classList.add("falta");
    (estado.metodo === "otra" ? $("#metodo-otro") : $("#metodos button")).focus();
    return aviso(estado.metodo === "otra" ? "Escribe cuál fue el método de pago" : "Elige el método de pago", true);
  }
  const { subtotal, descuento } = totales();
  if (descuento >= subtotal) { $("#desc-monto").focus(); return aviso("El descuento debe ser menor que el total", true); }
  const r = await api.registrar_venta(estado.carrito.map(({ id, cantidad, precio }) => ({ id, cantidad, precio })), $("#nota-venta").value, metodo, descuento);
  if (!r.ok) return aviso(r.error, true);
  estado.carrito = [];
  $("#nota-venta").value = "";
  mostrarDescuento(false);
  elegirMetodo(null);
  aviso(`Venta #${r.id} registrada · ${dinero(r.total)}`);
  refrescar();
  if (metodo !== "Efectivo") pedirComprobante(r.id, r.total, metodo);
}

// ------------------------------------------------------------------ REPORTES
// Reportes (gráficos, meta del mes y sugerencias): metricas.js
const niceMax = (m) => { const p = 10 ** Math.floor(Math.log10(m)); return Math.ceil(m / p) * p; };
const abreviar = (v) => v >= 1e6 ? (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M" : v >= 1e3 ? (v / 1e3).toFixed(1).replace(/\.0$/, "") + "k" : Math.round(v);

// ------------------------------------------------------------------ eventos
function enlazar() {
  $$(".nav button[data-vista]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.vista)));

  // tema claro/oscuro: se recuerda en config.json (la ventana borra su memoria al cerrarse)
  const tema = pref("tema") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.dataset.theme = tema;
  $("#tema").onclick = () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    ponerPref("tema", t);
  };

  // inicio: buscador de disponibilidad
  const bi = $("#buscar-inicio"), desp = $("#desp-inicio");
  bi.addEventListener("input", debounce(buscarEnInicio, 120));
  bi.addEventListener("click", () => { if (bi.value.trim() && desp.hidden) buscarEnInicio(); });
  bi.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); moverSeleccion(1); }
    if (e.key === "ArrowUp") { e.preventDefault(); moverSeleccion(-1); }
    if (e.key === "Enter" && !desp.hidden && opcionesInicio.length) { e.preventDefault(); elegirProducto(opcionesInicio[selInicio]); }
    if (e.key === "Escape") { if (!desp.hidden) desp.hidden = true; else { bi.value = ""; resaltarBotones(false); } }
  });
  document.addEventListener("mousedown", (e) => { if (!e.target.closest(".buscador")) desp.hidden = true; });
  const registrarDesdeInicio = () => formProducto(separarConsulta(bi.value.trim()), (x) => { estado.fichaId = x.id; });
  const recordarDesdeInicio = () => formRecordatorio(bi.value.trim());
  $("#ini-registrar").onclick = registrarDesdeInicio;
  $("#ini-recordar").onclick = recordarDesdeInicio;
  desp.addEventListener("click", (e) => {
    const op = e.target.closest(".opcion");
    if (op) return elegirProducto(opcionesInicio[+op.dataset.i]);
    const b = e.target.closest("button[data-ini]");
    if (b?.dataset.ini === "registrar") { desp.hidden = true; registrarDesdeInicio(); }
    if (b?.dataset.ini === "recordar") { desp.hidden = true; recordarDesdeInicio(); }
  });
  $("#ficha-inicio").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-f]");
    const p = estado.ficha;
    if (!b || !p) return;
    if (b.dataset.f === "vender") venderDesdeInicio(p);
    if (b.dataset.f === "stock") formEntrada(p);
    if (b.dataset.f === "editar") formProducto(p);
    if (b.dataset.f === "cerrar") { estado.fichaId = null; pintarFicha(); bi.focus(); }
  });
  $("#recordatorios").addEventListener("click", async (e) => {
    const reg = e.target.closest("[data-rec-reg]"), x = e.target.closest("[data-rec-x]");
    if (reg) {
      const r = estado.recordatorios.find((r) => r.id === +reg.dataset.recReg);
      // al guardar el producto, el recordatorio se da por resuelto
      formProducto(separarConsulta(r.texto), () => api.resolver_recordatorio(r.id).then(refrescar));
    }
    if (x && confirm("¿Descartar este recordatorio?")) { await api.resolver_recordatorio(+x.dataset.recX); refrescar(); }
  });

  // inventario
  $("#buscar-prod").addEventListener("input", debounce((e) => { estado.qProd = e.target.value; pintarInventario(); }));
  $("#nuevo-prod").onclick = () => formProducto();
  $("#nuevo-tipo").onclick = () => formTipo();
  $("#inv-grupos").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-acc], button[data-t]");
    if (!b) return;
    if (b.dataset.t) {
      const t = estado.tipos.find((x) => x.id === +b.dataset.id);
      if (b.dataset.t === "add") formProducto({ tipo: t.nombre, categoria: t.categoria });
      if (b.dataset.t === "editar") formTipo(t);
      if (b.dataset.t === "borrar" && confirm(`¿Eliminar el tipo «${t.nombre}»?`)) {
        const r = await api.eliminar_tipo(t.id);
        r.ok ? aviso("Tipo eliminado") : aviso(r.error, true);
        refrescar();
      }
      return;
    }
    const p = estado.productos.find((x) => x.id === +b.dataset.id);
    if (b.dataset.acc === "editar") formProducto(p);
    if (b.dataset.acc === "entrada") formEntrada(p);
    if (b.dataset.acc === "borrar" && confirm(`¿Eliminar «${p.nombre_completo}»? El historial de ventas se conserva.`)) {
      await api.eliminar_producto(p.id);
      aviso("Producto eliminado");
      refrescar();
    }
  });

  // ventas
  const bv = $("#buscar-venta");
  bv.addEventListener("input", debounce(buscarParaVenta, 100));
  bv.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { selSug = Math.min(selSug + 1, sugeridos.length - 1); pintarSugerencias(); e.preventDefault(); }
    if (e.key === "ArrowUp") { selSug = Math.max(selSug - 1, 0); pintarSugerencias(); e.preventDefault(); }
    if (e.key === "Enter" && sugeridos.length) { agregarAlCarrito(sugeridos[selSug]); e.preventDefault(); }
    if (e.key === "Escape") { bv.value = ""; sugeridos = []; pintarSugerencias(); }
  });
  $("#sugerencias").addEventListener("click", (e) => {
    const li = e.target.closest("li[data-i]");
    if (li) agregarAlCarrito(sugeridos[+li.dataset.i]);
  });
  $("#carrito").addEventListener("input", (e) => {
    const inp = e.target.closest("input[data-i]");
    if (!inp) return;
    const it = estado.carrito[+inp.dataset.i];
    let v = parseFloat(inp.value) || 0;
    if (inp.dataset.k === "cantidad") v = Math.max(1, Math.min(it.stock, Math.round(v)));
    it[inp.dataset.k] = v;
    inp.closest("tr").children[3].textContent = dinero(it.cantidad * it.precio);
    pintarTotal();
  });
  $("#carrito").addEventListener("change", pintarCarrito);
  $("#carrito").addEventListener("click", (e) => {
    const b = e.target.closest("[data-quitar]");
    if (b) { estado.carrito.splice(+b.dataset.quitar, 1); pintarCarrito(); }
  });
  $("#cobrar").onclick = cobrar;
  $("#abrir-desc").onclick = () => mostrarDescuento(true);
  $("#quitar-desc").onclick = () => mostrarDescuento(false);
  $("#desc-monto").addEventListener("input", pintarTotal);
  $("#desc-monto").addEventListener("keydown", (e) => { if (e.key === "Enter") cobrar(); });
  $("#metodos").addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (b) elegirMetodo(b.dataset.m); });
  $("#metodo-otro").addEventListener("keydown", (e) => { if (e.key === "Enter") cobrar(); });
  $("#buscar-hist").addEventListener("input", debounce((e) => { estado.qHist = e.target.value; pintarVentas(); }));
  $("#historial").addEventListener("click", async (e) => {
    const c = e.target.closest("[data-comp]");
    if (c && estado.movil?.ok) {
      $("#comp-titulo").textContent = `Comprobante de la venta #${c.dataset.vid}`;
      $("#comp-img").src = `${estado.movil.base}/fotos/${c.dataset.comp}?t=${estado.movil.token}`;
      $("#modal-comprobante").showModal();
      return;
    }
    const b = e.target.closest("[data-anular]");
    if (b && confirm(`¿Anular la venta #${b.dataset.anular}? El stock se devolverá al inventario.`)) {
      const r = await api.anular_venta(+b.dataset.anular);
      r.ok ? aviso("Venta anulada") : aviso(r.error, true);
      refrescar();
    }
  });

  // reportes
  estado.regFecha = hoyISO();
  $("#reg-fecha").value = estado.regFecha;
  $("#reg-fecha").onchange = (e) => { estado.regFecha = e.target.value || hoyISO(); pintarRegistros(); };
  $$("#reg-periodos button").forEach((b) => b.addEventListener("click", () => {
    estado.regPeriodo = b.dataset.p;
    $$("#reg-periodos button").forEach((x) => x.classList.toggle("activo", x === b));
    pintarRegistros();
  }));
  $("#buscar-reg").addEventListener("input", debounce((e) => { estado.qReg = e.target.value; pintarRegistros(); }));
  $$("#reg-ver button").forEach((b) => b.addEventListener("click", () => {
    estado.regVer = b.dataset.ver;
    $$("#reg-ver button").forEach((x) => x.classList.toggle("activo", x === b));
    pintarRegistros();
  }));
  $("#reg-anadir").onclick = () => anadirADia();
  $("#reg-dias").addEventListener("click", (e) => { const b = e.target.closest("[data-reg-anadir]"); if (b) anadirADia(b.dataset.regAnadir); });
  $("#fecha-ref").value = estado.fechaRef;
  $("#fecha-ref").onchange = (e) => { estado.fechaRef = e.target.value || hoyISO(); pintarReportes(); };
  $$("#periodos button").forEach((b) => b.addEventListener("click", () => {
    estado.periodo = b.dataset.p;
    $$("#periodos button").forEach((x) => x.classList.toggle("activo", x === b));
    pintarReportes();
  }));
  $("#exportar").onclick = async () => {
    const r = await api.exportar_obsidian(estado.periodo, estado.fechaRef);
    aviso(r.ok ? "Reporte guardado en la bóveda de Obsidian" : r.error, !r.ok);
  };
  addEventListener("resize", debounce(() => estado.vista === "reportes" && pintarReportes(), 200));

  // atajos
  addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.key.toLowerCase() === "f") {
      e.preventDefault();
      const id = { inicio: "#buscar-inicio", ventas: "#buscar-hist", inventario: "#buscar-prod" }[estado.vista];
      if (id) $(id).focus(); else irA("inicio");
    }
    if (e.altKey && "1234".includes(e.key)) irA(["inicio", "inventario", "rapido", "reportes"][+e.key - 1]);
    if (e.altKey && e.key.toLowerCase() === "r") { e.preventDefault(); irA("rapido"); }
  });
}

// ------------------------------------------------------------------ celular, reactividad y actualizaciones
function enlazarExtras() {
  // Fotos de productos: vista previa grande al pasar el mouse y visor al hacer clic
  const prev = $("#foto-hover"), prevImg = prev.querySelector("img");
  const ubicar = (e) => {
    const w = prev.offsetWidth, h = prev.offsetHeight, m = 18;
    let x = e.clientX + m, y = e.clientY - h / 2;
    if (x + w > innerWidth - 8) x = e.clientX - w - m;
    y = Math.max(8, Math.min(y, innerHeight - h - 8));
    prev.style.left = x + "px"; prev.style.top = y + "px";
  };
  document.addEventListener("mouseover", (e) => {
    const t = e.target.closest?.("img.thumb");
    if (!t || document.querySelector("dialog[open]")) return;
    prevImg.src = t.src; prev.hidden = false; ubicar(e);
  });
  document.addEventListener("mousemove", (e) => { if (!prev.hidden) ubicar(e); });
  document.addEventListener("mouseout", (e) => { if (e.target.closest?.("img.thumb")) prev.hidden = true; });
  document.addEventListener("click", (e) => {
    const t = e.target.closest?.("img.thumb");
    if (!t) return;
    e.preventDefault(); e.stopPropagation(); // que no abra la fila/ficha debajo
    prev.hidden = true;
    $("#img-grande").src = t.src;
    $("#img-titulo").textContent = t.alt || "";
    $("#modal-imagen").showModal();
  }, true);
  $("#modal-imagen").addEventListener("click", () => $("#modal-imagen").close());

  $("#abrir-movil").onclick = async () => {
    const m = estado.movil || (estado.movil = await api.info_movil());
    if (!m.ok) return aviso(m.error, true);
    $("#qr-wrap").innerHTML = m.qr;
    $("#url-movil").textContent = m.url;
    $("#modal-movil").showModal();
  };
  $("#cerrar-movil").onclick = () => $("#modal-movil").close();
  $("#comp-cerrar").onclick = () => $("#modal-comprobante").close();
  $("#foto-ver-qr").onclick = async () => {
    const p = estado.pedido;
    const m = await api.info_movil(null, p ? `${p.origen}-${p.id}` : null);
    if (!m.ok) return aviso(m.error, true);
    $("#foto-qr .qr").innerHTML = m.qr;
    $("#foto-qr .url").textContent = m.url;
    $("#foto-qr").hidden = false;
    $("#foto-ver-qr").hidden = true;
  };
  $("#foto-cerrar").onclick = () => $("#modal-foto").close();
  $("#modal-foto").addEventListener("close", () => { estado.pedido = null; api.cancelar_pedido(); });
  $("#qrp-cerrar").onclick = () => { $("#modal-qr-prod").close(); estado.esperandoFoto = null; };
  $("#actualizar-hist").onclick = async () => {
    const b = $("#actualizar-hist");
    b.classList.add("girando");
    await pintarVentas();
    setTimeout(() => b.classList.remove("girando"), 400);
    aviso("Historial actualizado");
  };

  // Reactividad: si el celular sube una foto o crea un producto, la PC se actualiza sola.
  let ultimo = null;
  setInterval(async () => {
    const n = await api.ping();
    if (ultimo !== null && n !== ultimo) {
      if (document.querySelector("dialog[open]:not(#modal-foto):not(#modal-qr-prod)")) return; // se aplica al cerrar la ventana
      refrescar();
      if ($("#modal-qr-prod").open) {
        const llego = estado.esperandoFoto && (await api.listar_productos("")).find((p) => p.id === estado.esperandoFoto)?.foto;
        if (llego) { $("#modal-qr-prod").close(); estado.esperandoFoto = null; aviso("Foto recibida"); ultimo = n; return; }
      }
      if (!$("#modal-foto").open) aviso("Cambios recibidos del celular");
      if ($("#modal-foto").open && !(await api.estado_pedido())) { $("#modal-foto").close(); aviso("Comprobante recibido"); ultimo = n; return; }
    }
    ultimo = n;
  }, 2000);

  $("#update-x").onclick = () => ($("#update").hidden = true);
  $("#update-btn").onclick = async () => {
    $("#update-btn").disabled = true;
    $("#update-txt").textContent = "Descargando actualización… la app se reiniciará sola.";
    const r = await api.instalar_actualizacion();
    if (!r.ok) { aviso(r.error, true); $("#update-btn").disabled = false; }
  };
}

document.addEventListener("click", (e) => {
  $$(".paleta:not([hidden])").forEach((p) => { if (!p.parentElement.contains(e.target)) p.hidden = true; });
});

window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  estado.prefs = await api.preferencias().catch(() => ({}));
  ponerIconos();
  enlazar();
  enlazarExtras();    // celular, fotos y comprobantes
  enlazarRapido();
  enlazarApartados();
  enlazarNuevos();    // gastos, descontar, anotaciones y proveedores (extras.js)
  enlazarDeudas();    // deudas y gastos fijos (deudas.js)
  api.version().then((v) => ($("#version").textContent = "v" + v));
  estado.movil = await api.info_movil();
  await cargarListas();
  recuperarCarritos();
  irA(estado.carrito?.length && !R.carrito.length ? "ventas" : R.carrito.length ? "rapido" : "inicio");
  // día nuevo con la app abierta: revisa cada 30 s y al volver a la ventana
  $("#dia-nuevo-ok").onclick = actualizarDiaNuevo;
  $("#modal-dia-nuevo").addEventListener("cancel", (e) => e.preventDefault());   // Esc no la cierra
  setInterval(avisarDiaNuevo, 30000);
  window.addEventListener("focus", avisarDiaNuevo);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) avisarDiaNuevo(); });
  api.buscar_actualizacion().then((u) => {
    if (!u.hay) return;
    $("#update-txt").textContent = `Hay una versión nueva disponible: ${u.version}`;
    $("#update").hidden = false;
  });
});
