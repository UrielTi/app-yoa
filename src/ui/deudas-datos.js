/* DEUDAS Y GASTOS FIJOS — cálculos puros, sin pantalla (arriendo, servicios, préstamos…).
 * Los mismos de Moviltec v1.7.1. Fechas en milisegundos: deudaDeLaBase() convierte lo que llega de Python.
 * Pruebas: node --test tests/deudas.test.js */
"use strict";

const CATEGORIAS_DEUDA = ["Arriendo", "Servicios", "Internet", "Préstamo", "Proveedor", "Nómina", "Otro"];
const DIA_MS = 86400000;

const periodoDeMs = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`; };
/** Fecha de pago de un mes (el día se ajusta si el mes es más corto), a las 11:59 p. m. */
function fechaPagoEnMes(anio, mes, dia) {
  const ultimo = new Date(anio, mes + 1, 0).getDate();
  return new Date(anio, mes, Math.min(Math.max(1, dia || 1), ultimo), 23, 59, 0, 0).getTime();
}

const pagadoEnPeriodo = (d, periodo) => (d.pagos || []).filter((p) => p.periodo === periodo).reduce((s, p) => s + (Number(p.monto) || 0), 0);

/** El próximo pago pendiente: fecha, periodo, cuánto falta. null si una deuda única ya se pagó. */
function proximoPago(d, ahora = Date.now()) {
  const monto = Number(d.monto) || 0;
  if (d.frecuencia === "mensual") {
    const h = new Date(ahora);
    // el mes más viejo sin pagar desde que se creó (si se atrasó, sigue apareciendo)
    const inicio = new Date(d.desde || d.creado_en || ahora);
    let anio = inicio.getFullYear(), mes = inicio.getMonth();
    if (fechaPagoEnMes(anio, mes, d.dia_pago) < (d.desde || d.creado_en || ahora) - DIA_MS) mes++;
    for (let i = 0; i < 36; i++) {
      const vence = fechaPagoEnMes(anio, mes, d.dia_pago);
      const periodo = periodoDeMs(vence);
      const falta = monto - pagadoEnPeriodo(d, periodo);
      if (falta > 0) return { vence, periodo, falta, pagado: monto - falta };
      mes++; if (mes > 11) { mes = 0; anio++; }
      if (vence > h.getTime() + 400 * DIA_MS) break;
    }
    return null;
  }
  const periodo = "unica";
  const falta = monto - pagadoEnPeriodo(d, periodo);
  return falta > 0 ? { vence: d.vence || null, periodo, falta, pagado: monto - falta } : null;
}

/** pagada · vencida · pronto (dentro de los días de aviso) · al_dia · pausada */
function estadoDeuda(d, ahora = Date.now()) {
  if (d.activa === false) return { estado: "pausada" };
  const p = proximoPago(d, ahora);
  if (!p) return { estado: "pagada" };
  const dias = p.vence ? Math.ceil((p.vence - ahora) / DIA_MS) : null;
  const aviso = Number(d.aviso_dias ?? 5);
  const estado = p.vence && p.vence < ahora ? "vencida" : dias != null && dias <= aviso ? "pronto" : "al_dia";
  return { estado, dias, ...p };
}

/** Cuánto hay que generar: lo que vence en los próximos `horizonte` días (y lo vencido),
 * y cuánto es por día para llegar a cada fecha. */
function planDePago(deudas, ahora = Date.now(), horizonte = 30) {
  const items = [];
  for (const d of deudas) {
    if (d.borrado || d.activa === false) continue;
    const e = estadoDeuda(d, ahora);
    if (!e.falta) continue;
    if (e.vence && e.vence > ahora + horizonte * DIA_MS) continue;
    const dias = e.vence ? Math.max(1, Math.ceil((e.vence - ahora) / DIA_MS)) : horizonte;
    items.push({ deuda: d, ...e, porDia: Math.ceil(e.falta / dias) });
  }
  items.sort((a, b) => (a.vence || Infinity) - (b.vence || Infinity));
  const total = items.reduce((s, i) => s + i.falta, 0);
  const vencido = items.filter((i) => i.estado === "vencida").reduce((s, i) => s + i.falta, 0);
  // meta diaria: lo vencido hay que cubrirlo ya; lo demás repartido hasta su fecha
  const porDia = items.reduce((s, i) => s + i.porDia, 0);
  const mensual = deudas.filter((d) => !d.borrado && d.activa !== false && d.frecuencia === "mensual").reduce((s, d) => s + (Number(d.monto) || 0), 0);
  return { items, total, vencido, porDia, mensual, porDiaMensual: Math.ceil(mensual / 30) };
}

/** Pagado en deudas dentro de [desde, hasta). */
function pagadoEntre(deudas, desde, hasta) {
  return deudas.filter((d) => !d.borrado).flatMap((d) => d.pagos || []).filter((p) => p.fecha >= desde && p.fecha < hasta)
    .reduce((s, p) => s + (Number(p.monto) || 0), 0);
}

/** Consejo: primero lo que queda cubre lo vencido; lo demás se reparte por día según la fecha de cada pago.
 * `queda` = lo que entró este mes menos lo que ya salió. */
function consejoDeudas(plan, queda) {
  const libre = Math.max(0, queda);
  const faltaVencido = Math.max(0, plan.vencido - libre);
  const resto = plan.total - plan.vencido;
  const sobra = Math.max(0, libre - plan.vencido);
  const faltaResto = Math.max(0, resto - sobra);
  const porDiaResto = plan.items.filter((i) => i.estado !== "vencida").reduce((s, i) => s + i.porDia, 0);
  const metaDia = resto > 0 && faltaResto > 0 ? Math.ceil((porDiaResto * faltaResto) / resto) : 0;
  return { faltaVencido, faltaResto, metaDia, metaSemana: metaDia * 7, alcanza: plan.total > 0 && faltaVencido === 0 && faltaResto === 0 };
}

/** Lo que llega de Python (fechas ISO) → fechas en ms, como las usan los cálculos. */
function deudaDeLaBase(x) {
  const dia = (iso, h, m) => { if (!iso) return null; const [a, me, d] = String(iso).slice(0, 10).split("-").map(Number); return new Date(a, me - 1, d, h, m).getTime(); };
  return { ...x, desde: dia(x.desde, 0, 0), vence: dia(x.vence, 23, 59), creado_en: x.creado ? new Date(x.creado).getTime() : null,
    activa: x.activa !== false && x.activa !== 0, pagos: (x.pagos || []).map((p) => ({ ...p, fecha: new Date(p.fecha).getTime() })) };
}

if (typeof module === "object" && module.exports) {
  module.exports = { CATEGORIAS_DEUDA, proximoPago, estadoDeuda, planDePago, pagadoEntre, consejoDeudas, deudaDeLaBase };
}
