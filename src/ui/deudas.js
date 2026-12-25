/* DEUDAS Y GASTOS FIJOS — arriendo, servicios, préstamos…: lista, «lo que tienes que generar»,
 * formulario, hoja de pago y recordatorios en Inicio. Los cálculos están en deudas-datos.js. */
"use strict";

const DG = { r: null, deudas: [] };
const ORDEN_ESTADO = { vencida: 0, pronto: 1, al_dia: 2, pagada: 3, pausada: 4 };
const fechaDeudaTxt = (ms) => new Date(ms).toLocaleDateString("es-CO", { day: "numeric", month: "long" });

/** Días de calendario de hoy a esa fecha (el 28 visto el 25 = 3), negativo si ya pasó. */
const diasCalendario = (ms) => { const a = new Date(); a.setHours(12, 0, 0, 0); const b = new Date(ms); b.setHours(12, 0, 0, 0); return Math.round((b - a) / DIA_MS); };
const cuandoTxt = (ms) => { const n = diasCalendario(ms); return n <= 0 ? "hoy" : n === 1 ? "mañana" : `en ${cuantos(n, "día")}`; };

function venceDeudaTxt(e) {
  if (!e.vence) return "Sin fecha límite";
  const n = diasCalendario(e.vence);
  if (e.estado === "vencida") return `Venció el ${fechaDeudaTxt(e.vence)} (${n >= 0 ? "hoy" : `hace ${cuantos(-n, "día")}`})`;
  return n <= 0 ? `Vence hoy, ${fechaDeudaTxt(e.vence)}` : n === 1 ? `Vence mañana, ${fechaDeudaTxt(e.vence)}` : `Vence el ${fechaDeudaTxt(e.vence)} (en ${cuantos(n, "día")})`;
}

function cadaCuandoTxt(d) {
  return d.frecuencia === "mensual" ? `Cada mes, el día ${d.dia_pago}` : d.vence ? `Un solo pago, hasta el ${fechaDeudaTxt(d.vence)}` : "Un solo pago";
}

/* Lo que queda este mes: lo vendido menos lo que ya salió (mercancía, gastos del día a día y deudas pagadas). */
function cuentaDelMes(r, deudas) {
  const [a, m] = r.mes.desde.split("-").map(Number);
  const pagadas = pagadoEntre(deudas, new Date(a, m - 1, 1).getTime(), new Date(a, m, 1).getTime());
  return { ...r.mes, pagadas, queda: r.mes.vendido - r.mes.mercancia - r.mes.gastos - pagadas };
}

function deudaHTML(d, e, porDia) {
  const cls = { vencida: "error-txt", pronto: "aviso-txt" }[e.estado] || "";
  const estadoTxt = e.estado === "pagada" ? '<span class="chip ok">Pagada ✓</span>' : e.estado === "pausada" ? '<span class="chip">Pausada · no recuerda</span>'
    : `<span class="${cls}">${venceDeudaTxt(e)}</span>`;
  const abono = e.falta != null && e.pagado > 0 ? `Abonado ${dinero(e.pagado)} · falta <b>${dinero(e.falta)}</b>` : "";
  const llegar = porDia && e.estado !== "vencida" ? `Para llegar: <b>${dinero(porDia)}</b> por día` : "";
  return `<li class="dg-item dg-${e.estado}">
    <div class="fila"><span><b>${esc(d.nombre)}</b> <span class="chip-metodo">${esc(d.categoria)}</span></span><strong>${dinero(d.monto)}</strong></div>
    <div class="meta">${cadaCuandoTxt(d)}${d.acreedor ? ` · se le paga a ${esc(d.acreedor)}` : ""}</div>
    <div>${estadoTxt}</div>
    ${abono || llegar ? `<div class="meta">${[abono, llegar].filter(Boolean).join(" · ")}</div>` : ""}
    ${d.notas ? `<div class="meta">${esc(d.notas)}</div>` : ""}
    <div class="fila"><span class="acc">${d.fotos.length ? `<button class="link" data-dg-foto="${d.id}" title="Ver la factura">${ico("paperclip")} ${cuantos(d.fotos.length, "foto")}</button>` : ""}
      <button class="link" data-dg-ed="${d.id}" title="Corregir, ver pagos, pausar o eliminar">${ico("pencil")} Editar</button></span>
      ${e.falta ? `<button class="primario" data-dg-pagar="${d.id}" data-ico="banknote">Registrar pago</button>` : ""}</div>
  </li>`;
}

function consejoHTML(plan, c, cuenta) {
  if (!plan.total) return `<p>${ico("check")} No hay pagos en los próximos 30 días.</p>`;
  if (c.alcanza) return `<p>${ico("check")} Con lo que te queda este mes alcanza para todo lo de los próximos 30 días. <b>Separa ya ese dinero.</b></p>`;
  const partes = [];
  if (plan.vencido) partes.push(c.faltaVencido ? `Hoy necesitas <b class="error-txt">${dinero(c.faltaVencido)}</b> para lo vencido.`
    : `<b>Paga ya lo vencido (${dinero(plan.vencido)})</b>: te alcanza con lo que queda.`);
  if (c.metaDia) partes.push(`Para lo demás, aparta <b>${dinero(c.metaDia)} por día</b> (${dinero(c.metaSemana)} por semana) hasta cada fecha de pago.`);
  const nota = cuenta.queda < 0 ? "Este mes ha salido más de lo que entró: la meta cuenta todo lo que falta, sin restar nada."
    : cuenta.queda > 0 ? `Ya se restó lo que te queda este mes (${dinero(cuenta.queda)}).` : "";
  return `<p>${partes.join(" ")}</p>${nota ? `<p class="meta">${nota}</p>` : ""}`;
}

async function pintarDeudas() {
  const r = await api.deudas_lista();
  DG.r = r;
  DG.deudas = r.deudas.map(deudaDeLaBase);
  const ahoraMs = Date.now();
  const plan = planDePago(DG.deudas, ahoraMs);
  const porDia = Object.fromEntries(plan.items.map((i) => [i.deuda.id, i.porDia]));
  const cuenta = cuentaDelMes(r, DG.deudas);
  const c = consejoDeudas(plan, cuenta.queda);
  const k = (t, v, d, cls = "") => `<div class="tarjeta ${cls}"><div class="t">${t}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
  $("#dg-kpis").innerHTML =
    k("Vence en 30 días", dinero(plan.total), plan.items.length ? `${cuantos(plan.items.length, "pago")}${plan.vencido ? ` · <span class="error-txt">${dinero(plan.vencido)} vencido</span>` : ""}` : "nada por pagar", plan.vencido ? "mal" : "") +
    k("Meta por día", dinero(c.metaDia), c.metaDia ? `${dinero(c.metaSemana)} por semana` : plan.total ? "ya alcanza" : "—") +
    k("Fijo al mes", dinero(plan.mensual), plan.mensual ? `unos ${dinero(plan.porDiaMensual)} por día` : "sin pagos mensuales");
  const fila = (t, v, signo = "−") => `<li><span>${t}</span><b>${signo}${dinero(v)}</b></li>`;
  $("#dg-mes").innerHTML = `<h3>Este mes entró <span class="meta">· ${esc(cuenta.etiqueta)}</span></h3>
    <ul class="dg-cuenta">${fila("Ventas (inventario y Vender)", cuenta.vendido, "")}${fila("Mercancía pagada a proveedores", cuenta.mercancia)}
      ${fila("Gastos del día a día", cuenta.gastos)}${fila("Deudas pagadas este mes", cuenta.pagadas)}
      <li class="dg-queda"><span>Te queda</span><b class="${cuenta.queda < 0 ? "error-txt" : ""}">${cuenta.queda < 0 ? "−" : ""}${dinero(Math.abs(cuenta.queda))}</b></li></ul>`;
  $("#dg-consejo").innerHTML = consejoHTML(plan, c, cuenta);
  const lista = DG.deudas.map((d) => ({ d, e: estadoDeuda(d, ahoraMs) }))
    .sort((a, b) => ORDEN_ESTADO[a.e.estado] - ORDEN_ESTADO[b.e.estado] || (a.e.vence || Infinity) - (b.e.vence || Infinity));
  $("#dg-lista").innerHTML = lista.length ? lista.map(({ d, e }) => deudaHTML(d, e, porDia[d.id])).join("")
    : '<li class="meta">Aún no hay deudas ni gastos fijos. Toca «Anotar deuda o gasto fijo» para agregar el arriendo, la luz, el internet o un préstamo.</li>';
  ponerIconos($("#v-deudas"));
}

async function verFotoDeuda(archivo, titulo) {
  const m = estado.movil?.ok ? estado.movil : (estado.movil = await api.info_movil());
  if (!m.ok) return aviso(m.error, true);
  $("#comp-titulo").textContent = titulo;
  $("#comp-img").src = `${m.base}/fotos/${archivo}?t=${m.token}`;
  $("#modal-comprobante").showModal();
}

function formDeuda(d = null) {
  const v = d || { frecuencia: "mensual", categoria: "", aviso_dias: 5, activa: true, pagos: [], fotos: [] };
  let frecuencia = v.frecuencia, categoria = v.categoria || "";
  const nuevas = [];   // fotos por subir
  const isoDe = (ms) => { if (!ms) return ""; const x = new Date(ms); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
  const pintarFotos = () => {
    $("#dg-fotos").innerHTML = (v.fotos || []).map((f) => `<span class="dg-foto"><button type="button" class="link" data-ver="${esc(f.archivo)}">${ico("image")} Factura</button>
        <button type="button" class="link peligro" data-quitar="${f.id}" title="Quitar esta foto">${ico("x")}</button></span>`).join("") +
      nuevas.map((src, i) => `<span class="dg-foto"><img src="${src}" alt=""><button type="button" class="link peligro" data-quitar-nueva="${i}" title="Quitar">${ico("x")}</button></span>`).join("");
    ponerIconos($("#dg-fotos"));
  };
  const elegirFrecuencia = (f) => {
    frecuencia = f;
    $$("#dg-frec button").forEach((b) => b.classList.toggle("activo", b.dataset.f === f));
    $("#dg-campo-dia").hidden = f !== "mensual";
    $("#dg-campo-vence").hidden = f !== "unica";
    if ($("#dg-ya")) $("#dg-ya-caja").hidden = f !== "mensual";
  };
  const pagosHTML = () => (v.pagos || []).length ? `<label class="ff-lbl">Pagos registrados</label><ul class="lista dg-pagos">${[...v.pagos].reverse().map((p) =>
    `<li><span>${dinero(p.monto)} <span class="meta">· ${new Date(p.fecha).toLocaleDateString("es-CO", { day: "numeric", month: "short", year: "numeric" })} · ${esc(p.metodo)} · ${p.periodo === "unica" ? "pago único" : `mes ${p.periodo}`}</span></span>
      <span class="acc">${p.foto ? `<button type="button" class="link" data-ver="${esc(p.foto)}" title="Ver comprobante">${ico("paperclip")}</button>` : ""}
      <button type="button" class="link peligro" data-quitar-pago="${p.id}" title="Quitar este pago (si se anotó mal)">${ico("trash-2")}</button></span></li>`).join("")}</ul>` : "";
  const guardar = async () => {
    const datos = { id: d?.id, nombre: $("#dg-nombre").value, categoria, monto: pesosNum($("#dg-monto").value), frecuencia,
      dia_pago: $("#dg-dia").value, vence: $("#dg-vence").value, aviso_dias: $("#dg-aviso").value, acreedor: $("#dg-acreedor").value,
      notas: $("#dg-notas").value, ya_pagado: !!$("#dg-ya")?.checked, activa: !$("#dg-pausada")?.checked };
    if (!(datos.monto >= 0)) { $("#dg-monto").focus(); return { ok: false, error: "Escribe el valor de cada pago" }; }
    const r = await api.guardar_deuda(datos);
    if (!r.ok) return r;
    let malas = 0;
    for (const f of nuevas) if (!(await api.guardar_foto_deuda(r.id, f)).ok) malas++;
    aviso(malas ? `Se guardó, pero ${cuantos(malas, "foto")} no` : d ? "Cambios guardados" : `Anotado: ${datos.nombre.trim()} · ${dinero(datos.monto)}`, !!malas);
    pintarDeudas();
  };
  const botones = [{ texto: "Cancelar" }, { texto: d ? "Guardar cambios" : "Guardar", clase: "primario", ico: "check", accion: guardar }];
  if (d) botones.unshift({ texto: "Eliminar", clase: "peligro", ico: "trash-2", accion: async () => {
    if (!confirm(`¿Eliminar «${d.nombre}»?\n\nYa no aparece ni recuerda. Sus pagos quedan guardados en la base.`)) return false;
    const r = await api.borrar_deuda(d.id);
    if (r.ok) { aviso("Deuda eliminada"); pintarDeudas(); }
    return r;
  } });
  ventana({
    titulo: d ? `Editar · ${d.nombre}` : "Anotar deuda o gasto fijo", icono: "wallet", ancha: true,
    cuerpo: `<div class="ff">
      <div class="ff-2">
        <div class="campo"><label for="dg-nombre">¿Qué es? *</label><input id="dg-nombre" value="${esc(v.nombre || "")}" placeholder="Ej.: Arriendo del local, Luz, Préstamo de Juan"></div>
        <div class="campo"><label for="dg-monto">Valor de cada pago *</label><input id="dg-monto" type="number" min="0" step="any" value="${v.monto ?? ""}" placeholder="$"></div>
      </div>
      <div class="chips" id="dg-cat">${CATEGORIAS_DEUDA.map((c) => `<button type="button" class="chip-btn ${c === categoria ? "activo" : ""}" data-cat="${c}">${c}</button>`).join("")}</div>
      <p class="meta">Las facturas de mercancía a crédito se anotan en Proveedores.</p>
      <label class="ff-lbl">¿Cada cuánto se paga?</label>
      <div class="metodos" id="dg-frec"><button type="button" data-f="mensual">Cada mes</button><button type="button" data-f="unica">Un solo pago</button></div>
      <div class="ff-2">
        <div class="campo" id="dg-campo-dia"><label for="dg-dia">Día del mes en que se paga</label><input id="dg-dia" type="number" min="1" max="31" value="${v.dia_pago || ""}" placeholder="Ej.: 5">
          <span class="meta">Si el mes es más corto, se paga el último día.</span></div>
        <div class="campo" id="dg-campo-vence" hidden><label for="dg-vence">Fecha límite <span class="meta">(opcional)</span></label><input id="dg-vence" type="date" value="${isoDe(v.vence)}"></div>
        <div class="campo"><label for="dg-aviso">Recordar cuántos días antes</label><input id="dg-aviso" type="number" min="0" max="60" value="${v.aviso_dias ?? 5}"></div>
      </div>
      ${d ? "" : `<label class="dg-check" id="dg-ya-caja"><input type="checkbox" id="dg-ya"> Lo de este mes ya está pagado <span class="meta">(empieza a contar desde el próximo mes)</span></label>`}
      <div class="ff-2">
        <div class="campo"><label for="dg-acreedor">¿A quién se le paga? <span class="meta">(opcional)</span></label><input id="dg-acreedor" value="${esc(v.acreedor || "")}" placeholder="Ej.: Don Luis, Air-e, Claro"></div>
        <div class="campo"><label for="dg-notas">Notas <span class="meta">(opcional)</span></label><input id="dg-notas" value="${esc(v.notas || "")}" placeholder="Número de cuenta, referencia de pago…"></div>
      </div>
      <label class="ff-foto"><input type="file" id="dg-archivo" accept="image/*" multiple hidden>${ico("camera")} <span>Agregar foto de la factura o recibo</span></label>
      <div class="dg-fotos" id="dg-fotos"></div>
      ${d ? `${pagosHTML()}<label class="dg-check"><input type="checkbox" id="dg-pausada" ${v.activa ? "" : "checked"}> Pausada <span class="meta">(ya no se paga: no recuerda ni cuenta en la meta)</span></label>` : ""}
    </div>`,
    botones,
    alAbrir: () => {
      elegirFrecuencia(frecuencia);
      pintarFotos();
      $("#ml-cuerpo").onclick = async (e) => {
        const t = (k) => e.target.closest(`[${k}]`);
        let b;
        if ((b = t("data-f"))) return elegirFrecuencia(b.dataset.f);
        if ((b = t("data-cat"))) { categoria = categoria === b.dataset.cat ? "" : b.dataset.cat; $$("#dg-cat [data-cat]").forEach((x) => x.classList.toggle("activo", x.dataset.cat === categoria)); return; }
        if ((b = t("data-ver"))) return verFotoDeuda(b.dataset.ver, v.nombre || "Foto");
        if ((b = t("data-quitar-nueva"))) { nuevas.splice(+b.dataset.quitarNueva, 1); return pintarFotos(); }
        if ((b = t("data-quitar"))) {
          if (!confirm("¿Quitar esta foto?")) return;
          const r = await api.borrar_foto_deuda(+b.dataset.quitar);
          if (!r.ok) return aviso(r.error, true);
          v.fotos = v.fotos.filter((f) => f.id !== +b.dataset.quitar);
          pintarFotos(); pintarDeudas();
          return;
        }
        if ((b = t("data-quitar-pago"))) {
          const p = v.pagos.find((x) => x.id === +b.dataset.quitarPago);
          if (!confirm(`¿Quitar el pago de ${dinero(p.monto)}? Úsalo solo si se anotó mal: vuelve a quedar pendiente.`)) return;
          const r = await api.anular_pago_deuda(p.id);
          if (!r.ok) return aviso(r.error, true);
          v.pagos = v.pagos.filter((x) => x.id !== p.id);
          b.closest("li").remove();
          aviso("Pago quitado");
          pintarDeudas();
        }
      };
      $("#dg-archivo").addEventListener("change", async (e) => {
        for (const a of e.target.files) {
          try { nuevas.push(await comprimirFoto(a)); } catch (err) { aviso(err.message, true); }
        }
        e.target.value = "";
        pintarFotos();
      });
      $("#dg-nombre").focus();
    },
  });
}

function pagarDeudaVentana(d) {
  const e = estadoDeuda(d);
  let metodo = "Efectivo", foto = null;
  const cuando = e.periodo === "unica" ? "" : ` · ${new Date(e.vence).toLocaleDateString("es-CO", { month: "long", year: "numeric" })}`;
  ventana({
    titulo: `Pagar ${d.nombre}${cuando}`, icono: "banknote",
    cuerpo: `<div class="ff"><p class="pg-total">Falta: <b>${dinero(e.falta)}</b>${e.pagado ? ` <span class="meta">(ya se abonaron ${dinero(e.pagado)})</span>` : ""}</p>
      <div class="campo"><label for="dp-monto">¿Cuánto pagas?</label><input id="dp-monto" type="number" min="1" step="any" max="${e.falta}" value="${e.falta}">
        <span class="meta" id="dp-abono">Si pagas menos, queda como abono y el resto sigue pendiente.</span></div>
      <label class="ff-lbl">¿Cómo pagaste?</label>
      <div class="metodos" id="dp-metodo"><button type="button" data-m="Efectivo" class="activo">Efectivo</button><button type="button" data-m="Transferencia">Transferencia</button></div>
      <label class="ff-foto"><input type="file" id="dp-archivo" accept="image/*" hidden>${ico("camera")} <span id="dp-foto-txt">Foto del comprobante (opcional)</span></label>
      <img id="dp-prev" class="ff-prev" hidden alt=""></div>`,
    botones: [{ texto: "Cancelar" }, {
      texto: "Registrar pago", clase: "primario", ico: "check", accion: async () => {
        const monto = pesosNum($("#dp-monto").value);
        if (!(monto > 0)) return { ok: false, error: "Escribe cuánto pagas" };
        const r = await api.pagar_deuda(d.id, monto, e.periodo, metodo, foto || "");
        if (!r.ok) return r;
        aviso(r.abono ? `Abono de ${dinero(r.monto)} a ${d.nombre} · faltan ${dinero(r.falta)}` : `${d.nombre}: pagado ${dinero(r.monto)} ✓`);
        pintarDeudas();
      },
    }],
    alAbrir: () => {
      $("#dp-metodo").onclick = (ev) => { const m = ev.target.closest("[data-m]"); if (!m) return; metodo = m.dataset.m; $$("#dp-metodo button").forEach((b) => b.classList.toggle("activo", b === m)); };
      $("#dp-archivo").addEventListener("change", async (ev) => {
        const a = ev.target.files[0];
        if (!a) return;
        try { foto = await comprimirFoto(a); $("#dp-prev").src = foto; $("#dp-prev").hidden = false; $("#dp-foto-txt").textContent = "Comprobante listo · cambiar"; }
        catch (err) { aviso(err.message, true); }
      });
      $("#dp-monto").select();
    },
  });
}

/* Aviso de Inicio («Hay deudas vencidas · $275.000 · Luz, Internet») y un recordatorio al día por deuda y periodo. */
function avisoDeudasFijasHTML(deudas) {
  const es = deudas.map(deudaDeLaBase).map((d) => ({ d, e: estadoDeuda(d) })).filter((x) => x.e.estado === "vencida" || x.e.estado === "pronto");
  const grupo = (lista, vencida) => {
    if (!lista.length) return "";
    const total = lista.reduce((s, x) => s + x.e.falta, 0);
    const nombres = lista.map((x) => x.d.nombre + (vencida || !x.e.vence ? "" : ` (${cuandoTxt(x.e.vence)})`)).join(", ");
    return `<button class="aviso-deuda ${vencida ? "vencida" : ""}" data-ir-deudas>${ico("wallet")}<span><b>${vencida ? "Hay deudas vencidas" : "Pagos que se acercan"} · ${dinero(total)} · ${esc(nombres)}</b>
      <span class="meta">Deudas y gastos fijos · toca para ver y registrar el pago</span></span>${ico("arrow-right")}</button>`;
  };
  return { html: grupo(es.filter((x) => x.e.estado === "vencida"), true) + grupo(es.filter((x) => x.e.estado === "pronto"), false), es };
}

async function recordarDeudasHoy(es) {
  if (!es.length) return;
  const hoy = hoyISO();
  const claves = es.map((x) => `deuda:${x.d.id}:${x.e.periodo}:${hoy}`);
  const nuevas = new Set(await api.deudas_avisos_nuevos(claves));
  const toca = es.filter((x, i) => nuevas.has(claves[i]));
  if (!toca.length) return;
  const vencidas = toca.filter((x) => x.e.estado === "vencida");
  aviso(`${vencidas.length ? "Deudas vencidas" : "Pagos que se acercan"}: ${toca.map((x) => `${x.d.nombre} ${dinero(x.e.falta)}`).join(", ")}`, vencidas.length > 0);
}

function enlazarDeudas() {
  $("#dg-nueva").onclick = () => formDeuda();
  $("#v-deudas").addEventListener("click", (e) => {
    const t = (k) => e.target.closest(`[${k}]`);
    const de = (b, k) => DG.deudas.find((x) => x.id === +b.dataset[k]);
    let b;
    if ((b = t("data-dg-pagar"))) return pagarDeudaVentana(de(b, "dgPagar"));
    if ((b = t("data-dg-ed"))) return formDeuda(de(b, "dgEd"));
    if ((b = t("data-dg-foto"))) { const d = de(b, "dgFoto"); return verFotoDeuda(d.fotos[d.fotos.length - 1].archivo, `Factura · ${d.nombre}`); }
  });
}
