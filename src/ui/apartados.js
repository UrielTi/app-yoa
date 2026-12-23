/* APARTADOS (separados): el cliente abona una parte y el producto queda guardado en la tienda.
 * Se pueden hacer desde Ventas y desde Rápido. Quedan como recordatorio (Inicio, Ventas y Rápido)
 * hasta que el cliente paga lo que falta y se lo lleva (entonces se vuelve una venta) o se cancela.
 * También aquí: «Unificar», cuando un producto que se registra en el inventario ya se vendía en Rápido. */
"use strict";

const AP = { ctx: null, lista: [], abono: null };

/* Botones de método de pago (Efectivo, Nequi… Otra) dentro de una ventana. */
function grupoMetodos(sel, otroSel) {
  let valor = null;
  const cont = $(sel), otro = $(otroSel);
  const poner = (m) => {
    valor = m;
    cont.querySelectorAll("button[data-m]").forEach((b) => b.classList.toggle("activo", b.dataset.m === m));
    cont.classList.remove("falta");
    otro.hidden = m !== "otra";
    if (m === "otra") otro.focus(); else otro.value = "";
  };
  cont.addEventListener("click", (e) => { const b = e.target.closest("button[data-m]"); if (b) poner(b.dataset.m); });
  return {
    poner,
    get valor() { return valor === "otra" ? otro.value.trim() : valor; },
    falta() { cont.classList.add("falta"); },
  };
}

/* ---------------------------------------------------------------- crear un apartado */
// ctx: {origen, items (para el backend), lineas [{nombre, cantidad, precio}], descuento, nota, fecha, destinoTexto, alListo}
function abrirApartado(ctx) {
  if (!ctx.lineas.length) return aviso("Agrega al menos un producto al carrito", true);
  AP.ctx = ctx;
  const subtotal = ctx.lineas.reduce((s, l) => s + l.cantidad * l.precio, 0);
  ctx.total = subtotal - (ctx.descuento || 0);
  if (!(ctx.total > 0)) return aviso("Revisa el descuento: el total debe ser mayor que 0", true);
  const f = $("#form-apartado");
  f.reset();
  AP.metodos.poner(null);
  $("#ap-error").textContent = "";
  $("#ap-fecha").hidden = !ctx.fecha && !ctx.destinoTexto;
  $("#ap-fecha").innerHTML = [ctx.fecha ? `Se guarda con fecha del <b>${esc(fechaDia(ctx.fecha))}</b>` : "", ctx.destinoTexto || ""].filter(Boolean).join(" · ");
  $("#ap-resumen").innerHTML = `<ul>${ctx.lineas.map((l) => `<li><span>${l.cantidad}× ${esc(l.nombre)}</span><b>${dinero(l.cantidad * l.precio)}</b></li>`).join("")}</ul>
    ${ctx.descuento ? `<div class="meta">Descuento −${dinero(ctx.descuento)}</div>` : ""}
    <div class="ap-total"><span>Total</span><b>${dinero(ctx.total)}</b></div>`;
  f.nota.value = ctx.nota || "";
  apSaldo();
  $("#modal-apartado").showModal();
  f.cliente.focus();
}

function apSaldo() {
  const abono = numero($("#form-apartado").abono.value) || 0, t = AP.ctx?.total || 0;
  const el = $("#ap-saldo");
  if (!abono) { el.innerHTML = `Total ${dinero(t)} · escribe cuánto abona`; el.className = "ap-saldo"; return; }
  if (abono >= t) { el.innerHTML = "Si paga todo de una vez no es apartado: usa <b>Registrar venta</b>."; el.className = "ap-saldo mal"; return; }
  el.innerHTML = `Abona <b>${dinero(abono)}</b> · queda debiendo <b>${dinero(t - abono)}</b>`;
  el.className = "ap-saldo";
}

async function guardarApartado(e) {
  if (e.submitter?.value !== "ok") return;
  e.preventDefault();
  const f = $("#form-apartado"), c = AP.ctx;
  const metodo = AP.metodos.valor;
  if (!f.cliente.value.trim()) { f.cliente.focus(); return ($("#ap-error").textContent = "Escribe el nombre del cliente"); }
  if (!(numero(f.abono.value) > 0)) { f.abono.focus(); return ($("#ap-error").textContent = "Escribe cuánto abona hoy"); }
  if (!metodo) { AP.metodos.falta(); return ($("#ap-error").textContent = "Elige cómo pagó el abono"); }
  const r = await api.crear_apartado(c.origen, c.items, numero(f.abono.value), metodo, f.cliente.value, f.telefono.value,
    f.nota.value, c.descuento || 0, c.fecha || "");
  if (!r.ok) return ($("#ap-error").textContent = r.error);
  $("#modal-apartado").close();
  aviso(`Apartado de ${f.cliente.value.trim()} guardado · debe ${dinero(r.saldo)}`);
  c.alListo?.(r);
  refrescar();
}

/* ---------------------------------------------------------------- recordatorio: apartados pendientes */
async function pintarApartados() {
  const cajas = ["#ini-apartados", "#v-apartados", "#r-apartados"].filter((s) => $(s).closest(".vista.activa"));
  if (!cajas.length) return;
  AP.lista = await api.listar_apartados("pendiente");
  for (const s of cajas) {
    $(s).closest(".panel").hidden = !AP.lista.length;
    $(s).innerHTML = AP.lista.map(apartadoHTML).join("");
  }
}

function apartadoHTML(a) {
  const pagado = Math.min(100, Math.round((a.abonado / a.total) * 100));
  const hace = a.dias <= 0 ? "hoy" : a.dias === 1 ? "ayer" : `hace ${a.dias} días`;
  return `<li class="apartado ${a.dias >= 15 ? "viejo" : ""}" data-ap="${a.clave}">
    <div class="ap-cab"><b>${esc(a.cliente)}</b>${a.telefono ? ` <span class="meta">${esc(a.telefono)}</span>` : ""}
      <span class="meta">· apartado ${hace}</span>${a.origen === "rapido" ? ` <span class="chip rapido">${ico("zap")} Rápido</span>` : ""}</div>
    <div class="ap-items">${a.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}`).join(" · ")}${a.nota ? ` <span class="meta">· ${esc(a.nota)}</span>` : ""}</div>
    <div class="ap-barra" title="${pagado}% pagado"><span style="width:${pagado}%"></span></div>
    <div class="ap-pie"><span>Abonó <b>${dinero(a.abonado)}</b> de ${dinero(a.total)}</span><span class="ap-debe">Debe <b>${dinero(a.saldo)}</b></span></div>
    <div class="ap-acc"><button data-ap-acc="abonar">Abonar</button>
      <button class="primario" data-ap-acc="entregar">Pagó todo · entregar</button>
      <button class="link peligro" data-ap-acc="cancelar">Cancelar</button></div>
  </li>`;
}

async function accionApartado(e) {
  const b = e.target.closest("[data-ap-acc]");
  if (!b) return;
  const a = AP.lista.find((x) => x.clave === b.closest("[data-ap]").dataset.ap);
  if (!a) return;
  if (b.dataset.apAcc === "cancelar") {
    if (!confirm(`¿Cancelar el apartado de ${a.cliente}?\n\nEl producto vuelve a quedar disponible.` +
      (a.abonado ? `\nYa abonó ${dinero(a.abonado)}: devuélveselo o acuérdalo con el cliente.` : ""))) return;
    const r = await api.cancelar_apartado(a.origen, a.id);
    r.ok ? aviso("Apartado cancelado: el producto vuelve a estar disponible") : aviso(r.error, true);
    return refrescar();
  }
  abrirAbono(a, b.dataset.apAcc);
}

function abrirAbono(a, modo) {
  AP.abono = { a, modo };
  const f = $("#form-abono");
  f.reset();
  AP.metodosAb.poner(null);
  $("#ab-error").textContent = "";
  const entregar = modo === "entregar";
  $("#ab-titulo").textContent = entregar ? `Entregar el apartado de ${a.cliente}` : `Abono de ${a.cliente}`;
  $("#ab-sub").innerHTML = entregar
    ? `${a.saldo > 0 ? `Paga lo que falta: <b>${dinero(a.saldo)}</b> y se lleva` : "Ya pagó todo. Se lleva"}: ${a.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}`).join(" · ")}.
       Queda como una venta de ${dinero(a.total)}.`
    : `Ha abonado ${dinero(a.abonado)} de ${dinero(a.total)} · debe <b>${dinero(a.saldo)}</b>`;
  $("#ab-monto-campo").hidden = entregar;
  f.monto.max = a.saldo;
  $("#ab-metodos").closest(".campo").hidden = entregar && a.saldo <= 0;
  $("#ab-ok").textContent = entregar ? "Entregar" : "Guardar abono";
  $("#modal-abono").showModal();
  (entregar ? $("#ab-metodos button") : f.monto).focus();
}

async function guardarAbono(e) {
  if (e.submitter?.value !== "ok") return;
  e.preventDefault();
  const { a, modo } = AP.abono, f = $("#form-abono"), metodo = AP.metodosAb.valor;
  const necesitaMetodo = modo === "abonar" || a.saldo > 0;
  if (modo === "abonar" && !(numero(f.monto.value) > 0)) { f.monto.focus(); return ($("#ab-error").textContent = "Escribe cuánto abona"); }
  if (necesitaMetodo && !metodo) { AP.metodosAb.falta(); return ($("#ab-error").textContent = "Elige cómo pagó"); }
  const r = modo === "abonar" ? await api.abonar_apartado(a.origen, a.id, numero(f.monto.value), metodo)
    : await api.entregar_apartado(a.origen, a.id, metodo || "");
  if (!r.ok) return ($("#ab-error").textContent = r.error);
  $("#modal-abono").close();
  aviso(modo === "abonar" ? (r.saldo > 0 ? `Abono guardado · ${a.cliente} debe ${dinero(r.saldo)}` : `${a.cliente} ya pagó todo: entrégale el producto`)
    : `Apartado entregado: quedó como venta ${a.origen === "rapido" ? "rápida " : ""}#${r.venta_id}`);
  refrescar();
}

/* ---------------------------------------------------------------- unificar con Rápido */
// Se llama después de registrar un producto en el inventario (o añadirle una referencia) si en Rápido
// ya hay productos que son el mismo. `stockContado`: el producto se acaba de crear con el stock de hoy.
function revisarUnificar(pid, nombre, candidatos, stockContado) {
  if (!candidatos?.length) return Promise.resolve();
  return new Promise((listo) => {
    const dlg = $("#modal-unificar");
    const vendidos = candidatos.reduce((s, c) => s + c.pendientes, 0), ventas = candidatos.reduce((s, c) => s + c.ventas_pendientes, 0);
    $("#un-texto").innerHTML = `<b>${esc(nombre)}</b> es el mismo producto que ${candidatos.length === 1 ? "este, que ya se registró" : "estos, que ya se registraron"} en Rápido.
      Únelos para no tener productos de más: queda uno solo${ventas ? ` y ${ventas === 1 ? "su venta pasa" : `sus ${ventas} ventas pasan`} a Ventas con su fecha` : ""}.`;
    $("#un-lista").innerHTML = candidatos.map((c) => `<li><span>${ico("zap")} <b>${esc(c.nombre)}</b> <span class="meta">${dinero(c.precio)} · registrado ${fechaCorta(c.creado)}</span></span>
      <span class="chip ${c.pendientes ? "vendido" : ""}">${c.pendientes ? `${pl(c.pendientes, "vendido")} en Rápido` : "sin ventas"}</span></li>`).join("");
    const uds = vendidos === 1 ? "la unidad ya vendida en Rápido" : `las ${vendidos} unidades ya vendidas en Rápido`;
    $("#un-ayuda").textContent = !vendidos ? "" : stockContado
      ? `El stock que escribiste se mantiene: ${uds} se ${vendidos === 1 ? "cuenta" : "cuentan"} aparte.`
      : `Se ${vendidos === 1 ? "descuenta" : "descuentan"} del stock actual ${uds}.`;
    $("#un-error").textContent = "";
    const cerrar = () => { dlg.close(); listo(); };
    $("#un-si").onclick = async () => {
      $("#un-si").disabled = true;
      const r = await api.unificar_rapido(pid, candidatos.map((c) => c.id), stockContado);
      $("#un-si").disabled = false;
      if (!r.ok) return ($("#un-error").textContent = r.error);
      aviso(`Unificado: ${pl(r.unificados, "producto")} de Rápido${r.ventas ? ` · ${pl(r.ventas, "venta pasada", "ventas pasadas")} a Ventas` : ""}` +
        (r.omitidas.length ? ` · ${pl(r.omitidas.length, "venta espera", "ventas esperan")} stock` : ""));
      cerrar();
      refrescar();
    };
    $("#un-no").onclick = () => { if (confirm("¿Seguro que no es el mismo producto? Quedarán como dos productos distintos.")) cerrar(); };
    dlg.oncancel = (ev) => ev.preventDefault();   // Esc no la cierra: hay que decidir
    dlg.showModal();
  });
}

/* ---------------------------------------------------------------- eventos */
function enlazarApartados() {
  AP.metodos = grupoMetodos("#ap-metodos", "#ap-metodo-otro");
  AP.metodosAb = grupoMetodos("#ab-metodos", "#ab-metodo-otro");
  $("#form-apartado").addEventListener("submit", guardarApartado);
  $("#form-apartado").abono.addEventListener("input", apSaldo);
  $("#ap-mitad").onclick = () => { $("#form-apartado").abono.value = Math.round((AP.ctx?.total || 0) / 2); apSaldo(); };
  $("#form-abono").addEventListener("submit", guardarAbono);
  ["#ini-apartados", "#v-apartados", "#r-apartados"].forEach((s) => $(s).addEventListener("click", accionApartado));

  // Ventas: apartar lo que hay en el carrito (el stock queda reservado)
  $("#apartar").onclick = () => {
    const { descuento } = totales();
    abrirApartado({
      origen: "principal", descuento, nota: $("#nota-venta").value,
      items: estado.carrito.map(({ id, cantidad, precio }) => ({ id, cantidad, precio })),
      lineas: estado.carrito.map((it) => ({ nombre: it.nombre, cantidad: it.cantidad, precio: it.precio })),
      destinoTexto: "El producto queda reservado: ya no aparece disponible para otro cliente",
      alListo: () => { estado.carrito = []; $("#nota-venta").value = ""; mostrarDescuento(false); elegirMetodo(null); },
    });
  };
}
