/* EXTRAS — gastos del día, descontar del stock lo vendido en Rápido antes del cambio,
 * anotaciones (qué le sirve y qué no a cada modelo) y proveedores (facturas de compra y deudas). */
"use strict";

const cuantos = (n, uno, varios = uno + "s") => `${n} ${n === 1 ? uno : varios}`;
const fechaDiaCorta = (iso) => new Date(String(iso).slice(0, 10) + "T12:00:00").toLocaleDateString("es-CO", { weekday: "short", day: "numeric", month: "short" });
const pesosNum = (v) => { const n = parseFloat(String(v ?? "").replace(/[$.\s]/g, "").replace(",", ".")); return Number.isFinite(n) ? n : NaN; };

/* Ventana genérica: título, contenido y botones. Cada botón: { texto, clase, ico, accion }.
 * Si `accion` devuelve false o { ok:false, error }, la ventana sigue abierta. */
function ventana({ titulo, icono = "", cuerpo, botones = [], alAbrir, alCerrar, ancha = false }) {
  const dlg = $("#modal-libre");
  dlg.classList.toggle("grande", ancha);
  $("#ml-titulo").innerHTML = (icono ? ico(icono) + " " : "") + esc(titulo);
  $("#ml-cuerpo").innerHTML = cuerpo;
  $("#ml-error").textContent = "";
  const acc = $("#ml-acciones");
  acc.innerHTML = botones.map((b, i) => `<button type="button" class="${b.clase || ""}" data-ml="${i}">${b.ico ? ico(b.ico) + " " : ""}${esc(b.texto)}</button>`).join("");
  const error = (m) => ($("#ml-error").textContent = m || "");
  let ocupado = false;
  acc.onclick = async (e) => {
    const b = botones[+e.target.closest("[data-ml]")?.dataset.ml];
    if (!b || ocupado) return;
    if (!b.accion) return dlg.close();
    ocupado = true;   // evita doble clic: una sola vez cada acción
    acc.querySelectorAll("button").forEach((x) => (x.disabled = true));
    try {
      const r = await b.accion();
      if (r === false) return;
      if (r && r.ok === false) return error(r.error);
      dlg.close();
    } finally {
      ocupado = false;
      acc.querySelectorAll("button").forEach((x) => (x.disabled = false));
    }
  };
  dlg.onclose = () => { dlg.onclose = null; alCerrar?.(); };
  ponerIconos(dlg);
  dlg.showModal();
  alAbrir?.(dlg, error);
  return { dlg, error, cerrar: () => dlg.close() };
}

/* ================================================================ GASTOS DEL DÍA */
const CONCEPTOS = ["Almuerzo", "Transporte", "Bolsas", "Aseo", "Domicilio", "Papelería"];

async function abrirGastos(dia = "") {
  const d = dia || hoyISO();
  const hoy = d === hoyISO();
  let metodo = "Efectivo";
  const pintar = async () => {
    const g = await api.gastos_dia(d);
    $("#gs-lista").innerHTML = g.gastos.length
      ? g.gastos.map((x) => `<li><span><b>${esc(x.concepto)}</b><br><span class="meta">${x.fecha.slice(11, 16)} · ${esc(x.metodo)}</span></span>
          <span><strong>−${dinero(x.monto)}</strong> <button type="button" class="link peligro" data-gs-x="${x.id}" title="Borrar este gasto">${ico("x")}</button></span></li>`).join("")
      : `<li class="meta">${hoy ? "Hoy" : "Ese día"} no se ha anotado ningún gasto.</li>`;
    $("#gs-total").innerHTML = g.total ? `Gastado ${hoy ? "hoy" : "ese día"}: <b>${dinero(g.total)}</b>${g.efectivo ? ` <span class="meta">(${dinero(g.efectivo)} en efectivo, salió de la caja)</span>` : ""}` : "";
  };
  const guardar = async () => {
    const concepto = $("#gs-concepto").value.trim(), monto = pesosNum($("#gs-monto").value);
    if (!concepto) { $("#gs-concepto").focus(); return { ok: false, error: "Escribe en qué se gastó" }; }
    if (!(monto > 0)) { $("#gs-monto").focus(); return { ok: false, error: "Escribe cuánto se gastó" }; }
    const r = await api.crear_gasto(concepto, monto, metodo, hoy ? "" : d);
    if (!r.ok) return r;
    $("#gs-concepto").value = $("#gs-monto").value = "";
    $("#gs-concepto").focus();
    aviso(`Gasto anotado: ${concepto} −${dinero(monto)}`);
    await pintar();
    return false;   // la ventana sigue abierta para anotar otro
  };
  ventana({
    titulo: hoy ? "Gastos de hoy" : `Gastos del ${fechaDiaCorta(d)}`, icono: "wallet",
    cuerpo: `<p class="meta">Plata que salió del negocio este día (almuerzo, transporte, bolsas…). Se resta del total del día.</p>
      <div class="gs-form">
        <div class="campo"><label for="gs-concepto">¿En qué?</label><input id="gs-concepto" list="gs-conceptos" placeholder="Ej.: almuerzo" autocomplete="off"></div>
        <div class="campo"><label for="gs-monto">¿Cuánto?</label><input id="gs-monto" type="number" min="1" step="any" placeholder="$"></div>
      </div>
      <datalist id="gs-conceptos">${CONCEPTOS.map((c) => `<option value="${c}">`).join("")}</datalist>
      <div class="chips gs-rapidos">${CONCEPTOS.map((c) => `<button type="button" class="chip-btn" data-gs-c="${c}">${c}</button>`).join("")}</div>
      <div class="metodos gs-metodo" id="gs-metodo"><button type="button" data-m="Efectivo" class="activo" data-ico="banknote">Efectivo (de la caja)</button><button type="button" data-m="Transferencia">Transferencia</button></div>
      <p class="gs-total" id="gs-total"></p>
      <ul class="lista" id="gs-lista"></ul>`,
    botones: [{ texto: "Cerrar" }, { texto: "Anotar gasto", clase: "primario", ico: "plus", accion: guardar }],
    alAbrir: (dlg) => {
      $("#ml-cuerpo").onclick = async (e) => {
        const c = e.target.closest("[data-gs-c]");
        if (c) { $("#gs-concepto").value = c.dataset.gsC; return $("#gs-monto").focus(); }
        const m = e.target.closest("#gs-metodo [data-m]");
        if (m) { metodo = m.dataset.m; $$("#gs-metodo button").forEach((b) => b.classList.toggle("activo", b === m)); return; }
        const x = e.target.closest("[data-gs-x]");
        if (x && confirm("¿Borrar este gasto?")) { await api.borrar_gasto(+x.dataset.gsX); pintar(); }
      };
      dlg.querySelector("#gs-monto").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#ml-acciones [data-ml='1']").click(); } };
      pintar();
      $("#gs-concepto").focus();
    },
    alCerrar: () => refrescar(),
  });
}

async function pintarBadgeGastos(sel, dia = "") {
  const g = await api.gastos_dia(dia || hoyISO());
  const b = $(sel);
  if (!b) return g;
  b.hidden = !g.total;
  b.textContent = g.total ? "−" + dinero(g.total) : "";
  return g;
}

/* ================================================================ DESCONTAR VENTAS RÁPIDAS VIEJAS */
// Antes, vender en Rápido algo del inventario no tocaba su stock. Esto lo descuenta una sola vez.
function avisoDescontar(sel, unidades) {
  const caja = $(sel);
  if (!caja) return;
  caja.innerHTML = unidades ? `<div class="aviso-descontar">
      ${ico("circle-alert")}<span><b>${cuantos(unidades, "unidad vendida", "unidades vendidas")} en Rápido aún no se ${unidades === 1 ? "descontó" : "descontaron"} del stock del inventario</b>
      <span class="meta">Son ventas de antes de este cambio. Desde hoy cada venta descuenta sola.</span></span>
      <button class="primario" data-descontar>Revisar y descontar</button></div>` : "";
  const b = caja.querySelector("[data-descontar]");
  if (b) b.onclick = abrirDescontar;
}

async function abrirDescontar() {
  const p = await api.rapido_por_descontar();
  if (!p.productos.length) { aviso("No hay nada por descontar ✓"); return refrescar(); }
  const filas = p.productos.map((g) => `<tr class="${g.alcanza ? "" : "no-alcanza"}">
      <td><label class="chk"><input type="checkbox" data-pid="${g.id}" ${g.alcanza ? "checked" : "disabled"}> ${esc(g.nombre)}</label>
        <div class="meta">${g.desde === g.hasta ? fechaDiaCorta(g.desde) : `${fechaDiaCorta(g.desde)} – ${fechaDiaCorta(g.hasta)}`}</div></td>
      <td class="n">${g.unidades}</td><td class="n">${g.stock}</td>
      <td class="n">${g.alcanza ? `<b>${g.queda}</b>` : `<span class="error-txt">No alcanza: cuenta cuántos hay y corrige el stock en Inventario</span>`}</td></tr>`).join("");
  const total = () => p.productos.filter((g) => $(`#ml-cuerpo [data-pid="${g.id}"]`)?.checked).reduce((s, g) => s + g.unidades, 0);
  const v = ventana({
    titulo: "Descontar del stock lo vendido en Rápido", icono: "package", ancha: true,
    cuerpo: `<p>Estas ventas se hicieron en Rápido con productos que ya estaban en el inventario, pero su stock todavía no bajó.
        Revisa la lista: al confirmar, se resta del stock <b>una sola vez</b> (si vuelves a tocar el botón no se descuenta de nuevo).</p>
      <table class="tabla-descontar"><thead><tr><th>Producto</th><th class="n">Vendidas</th><th class="n">Stock ahora</th><th class="n">Quedaría</th></tr></thead><tbody>${filas}</tbody></table>
      ${p.solo_rapido ? `<p class="meta">${cuantos(p.solo_rapido, "unidad", "unidades")} de productos registrados solo en Rápido no se tocan: todavía no tienen stock (se cuentan a mano al pasarlos al inventario).</p>` : ""}
      <p class="meta">Si te equivocas, lo puedes deshacer con «Deshacer» en Inventario (la última extracción).</p>`,
    botones: [{ texto: "Ahora no" }, {
      texto: "Descontar", clase: "primario", ico: "check", accion: async () => {
        const ids = [...$$("#ml-cuerpo [data-pid]:checked")].map((x) => +x.dataset.pid);
        if (!ids.length) return { ok: false, error: "Marca al menos un producto" };
        const n = total();
        if (!confirm(`Se van a restar ${cuantos(n, "unidad", "unidades")} del stock del inventario. ¿Confirmas?`)) return false;
        const r = await api.rapido_descontar_pendientes(ids);
        if (!r.ok) return r;
        aviso(`Listo: se descontaron ${cuantos(r.unidades, "unidad", "unidades")} de ${cuantos(r.productos, "producto")}` +
          (r.omitidos.length ? ` · ${cuantos(r.omitidos.length, "producto")} sin tocar (no alcanzaba el stock)` : ""));
        refrescar();
      },
    }],
  });
  const actualizar = () => { const b = $("#ml-acciones [data-ml='1']"); const n = total(); b.lastChild.textContent = n ? ` Descontar ${cuantos(n, "unidad", "unidades")}` : " Descontar"; };
  v.dlg.querySelector("#ml-cuerpo").onchange = actualizar;
  actualizar();
}

/* ================================================================ AVISOS DE INICIO */
function pintarAvisosInicio(t) {
  const deudas = (t.deudas || []).map((g) => `<button class="aviso-deuda ${g.dias < 0 ? "vencida" : ""}" data-ir-prov>
      ${ico("truck")}<span><b>${g.dias < 0 ? `Venció hace ${cuantos(-g.dias, "día")}` : g.dias === 0 ? "Hoy" : "Mañana"} hay que pagarle ${dinero(g.total)} a ${esc(g.proveedor)}</b>
      <span class="meta">${cuantos(g.facturas.length, "factura")} a crédito · toca para verlas</span></span>${ico("arrow-right")}</button>`).join("");
  const fijas = avisoDeudasFijasHTML(t.deudas_fijas || []);   // deudas y gastos fijos (deudas.js)
  $("#ini-avisos").innerHTML = fijas.html + deudas + '<div id="ini-descontar"></div>';
  avisoDescontar("#ini-descontar", t.por_descontar);
  $$("#ini-avisos [data-ir-prov]").forEach((b) => (b.onclick = () => irA("proveedores")));
  $$("#ini-avisos [data-ir-deudas]").forEach((b) => (b.onclick = () => irA("deudas")));
  recordarDeudasHoy(fijas.es);
}

/* ================================================================ ANOTACIONES */
const AN = { q: "", edit: null, sirve: 1 };

function anotacionHTML(a, q = "") {
  return `<li class="anot ${a.sirve ? "sirve" : "no-sirve"}">
    <span class="anot-ico">${ico(a.sirve ? "check" : "x")}</span>
    <span class="anot-txt"><b>${resaltar(a.producto, q)}</b> <span class="anot-verbo">${a.sirve ? "le sirve a" : "NO le sirve a"}</span>
      <span class="anot-modelos">${a.modelos.split(/\s*[,;]\s*/).filter(Boolean).map((m) => `<span class="chip-ref">${resaltar(m, q)}</span>`).join("")}</span>
      ${a.nota ? `<span class="meta anot-nota">${esc(a.nota)}</span>` : ""}</span>
    <span class="acc"><button class="link" data-an-ed="${a.id}" title="Corregir">${ico("pencil")}</button><button class="link peligro" data-an-x="${a.id}" title="Borrar">${ico("trash-2")}</button></span>
  </li>`;
}

async function pintarAnotaciones() {
  const lista = await api.listar_anotaciones(AN.q);
  AN.lista = lista;
  const si = lista.filter((a) => a.sirve), no = lista.filter((a) => !a.sirve);
  const bloque = (titulo, cls, xs) => xs.length ? `<div class="panel"><h2 class="${cls}">${titulo} <span class="sub-h2">· ${xs.length}</span></h2><ul class="lista anots">${xs.map((a) => anotacionHTML(a, AN.q)).join("")}</ul></div>` : "";
  $("#an-lista").innerHTML = lista.length ? `<div class="grid2">${bloque("Sí le sirve", "tit-sirve", si) || '<div></div>'}${bloque("NO le sirve", "tit-no-sirve", no) || '<div></div>'}</div>`
    : `<div class="panel"><p class="vacio">${AN.q ? `No hay anotaciones sobre «${esc(AN.q)}».` : "Aún no hay anotaciones. Anota aquí, por ejemplo, que el vidrio del A15 le sirve al A16, o que un estuche NO le sirve a cierto modelo."}</p></div>`;
}

function anSirve(s) {
  AN.sirve = +s;
  $$("#an-sirve button").forEach((b) => b.classList.toggle("activo", +b.dataset.s === AN.sirve));
}

function anLimpiar() {
  AN.edit = null;
  $("#an-producto").value = $("#an-modelos").value = $("#an-nota").value = "";
  $("#an-error").textContent = "";
  $("#an-cancelar").hidden = true;
  $("#an-guardar").lastChild.textContent = " Guardar";
  anSirve(1);
}

async function anGuardar(e) {
  e.preventDefault();
  const r = await api.guardar_anotacion({ id: AN.edit, producto: $("#an-producto").value, modelos: $("#an-modelos").value, sirve: AN.sirve, nota: $("#an-nota").value });
  if (!r.ok) { $("#an-error").textContent = r.error; return; }
  aviso(AN.edit ? "Anotación corregida" : "Anotación guardada");
  anLimpiar();
  $("#an-producto").focus();
  pintarAnotaciones();
}

/* En el buscador de Inicio: si hay anotaciones sobre lo que se busca, se muestran debajo. */
async function anotacionesEnBusqueda(q, cont) {
  const xs = (await api.listar_anotaciones(q)).slice(0, 5);
  if (!xs.length || $("#buscar-inicio").value.trim() !== q) return;
  cont.insertAdjacentHTML("beforeend", `<div class="grupo grupo-anot"><div class="grupo-tipo">${ico("notebook-pen")} Anotaciones</div>
    <ul class="lista anots">${xs.map((a) => anotacionHTML(a, q).replace(/<span class="acc">.*?<\/span>\s*<\/li>/s, "</li>")).join("")}</ul></div>`);
}

/* ================================================================ PROVEEDORES */
const PV = { periodo: "mes", fecha: null, q: "" };

const venceTxt = (dias) => dias < 0 ? `Venció hace ${cuantos(-dias, "día")}` : dias === 0 ? "Se paga hoy" : dias === 1 ? "Se paga mañana" : `Pagar en ${cuantos(dias, "día")}`;

function barrasHTML(xs) {
  if (!xs.length) return '<p class="meta">Sin compras en este periodo.</p>';
  const max = Math.max(...xs.map((x) => x.total), 1);
  return `<ul class="barras-h">${xs.map((x) => `<li><div class="b-fila"><span>${esc(x.nombre)}</span><b>${dinero(x.total)}</b></div>
    <div class="b-pista"><div class="b-barra" style="width:${Math.max(3, Math.round((x.total / max) * 100))}%"></div></div></li>`).join("")}</ul>`;
}

function facturaHTML(f) {
  const estadoF = f.modalidad === "contado" ? '<span class="chip">De contado</span>'
    : f.saldada ? '<span class="chip ok">Crédito · pagada ✓</span>'
    : `<span class="chip pendiente">Crédito · debe ${dinero(f.debe)}</span> <span class="meta">${f.pagado ? `abonado ${dinero(f.pagado)} · ` : ""}pagar antes del ${fechaDiaCorta(f.fecha_pago)}</span>`;
  return `<li class="${f.anulada ? "anulada" : ""}">
    <div class="fila"><span><b>${esc(f.proveedor)}</b> <span class="meta">${fechaDiaCorta(f.fecha)}${f.numero ? ` · factura ${esc(f.numero)}` : ""}</span>
      ${f.categoria ? ` <span class="chip-metodo">${esc(f.categoria)}</span>` : ""}</span><strong>${dinero(f.total)}</strong></div>
    <div>${esc(f.descripcion)}</div>
    <div class="fila"><span>${estadoF}</span>
      <span class="acc">${f.foto ? `<button class="link" data-pv-foto="${esc(f.foto)}" title="Ver la foto de la factura">${ico("paperclip")} Foto</button>` : ""}
        <button class="link" data-pv-ed="${f.id}" title="Corregir">${ico("pencil")}</button>
        <button class="link peligro" data-pv-x="${f.id}" title="Anular esta factura">${ico("trash-2")}</button></span></div>
    ${f.notas ? `<div class="meta">${esc(f.notas)}</div>` : ""}
  </li>`;
}

function grupoDeudaHTML(g, i) {
  return `<div class="deuda-g ${g.dias < 0 ? "vencida" : g.dias <= 1 ? "urgente" : ""}">
    <div class="fila"><span><b>${esc(g.proveedor)}</b>${g.contacto ? ` <span class="meta">· ${esc(g.contacto)}</span>` : ""}</span><strong>${dinero(g.total)}</strong></div>
    <div class="meta">${cuantos(g.facturas.length, "factura")} · <span class="${g.dias < 0 ? "error-txt" : g.dias <= 1 ? "aviso-txt" : ""}">${venceTxt(g.dias)} (${fechaDiaCorta(g.fecha_pago)})</span></div>
    <ul class="deuda-items">${g.facturas.map((f) => `<li><span>${esc(f.descripcion)} <span class="meta">${fechaDiaCorta(f.fecha)}${f.numero ? ` · #${esc(f.numero)}` : ""}${f.pagado ? ` · abonado ${dinero(f.pagado)}` : ""}</span></span>
      <span>${dinero(f.debe)} <button class="link" data-pv-abono="${f.id}">Abonar</button>${g.facturas.length > 1 ? `<button class="link" data-pv-pagar="${f.id}">Pagar solo esta</button>` : ""}</span></li>`).join("")}</ul>
    <div class="fila"><button class="link" data-pv-fecha="${i}" data-ico="history">Cambiar fecha de pago</button>
      <button class="primario" data-pv-todo="${i}" data-ico="check">${g.facturas.length > 1 ? "Pagué todo" : "Ya la pagué"} · ${dinero(g.total)}</button></div>
  </div>`;
}

async function pintarProveedores() {
  PV.fecha = PV.fecha || hoyISO();
  $("#pv-fecha").value = PV.fecha;
  $$("#pv-periodos button").forEach((b) => b.classList.toggle("activo", b.dataset.p === PV.periodo));
  const r = await api.proveedores_resumen(PV.periodo, PV.fecha, PV.q);
  PV.r = r;
  $("#pv-deudas").innerHTML = `<h2 class="con-accion"><span>Por pagar a proveedores</span>${r.debe_total ? `<span class="pv-debe">Debes en total <b>${dinero(r.debe_total)}</b></span>` : ""}</h2>` +
    (r.deudas.length ? `<div class="deudas">${r.deudas.map(grupoDeudaHTML).join("")}</div>` : '<p class="meta">No le debes nada a ningún proveedor ✓</p>');
  $("#pv-etiqueta").textContent = r.etiqueta;
  const k = (t, v, d, cls = "") => `<div class="tarjeta ${cls}"><div class="t">${t}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
  $("#pv-kpis").innerHTML =
    k("Invertido en compras", dinero(r.invertido), `de contado ${dinero(r.contado)} · a crédito ${dinero(r.credito)}`) +
    k("Vendido", dinero(r.vendido), "Ventas y Rápido en el mismo periodo") +
    k("Vendido − invertido", (r.diferencia < 0 ? "−" : "") + dinero(Math.abs(r.diferencia)),
      r.invertido ? `lo vendido es el ${Math.round((r.vendido / r.invertido) * 100)}% de lo invertido` : "—", r.diferencia < 0 ? "mal" : "") +
    k("Ganancia de lo vendido", dinero(r.ganancia_ventas), r.vendido ? `margen ${Math.round((r.ganancia_ventas / r.vendido) * 100)}% (precio de venta − precio proveedor)` : "—") +
    k("Pagado a proveedores", dinero(r.pagado_periodo), "abonos y pagos de facturas a crédito");
  $("#pv-por-prov").innerHTML = barrasHTML(r.por_proveedor);
  $("#pv-por-cat").innerHTML = barrasHTML(r.por_categoria);
  $("#pv-facturas").innerHTML = r.facturas.length ? r.facturas.map(facturaHTML).join("")
    : `<li class="meta">${PV.q ? "Sin resultados" : "No hay facturas en este periodo. Toca «Registrar factura» para anotar una compra."}</li>`;
  ponerIconos($("#v-proveedores"));
}

function comprimirFoto(archivo, max = 1600) {
  return new Promise((ok, mal) => {
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, max / Math.max(img.width, img.height));
      const c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(img.src);
      ok(c.toDataURL("image/jpeg", 0.82));
    };
    img.onerror = () => mal(new Error("No se pudo leer la imagen"));
    img.src = URL.createObjectURL(archivo);
  });
}

async function formFactura(f = null) {
  const { proveedores, categorias } = await api.lista_proveedores();
  const v = f || { fecha: hoyISO(), modalidad: "contado" };
  let modalidad = v.modalidad, categoria = v.categoria || "", junto, foto = null;
  const chipsProv = proveedores.slice(0, 8).map((p) => `<button type="button" class="chip-btn" data-fprov="${esc(p.nombre)}">${esc(p.nombre)}</button>`).join("");
  const finMes = (iso) => { const d = new Date(iso + "T12:00:00"); return new Date(d.getFullYear(), d.getMonth() + 1, 0, 12).toISOString().slice(0, 10); };
  const pintarDeuda = async () => {
    const caja = $("#ff-deuda"), nombre = $("#ff-prov").value.trim();
    const d = nombre ? await api.deuda_proveedor(nombre, f?.id || 0) : null;
    if (!d) { caja.hidden = true; $("#ff-pago").hidden = modalidad !== "credito"; return; }
    if (junto === undefined && !f) junto = d.fechas[0].fecha_pago;
    caja.hidden = false;
    caja.innerHTML = `<p>${ico("truck")} Ya le debes <b>${dinero(d.total)}</b> a <b>${esc(nombre)}</b> (${cuantos(d.n, "factura")} a crédito).</p>` +
      (modalidad === "credito" ? `<p class="meta">¿Pagas esta junto con lo otro o en otra fecha?</p><div class="chips">${d.fechas.map((x) =>
        `<button type="button" class="chip-btn ${junto === x.fecha_pago ? "activo" : ""}" data-junto="${x.fecha_pago}">Juntar: pagar todo el ${fechaDiaCorta(x.fecha_pago)}</button>`).join("")}
        <button type="button" class="chip-btn ${junto ? "" : "activo"}" data-junto="">Separar: otra fecha</button></div>` : "");
    $("#ff-pago").hidden = modalidad !== "credito" || !!junto;
    if (modalidad === "credito" && junto) $("#ff-fpago").value = junto;
    ponerIconos(caja);
  };
  const usarProveedor = () => {
    const p = proveedores.find((x) => norm(x.nombre) === norm($("#ff-prov").value.trim()));
    $$("[data-fprov]").forEach((b) => b.classList.toggle("activo", !!p && norm(b.dataset.fprov) === norm(p.nombre)));
    if (p && !f) {
      if (!$("#ff-contacto").value.trim()) $("#ff-contacto").value = p.contacto || "";
      elegirModalidad(p.modalidad);
      $("#ff-prov-ok").textContent = `Proveedor de siempre (${cuantos(p.compras, "compra")} antes): se llenaron sus datos. Puedes cambiarlos.`;
    } else $("#ff-prov-ok").textContent = "";
    junto = f ? null : undefined;
    pintarDeuda();
  };
  const elegirModalidad = (m) => {
    modalidad = m;
    $$("#ff-modalidad button").forEach((b) => b.classList.toggle("activo", b.dataset.m === m));
    $("#ff-pago").hidden = m !== "credito";
  };
  const guardar = async (confirmarRepetida = false) => {
    const datos = { id: f?.id, proveedor: $("#ff-prov").value, contacto: $("#ff-contacto").value, descripcion: $("#ff-desc").value,
      categoria, total: pesosNum($("#ff-total").value), numero: $("#ff-numero").value, fecha: $("#ff-fecha").value,
      modalidad, fecha_pago: modalidad === "credito" ? $("#ff-fpago").value : "", notas: $("#ff-notas").value, confirmar_repetida: confirmarRepetida };
    if (!(datos.total > 0)) { $("#ff-total").focus(); return { ok: false, error: "Escribe el total de la factura" }; }
    const r = await api.guardar_factura(datos);
    if (r.repetida) return confirm(r.error + "\n\nToca Aceptar si es otra factura distinta.") ? guardar(true) : false;
    if (!r.ok) return r;
    if (foto) {
      const rf = await api.guardar_foto_factura(r.id, foto);
      if (!rf.ok) aviso("La factura se guardó, pero la foto no: " + rf.error, true);
    }
    aviso(f ? "Factura corregida" : `Factura de ${datos.proveedor.trim()} registrada · ${dinero(datos.total)}`);
    pintarProveedores();
  };
  ventana({
    titulo: f ? "Corregir factura" : "Registrar factura de compra", icono: "truck", ancha: true,
    cuerpo: `<div class="ff">
      <div class="campo"><label for="ff-prov">Proveedor *</label><input id="ff-prov" list="ff-provs" value="${esc(v.proveedor || "")}" placeholder="Ej.: Accesorios Juan, local 204" autocomplete="off"></div>
      ${chipsProv ? `<div class="chips ff-chips">${chipsProv}</div>` : ""}
      <p class="meta" id="ff-prov-ok"></p>
      <datalist id="ff-provs">${proveedores.map((p) => `<option value="${esc(p.nombre)}">`).join("")}</datalist>
      <div class="ff-2">
        <div class="campo"><label for="ff-contacto">A quién y teléfono <span class="meta">(opcional)</span></label><input id="ff-contacto" value="${esc(v.contacto || "")}" placeholder="Ej.: Juan 300 123 4567"></div>
        <div class="campo"><label for="ff-numero"># de factura <span class="meta">(opcional)</span></label><input id="ff-numero" value="${esc(v.numero || "")}" placeholder="Ej.: FV-1023"></div>
      </div>
      <div class="campo"><label for="ff-desc">¿Qué se compró? *</label><input id="ff-desc" value="${esc(v.descripcion || "")}" placeholder="Ej.: 20 vidrios A15, 10 estuches silicón iPhone 13"></div>
      <div class="chips" id="ff-cat">${categorias.map((c) => `<button type="button" class="chip-btn ${c === categoria ? "activo" : ""}" data-cat="${c}">${c}</button>`).join("")}</div>
      <div class="ff-2">
        <div class="campo"><label for="ff-total">Total de la factura *</label><input id="ff-total" type="number" min="1" step="any" value="${v.total || ""}" placeholder="$"></div>
        <div class="campo"><label for="ff-fecha">Día de la compra</label><input id="ff-fecha" type="date" value="${v.fecha}" max="${hoyISO()}"></div>
      </div>
      <label class="ff-lbl">¿Cómo se pagó?</label>
      <div class="metodos" id="ff-modalidad"><button type="button" data-m="contado">De contado (ya está pagada)</button><button type="button" data-m="credito">A crédito (se paga después)</button></div>
      <div class="ff-deuda" id="ff-deuda" hidden></div>
      <div class="campo" id="ff-pago" hidden><label for="ff-fpago">¿Hasta cuándo hay que pagarla?</label><input id="ff-fpago" type="date" value="${v.fecha_pago || finMes(v.fecha)}">
        <span class="meta">Por defecto, el último día del mes. Inicio te avisa un día antes.</span></div>
      <div class="campo"><label for="ff-notas">Notas <span class="meta">(opcional)</span></label><input id="ff-notas" value="${esc(v.notas || "")}"></div>
      <label class="ff-foto"><input type="file" id="ff-archivo" accept="image/*" hidden>${ico("camera")} <span id="ff-foto-txt">${v.foto ? "Cambiar la foto de la factura" : "Foto de la factura (opcional)"}</span></label>
      <img id="ff-prev" class="ff-prev" hidden alt="">
    </div>`,
    botones: [{ texto: "Cancelar" }, { texto: f ? "Guardar cambios" : "Guardar factura", clase: "primario", ico: "check", accion: () => guardar() }],
    alAbrir: (dlg) => {
      elegirModalidad(modalidad);
      const c = $("#ml-cuerpo");
      c.onclick = (e) => {
        const p = e.target.closest("[data-fprov]");
        if (p) { $("#ff-prov").value = p.dataset.fprov; return usarProveedor(); }
        const m = e.target.closest("#ff-modalidad [data-m]");
        if (m) { elegirModalidad(m.dataset.m); return pintarDeuda(); }
        const ct = e.target.closest("[data-cat]");
        if (ct) { categoria = categoria === ct.dataset.cat ? "" : ct.dataset.cat; $$("#ff-cat [data-cat]").forEach((b) => b.classList.toggle("activo", b.dataset.cat === categoria)); return; }
        const j = e.target.closest("[data-junto]");
        if (j) { junto = j.dataset.junto || null; return pintarDeuda(); }
      };
      $("#ff-prov").addEventListener("change", usarProveedor);
      $("#ff-prov").addEventListener("input", debounce(() => pintarDeuda(), 250));
      $("#ff-fecha").addEventListener("change", () => { if (!junto && !f) $("#ff-fpago").value = finMes($("#ff-fecha").value || hoyISO()); });
      $("#ff-archivo").addEventListener("change", async (e) => {
        const a = e.target.files[0];
        if (!a) return;
        try {
          foto = await comprimirFoto(a);
          $("#ff-prev").src = foto; $("#ff-prev").hidden = false;
          $("#ff-foto-txt").textContent = "Foto lista (se guarda con la factura) · cambiar";
        } catch (err) { aviso(err.message, true); }
      });
      if (v.proveedor) pintarDeuda();
      (f ? $("#ff-desc") : $("#ff-prov")).focus();
    },
  });
}

function pagarVentana(ids, total, titulo, abono = false) {
  let metodo = "Efectivo";
  ventana({
    titulo, icono: "banknote",
    cuerpo: `${abono ? `<div class="campo"><label for="pg-monto">¿Cuánto abonas? <span class="meta">(debe ${dinero(total)})</span></label>
        <input id="pg-monto" type="number" min="1" step="any" max="${total}" placeholder="$"></div>` : `<p class="pg-total">Total a pagar: <b>${dinero(total)}</b></p>`}
      <label class="ff-lbl">¿Cómo le pagaste?</label>
      <div class="metodos" id="pg-metodo"><button type="button" data-m="Efectivo" class="activo" data-ico="banknote">Efectivo</button><button type="button" data-m="Transferencia">Transferencia</button></div>
      <div class="campo"><label for="pg-nota">Nota <span class="meta">(opcional)</span></label><input id="pg-nota" placeholder="Ej.: le pagué a Juan en el local"></div>`,
    botones: [{ texto: "Cancelar" }, {
      texto: abono ? "Registrar abono" : "Sí, ya pagué", clase: "primario", ico: "check", accion: async () => {
        const monto = abono ? pesosNum($("#pg-monto").value) : null;
        if (abono && !(monto > 0)) return { ok: false, error: "Escribe cuánto abonas" };
        const r = await api.pagar_facturas(ids, abono ? monto : null, metodo, $("#pg-nota").value);
        if (!r.ok) return r;
        aviso(`Pago registrado: ${dinero(r.pagado)}${r.facturas > 1 ? ` (${r.facturas} facturas)` : ""}`);
        pintarProveedores();
      },
    }],
    alAbrir: () => {
      $("#pg-metodo").onclick = (e) => { const m = e.target.closest("[data-m]"); if (!m) return; metodo = m.dataset.m; $$("#pg-metodo button").forEach((b) => b.classList.toggle("activo", b === m)); };
      (abono ? $("#pg-monto") : $("#pg-nota")).focus();
    },
  });
}

function cambiarFechaVentana(g) {
  const otras = PV.r.deudas.filter((x) => x.proveedor_id === g.proveedor_id && x.fecha_pago !== g.fecha_pago);
  ventana({
    titulo: `Fecha de pago · ${g.proveedor}`, icono: "history",
    cuerpo: `${otras.length ? `<p>Juntar con otra deuda de ${esc(g.proveedor)}:</p><div class="chips">${otras.map((x) => `<button type="button" class="chip-btn" data-fp="${x.fecha_pago}">Pagar todo el ${fechaDiaCorta(x.fecha_pago)} (${dinero(x.total)})</button>`).join("")}</div>` : ""}
      <div class="campo"><label for="cf-fecha">O elige el día de pago</label><input id="cf-fecha" type="date" value="${g.fecha_pago}"></div>`,
    botones: [{ texto: "Cancelar" }, {
      texto: "Guardar", clase: "primario", ico: "check", accion: async () => {
        const r = await api.cambiar_fecha_pago(g.facturas.map((f) => f.id), $("#cf-fecha").value);
        if (!r.ok) return r;
        aviso("Fecha de pago cambiada");
        pintarProveedores();
      },
    }],
    alAbrir: () => { $("#ml-cuerpo").onclick = (e) => { const b = e.target.closest("[data-fp]"); if (b) $("#cf-fecha").value = b.dataset.fp; }; },
  });
}

/* ================================================================ eventos */
function enlazarNuevos() {   // gastos, descontar, anotaciones y proveedores
  $("#v-gastos").onclick = () => abrirGastos();
  $("#r-gastos").onclick = () => abrirGastos(R.modo === "pasado" ? R.pasado : "");

  // anotaciones
  $("#an-form").addEventListener("submit", anGuardar);
  $("#an-sirve").onclick = (e) => { const b = e.target.closest("[data-s]"); if (b) anSirve(b.dataset.s); };
  $("#an-cancelar").onclick = anLimpiar;
  $("#an-buscar").addEventListener("input", debounce((e) => { AN.q = e.target.value; pintarAnotaciones(); }, 150));
  $("#an-lista").addEventListener("click", async (e) => {
    const ed = e.target.closest("[data-an-ed]"), x = e.target.closest("[data-an-x]");
    const a = AN.lista?.find((y) => y.id === +(ed || x)?.dataset[ed ? "anEd" : "anX"]);
    if (!a) return;
    if (x) {
      if (!confirm(`¿Borrar la anotación «${a.producto} ${a.sirve ? "le sirve a" : "NO le sirve a"} ${a.modelos}»?`)) return;
      await api.borrar_anotacion(a.id);
      return pintarAnotaciones();
    }
    AN.edit = a.id;
    $("#an-producto").value = a.producto; $("#an-modelos").value = a.modelos; $("#an-nota").value = a.nota || "";
    anSirve(a.sirve);
    $("#an-cancelar").hidden = false;
    $("#an-guardar").lastChild.textContent = " Guardar cambios";
    $("#an-producto").focus();
  });

  // proveedores
  $("#pv-nueva").onclick = () => formFactura();
  $$("#pv-periodos button").forEach((b) => b.addEventListener("click", () => { PV.periodo = b.dataset.p; pintarProveedores(); }));
  $("#pv-fecha").onchange = (e) => { PV.fecha = e.target.value || hoyISO(); pintarProveedores(); };
  $("#pv-buscar").addEventListener("input", debounce((e) => { PV.q = e.target.value; pintarProveedores(); }, 200));
  $("#v-proveedores").addEventListener("click", async (e) => {
    const t = (k) => e.target.closest(`[${k}]`);
    let b;
    if ((b = t("data-pv-todo"))) { const g = PV.r.deudas[+b.dataset.pvTodo]; return pagarVentana(g.facturas.map((f) => f.id), g.total, `Pagarle a ${g.proveedor}`); }
    if ((b = t("data-pv-fecha"))) return cambiarFechaVentana(PV.r.deudas[+b.dataset.pvFecha]);
    const todas = PV.r.deudas.flatMap((g) => g.facturas);
    if ((b = t("data-pv-abono"))) { const f = todas.find((x) => x.id === +b.dataset.pvAbono); return pagarVentana([f.id], f.debe, `Abonar a ${f.proveedor}`, true); }
    if ((b = t("data-pv-pagar"))) { const f = todas.find((x) => x.id === +b.dataset.pvPagar); return pagarVentana([f.id], f.debe, `Pagar «${f.descripcion}»`); }
    if ((b = t("data-pv-ed"))) return formFactura(PV.r.facturas.find((x) => x.id === +b.dataset.pvEd));
    if ((b = t("data-pv-x"))) {
      const f = PV.r.facturas.find((x) => x.id === +b.dataset.pvX);
      if (!confirm(`¿Anular la factura de ${f.proveedor} por ${dinero(f.total)}?\n\nSe quita de lo invertido${f.debe ? " y de lo que se le debe" : ""}.`)) return;
      const r = await api.anular_factura(f.id);
      r.ok ? aviso("Factura anulada") : aviso(r.error, true);
      return pintarProveedores();
    }
    if ((b = t("data-pv-foto"))) {
      const m = estado.movil?.ok ? estado.movil : (estado.movil = await api.info_movil());
      if (!m.ok) return aviso(m.error, true);
      $("#comp-titulo").textContent = "Foto de la factura";
      $("#comp-img").src = `${m.base}/fotos/${b.dataset.pvFoto}?t=${m.token}`;
      $("#modal-comprobante").showModal();
    }
  });
}


/* ================================================================ AÑADIR A UN DÍA PASADO (desde Registros)
 * Venta → Vender en ese día · Gasto → gastos de ese día · Mercancía → entra stock con esa fecha. */
function anadirADia(dia = "") {
  const ayer = (() => { const d = new Date(); d.setDate(d.getDate() - 1); return d.toLocaleDateString("en-CA"); })();
  let fecha = dia || ayer;
  const opcion = (k, icono, tit, txt) => `<button type="button" class="ad-op" data-ad="${k}">${ico(icono)}<span><b>${tit}</b><span class="meta">${txt}</span></span></button>`;
  const v = ventana({
    titulo: "Añadir a un día", icono: "plus",
    cuerpo: `<label class="campo"><span>¿Qué día?</span><input type="date" id="ad-fecha" value="${fecha}" max="${hoyISO()}"></label>
      <p class="meta" id="ad-dia"></p>
      <div class="ad-ops">
        ${opcion("venta", "zap", "Una venta", "Se abre Vender en ese día: buscas el producto, cobras y queda con esa fecha")}
        ${opcion("gasto", "wallet", "Un gasto", "Plata que salió ese día (almuerzo, transporte…)")}
        ${opcion("mercancia", "package", "Mercancía que entró", "Unidades de un producto del inventario que llegaron ese día")}
      </div>`,
    botones: [{ texto: "Cerrar" }],
    alAbrir: (dlg, error) => {
      const pintarDia = () => ($("#ad-dia").textContent = fecha ? `${fechaLarga(fecha)}${fecha === hoyISO() ? " (hoy)" : ""}` : "");
      pintarDia();
      $("#ad-fecha").onchange = (e) => { fecha = e.target.value; error(""); pintarDia(); };
      dlg.querySelector(".ad-ops").onclick = (e) => {
        const b = e.target.closest("[data-ad]");
        if (!b) return;
        if (!fecha) return error("Elige el día");
        if (fecha > hoyISO()) return error("Ese día todavía no llega");
        const que = b.dataset.ad;
        dlg.close();
        if (que === "venta") {
          irA("rapido");
          if (fecha === hoyISO()) { rTab("inicio"); return; }
          R.tab = "registro";
          rEntrarPasado(fecha);
        } else if (que === "gasto") abrirGastos(fecha);
        else entradaEnDia(fecha);
      };
    },
  });
  return v;
}

function entradaEnDia(fecha) {
  let prod = null, lista = [];
  ventana({
    titulo: `Mercancía que entró · ${fechaLarga(fecha)}`, icono: "package",
    cuerpo: `<div class="ff">
      <label class="campo"><span>Producto del inventario *</span><input id="en-buscar" placeholder="Busca: vidrio a15, cargador tipo c…" autocomplete="off"></label>
      <ul class="sugerencias en-sug" id="en-sug"></ul>
      <p id="en-prod" class="meta">Si el producto todavía no existe, créalo primero en Inventario.</p>
      <div class="ff-2">
        <label class="campo"><span>¿Cuántas unidades entraron? *</span><input id="en-cant" inputmode="numeric" placeholder="Ej.: 10"></label>
        <label class="campo"><span>Precio proveedor por unidad</span><input id="en-costo" inputmode="numeric" placeholder="$"></label>
      </div>
      <label class="campo"><span>Nota (opcional)</span><input id="en-nota" placeholder="Ej.: llegó de Accesorios Juan"></label>
    </div>`,
    botones: [{ texto: "Cancelar" }, { texto: "Guardar entrada", clase: "primario", ico: "check", accion: async () => {
      if (!prod) return { ok: false, error: "Elige el producto de la lista" };
      const cant = parseInt($("#en-cant").value, 10);
      if (!Number.isInteger(cant) || cant < 1) return { ok: false, error: "Escribe cuántas unidades entraron (1 o más)" };
      if (cant > 500 && !confirm(`¿Seguro que entraron ${cant} unidades de «${prod.nombre_completo}»?`)) return false;
      const costoTxt = $("#en-costo").value.trim();
      const costo = costoTxt ? pesosNum(costoTxt) : null;
      if (costoTxt && !(costo >= 0)) return { ok: false, error: "El precio proveedor debe ser un número" };
      if (costo && prod.precio && costo > prod.precio && !confirm("El precio proveedor es mayor que el de venta. ¿Guardar igual?")) return false;
      const r = await api.entrada_stock(prod.id, cant, costo, $("#en-nota").value.trim(), fecha);
      if (r.ok) { aviso(`Entraron ${cant} de «${prod.nombre_completo}» el ${fechaDiaCorta(fecha)}`); refrescar(); }
      return r;
    } }],
    alAbrir: () => {
      const buscar = debounce(async () => {
        const q = $("#en-buscar").value.trim();
        lista = q ? (await api.listar_productos(q)).slice(0, 8) : [];
        $("#en-sug").innerHTML = lista.map((p, i) => `<li data-i="${i}"><span><b>${esc(p.nombre_completo)}</b></span><span class="meta">${p.stock} en stock · ${dinero(p.precio)}</span></li>`).join("");
      }, 200);
      $("#en-buscar").oninput = () => { prod = null; buscar(); };
      $("#en-sug").onclick = (e) => {
        const li = e.target.closest("[data-i]");
        if (!li) return;
        prod = lista[+li.dataset.i];
        $("#en-buscar").value = prod.nombre_completo;
        $("#en-sug").innerHTML = "";
        $("#en-prod").innerHTML = `Hoy tiene <b>${prod.stock}</b> en stock · proveedor ${dinero(prod.costo)} · venta ${dinero(prod.precio)}`;
        if (!$("#en-costo").value) $("#en-costo").value = prod.costo || "";
        $("#en-cant").focus();
      };
      $("#en-buscar").focus();
    },
  });
}
