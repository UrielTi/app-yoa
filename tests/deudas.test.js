// Pruebas de los cálculos de deudas (src/ui/deudas-datos.js). Correr: node --test tests/deudas.test.js
"use strict";
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { proximoPago, estadoDeuda, planDePago, pagadoEntre, consejoDeudas, deudaDeLaBase } = require("../src/ui/deudas-datos.js");

const f = (a, m, d, h = 12) => new Date(a, m - 1, d, h).getTime();

test("deuda mensual: el primer pago es el siguiente día de pago después de crearla", () => {
  const d = { frecuencia: "mensual", monto: 800000, dia_pago: 5, creado_en: f(2026, 12, 20) };
  const p = proximoPago(d, f(2026, 12, 25));
  assert.equal(new Date(p.vence).getDate(), 5);
  assert.equal(new Date(p.vence).getMonth(), 0);   // enero
  assert.equal(p.periodo, "2027-01");
  assert.equal(p.falta, 800000);
});

test("pago parcial y completo de un mes pasan al siguiente", () => {
  const d = { frecuencia: "mensual", monto: 300000, dia_pago: 10, creado_en: f(2026, 12, 1), pagos: [{ periodo: "2026-12", monto: 100000, fecha: f(2026, 12, 8) }] };
  assert.equal(proximoPago(d, f(2026, 12, 9)).falta, 200000);
  d.pagos.push({ periodo: "2026-12", monto: 200000, fecha: f(2026, 12, 9) });
  assert.equal(proximoPago(d, f(2026, 12, 9)).periodo, "2027-01");
});

test("estado: vencida, pronto según los días de aviso, al día y pagada", () => {
  const d = { frecuencia: "mensual", monto: 100000, dia_pago: 10, aviso_dias: 5, creado_en: f(2026, 11, 1) };
  assert.equal(estadoDeuda(d, f(2026, 11, 2)).estado, "al_dia");
  assert.equal(estadoDeuda(d, f(2026, 11, 7)).estado, "pronto");
  assert.equal(estadoDeuda(d, f(2026, 11, 12)).estado, "vencida");   // noviembre sin pagar
  const u = { frecuencia: "unica", monto: 50000, vence: f(2026, 12, 30), pagos: [{ periodo: "unica", monto: 50000, fecha: f(2026, 12, 20) }] };
  assert.equal(estadoDeuda(u, f(2026, 12, 21)).estado, "pagada");
});

test("el día 31 en un mes corto se paga el último día", () => {
  const d = { frecuencia: "mensual", monto: 1, dia_pago: 31, creado_en: f(2027, 2, 1) };
  assert.equal(new Date(proximoPago(d, f(2027, 2, 2)).vence).getDate(), 28);
});

test("plan de pago: total de los próximos 30 días y cuánto generar por día", () => {
  const hoy = f(2026, 12, 25);
  const deudas = [
    { id: "a", nombre: "Arriendo", frecuencia: "mensual", monto: 900000, dia_pago: 5, creado_en: f(2026, 12, 1), pagos: [{ periodo: "2026-12", monto: 900000, fecha: f(2026, 12, 5) }] },
    { id: "b", nombre: "Luz", frecuencia: "mensual", monto: 120000, dia_pago: 20, creado_en: f(2026, 12, 1) },   // diciembre vencido
    { id: "c", nombre: "Préstamo", frecuencia: "unica", monto: 2000000, vence: f(2027, 3, 1) },   // fuera de los 30 días
  ];
  const p = planDePago(deudas, hoy);
  assert.deepEqual(p.items.map((i) => i.deuda.id), ["b", "a"]);
  assert.equal(p.vencido, 120000);
  assert.equal(p.total, 1020000);
  assert.equal(p.mensual, 1020000);
  assert.equal(p.items[0].porDia, 120000);   // vencida: se cubre ya
  assert.equal(p.items[1].porDia, Math.ceil(900000 / 12));   // 12 días hasta el 5 de enero
  assert.equal(pagadoEntre(deudas, f(2026, 12, 1), f(2027, 1, 1)), 900000);
});

// --- propias de Inventario
test("consejo: lo que queda cubre primero lo vencido y lo vencido no infla la meta diaria", () => {
  const plan = { total: 1020000, vencido: 120000, items: [{ estado: "vencida", porDia: 120000 }, { estado: "al_dia", porDia: 75000 }] };
  const c = consejoDeudas(plan, 50000);
  assert.equal(c.faltaVencido, 70000);
  assert.equal(c.faltaResto, 900000);
  assert.equal(c.metaDia, 75000);
  assert.equal(c.metaSemana, 525000);
  const m = consejoDeudas(plan, 570000);   // cubre lo vencido y 450.000 del resto: la meta baja a la mitad
  assert.equal(m.faltaVencido, 0);
  assert.equal(m.metaDia, 37500);
  assert.equal(consejoDeudas(plan, 2000000).alcanza, true);
});

test("lo que llega de la base (fechas ISO) se convierte bien", () => {
  const d = deudaDeLaBase({ frecuencia: "mensual", monto: 100, dia_pago: 5, desde: "2027-01-01", vence: null, activa: true, creado: "2026-12-20T10:00:00",
    pagos: [{ periodo: "2027-01", monto: 40, fecha: "2027-01-03T09:30:00" }] });
  assert.equal(d.desde, new Date(2027, 0, 1).getTime());
  assert.equal(proximoPago(d, f(2026, 12, 25)).periodo, "2027-01");   // «lo de este mes ya está pagado»
  assert.equal(proximoPago(d, f(2026, 12, 25)).falta, 60);
  const u = deudaDeLaBase({ frecuencia: "unica", monto: 10, vence: "2027-01-15", activa: 0, pagos: [] });
  assert.equal(new Date(u.vence).getHours(), 23);
  assert.equal(estadoDeuda(u).estado, "pausada");
});
