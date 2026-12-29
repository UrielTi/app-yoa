/* RÁPIDO — modo aparte para empezar a usar la app ya:
 * registrar productos solo con nombre y precio, y vender sin cantidades ni ubicación.
 * Guarda todo en su propia base (rapido.db). Si se vende algo que ya está en el inventario principal,
 * su stock se descuenta en el momento (la venta sigue en Rápido hasta pasarla a Ventas).
 * Desde Inventario y Ventas se «extrae» lo rápido al inventario principal. */
"use strict";

const R = {
  tab: "inicio", carrito: [], metodo: null, sug: [], sel: 0, qInv: "",
  regPeriodo: "mes", regFecha: null, metPeriodo: "dia", metFecha: null,
  ext: {}, // valores escritos en la ventana de extraer (se conservan al cambiar las fechas)
  literal: false, // «Dejar como lo escribí»: no aplicar el corrector
  pasado: null,   // «2026-12-22»: registrando ventas de un día pasado (dentro de la pestaña Vender)
  modo: "hoy", carritos: { hoy: [], pasado: [] }, // cada modo con su propio carrito
  refsExtra: [], // otras referencias a las que sirve el producto que se está registrando
  nuevas: new Set(), // ventas registradas en esta sesión («r12» rápida, «p40» de Ventas): se resaltan
};
const pl = (n, uno, varios = uno + "s") => `${n} ${n === 1 ? uno : varios}`;
const hora = (iso) => iso.slice(11, 16);
const numero = (v) => { const n = parseFloat(String(v ?? "").replace(",", ".")); return Number.isFinite(n) ? n : NaN; };

async function pintarRapido() {
  $$("#r-tabs button").forEach((b) => b.classList.toggle("activo", b.dataset.t === R.tab));
  $$(".r-tab").forEach((t) => t.classList.toggle("activa", t.id === "rt-" + R.tab));
  const [p, desc] = await Promise.all([api.pendientes_rapido(), api.rapido_por_descontar()]);
  rPintarPendientes(p);
  avisoDescontar("#r-descontar", desc.unidades);
  rUbicarVenta();
  if (R.tab === "metricas") R.tab = "inicio";   // Métricas rápidas se quitó: todo está en Reportes
  await { inicio: rInicio, inventario: rInventario, registro: rRegistro }[R.tab]();
}

/* La ventana de vender es una sola: en la pestaña Vender, arriba para hoy o dentro del recuadro
 * naranja mientras se anotan ventas de un día pasado. Cada modo conserva su propio carrito. */
function rUbicarVenta() {
  const modo = R.tab === "inicio" && R.pasado ? "pasado" : "hoy";
  if (modo === R.modo) return;
  R.carritos[R.modo] = R.carrito;
  R.carrito = R.carritos[modo];
  R.modo = modo;
  const venta = $("#rt-venta");
  (modo === "pasado" ? $("#r-pas-slot") : $("#rt-inicio")).appendChild(venta);
  rMetodo(null);
  rDescuento(false);
  $("#r-buscar").value = "";
  $("#r-reg-nombre").value = "";
  rPrevia();
}

// día en que se guarda lo que se registra/vende ahora: el pasado solo en la pestaña Vender, con el recuadro naranja
const rDia = () => (R.modo === "pasado" ? R.pasado : "");
const fechaDia = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long" }).replace(/^\p{L}/u, (c) => c.toUpperCase());
const ayerISO = () => { const d = new Date(Date.now() - new Date().getTimezoneOffset() * 60000 - 864e5); return d.toISOString().slice(0, 10); };

function rEntrarPasado(fecha) {
  if (!fecha) return aviso("Elige el día", true);
  if (fecha > hoyISO()) return aviso("Ese día todavía no llega", true);
  if (fecha === hoyISO()) { aviso("Ese día es hoy: véndelo normal aquí mismo"); return rTab("inicio"); }
  R.pasado = fecha;
  R.tab = "inicio";
  pintarRapido().then(() => { scrollTo({ top: 0 }); $("#r-buscar").focus({ preventScroll: true }); });
}

function rSalirPasado() {
  if (R.carrito.length && !confirm("El carrito tiene productos sin registrar. ¿Salir igual? Se descartan.")) return;
  R.carritos.pasado = R.carrito = [];
  R.pasado = null;
  pintarRapido();
}

/* Recordatorio: hay registros rápidos listos para pasar al inventario principal.
 * Se puede ocultar; vuelve a abrirse solo cuando aparecen registros nuevos. */
function rPintarPendientes(p) {
  const caja = $("#r-pend"), n = p.productos + p.ventas;
  R.pend = p;
  caja.hidden = !n;
  if (!n) return;
  const oculto = +(pref("r-pend-oculto") ?? -1);
  const plegado = oculto >= n;   // ocultado con estos mismos (o más) pendientes
  if (oculto > n) ponerPref("r-pend-oculto", n);   // ya se pasaron algunos: recordar la cifra nueva
  const detalle = [p.productos ? pl(p.productos, "producto") : "", p.ventas ? pl(p.ventas, "venta") : ""].filter(Boolean).join(" · ");
  caja.classList.toggle("plegado", plegado);
  caja.innerHTML = plegado
    ? `<button class="r-pend-mini" data-pend="abrir" title="Mostrar el recordatorio">${ico("check")} ${detalle} listos para pasar ${ico("chevron-down")}</button>`
    : `<button class="r-pend-ir" data-pend="ir" title="Abrir Inventario para pasarlos">
         <span class="r-pend-check">${ico("check")}</span>
         <span class="r-pend-txt"><b>Lo nuevo que vendiste está listo para pasar al inventario</b>
           <span>${detalle} · toca aquí para pasarlos</span></span>
         <span class="r-pend-flecha">Pasar al inventario ${ico("arrow-right")}</span></button>
       <button class="r-pend-x" data-pend="ocultar" title="Ocultar este recordatorio">${ico("x")}</button>`;
}

async function rIrAPasar() {
  const p = R.pend || (await api.pendientes_rapido());
  if (p.productos) { irA("inventario"); await abrirExtraerProductos(); }
  else if (p.ventas) await abrirExtraerVentas();
}

function rTab(t) {
  R.tab = t;
  pintarRapido();
  if (t === "inicio") $("#r-buscar").focus();
}

/* ---------------------------------------------------------------- INICIO RÁPIDO: vender + registrar */
/* ¿Cuándo fue la venta? Hoy: «Ahora» (lo normal) o una franja que ya pasó, para lo que se anota tarde.
 * En un día pasado hay que elegir la franja (o «No sé»). */
// las 4 de siempre más la de temprano (7–10) y la de la noche (9–12)
let FRANJAS_UI = [
  { k: "7-10", corta: "7–10", txt: "7 a. m. – 10 a. m.", desde: 7 },
  { k: "10-13", corta: "10–1", txt: "10 a. m. – 1 p. m.", desde: 10 },
  { k: "13-15", corta: "1–3", txt: "1 p. m. – 3 p. m.", desde: 13 },
  { k: "15-18", corta: "3–6", txt: "3 p. m. – 6 p. m.", desde: 15 },
  { k: "18-21", corta: "6–9", txt: "6 p. m. – 9 p. m.", desde: 18 },
  { k: "21-24", corta: "9–12", txt: "9 p. m. – 12 a. m.", desde: 21 },
];
function rPintarFranja() {
  const pasado = !!rDia(), h = new Date().getHours();
  if (R.franjaModo !== pasado) { R.franja = pasado ? null : ""; R.franjaModo = pasado; }
  const ops = [...(pasado ? [] : [{ k: "", corta: "Ahora" }]), ...FRANJAS_UI, ...(pasado ? [{ k: "", corta: "No sé", nose: true }] : [])];
  $("#r-franja").innerHTML = ops.map((f) => {
    const futura = !pasado && f.desde != null && h < f.desde;
    const activo = R.franja === f.k && (f.k !== "" || (pasado ? R.franjaNoSe : true));
    return `<button type="button" data-franja="${f.k}" ${f.nose ? "data-nose" : ""} class="${activo ? "activo" : ""}" ${futura ? "disabled title='Todavía no llega'" : `title="${esc(f.txt || "")}"`}>${f.corta}</button>`;
  }).join("");
  const tarde = !pasado && h >= 21;
  $("#r-franja-caja").classList.toggle("ojo", tarde || (pasado && R.franja == null));
  $("#r-franja-txt").innerHTML = pasado
    ? (R.franja == null ? "Elige el lapso en que se vendió: así la gráfica del día queda bien." : R.franja ? `Se guarda en la franja de ${FRANJAS_UI.find((f) => f.k === R.franja).txt}` : "Se guarda sin franja (sale como registrada tarde).")
    : R.franja ? `Se guarda en la franja de ${FRANJAS_UI.find((f) => f.k === R.franja).txt}: para lo que se vendió antes y se anota ahora.`
    : tarde ? `${ico("history")} Ya es de noche: si es una venta que se olvidó anotar, elige en qué franja fue (si se vendió ahora, déjalo en «Ahora»).`
    : "Si se vendió hace rato y apenas se anota (hubo bolea), elige la franja en que fue.";
}

function rPintarPasado() {
  const pasado = !!R.pasado;
  $("#r-pas-ini").hidden = pasado;
  $("#r-pas-zona").hidden = !pasado;
  $("#r-pas-fecha").max = $("#r-pas-cambiar").max = ayerISO();
  if (!$("#r-pas-fecha").value) $("#r-pas-fecha").value = ayerISO();
  if (pasado) {
    $("#r-pas-dia").textContent = fechaDia(R.pasado);
    $("#r-pas-cambiar").value = R.pasado;
  }
}

async function rInicio() {
  rPintarPasado();
  rPintarFranja();
  await rBuscar();
  rPintarCarrito();
  const dia = (await api.rapido_registro("dia", rDia() || hoyISO())).dias[0];
  // las de Rápido y las que se fueron directo a Ventas (todo su carrito ya estaba en el inventario)
  const ventas = dia ? [...dia.ventas.map((v) => ({ ...v, _o: "r" })), ...dia.principales.map((v) => ({ ...v, _o: "p" }))] : [];
  // en un día pasado la hora es la de ahora, no la de la venta: lo último registrado va primero
  const nueva = (v) => R.nuevas.has(`${v._o}${v.id}`);
  ventas.sort((a, b) => (nueva(b) - nueva(a)) || (rDia() ? 0 : b.fecha.localeCompare(a.fecha)) || (b.id - a.id));
  $("#r-hoy-tit").textContent = rDia() ? `Ventas del ${fechaDia(rDia())}` : "Ventas de hoy";
  $("#r-hoy-total").textContent = dia && dia.n_ventas ? `· ${pl(dia.n_ventas, "venta")} · ${dinero(dia.total)}${dia.gastado ? ` · gastos −${dinero(dia.gastado)}` : ""}` : "";
  pintarBadgeGastos("#r-badge-gastos", rDia());
  $("#r-hoy").innerHTML = ventas.length ? ventas.map((v) => {
      const html = v._o === "r" ? rVentaHTML(v) : rVentaPrincipalHTML(v);
      return nueva(v) ? html.replace("<li class=\"", `<li class="nueva `) : html;
    }).join("")
    : `<li class="meta">${rDia() ? "Aún no hay ventas registradas ese día." : "Aún no hay ventas hoy en Rápido."}</li>`;
  // la lista tiene su propia barra: si estaba bajada, la venta recién registrada quedaba cortada arriba
  // (se veía el descuento pero no el producto). Vuelve arriba para que se vea completa.
  if (R.irArriba) { R.irArriba = false; $("#r-hoy").scrollTop = 0; }
  pintarDiaVender();
}

// Venta que quedó en Ventas (inventario principal): se muestra en el día para que se vea todo junto
function rVentaPrincipalHTML(v) {
  return `<li class="${v.anulada ? "anulada" : ""}">
    <div class="fila"><span class="meta">Ventas #${v.id}${rDia() ? "" : ` · ${hora(v.fecha)}`}</span><strong>${dinero(v.total)}</strong></div>
    <div>${v.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}`).join(" · ")}</div>
    ${v.descuento > 0 ? `<div class="meta">Descuento −${dinero(v.descuento)}</div>` : ""}
    <div class="fila"><span class="chip-metodo">${esc(v.metodo_pago || "Efectivo")}</span>
      ${v.anulada ? '<span class="chip">anulada</span>' : '<span class="chip ok">En Ventas (inventario)</span>'}</div>
    ${v.nota ? `<div class="meta">${esc(v.nota)}</div>` : ""}
  </li>`;
}

/* «Sirve para: 17 Pro Max · 16 Pro · …»: todas las referencias del producto, con las buscadas resaltadas y primero. */
function rSirveHTML(p, q) {
  const refs = p.refs_todas || p.refs || [];
  if (refs.length < 2 && p.origen !== "principal") return "";   // con una sola, ya está en el nombre
  if (!refs.length) return "";
  const toks = norm(q).split(/\s+/).filter(Boolean);
  const pega = (r) => toks.length && toks.some((k) => norm(r).split(/\s+/).includes(k));
  const orden = [...refs].sort((a, b) => pega(b) - pega(a));
  return `<span class="r-sirve">Sirve para: ${orden.map((r) => `<span class="r-ref ${pega(r) ? "si" : ""}">${resaltar(r, q)}</span>`).join("")}</span>`;
}
// del inventario el nombre ya trae todas las referencias («Lente · 17 Pro Max, 16 Pro…»): se muestra solo el tipo y abajo «Sirve para»
const rNombreCorto = (p) => (p.origen === "principal" && p.tipo && (p.refs_todas || []).length ? p.tipo : p.nombre);

async function rBuscar() {
  const q = $("#r-buscar").value.trim();
  const r = await api.rapido_productos(q, true);
  if ($("#r-buscar").value.trim() !== q) return;   // ya escribieron otra cosa: vale la búsqueda más nueva
  R.qBuscado = q;
  const rap = r.rapidos.slice(0, q ? 30 : 10), pri = q ? r.principal.slice(0, 10) : [];
  R.sug = [...rap, ...pri];
  R.sel = Math.min(R.sel, Math.max(R.sug.length - 1, 0));
  const op = (p, i) => `<li class="op ${i === R.sel ? "sel" : ""}" data-i="${i}">
      <span class="r-op-txt"><span>${p.origen === "principal" ? tipoIco(p.icono, p.nombre) : ico("zap", "tipo")}${resaltar(rNombreCorto(p), q)}
        ${p.origen === "principal" ? (p.stock > 0 ? `<span class="meta">· ${p.stock} en stock</span>` : '<span class="agotado-inv">· agotado en el inventario</span>')
          : p.extraido ? `<span class="chip ok">en inventario</span>` : ""}</span>
        ${rSirveHTML(p, q)}</span>
      <b>${dinero(p.precio)}</b></li>`;
  let html = "";
  if (rap.length) html += `<li class="grupo">${q ? "Productos nuevos" : "Productos nuevos (aún sin pasar al inventario)"}</li>` + rap.map((p, i) => op(p, i)).join("");
  if (pri.length) html += `<li class="grupo">Del inventario principal <span class="meta">— al venderlo se descuenta su stock</span></li>` + pri.map((p, i) => op(p, rap.length + i)).join("");
  if (q && !R.sug.some((p) => norm(p.nombre) === norm(q))) html += `<li class="nuevo" data-nuevo title="Pasa este nombre al formulario de la derecha">
      <span class="r-nuevo-mas">${ico("plus")}</span>
      <span class="r-nuevo-txt"><b>Registrar «${esc(q)}»</b><span>${R.sug.length ? "¿No es ninguno de estos? " : "No está registrado. "}Toca aquí y ponle el precio a la derecha</span></span>
      ${ico("arrow-right")}</li>`;
  if (!html) html = `<li class="meta vacia">Aún no hay productos nuevos: si vendes algo que no está en el inventario, regístralo a la derecha (solo nombre y precio).</li>`;
  $("#r-sug").innerHTML = html;
}

// Lo que es del inventario principal descuenta su stock al venderlo: no se puede vender más de lo que hay.
function confirmaStock(it, cantidad) {
  const stock = it.origen === "principal" ? it.stock : it.principal_id ? it.principal_stock : null;
  if (stock == null) return true;
  const pid = it.origen === "principal" ? it.id : it.principal_id;
  const enCarro = R.carrito.filter((x) => x !== it && (x.origen === "principal" ? x.id : x.principal_id) === pid).reduce((s, x) => s + x.cantidad, 0);
  if (cantidad + enCarro <= stock) return true;
  aviso(stock > 0 ? `Solo quedan ${stock} de «${it.nombre}» en el inventario. Si hay más, corrige el stock en Inventario.`
    : `«${it.nombre}» está agotado en el inventario. Si sí hay, corrige el stock en Inventario.`, true);
  return false;
}

function rAgregar(p) {
  if (!p) return;
  const ya = R.carrito.find((x) => x.origen === p.origen && x.id === p.id);
  if (!confirmaStock(ya || p, (ya?.cantidad || 0) + 1)) return;
  if (ya) ya.cantidad++;
  else R.carrito.push({ origen: p.origen, id: p.id, nombre: p.nombre, lista: p.precio, precio: p.precio, cantidad: 1, stock: p.stock,
    principal_id: p.origen === "principal" ? p.id : p.principal_id || null,
    principal_stock: p.origen === "principal" ? p.stock : p.principal_stock ?? null });
  $("#r-buscar").value = "";
  R.sel = 0;
  rBuscar();
  rPintarCarrito();
  $("#r-buscar").focus();
}

function rPintarCarrito() {
  $("#r-carrito").innerHTML = R.carrito.map((it, i) => `
    <tr>
      <td>${esc(it.nombre)}${it.principal_id ? ` <span class="chip" title="Al vender se descuenta del stock del inventario">inventario</span>` : ""}
        <div class="meta lista-precio" data-lista="${i}" ${it.precio === it.lista ? "hidden" : ""}>Precio normal ${dinero(it.lista)}</div></td>
      <td class="n"><input class="precio" type="number" min="1" step="any" value="${it.precio}" data-i="${i}" title="Cambia el precio solo para esta venta"></td>
      <td class="n"><span class="pasos-cant"><button class="link" data-menos="${i}" title="Una menos">${ico("minus")}</button><b>${it.cantidad}</b><button class="link" data-mas="${i}" title="Una más">${ico("plus")}</button></span></td>
      <td class="n" data-sub="${i}">${dinero(it.cantidad * it.precio)}</td>
      <td class="acc"><button class="link peligro" data-quitar="${i}" title="Quitar">${ico("x")}</button></td>
    </tr>`).join("");
  $("#r-carrito-vacio").hidden = R.carrito.length > 0;
  const n = R.carrito.reduce((s, it) => s + it.cantidad, 0);
  $("#r-carro-n").textContent = n ? pl(n, "producto") : "";
  $(".r-carro").classList.toggle("lleno", n > 0);
  rPintarTotal();
}

function rTotales() {
  const subtotal = R.carrito.reduce((s, it) => s + it.cantidad * (it.precio || 0), 0);
  const descuento = $("#r-desc-campo").hidden ? 0 : Math.max(0, numero($("#r-desc-monto").value) || 0);
  return { subtotal, descuento, total: subtotal - descuento };
}

function rPintarTotal() {
  const t = rTotales();
  $("#r-desglose").hidden = !t.descuento;
  $("#r-subtotal").textContent = dinero(t.subtotal);
  $("#r-desc").textContent = "−" + dinero(t.descuento);
  $("#r-total").textContent = dinero(t.total);
  $("#r-total").classList.toggle("mal", t.descuento > 0 && t.total <= 0);
}

function rApartar() {
  if (avisarDiaNuevo()) return;
  if (!R.carrito.length) { $("#r-buscar").focus(); return aviso("Agrega al menos un producto al carrito", true); }
  if (R.carrito.some((it) => !(it.precio > 0))) return aviso("Revisa los precios: deben ser mayores que 0", true);
  const { subtotal, descuento } = rTotales();
  if (descuento >= subtotal) return aviso("El descuento debe ser menor que el total", true);
  const enInv = rTodoEnInventario();   // todo del inventario: se aparta allí y se reserva el stock
  abrirApartado({
    origen: enInv ? "principal" : "rapido", descuento, nota: $("#r-nota").value, fecha: rDia(),
    items: enInv ? enInv.map(({ id, cantidad, precio }) => ({ id, cantidad, precio }))
      : R.carrito.map(({ origen, id, cantidad, precio }) => ({ origen, id, cantidad, precio })),
    lineas: (enInv || R.carrito).map((it) => ({ nombre: it.nombre, cantidad: it.cantidad, precio: it.precio })),
    destinoTexto: enInv ? "Todo está en el inventario: queda reservado allí" : "",
    alListo: () => { R.carrito.length = 0; $("#r-nota").value = ""; rDescuento(false); rMetodo(null); },
  });
}

function rDescuento(si) {
  $("#r-desc-campo").hidden = !si;
  $("#r-abrir-desc").hidden = si;
  if (si) $("#r-desc-monto").focus(); else $("#r-desc-monto").value = "";
  rPintarTotal();
}

function rMetodo(m) {
  R.metodo = m;
  $$("#r-metodos button").forEach((b) => b.classList.toggle("activo", b.dataset.m === m));
  $("#r-metodos").classList.remove("falta");
  $("#r-metodo-otro").hidden = m !== "otra";
  if (m === "otra") $("#r-metodo-otro").focus(); else $("#r-metodo-otro").value = "";
}

/* ¿Todo lo del carrito ya está en el inventario principal y con stock? Un apartado así se guarda en
 * el inventario (el stock queda reservado allí). Devuelve las líneas o null. */
function rTodoEnInventario() {
  if (!R.carrito.length || R.carrito.some((it) => !it.principal_id)) return null;
  const lineas = {};
  for (const it of R.carrito) {
    const l = (lineas[it.principal_id] ||= { id: it.principal_id, nombre: it.nombre, cantidad: 0, precio: it.precio, stock: it.principal_stock });
    l.cantidad += it.cantidad;
    if (it.precio !== l.precio) return null;   // mismo producto a dos precios: que siga en Rápido
  }
  const ls = Object.values(lineas);
  return ls.every((l) => l.stock != null && l.cantidad <= l.stock) ? ls : null;
}

async function rCobrar() {
  if (avisarDiaNuevo()) return;
  if (!R.carrito.length) { $("#r-buscar").focus(); return aviso("Agrega al menos un producto", true); }
  if (R.carrito.some((it) => !(it.precio > 0))) return aviso("Revisa los precios: deben ser mayores que 0", true);
  const metodo = R.metodo === "otra" ? $("#r-metodo-otro").value.trim() : R.metodo;
  if (!metodo) {
    $("#r-metodos").classList.add("falta");
    return aviso(R.metodo === "otra" ? "Escribe cuál fue el método de pago" : "Elige el método de pago", true);
  }
  const { subtotal, descuento } = rTotales();
  if (descuento >= subtotal) { $("#r-desc-monto").focus(); return aviso("El descuento debe ser menor que el total", true); }
  if (R.franja == null) {   // día pasado: que diga en qué lapso fue (o «No sé»)
    $("#r-franja").classList.add("falta");
    return aviso("Elige en qué franja fue la venta (o «No sé»)", true);
  }
  const r = await api.rapido_registrar_venta(R.carrito.map(({ origen, id, precio, cantidad }) => ({ origen, id, precio, cantidad })),
    metodo, descuento, $("#r-nota").value, rDia(), R.franja || "");
  if (!r.ok) return aviso(r.error, true);
  const franjaTxt = R.franja ? ` · franja ${FRANJAS_UI.find((f) => f.k === R.franja).corta}` : "";
  if (!rDia()) R.franja = "";   // hoy vuelve a «Ahora»; en un día pasado se queda (suelen ser varias del mismo lapso)
  rPintarFranja();
  R.carrito.length = 0;   // vacía el carrito del modo actual (hoy o día pasado)
  $("#r-nota").value = "";
  rDescuento(false);
  rMetodo(null);
  R.nuevas.add(`r${r.id}`);
  R.irArriba = true;
  aviso(`Venta rápida #${r.id} · ${dinero(r.total)}${rDia() ? ` · guardada el ${fechaDia(rDia()).toLowerCase()}` : ""}${franjaTxt}`);
  refrescar();
  if (metodo !== "Efectivo") pedirComprobante(r.id, r.total, metodo, "rapido");
}

async function rRegistrar(vender) {
  const escrito = $("#r-reg-nombre").value.trim(), precio = numero($("#r-reg-precio").value);
  if (!escrito) { $("#r-reg-nombre").focus(); return aviso("Escribe el nombre del producto", true); }
  if (!(precio > 0)) { $("#r-reg-precio").focus(); return aviso("Escribe el precio de venta", true); }
  const costo = $("#r-costo-campo").hidden ? "" : $("#r-reg-costo").value.trim();
  if (costo && !(numero(costo) > 0)) { $("#r-reg-costo").focus(); return aviso("Revisa el precio proveedor (o quítalo, es opcional)", true); }
  const mayor = costo && numero(costo) > precio;
  if (mayor && !confirm(`El precio proveedor (${dinero(numero(costo))}) es mayor que el de venta (${dinero(precio)}): perderías plata.\n\n¿Guardarlo igual?`)) return $("#r-reg-costo").focus();
  const r = await api.rapido_guardar_producto({ nombre: escrito, precio, literal: R.literal, fecha: rDia(), refs_extra: R.refsExtra,
    costo: costo ? numero(costo) : "", costo_mayor: !!mayor });
  if (!r.ok) return aviso(r.error, true);
  rCosto(false);
  const nombre = r.nombre || escrito;
  $("#r-reg-nombre").value = "";
  $("#r-reg-precio").value = "";
  R.literal = false;
  R.refsExtra = [];
  rPrevia();
  if (vender) { rAgregar({ origen: "rapido", id: r.id, nombre, precio }); aviso(`«${nombre}» registrado y añadido al carrito`); }
  else { aviso(`«${nombre}» guardado en Productos nuevos`); rBuscar(); $("#r-reg-nombre").focus(); }
}

/* Precio proveedor (opcional): un texto que al tocarlo muestra el campo. */
function rCosto(si) {
  $("#r-costo-campo").hidden = !si;
  $("#r-costo-abrir").hidden = si;
  if (si) $("#r-reg-costo").focus(); else $("#r-reg-costo").value = "";
  rGanancia();
}
function rGanancia() {
  const c = numero($("#r-reg-costo").value), v = numero($("#r-reg-precio").value), el = $("#r-costo-gan");
  if (!(c > 0) || !(v > 0)) { el.textContent = ""; return; }
  const g = v - c;
  el.innerHTML = g > 0 ? `Ganas <b>${dinero(g)}</b> por unidad (${pct((g / v) * 100)})` : `<span class="mal">Pierdes ${dinero(-g)} por unidad</span>`;
}

/* Vista previa del corrector: cómo va a quedar, el tipo y las referencias que detectó. */
// Las referencias van aparte del nombre: las que se detectaron y otras que se añaden con «+» (opcional).
function refsHTMLPrevia(detectadas) {
  const extra = R.refsExtra.filter((x) => !detectadas.some((d) => norm(d) === norm(x)));
  const todas = [...detectadas.map((r) => `<span class="chip-ref">${esc(r)}</span>`),
    ...extra.map((r) => `<span class="chip-ref extra">${esc(r)}<button type="button" data-ref-x="${esc(r)}" title="Quitar">×</button></span>`)];
  return `<div class="r-prev-refs">
    <span class="r-prev-tit">${todas.length ? `Sirve para ${todas.length === 1 ? "la referencia" : `las ${todas.length} referencias`}:` : "Sin referencia de celular"}</span>
    ${todas.join("")}
    <button type="button" class="r-ref-mas" data-ref-mas title="Opcional: otros celulares a los que también le sirve">${ico("plus")} ${todas.length ? "Otra" : "Añadir referencia"}</button>
    <span class="r-ref-nueva" hidden><input list="lista-refs" placeholder="Ej.: Y9 Prime 2019" data-ref-inp><button type="button" data-ref-ok>Añadir</button></span>
  </div>`;
}

async function rAnadirRef() {
  const inp = $("[data-ref-inp]"), texto = inp?.value.trim();
  if (!texto) return inp?.focus();
  const { refs } = await api.rapido_referencia(texto);
  for (const r of refs) if (!R.refsExtra.some((x) => norm(x) === norm(r))) R.refsExtra.push(r);
  await rPrevia();
  $("[data-ref-mas]")?.click();   // deja el campo abierto para añadir otra
}
async function rPrevia() {
  const caja = $("#r-reg-prev"), texto = $("#r-reg-nombre").value.trim();
  if (!texto) { caja.hidden = true; R.refsExtra = []; return; }
  if (R.literal) {
    caja.innerHTML = `<div>Se registrará tal cual: <b>${esc(texto)}</b></div>${refsHTMLPrevia([])}<button type="button" class="link" data-corregir>Corregir automáticamente</button>`;
    caja.hidden = false;
    return;
  }
  const it = await api.rapido_interpretar(texto);
  if ($("#r-reg-nombre").value.trim() !== texto) return; // ya escribieron otra cosa
  const igual = it.nombre === texto;
  caja.innerHTML = `
    <div>${igual ? "Se registrará como" : "Se corrige a"} <b class="r-prev-nombre">${esc(it.nombre)}</b></div>
    <div class="r-prev-det">
      ${it.tipo ? `<span class="chip">Tipo: ${esc(it.tipo)}</span>` : ""}
    </div>
    ${refsHTMLPrevia(it.refs)}
    ${it.correcciones.length || it.agregado ? `<div class="meta">${[
      ...it.correcciones.map(([de, a]) => `<s>${esc(de)}</s> → ${esc(a)}`),
      it.agregado ? `se agregó «${esc(it.agregado)}»` : ""].filter(Boolean).join(" · ")}</div>` : ""}
    ${igual ? "" : '<button type="button" class="link" data-literal>Dejar como lo escribí</button>'}`;
  caja.hidden = false;
}

/* La sugerencia «Registrar …» pasa lo escrito al formulario de la derecha y lo resalta. */
function rPasarAlRegistro() {
  const q = $("#r-buscar").value.trim();
  if (!q) return;
  $("#r-reg-nombre").value = q;
  R.literal = false;
  rPrevia();
  const panel = $("#r-panel-reg");
  panel.classList.remove("destello"); void panel.offsetWidth; panel.classList.add("destello");
  panel.scrollIntoView({ block: "nearest", behavior: "smooth" });
  $("#r-reg-precio").focus();
}

function rVentaHTML(v, conFecha = false) {
  return `<li class="${v.anulada ? "anulada" : ""}">
    <div class="fila"><span class="meta">#${v.id}${conFecha ? ` · ${fechaCorta(v.fecha)}` : rDia() ? "" : ` · ${hora(v.fecha)}`}</span><strong>${dinero(v.total)}</strong></div>
    <div>${v.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}${i.precio_unit !== i.precio_lista
      ? ` <span class="meta">a ${dinero(i.precio_unit)} <s>${dinero(i.precio_lista)}</s></span>` : ""}${i.descontado_id && !v.extraida ? ` <span class="meta" title="Ya se descontó del stock del inventario">· stock descontado</span>` : ""}`).join(" · ")}</div>
    ${v.descuento > 0 ? `<div class="meta">Descuento −${dinero(v.descuento)} (antes ${dinero(v.subtotal)})</div>` : ""}
    <div class="fila"><span class="chip-metodo">${esc(v.metodo_pago)}</span>${v.quien ? ` <span class="chip quien-cel" title="Se vendió desde ese celular">${ico("smartphone")} ${esc(v.quien)}</span>` : ""}
      ${v.anulada ? `<span class="chip">anulada</span>`
        : v.anulada_principal ? `<span class="chip" title="Se pasó al inventario y luego se anuló en Ventas (venta #${v.principal_id})">Anulada en Ventas</span>`
        : v.extraida ? `<span class="chip ok" title="Ya está en el historial de Ventas del inventario principal">En inventario · venta #${v.principal_id}</span>`
        : `<button class="link peligro" data-r-anular="${v.id}">Anular</button>`}</div>
    ${v.anulada ? "" : v.comprobante
      ? `<div class="fila"><button class="ver-comp" data-r-comp="${esc(v.comprobante)}" data-vid="${v.id}">${ico("paperclip")} Ver comprobante</button></div>`
      : !["Efectivo", "Apartado"].includes(v.metodo_pago)
        ? `<div class="fila"><span class="falta-comp">${ico("camera")} Falta comprobante</span>
            <button class="link" data-r-pedir="${v.id}" data-total="${v.total}" data-metodo="${esc(v.metodo_pago)}">Tomar foto</button></div>` : ""}
    ${v.nota ? `<div class="meta">${esc(v.nota)}</div>` : ""}
  </li>`;
}

/* ---------------------------------------------------------------- INVENTARIO RÁPIDO */
async function rInventario() {
  const q = R.qInv.trim();
  const ps = (await api.rapido_productos(q, false)).rapidos;
  $("#r-inv").innerHTML = ps.length ? `
    <table class="tabla-r">
      <thead><tr><th>Producto</th><th class="n">Precio</th><th class="n">Vendidos</th><th class="n">Vendido $</th><th>Estado</th><th></th></tr></thead>
      <tbody>${ps.map((p) => `<tr>
        <td><b>${resaltar(p.nombre, q)}</b>
          <div class="meta">Tipo: ${esc(p.tipo)}${p.refs.length ? ` · sirve para ${p.refs.map(esc).join(", ")}` : ""}</div>
          <div class="meta">Registrado ${fechaCorta(p.creado)}${p.ultima_venta ? ` · última venta ${fechaCorta(p.ultima_venta)}` : ""}</div></td>
        <td class="n">${dinero(p.precio)}</td>
        <td class="n">${p.vendidos}</td>
        <td class="n">${dinero(p.ingresos)}</td>
        <td>${p.extraido ? `<span class="chip ok" title="${esc(p.principal || "")}">En inventario${p.principal_codigo ? ` · ${esc(p.principal_codigo)}` : ""}</span>`
          : `<span class="chip pendiente" title="Pásalo desde Inventario → Pasar productos nuevos">Por pasar</span>`}</td>
        <td class="acc"><button class="link" data-r-editar="${p.id}" title="Editar">${ico("pencil")}</button>
          <button class="link peligro" data-r-borrar="${p.id}" title="Quitar de Rápido">${ico("trash-2")}</button></td>
      </tr>`).join("")}</tbody>
    </table>`
    : `<p class="vacio">${q ? "Ningún producto coincide." : "No hay productos nuevos: todo lo que se vendió ya está en el inventario."}</p>`;
  R.invLista = ps;
}

function rFormProducto(p = {}) {
  modal(p.id ? "Editar producto nuevo" : "Producto nuevo (aún no está en el inventario)",
    campo("nombre", "Nombre *", p.nombre || "", "text", 'required autocomplete="off" placeholder="Ej.: Estuche iPhone 15 negro"') +
    `<div class="campos2">${campo("precio", "Precio de venta *", p.precio || "", "number", 'required min="1" step="any"')}${
      campo("costo", "Precio proveedor (opcional)", p.costo || "", "number", 'min="1" step="any" placeholder="Lo que te costó"')}</div>` +
    `<label class="chk"><input type="checkbox" name="literal"> Guardar tal cual lo escribí (sin corregir)</label>
     <p class="meta">Al guardar se corrige el nombre y se detectan el tipo y las referencias. La cantidad y la ubicación se ponen al pasarlo al inventario principal.</p>`,
    (d) => api.rapido_guardar_producto({ id: p.id, nombre: d.nombre, precio: numero(d.precio), literal: !!d.literal,
      costo: String(d.costo || "").trim(), costo_mayor: true }));
}

/* ---------------------------------------------------------------- VENTAS POR DÍA (data-t="registro"): bitácora por día */
// Tocar «Efectivo» o «Transferencias» deja en «Ventas» solo las de ese pago; «Total vendido» las vuelve a mostrar todas.
const metodoDe = (v) => v.metodo_pago || "Efectivo";
const pasaFiltro = (metodo, filtro) => filtro === "efectivo" ? metodo === "Efectivo"
  : filtro === "transferencias" ? metodo !== "Efectivo" && metodo !== "Apartado" : true;

function rVentasDiaHTML(d) {
  const f = (R.regFiltro ||= {})[d.fecha] || "todas";
  const ok = (v) => f === "todas" || (!v.anulada && pasaFiltro(metodoDe(v), f));
  const html = d.ventas.filter(ok).map((v) => rVentaHTML(v)).join("") + d.principales.filter(ok).map(rVentaPrincipalHTML).join("");
  const abonos = d.abonos.filter((b) => pasaFiltro(b.metodo, f));
  const sob = [f !== "transferencias" && d.sobrante_efectivo && `${dinero(d.sobrante_efectivo)} en efectivo`,
               f !== "efectivo" && d.sobrante_cuenta && `${dinero(d.sobrante_cuenta)} en la cuenta`].filter(Boolean);
  const nombre = { efectivo: "en efectivo", transferencias: "por transferencia" }[f];
  return (nombre ? `<p class="meta filtro-txt">Solo las pagadas ${nombre} · <button class="link" data-filtro-dia="${d.fecha}" data-filtro="todas">ver todas</button></p>` : "")
    + (html ? `<ul class="lista historial">${html}</ul>` : `<p class="meta">${nombre ? `Ninguna venta ${nombre} este día.` : "Ninguna este día."}</p>`)
    + (sob.length ? `<p class="meta dia-abonos">${ico("plus")} Sobrante: ${sob.join(" · ")}</p>` : "")
    + (abonos.length ? `<p class="meta dia-abonos">${ico("bookmark")} ${nombre ? "Y" : "Además"} ${pl(abonos.length, "abono")} de apartados: ${abonos.map((b) => `${esc(b.cliente)} ${dinero(b.monto)} (${esc(b.metodo)})`).join(" · ")}</p>` : "");
}

function rFiltrarDia(fecha, filtro) {
  const d = (R.regDias || []).find((x) => x.fecha === fecha);
  if (!d) return;
  (R.regFiltro ||= {})[fecha] = filtro;
  const panel = $(`#r-reg-dias [data-dia="${fecha}"]`);
  panel.querySelectorAll(".dia-f").forEach((b) => b.classList.toggle("activo", b.dataset.filtro === filtro));
  panel.querySelector(".r-ventas-dia").innerHTML = rVentasDiaHTML(d);
  ponerIconos(panel);
}

// Caja (efectivo contado ese día) y Sobrante (ventas que no se anotaron: suma al total vendido)
function rAnotarCaja(fecha, que) {
  const d = (R.regDias || []).find((x) => x.fecha === fecha) || { fecha, caja: null, efectivo: 0, sobrante_efectivo: 0, sobrante_cuenta: 0 };
  const monto = (v) => { const t = String(v || "").trim(), n = numero(t); return t === "" ? "" : Number.isFinite(n) ? n : t; };
  if (que === "caja") return modal(`Caja · ${fechaLarga(fecha)}`,
    campo("monto", "¿Cuánto efectivo había en la caja?", d.caja ?? "", "number", 'min="0" step="any" autocomplete="off" placeholder="Ej.: 150000"') +
    `<p class="meta">Solo se anota, para compararlo: ese día entraron ${dinero(d.efectivo || 0)} en efectivo. Déjalo vacío para borrarlo.</p>`,
    (x) => api.guardar_dia_caja(fecha, "caja", monto(x.monto)));
  modal(`Sobrante · ${fechaLarga(fecha)}`,
    `<div class="campos2">${campo("efectivo", "Sobró en efectivo", d.sobrante_efectivo || "", "number", 'min="0" step="any" autocomplete="off" placeholder="Ej.: 5000"')}${
      campo("cuenta", "Sobró en la cuenta bancaria", d.sobrante_cuenta || "", "number", 'min="0" step="any" autocomplete="off" placeholder="Ej.: 20000"')}</div>` +
    `<p class="meta">Plata de más por ventas que se olvidó anotar. La de efectivo se suma a <b>Efectivo</b>, la de la cuenta a <b>Transferencias</b>, y las dos al <b>Total vendido</b>. Deja vacío lo que no sobró.</p>`,
    async (x) => {
      const a = await api.guardar_dia_caja(fecha, "sobrante", monto(x.efectivo));
      return a.ok ? api.guardar_dia_caja(fecha, "sobrante_cuenta", monto(x.cuenta)) : a;
    });
}

async function rRegistro() {
  R.regFecha = R.regFecha || hoyISO();
  $("#r-reg-fecha").value = R.regFecha;
  $$("#r-reg-periodos button").forEach((b) => b.classList.toggle("activo", b.dataset.p === R.regPeriodo));
  const r = await api.rapido_registro(R.regPeriodo, R.regFecha);
  $("#r-reg-etiqueta").textContent = r.etiqueta;
  R.regDias = r.dias;
  $("#r-reg-dias").innerHTML = r.dias.length ? r.dias.map((d) => {
    const pp = d.por_pasar, falta = pp.productos + pp.ventas;
    return `
    <div class="panel dia-reg" data-dia="${d.fecha}">
      <div class="dia-cab"><b>${fechaLarga(d.fecha)}</b>
        <span class="meta">${pl(d.productos.length, "producto registrado", "productos registrados")}</span>
        ${falta ? `<button class="primario dia-pasar" data-pasar-dia="${d.fecha}" data-ico="arrow-right" title="Pasa lo de este día al inventario principal">
            Pasar este día al inventario principal <span class="meta-b">${[pp.productos && pl(pp.productos, "producto"), pp.ventas && pl(pp.ventas, "venta")].filter(Boolean).join(" · ")}</span></button>`
          : (d.productos.length || d.ventas.length) ? '<span class="chip ok dia-ok">Todo pasado al inventario ✓</span>' : ""}</div>
      <div class="dia-cols">
        <div><span>Ventas</span><b>${d.n_ventas}</b></div>
        ${[["efectivo", "Efectivo", dinero(d.efectivo) + (d.sobrante_efectivo ? `<small>incluye sobrante ${dinero(d.sobrante_efectivo)}</small>` : ""), "Ver solo las ventas en efectivo"],
           ["transferencias", "Transferencias", dinero(d.transferencias) + (d.sobrante_cuenta ? `<small>incluye sobrante ${dinero(d.sobrante_cuenta)}</small>` : ""), "Ver solo las ventas por transferencia"],
           ["todas", "Total vendido", dinero(d.total) + (d.sobrante ? `<small>incluye sobrante ${dinero(d.sobrante)}</small>` : ""), "Ver todas las ventas"]]
          .map(([f, t, v, tip]) => `<button class="dia-f ${((R.regFiltro || {})[d.fecha] || "todas") === f ? "activo" : ""}" data-filtro-dia="${d.fecha}" data-filtro="${f}" title="${tip}"><span>${t}</span><b>${v}</b></button>`).join("")}
        <div class="gasto ${d.gastado ? "" : "sin"}"><span>Gastos</span><b>${d.gastado ? "−" + dinero(d.gastado) : dinero(0)}</b></div>
        <button class="dia-anotar ${d.caja == null ? "sin" : ""}" data-caja-dia="${d.fecha}" data-campo="caja" title="Anotar cuánto efectivo había en la caja"><span>Caja</span><b>${d.caja == null ? "Anotar" : dinero(d.caja)}</b></button>
        <button class="dia-anotar ${d.sobrante ? "" : "sin"}" data-caja-dia="${d.fecha}" data-campo="sobrante" title="Plata de más por ventas que no se anotaron (se suma al total vendido)"><span>Sobrante</span><b>${d.sobrante ? "+" + dinero(d.sobrante) : "Anotar"}</b>${
          d.sobrante ? `<small>${[d.sobrante_efectivo && `${dinero(d.sobrante_efectivo)} efectivo`, d.sobrante_cuenta && `${dinero(d.sobrante_cuenta)} cuenta`].filter(Boolean).join(" · ")}</small>` : ""}</button>
        <div class="tot"><span>Queda del día</span><b>${dinero(d.queda)}</b></div>
      </div>
      ${d.gastos.length ? `<p class="meta dia-abonos">${ico("wallet")} Gastos: ${d.gastos.map((g) => `${esc(g.concepto)} ${dinero(g.monto)} (${esc(g.metodo)})`).join(" · ")}</p>` : ""}
      <div class="grid2 r-dia">
        <div><h3>Registrados</h3>${d.productos.length ? `<ul class="lista">${d.productos.map((p) => `<li>
            <span><span class="meta">${hora(p.creado)}</span> ${esc(p.nombre)}${p.activo ? "" : ' <span class="meta">· quitado</span>'}</span>
            <span>${dinero(p.precio)} ${p.extraido ? '<span class="chip ok">en inventario</span>' : '<span class="chip pendiente">por pasar</span>'}</span></li>`).join("")}</ul>`
          : '<p class="meta">Ninguno este día.</p>'}</div>
        <div><h3>Ventas</h3><div class="r-ventas-dia">${rVentasDiaHTML(d)}</div></div>
      </div>
    </div>`; }).join("")
    : `<div class="panel"><p class="vacio">No hubo movimientos en Rápido en este periodo.</p></div>`;
  ponerIconos($("#r-reg-dias"));
}

// «Pasar este día al inventario principal»: primero sus productos (costo y cantidades), luego sus ventas
async function rPasarDia(dia) {
  const d = (R.regDias || []).find((x) => x.fecha === dia);
  if (!d) return;
  if (d.por_pasar.productos) {   // primero los productos (sus ventas pasan solas con ellos)
    if (d.por_pasar.desde !== d.por_pasar.hasta) aviso("Ese día se vendieron productos registrados otro día: también están marcados para pasarlos");
    return abrirExtraerProductos(d.por_pasar);
  }
  if (d.por_pasar.ventas) return abrirExtraerVentas(dia);
  aviso("Todo lo de ese día ya está en el inventario principal ✓");
}

/* ---------------------------------------------------------------- MÉTRICAS RÁPIDAS */
async function rMetricas() {
  R.metFecha = R.metFecha || hoyISO();
  $("#r-met-fecha").value = R.metFecha;
  $$("#r-met-periodos button").forEach((b) => b.classList.toggle("activo", b.dataset.p === R.metPeriodo));
  const r = await api.rapido_resumen(R.metPeriodo, R.metFecha);
  const t = r.totales;
  $("#r-met-etiqueta").textContent = r.etiqueta;
  const k = (titulo, v, d = "") => `<div class="tarjeta"><div class="t">${titulo}</div><div class="v">${v}</div>${d ? `<div class="d">${d}</div>` : ""}</div>`;
  $("#r-kpis").innerHTML =
    k("Total vendido", dinero(t.total)) + k("Ventas", t.ventas) + k("Unidades", t.unidades) +
    k("Ticket promedio", dinero(t.ticket)) + k("Descuentos dados", dinero(t.descuentos)) +
    k("Productos registrados", t.registrados, "en este periodo");
  const vacio = (n) => `<tr><td colspan="${n}" class="vacio">Sin ventas en este periodo</td></tr>`;
  $("#r-top").innerHTML = r.top.length ? r.top.map((p) => `<tr><td>${esc(p.nombre)}</td><td class="n">${p.unidades}</td><td class="n">${dinero(p.total)}</td></tr>`).join("") : vacio(3);
  $("#r-por-metodo").innerHTML = r.metodos.length ? r.metodos.map((m) => `<tr><td>${esc(m.metodo)}</td><td class="n">${m.ventas}</td><td class="n">${dinero(m.total)}</td></tr>`).join("") : vacio(3);
  const max = Math.max(1, ...r.dias.map((d) => d.total));
  $("#r-por-dia").innerHTML = r.dias.length ? r.dias.map((d) => `<tr><td>${fechaLarga(d.fecha)}</td><td class="n">${d.ventas}</td>
      <td class="barra-celda"><span class="barra-h" style="width:${Math.max(3, (d.total / max) * 100)}%"></span></td><td class="n">${dinero(d.total)}</td></tr>`).join("") : vacio(4);
  $("#r-met-pend").innerHTML = r.pendientes.productos || r.pendientes.ventas
    ? `Quedan por pasar al inventario principal <b>${pl(r.pendientes.productos, "producto")}</b> y <b>${pl(r.pendientes.ventas, "venta")}</b>. Al pasarlos se calcula la ganancia con el precio del proveedor.`
    : "Todo lo de Rápido ya está en el inventario principal.";
}

/* ================================================================ EXTRAER al inventario principal */
async function actualizarPendientes() {
  const p = await api.pendientes_rapido();
  for (const [id, n] of [["#badge-prod", p.productos], ["#badge-ventas", p.ventas]]) {
    $(id).textContent = n;
    $(id).hidden = !n;
  }
}

const primeraFecha = (fechas) => (fechas.length ? fechas.reduce((a, b) => (a < b ? a : b)).slice(0, 10) : hoyISO());

// ---------- productos
// Sin argumentos: todo lo pendiente. Con `dia` (Ventas por día): las fechas y los productos de ese día.
async function abrirExtraerProductos(dia = null) {
  const todos = (await api.extraccion_productos("", hoyISO(), false)).productos;
  $("#ext-desde").value = dia ? dia.desde : primeraFecha(todos.map((p) => p.creado));
  $("#ext-hasta").value = dia ? dia.hasta : hoyISO();
  R.extSolo = dia ? new Set(dia.ids) : null;   // marcados de entrada: solo los de ese día
  for (const v of Object.entries(R.ext)) v[1].marcado = !R.extSolo || R.extSolo.has(+v[0]);
  $("#ext-todos").checked = false;
  $("#ext-error").textContent = "";
  R.principales = await api.listar_productos("");
  revisarExtraer(false);
  await pintarExtraerProductos();
  await pintarUltima("#ext-ultima");
  $("#modal-extraer").showModal();
}

/* Deshacer la última extracción (por si se equivocaron en costos o cantidades) */
async function pintarUltima(sel) {
  const u = await api.ultima_extraccion();
  $(sel).hidden = !u;
  if (u) $(sel).innerHTML = `<span>Última extracción: <b>${fechaCorta(u.fecha)}</b> · ${esc(u.resumen)}</span>
    <button class="link peligro" data-deshacer>Deshacer</button>`;
}
async function deshacerUltima(e) {
  if (!e.target.closest("[data-deshacer]")) return;
  const u = await api.ultima_extraccion();
  if (!u || !confirm(`¿Deshacer la extracción del ${fechaCorta(u.fecha)} (${u.resumen})?\n\n` +
    "Se borra del inventario lo que creó (productos, entradas y ventas) y en Rápido vuelve a quedar «por pasar», como antes.")) return;
  const r = await api.deshacer_extraccion();
  if (!r.ok) return aviso(r.error, true);
  aviso(`Extracción deshecha: ${r.resumen}`);
  await cargarListas();
  if ($("#modal-extraer").open) { R.principales = await api.listar_productos(""); revisarExtraer(false); await pintarExtraerProductos(); await pintarUltima("#ext-ultima"); }
  if ($("#modal-extraer-v").open) { await pintarExtraerVentas(); await pintarUltima("#extv-ultima"); }
  refrescar();
}

// Paso 2: resumen de todo lo que va a pasar, con avisos de errores típicos (un cero de más o de menos).
function revisarExtraer(si) {
  R.revisando = si;
  $("#ext-lista").hidden = si;
  $(".ext-todo").hidden = si;
  $("#ext-revisar").hidden = !si;
  $("#ext-volver").hidden = !si;
  if (!si) contarExtraer();
}

async function pintarExtraerProductos() {
  const r = await api.extraccion_productos($("#ext-desde").value, $("#ext-hasta").value, $("#ext-todos").checked);
  R.extLista = r.productos;
  const opciones = (sel) => `<option value="">Producto nuevo</option><optgroup label="Sumar al stock de uno que ya existe">${
    R.principales.map((p) => `<option value="${p.id}" ${p.id === sel ? "selected" : ""}>${esc(p.nombre_completo)} — ${p.stock} en stock</option>`).join("")}</optgroup>`;
  $("#ext-lista").innerHTML = r.productos.length ? r.productos.map((p) => {
    if (p.extraido) return `<div class="ext-item hecho"><div class="ext-cab"><span class="chk-vacio"></span><b>${esc(p.nombre)}</b>
      <span class="meta">${dinero(p.precio)} · registrado ${fechaCorta(p.creado)}</span>
      <span class="chip ok">Ya en inventario: ${esc(p.principal || "")}</span></div></div>`;
    const v = R.ext[p.id] ||= { marcado: !R.extSolo || R.extSolo.has(p.id), destino: p.sugerido ? String(p.sugerido) : "", tipo: p.tipo || p.nombre, refs: (p.refs || []).join(", "), precio: p.precio, costo: p.costo || "", disp: "", ubic: "", foto: "" };
    return `<div class="ext-item ${v.marcado ? "" : "apagado"}" data-id="${p.id}">
      <label class="ext-cab"><input type="checkbox" class="ext-chk" ${v.marcado ? "checked" : ""}>
        <b>${esc(p.nombre)}</b><span class="meta">${dinero(p.precio)} · registrado ${fechaCorta(p.creado)}${p.activo ? "" : " · quitado de Rápido, pero tiene ventas por pasar"}</span>
        <span class="chip ${p.pendientes ? "vendido" : ""}">${p.pendientes ? `Ya vendidos en Rápido: ${p.pendientes} · ${dinero(p.ingresos)}` : "Sin ventas en Rápido"}</span></label>
      <div class="ext-campos">
        <div class="campo ancho2"><label>Pasar como</label><select data-k="destino">${opciones(+v.destino || 0)}</select>
          ${p.sugerido ? '<div class="meta">Ya hay uno igual en el inventario: se sumará a ese.</div>' : ""}</div>
        <div class="campo solo-nuevo" ${v.destino ? "hidden" : ""}><label>Tipo de producto *</label><input data-k="tipo" list="lista-tipos" value="${esc(v.tipo)}"></div>
        <div class="campo solo-nuevo" ${v.destino ? "hidden" : ""}><label>Referencias <span class="meta">(separa con coma)</span></label><input data-k="refs" list="lista-refs" value="${esc(v.refs)}" placeholder="Ej.: iPhone 15"></div>
        <div class="campo solo-nuevo" ${v.destino ? "hidden" : ""}><label>Precio de venta</label><input data-k="precio" type="number" min="1" step="any" value="${esc(v.precio)}"></div>
        <div class="campo"><label>Precio del proveedor *</label><input data-k="costo" type="number" min="1" step="any" value="${esc(v.costo)}" placeholder="Costo por unidad"></div>
        <div class="campo"><label>Cantidad disponible hoy *</label><input data-k="disp" type="number" min="0" step="1" value="${esc(v.disp)}" placeholder="Lo que queda"></div>
        <div class="campo"><label>Ubicación</label><input data-k="ubic" class="mayus" maxlength="8" value="${esc(v.ubic)}" placeholder="Ej.: B2 o #1-A1" autocomplete="off">
          <div class="meta solo-suma" ${v.destino ? "" : "hidden"}>Solo se usa si ese producto aún no tiene ubicación</div></div>
        <div class="campo solo-nuevo ext-foto" ${v.destino ? "hidden" : ""}><label>Foto</label>
          <label class="boton-foto">${v.foto ? `<img src="${v.foto}" alt="">` : ico("camera")}<span>${v.foto ? "Cambiar" : "Elegir foto"}</span>
            <input type="file" accept="image/*" data-foto hidden></label>
          ${v.foto ? '<button type="button" class="link peligro" data-quitar-foto>Quitar</button>' : ""}</div>
      </div>
      <p class="ext-resumen" data-res="${p.id}"></p>
    </div>`;
  }).join("") : `<p class="vacio">No hay productos de Rápido ${$("#ext-todos").checked ? "" : "por pasar "}registrados en esas fechas.</p>`;
  r.productos.forEach((p) => !p.extraido && resumenExtraer(p.id));
  contarExtraer();
}

function resumenExtraer(id) {
  const p = R.extLista.find((x) => x.id === id), v = R.ext[id], el = $(`[data-res="${id}"]`);
  if (!p || !el) return;
  const costo = numero(v.costo), disp = parseInt(v.disp, 10);
  const destino = v.destino && R.principales.find((x) => x.id === +v.destino);
  const precio = destino ? destino.precio : numero(v.precio) || p.precio;
  const partes = [];
  if (Number.isFinite(disp)) {
    const entran = disp + p.pendientes;
    partes.push(`Entran <b>${entran} und.</b>${p.pendientes ? ` (${disp} que queda${disp === 1 ? "" : "n"} + ${p.pendientes} ya vendida${p.pendientes === 1 ? "" : "s"})` : ""} → quedan <b>${disp}</b> en stock${destino ? ` además de las ${destino.stock} que ya hay` : ""}`);
  }
  if (costo > 0) {
    const g = precio - costo;
    partes.push(`ganancia por unidad <b class="${g > 0 ? "" : "mal"}">${dinero(g)}</b> <span class="${claseMargen(precio ? (g / precio) * 100 : 0)}">${pct(precio ? (g / precio) * 100 : 0)}</span>`);
    if (p.pendientes) partes.push(`lo ya vendido deja ${dinero(p.ingresos - costo * p.pendientes)}`);
  }
  if (p.ventas_pendientes) partes.push(p.ventas_pendientes === 1 ? "su venta pasa sola a Ventas con su fecha" : `sus ${p.ventas_pendientes} ventas pasan solas a Ventas con su fecha`);
  el.innerHTML = partes.length ? partes.join(" · ") : '<span class="meta">Escribe el precio del proveedor y cuántas quedan hoy.</span>';
}

function contarExtraer() {
  const n = Object.entries(R.ext).filter(([id, v]) => v.marcado && R.extLista?.some((p) => p.id === +id && !p.extraido)).length;
  $("#ext-ok").textContent = n ? `Revisar ${pl(n, "producto")} antes de pasar` : "Revisar antes de pasar";
  $("#ext-ok").disabled = !n;
  const libres = (R.extLista || []).filter((p) => !p.extraido);
  $("#ext-marcar").checked = libres.length > 0 && libres.every((p) => R.ext[p.id]?.marcado);
}

async function confirmarExtraerProductos() {
  $("#ext-error").textContent = "";
  const elegidos = (R.extLista || []).filter((p) => !p.extraido && R.ext[p.id]?.marcado);
  for (const p of elegidos) {
    const v = R.ext[p.id], item = $(`.ext-item[data-id="${p.id}"]`);
    const falta = !(numero(v.costo) > 0) ? "costo" : !/^\d+$/.test(String(v.disp).trim()) ? "disp" : (!v.destino && !v.tipo.trim()) ? "tipo" : null;
    if (falta) {
      const msg = { costo: "el precio del proveedor", disp: "la cantidad disponible (0 si se agotó)", tipo: "el tipo de producto" }[falta];
      $("#ext-error").textContent = `Falta ${msg} de «${p.nombre}»`;
      const inp = item.querySelector(`[data-k="${falta}"]`);
      inp.classList.add("falta"); inp.focus();
      return;
    }
  }
  const lista = elegidos.map((p) => {
    const v = R.ext[p.id];
    return v.destino ? { id: p.id, principal_id: +v.destino, costo: numero(v.costo), disponible: +v.disp, ubicacion: v.ubic.trim() }
      : { id: p.id, tipo: v.tipo.trim(), refs: v.refs.split(",").map((x) => x.trim()).filter(Boolean),
          precio: numero(v.precio) || p.precio, costo: numero(v.costo), disponible: +v.disp, ubicacion: v.ubic.trim(), foto: v.foto || "" };
  });
  if (!R.revisando) return mostrarRevision(elegidos, lista);
  $("#ext-ok").disabled = true;
  const r = await api.extraer_productos(lista);
  $("#ext-ok").disabled = false;
  if (!r.ok) {
    $("#ext-error").textContent = r.error;
    if (r.restaurado || r.parcial) { revisarExtraer(false); await pintarExtraerProductos(); await pintarUltima("#ext-ultima"); await cargarListas(); refrescar(); }
    return;
  }
  elegidos.forEach((p) => delete R.ext[p.id]);
  $("#modal-extraer").close();
  const partes = [r.creados && pl(r.creados, "producto nuevo", "productos nuevos"), r.sumados && `${pl(r.sumados, "sumado", "sumados")} a existentes`,
    r.ventas && `${pl(r.ventas, "venta pasada", "ventas pasadas")} a Ventas`].filter(Boolean);
  aviso(`Listo: ${partes.join(" · ")}${r.ventas_pendientes ? ` · ${pl(r.ventas_pendientes, "venta quedó", "ventas quedaron")} por pasar: ${
    r.omitidas.map((o) => `#${o.id} (${o.motivo})`).join(" · ")}` : ""}`, !!r.ventas_pendientes);
  await cargarListas();
  refrescar();
}

function mostrarRevision(elegidos, lista) {
  let alertas = 0, unidades = 0, inversion = 0, ventas = 0;
  const filas = elegidos.map((p, k) => {
    const it = lista[k], destino = it.principal_id && R.principales.find((x) => x.id === it.principal_id);
    const precio = destino ? destino.precio : it.precio, entran = it.disponible + p.pendientes, g = precio - it.costo;
    const margen = precio ? (g / precio) * 100 : 0;
    const avisos = [];
    if (g <= 0) avisos.push(`Pierdes ${dinero(-g)} por unidad: ¿el precio del proveedor (${dinero(it.costo)}) está bien?`);
    else if (margen >= 85) avisos.push(`Margen de ${pct(margen)}: ¿le falta un cero al precio del proveedor (${dinero(it.costo)})?`);
    if (it.disponible > 200) avisos.push(`¿De verdad quedan ${it.disponible} unidades?`);
    if (destino && destino.stock > 0) avisos.push(`Se suma a las ${destino.stock} que ya hay de «${destino.nombre_completo}»`);
    alertas += avisos.filter((a) => !a.startsWith("Se suma")).length;
    unidades += entran; inversion += entran * it.costo; ventas += p.ventas_pendientes;
    const nombreFinal = destino ? destino.nombre_completo : nombreConRefs(it.tipo, it.refs);
    const extras = [it.ubicacion && !(destino && destino.ubicacion) ? `${ico("map-pin")} ${esc(it.ubicacion.toUpperCase())}` : "",
      it.foto ? `${ico("camera")} con foto` : ""].filter(Boolean).join(" · ");
    return `<tr class="${avisos.some((a) => !a.startsWith("Se suma")) ? "alerta" : ""}">
      <td><b>${esc(p.nombre)}</b><div class="meta">${destino ? "Se suma a" : "Nuevo"}: ${esc(nombreFinal)}${extras ? ` · ${extras}` : ""}</div>
        ${avisos.map((a) => `<div class="${a.startsWith("Se suma") ? "meta" : "aviso-ext"}">${esc(a)}</div>`).join("")}</td>
      <td class="n">${dinero(it.costo)}</td><td class="n">${dinero(precio)}</td>
      <td class="n"><span class="${claseMargen(margen)}">${pct(margen)}</span></td>
      <td class="n">${entran}${p.pendientes ? `<div class="meta">${it.disponible} + ${p.pendientes} vendidas</div>` : ""}</td>
      <td class="n"><b>${it.disponible}</b></td></tr>`;
  }).join("");
  $("#ext-revisar").innerHTML = `
    <h3>Revisa antes de pasar</h3>
    <p class="meta">Entran <b>${unidades} und.</b> · inversión <b>${dinero(inversion)}</b>${ventas ? ` · pasan <b>${pl(ventas, "venta")}</b> a Ventas con su fecha` : ""}.
      Se guarda una copia de seguridad y podrás <b>deshacerlo</b> si te equivocas.</p>
    ${alertas ? `<p class="aviso-ext fuerte">${pl(alertas, "cosa rara", "cosas raras")} para revisar: están marcadas abajo.</p>` : ""}
    <table class="tabla-rev"><thead><tr><th>Producto</th><th class="n">Costo</th><th class="n">Precio</th><th class="n">Margen</th>
      <th class="n">Entran</th><th class="n">Stock final</th></tr></thead><tbody>${filas}</tbody></table>`;
  revisarExtraer(true);
  $("#ext-ok").textContent = alertas ? "Está bien, pasar igual" : `Confirmar y pasar ${pl(elegidos.length, "producto")}`;
  $("#ext-ok").disabled = false;
}

// ---------- ventas
async function abrirExtraerVentas(dia = "") {
  const todas = (await api.extraccion_ventas("", hoyISO(), false)).ventas;
  $("#extv-desde").value = dia || primeraFecha(todas.map((v) => v.fecha));
  $("#extv-hasta").value = dia || hoyISO();
  $("#extv-todas").checked = false;
  $("#extv-error").textContent = "";
  R.extV = new Set(todas.filter((v) => v.lista).map((v) => v.id));
  await pintarExtraerVentas();
  await pintarUltima("#extv-ultima");
  $("#modal-extraer-v").showModal();
}

async function pintarExtraerVentas() {
  const r = await api.extraccion_ventas($("#extv-desde").value, $("#extv-hasta").value, $("#extv-todas").checked);
  R.extVLista = r.ventas;
  const bloqueadas = r.ventas.filter((v) => !v.extraida && !v.lista).length;
  $("#extv-ir-prod").hidden = !bloqueadas;
  $("#extv-lista").innerHTML = r.ventas.length ? r.ventas.map((v) => `
    <label class="extv-item ${v.extraida ? "hecho" : v.lista ? "" : "bloqueada"}">
      ${v.extraida || !v.lista ? '<span class="chk-vacio"></span>' : `<input type="checkbox" data-v="${v.id}" ${R.extV.has(v.id) ? "checked" : ""}>`}
      <span class="extv-info">
        <span class="fila"><span><b>#${v.id}</b> <span class="meta">${fechaCorta(v.fecha)}</span> <span class="chip-metodo">${esc(v.metodo_pago)}</span></span>
          <strong>${dinero(v.total)}</strong></span>
        <span>${v.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}${i.precio_unit !== i.precio_lista ? ` <span class="meta">a ${dinero(i.precio_unit)}</span>` : ""}`).join(" · ")}</span>
        ${v.descuento > 0 ? `<span class="meta">Descuento −${dinero(v.descuento)}</span>` : ""}
        ${v.comprobante ? `<span class="meta">${ico("paperclip")} con comprobante (pasa con su foto)</span>` : ""}
        ${v.extraida ? `<span class="chip ok">Ya en Ventas · #${v.principal_id}</span>` : v.lista ? "" : `<span class="motivo">${ico("x")} ${esc(v.motivo)}</span>`}
      </span>
    </label>`).join("") : `<p class="vacio">No hay ventas de Rápido ${$("#extv-todas").checked ? "" : "por pasar "}en esas fechas.</p>`;
  contarExtraerVentas();
}

function contarExtraerVentas() {
  const listas = (R.extVLista || []).filter((v) => !v.extraida && v.lista);
  const sel = listas.filter((v) => R.extV.has(v.id));
  const total = sel.reduce((s, v) => s + v.total, 0);
  $("#extv-cuenta").textContent = sel.length ? `${pl(sel.length, "venta")} · ${dinero(total)}` : "";
  $("#extv-ok").textContent = sel.length ? `Pasar ${pl(sel.length, "venta")} a Ventas` : "Pasar a Ventas";
  $("#extv-ok").disabled = !sel.length;
  $("#extv-marcar").checked = listas.length > 0 && sel.length === listas.length;
}

async function confirmarExtraerVentas() {
  const ids = (R.extVLista || []).filter((v) => !v.extraida && v.lista && R.extV.has(v.id)).map((v) => v.id);
  $("#extv-ok").disabled = true;
  const r = await api.extraer_ventas(ids);
  $("#extv-ok").disabled = false;
  if (!r.ok) { $("#extv-error").textContent = r.error; return; }
  ids.forEach((id) => R.extV.delete(id));
  if (r.omitidas.length) {
    $("#extv-error").textContent = `Se pasaron ${r.importadas}. No se pudieron: ` + r.omitidas.map((o) => `#${o.id} (${o.motivo})`).join(" · ");
    await pintarExtraerVentas();
  } else {
    $("#modal-extraer-v").close();
    aviso(`${pl(r.importadas, "venta pasada", "ventas pasadas")} a Ventas, con su fecha original`);
  }
  await pintarUltima("#extv-ultima");
  refrescar();
}

/* ---------------------------------------------------------------- eventos */
function enlazarRapido() {
  $("#r-tabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-t]"); if (b) rTab(b.dataset.t); });
  $("#r-pend").addEventListener("click", (e) => {
    const b = e.target.closest("[data-pend]");
    if (!b || !R.pend) return;
    if (b.dataset.pend === "ir") return rIrAPasar();
    if (b.dataset.pend === "ocultar") ponerPref("r-pend-oculto", R.pend.productos + R.pend.ventas);
    if (b.dataset.pend === "abrir") ponerPref("r-pend-oculto", null);
    rPintarPendientes(R.pend);
  });

  // vender
  const bus = $("#r-buscar"), sug = $("#r-sug");
  bus.addEventListener("input", debounce(() => { R.sel = 0; rBuscar(); }, 120));
  bus.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      R.sel = Math.max(0, Math.min(R.sug.length - 1, R.sel + (e.key === "ArrowDown" ? 1 : -1)));
      $$("#r-sug li.op").forEach((li) => li.classList.toggle("sel", +li.dataset.i === R.sel));
    }
    if (e.key === "Enter") {
      e.preventDefault();
      // Enter antes de que lleguen las sugerencias de lo escrito: buscar primero (si no, agrega lo de antes)
      if (R.qBuscado !== bus.value.trim()) return rBuscar().then(() => R.qBuscado === bus.value.trim() && bus.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" })));
      if (R.sug.length) rAgregar(R.sug[R.sel]);
      else if (bus.value.trim()) rPasarAlRegistro();
    }
    if (e.key === "Escape") { bus.value = ""; rBuscar(); }
  });
  sug.addEventListener("click", (e) => {
    const op = e.target.closest("li.op");
    if (op) return rAgregar(R.sug[+op.dataset.i]);
    if (e.target.closest("[data-nuevo]")) rPasarAlRegistro();
  });
  $("#r-carrito").addEventListener("input", (e) => {
    const i = e.target.dataset.i;
    if (i === undefined) return;
    const it = R.carrito[+i];
    it.precio = numero(e.target.value) || 0;
    $(`[data-sub="${i}"]`).textContent = dinero(it.precio * it.cantidad);
    $(`[data-lista="${i}"]`).hidden = it.precio === it.lista;
    rPintarTotal();
  });
  $("#r-carrito").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.quitar !== undefined) R.carrito.splice(+b.dataset.quitar, 1);
    if (b.dataset.mas !== undefined) { const it = R.carrito[+b.dataset.mas]; if (confirmaStock(it, it.cantidad + 1)) it.cantidad++; }
    if (b.dataset.menos !== undefined) { const it = R.carrito[+b.dataset.menos]; if (it.cantidad > 1) it.cantidad--; else R.carrito.splice(+b.dataset.menos, 1); }
    rPintarCarrito();
  });
  $("#r-metodos").addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (b) rMetodo(b.dataset.m); });
  $("#r-metodo-otro").addEventListener("keydown", (e) => { if (e.key === "Enter") rCobrar(); });
  $("#r-abrir-desc").onclick = () => rDescuento(true);
  $("#r-quitar-desc").onclick = () => rDescuento(false);
  $("#r-desc-monto").addEventListener("input", rPintarTotal);
  $("#r-cobrar").onclick = rCobrar;
  $("#r-apartar").onclick = rApartar;
  $("#r-reg-dias").addEventListener("click", (e) => {
    const b = e.target.closest("[data-pasar-dia]"); if (b) return rPasarDia(b.dataset.pasarDia);
    const f = e.target.closest("[data-filtro-dia]"); if (f) return rFiltrarDia(f.dataset.filtroDia, f.dataset.filtro);
    const c = e.target.closest("[data-caja-dia]"); if (c) return rAnotarCaja(c.dataset.cajaDia, c.dataset.campo);
  });

  // registrar (con corrector)
  $("#r-form-reg").addEventListener("submit", (e) => { e.preventDefault(); rRegistrar(e.submitter?.value === "vender"); });
  $("#r-reg-nombre").addEventListener("input", debounce(rPrevia, 180));
  $("#r-costo-abrir").onclick = () => rCosto(true);
  $("#r-costo-quitar").onclick = () => rCosto(false);
  $("#r-reg-costo").addEventListener("input", rGanancia);
  $("#r-reg-precio").addEventListener("input", rGanancia);
  $("#r-reg-prev").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("[data-ref-inp]")) { e.preventDefault(); rAnadirRef(); }
  });
  $("#r-reg-prev").addEventListener("click", (e) => {
    if (e.target.closest("[data-ref-mas]")) {
      e.target.closest("[data-ref-mas]").hidden = true;
      $(".r-ref-nueva").hidden = false;
      return $("[data-ref-inp]").focus();
    }
    if (e.target.closest("[data-ref-ok]")) return rAnadirRef();
    const x = e.target.closest("[data-ref-x]");
    if (x) { R.refsExtra = R.refsExtra.filter((r) => r !== x.dataset.refX); return rPrevia(); }
    if (e.target.closest("[data-literal]")) R.literal = true;
    else if (e.target.closest("[data-corregir]")) R.literal = false;
    else return;
    rPrevia();
    $("#r-reg-nombre").focus();
  });

  $("#r-franja").addEventListener("click", (e) => {
    const b = e.target.closest("[data-franja]");
    if (!b || b.disabled) return;
    R.franja = b.dataset.franja;
    R.franjaNoSe = b.hasAttribute("data-nose");
    $("#r-franja").classList.remove("falta");
    rPintarFranja();
  });

  // anular, ver o pedir comprobante (en cualquier lista de ventas rápidas: Rápido, Ventas…)
  document.addEventListener("click", async (e) => {
    const c = e.target.closest("[data-r-comp]");
    if (c && estado.movil?.ok) {
      $("#comp-titulo").textContent = c.dataset.tit || `Comprobante de la venta rápida #${c.dataset.vid}`;
      $("#comp-img").src = `${estado.movil.base}/fotos/${c.dataset.rComp}?t=${estado.movil.token}`;
      return $("#modal-comprobante").showModal();
    }
    const f = e.target.closest("[data-r-pedir]");
    if (f) return pedirComprobante(+f.dataset.rPedir, +f.dataset.total, f.dataset.metodo, "rapido");
    const b = e.target.closest("[data-r-anular]");
    if (!b || !confirm(`¿Anular la venta rápida #${b.dataset.rAnular}?\n\nLo que era del inventario vuelve a su stock.`)) return;
    const r = await api.rapido_anular_venta(+b.dataset.rAnular);
    r.ok ? aviso("Venta anulada") : aviso(r.error, true);
    refrescar();
  });

  // inventario rápido
  $("#r-buscar-inv").addEventListener("input", debounce((e) => { R.qInv = e.target.value; rInventario(); }));
  $("#r-nuevo").onclick = () => rFormProducto();
  $("#r-inv").addEventListener("click", async (e) => {
    const ed = e.target.closest("[data-r-editar]"), bo = e.target.closest("[data-r-borrar]");
    const p = R.invLista?.find((x) => x.id === +(ed || bo)?.dataset[ed ? "rEditar" : "rBorrar"]);
    if (!p) return;
    if (ed) return rFormProducto(p);
    if (!p.extraido && p.ventas_pendientes) return aviso(`Tiene ${pl(p.ventas_pendientes, "venta")} sin pasar: pásalo primero al inventario (Inventario → Pasar productos nuevos) o anula esas ventas`, true);
    const extra = p.extraido ? "\nYa está en el inventario principal: allí sigue igual." : "";
    if (!confirm(`¿Quitar «${p.nombre}» de Rápido?${extra}`)) return;
    const r = await api.rapido_eliminar_producto(p.id);
    r.ok ? aviso("Quitado de Rápido") : aviso(r.error, true);
    refrescar();
  });

  // anotar ventas de un día pasado (recuadro naranja en la pestaña Vender)
  $("#r-pas-ir").onclick = () => rEntrarPasado($("#r-pas-fecha").value);
  $("#r-pas-fecha").addEventListener("keydown", (e) => { if (e.key === "Enter") rEntrarPasado(e.target.value); });
  $("#r-pas-salir").onclick = rSalirPasado;
  $("#r-pas-cambiar").addEventListener("change", (e) => {
    const f = e.target.value;
    if (!f || f === R.pasado) return;
    if (f >= hoyISO()) { e.target.value = R.pasado; return aviso("Elige un día anterior a hoy", true); }
    R.pasado = f;   // el carrito se conserva: se registrará en el día nuevo
    pintarRapido();
  });

  // registro y métricas
  $("#r-reg-periodos").addEventListener("click", (e) => { const b = e.target.closest("button[data-p]"); if (b) { R.regPeriodo = b.dataset.p; rRegistro(); } });
  $("#r-reg-fecha").addEventListener("change", (e) => { R.regFecha = e.target.value || hoyISO(); rRegistro(); });
  $("#r-met-periodos").addEventListener("click", (e) => { const b = e.target.closest("button[data-p]"); if (b) { R.metPeriodo = b.dataset.p; rMetricas(); } });
  $("#r-met-fecha").addEventListener("change", (e) => { R.metFecha = e.target.value || hoyISO(); rMetricas(); });

  // extraer productos (Inventario)
  $("#extraer-prod").onclick = abrirExtraerProductos;
  ["#ext-desde", "#ext-hasta", "#ext-todos"].forEach((s) => $(s).addEventListener("change", () => { revisarExtraer(false); pintarExtraerProductos(); }));
  $("#ext-lista").addEventListener("input", (e) => {
    const item = e.target.closest(".ext-item[data-id]");
    if (!item) return;
    const id = +item.dataset.id, v = R.ext[id];
    if (e.target.classList.contains("ext-chk")) { v.marcado = e.target.checked; item.classList.toggle("apagado", !v.marcado); contarExtraer(); return; }
    const k = e.target.dataset.k;
    if (!k) return;
    v[k] = e.target.value;
    e.target.classList.remove("falta");
    if (k === "destino") {
      item.querySelectorAll(".solo-nuevo").forEach((c) => (c.hidden = !!v.destino));
      item.querySelectorAll(".solo-suma").forEach((c) => (c.hidden = !v.destino));
    }
    if (!v.marcado) { v.marcado = true; item.querySelector(".ext-chk").checked = true; item.classList.remove("apagado"); contarExtraer(); }
    resumenExtraer(id);
  });
  // foto de un producto nuevo: se elige del computador, se achica y viaja al pasar
  $("#ext-lista").addEventListener("change", async (e) => {
    if (!e.target.matches("[data-foto]") || !e.target.files[0]) return;
    const item = e.target.closest(".ext-item[data-id]"), v = R.ext[+item.dataset.id];
    try { v.foto = await comprimirFoto(e.target.files[0], 1200); } catch (err) { return aviso(err.message, true); }
    pintarExtraerProductos();
  });
  $("#ext-lista").addEventListener("click", (e) => {
    if (!e.target.closest("[data-quitar-foto]")) return;
    R.ext[+e.target.closest(".ext-item[data-id]").dataset.id].foto = "";
    pintarExtraerProductos();
  });
  $("#ext-marcar").addEventListener("change", (e) => { (R.extLista || []).forEach((p) => { if (R.ext[p.id]) R.ext[p.id].marcado = e.target.checked; }); pintarExtraerProductos(); });
  $("#ext-ok").onclick = confirmarExtraerProductos;
  $("#ext-volver").onclick = () => revisarExtraer(false);
  $("#ext-cancelar").onclick = () => $("#modal-extraer").close();
  $("#ext-ultima").addEventListener("click", deshacerUltima);
  $("#extv-ultima").addEventListener("click", deshacerUltima);

  // extraer ventas (Ventas)
  $("#extraer-ventas").onclick = abrirExtraerVentas;
  ["#extv-desde", "#extv-hasta", "#extv-todas"].forEach((s) => $(s).addEventListener("change", pintarExtraerVentas));
  $("#extv-lista").addEventListener("change", (e) => {
    const id = +e.target.dataset.v;
    if (!id) return;
    e.target.checked ? R.extV.add(id) : R.extV.delete(id);
    contarExtraerVentas();
  });
  $("#extv-marcar").addEventListener("change", (e) => {
    (R.extVLista || []).filter((v) => !v.extraida && v.lista).forEach((v) => (e.target.checked ? R.extV.add(v.id) : R.extV.delete(v.id)));
    pintarExtraerVentas();
  });
  $("#extv-ok").onclick = confirmarExtraerVentas;
  $("#extv-cancelar").onclick = () => $("#modal-extraer-v").close();
  $("#extv-ir-prod").onclick = () => { $("#modal-extraer-v").close(); abrirExtraerProductos(); };
}
