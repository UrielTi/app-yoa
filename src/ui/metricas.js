/* REPORTES: cuándo se vende más (por hora, día y semana), la meta del mes con su plan,
 * qué tipos de producto dejan más margen y qué reponer para no quedarse sin stock. */
"use strict";

// en reportes, pesos redondos (sin centavos en planes y promedios)
const pesos = (n) => dinero(Math.round(n || 0));
const horaCorta = (h) => (h === 0 ? "12a" : h < 12 ? `${h}a` : h === 12 ? "12m" : `${h - 12}p`);   // para el eje
const plural = (dia) => (dia.endsWith("s") ? dia : dia + "s");   // «sábado» → «sábados», «lunes» igual
const horaTxt = (h) => (h === 0 ? "12 a. m." : h < 12 ? `${h} a. m.` : h === 12 ? "12 m." : `${h - 12} p. m.`);
const kpi = (titulo, v, d = "", clase = "") => `<div class="tarjeta ${clase}"><div class="t">${titulo}</div><div class="v">${v}</div>${d ? `<div class="d">${d}</div>` : ""}</div>`;
const fechaCortaDia = (iso) => new Date(iso + "T12:00:00").toLocaleDateString("es-CO", { day: "numeric", month: "short" });

async function pintarReportes() {
  await diaInicialReportes();
  const turno = (estado.repTurno = (estado.repTurno || 0) + 1);   // si cambian de periodo rápido, vale la última
  const [r, m, meta, rep] = await Promise.all([
    api.resumen(estado.periodo, estado.fechaRef), api.metricas(estado.periodo, estado.fechaRef),
    api.meta_mes(estado.fechaRef), api.sugerencias_stock(estado.fechaRef),
  ]);
  if (turno !== estado.repTurno) return;
  pintarTiraDias();
  const t = r.totales;
  $("#etiqueta-periodo").textContent = r.etiqueta;
  const conCosto = t.total - (t.rapido?.venta_sin_costo || 0);   // el margen, solo sobre lo que tiene precio proveedor
  const margen = conCosto > 0 ? Math.round((t.ganancia / conCosto) * 100) : 0;
  $("#rep-kpis").innerHTML =
    kpi("Total vendido", pesos(t.total), t.rapido?.total ? `incluye ${pesos(t.rapido.total)} vendido en ${ico("zap")} Vender` : "") +
    kpi("Ganancia bruta", pesos(t.ganancia), `margen <span class="${claseMargen(margen)}">${margen}%</span>` +
      (t.rapido?.sin_costo ? `<br>sin contar ${t.rapido.sin_costo} und. sin precio proveedor` : "")) +
    kpi("Ventas", t.ventas) + kpi("Unidades", t.unidades) + kpi("Ticket promedio", pesos(t.ticket)) +
    (t.descuentos ? kpi("Descuentos dados", pesos(t.descuentos)) : "");
  $("#top").innerHTML = r.top.length
    ? r.top.map((p) => `<tr><td>${esc(p.nombre)}</td><td class="n">${p.unidades}</td><td class="n">${pesos(p.total)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="vacio">Sin ventas en este periodo</td></tr>`;
  $("#por-metodo").innerHTML = r.por_metodo.length
    ? r.por_metodo.map((x) => `<tr><td>${esc(x.metodo)}</td><td class="n">${x.ventas}</td><td class="n">${pesos(x.total)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="vacio">Sin ventas en este periodo</td></tr>`;

  // gráfico principal: el pico resaltado
  const pico = r.serie.reduce((a, d, i) => (d.v > (r.serie[a]?.v || 0) ? i : a), -1);
  const diario = estado.periodo === "dia";
  const serie = diario ? serieFranjas(r.franjas) : r.serie;
  const pico_ = serie.reduce((a, d, i) => (d.v > (serie[a]?.v || 0) ? i : a), -1);
  grafico(serie, "#grafico", { pico: pico_, fmtK: diario ? (k) => serie.find((d) => d.k === k)?.nombre || k : null });
  $("#rep-pico").innerHTML = pico_ >= 0 && serie[pico_].v > 0
    ? `${ico("trending-up")} Se vendió más ${diario ? `de ${serie[pico_].nombre}`
      : ["trimestre", "anio"].includes(estado.periodo) ? `en ${r.serie[pico].k}` : `el ${m.mejor_dia ? `${m.mejor_dia.dia.toLowerCase()} ${fechaCortaDia(m.mejor_dia.fecha)}` : r.serie[pico].k}`}: <b>${pesos(serie[pico_].v)}</b>` : "";
  pintarCuando(m);
  pintarMeta(meta);
  pintarTipos(m.tipos, m.sin_registrar);
  pintarReponer(rep);
  ponerIconos($("#v-reportes"));
}

/* ---------------------------------------------------------------- ¿cuándo se vende más? */
function pintarCuando(m) {
  const diario = estado.periodo === "dia";
  $("#rep-cuando").hidden = !m.total;
  $("#rep-dias-sem").hidden = diario;           // en un día el gráfico principal ya es por hora
  $("#rep-cuando").classList.toggle("uno", diario);
  if (!m.total) return;
  // por franjas del día (las ventas se anotan en tandas: cuenta el lapso, no la hora exacta)
  const fr = serieFranjas(m.franjas);
  const pF = fr.reduce((a, d, i) => (d.v > fr[a].v ? i : a), 0);
  if (!diario) grafico(fr, "#graf-horas", { pico: pF, alto: 160, fmtK: (k) => fr.find((d) => d.k === k)?.nombre || k });
  else $("#graf-horas").innerHTML = "";
  $("#txt-horas").innerHTML = fr[pF]?.v ? `La franja con más ventas es la de <b>${fr[pF].nombre}</b> (${pesos(fr[pF].v)}, ${Math.round((fr[pF].v / m.total) * 100)}% del periodo).` : "";
  if (diario) return;
  const pS = m.semana.reduce((a, d, i) => (d.promedio > m.semana[a].promedio ? i : a), 0);
  grafico(m.semana.map((d) => ({ k: d.dia.slice(0, 3), v: d.promedio })), "#graf-semana", { pico: pS, alto: 160 });
  const orden = [...m.semana].sort((a, b) => b.promedio - a.promedio).filter((d) => d.promedio > 0);
  $("#txt-semana").innerHTML = orden.length > 1
    ? `Los <b>${plural(orden[0].dia.toLowerCase())}</b> se vende más (${pesos(orden[0].promedio)} en promedio) y los <b>${plural(orden[orden.length - 1].dia.toLowerCase())}</b> menos (${pesos(orden[orden.length - 1].promedio)}).`
    : "";
}

/* ---------------------------------------------------------------- META DEL MES */
function pintarMeta(m) {
  const caja = $("#rep-meta");
  const pct_ = Math.min(100, m.avance), esp = Math.min(100, m.meta ? (m.esperado / m.meta) * 100 : 0);
  const adelantado = m.vendido >= m.esperado;
  const estadoTxt = m.estado === "pasado" ? (m.vendido >= m.meta ? "Cumplida ✓" : "No se alcanzó")
    : m.falta <= 0 ? "¡Cumplida! ✓" : m.estado === "futuro" ? "Aún no empieza" : adelantado ? "Vas adelantado" : "Vas atrasado";
  const claseEstado = m.falta <= 0 || (m.estado === "actual" && adelantado) ? "ok" : m.estado === "futuro" ? "" : "mal";
  caja.innerHTML = `
    <div class="meta-cab">
      <h2 data-ico="target">Meta de ${esc(m.etiqueta.toLowerCase())}</h2>
      <span class="chip meta-estado ${claseEstado}">${estadoTxt}</span>
      <button class="link" id="meta-cambiar" data-ico="pencil">Cambiar meta</button>
    </div>
    <div class="meta-cifras">
      <div class="meta-grande"><b>${pesos(m.vendido)}</b> <span>de ${pesos(m.meta)}</span></div>
      <div class="meta-pct">${m.avance}%</div>
    </div>
    <div class="meta-barra" title="Lo vendido. La raya es donde deberías ir hoy según el plan">
      <span class="lleno ${claseEstado}" style="width:${pct_}%"></span>
      ${m.estado === "actual" ? `<span class="meta-hoy" style="left:${esp}%"><em>hoy: ${pesos(m.esperado)}</em></span>` : ""}
    </div>
    <div class="tarjetas meta-kpis">
      ${kpi("Falta", pesos(m.falta), m.dias_restantes ? `${pl(m.dias_restantes, "día")} para cerrar el mes` : "")}
      ${m.dias_restantes ? kpi("Hay que vender por día", pesos(m.por_dia_necesario), m.promedio_dia ? `hoy el promedio es ${pesos(m.promedio_dia)}` : "", m.promedio_dia && m.promedio_dia < m.por_dia_necesario ? "alerta" : "") : ""}
      ${m.estado === "actual" && m.meta_hoy ? kpi("Meta de hoy", pesos(m.meta_hoy), "según el día de la semana") : ""}
      ${m.estado === "actual" ? kpi("Al ritmo actual cierras en", pesos(m.proyeccion), `${m.proyeccion >= m.meta ? "+" : "−"}${pesos(Math.abs(m.proyeccion - m.meta))} de la meta`, m.proyeccion >= m.meta ? "bien" : "alerta") : ""}
      ${kpi("Ganancia del mes", pesos(m.ganancia), m.margen != null ? `margen <span class="${claseMargen(m.margen)}">${m.margen}%</span>` : "sin ventas con costo")}
    </div>
    <h3>Avance acumulado del mes</h3>
    <div id="graf-meta" class="viz-root meta-graf"></div>
    <div class="meta-leyenda"><span><i class="l-real"></i>Vendido</span><span><i class="l-plan"></i>Plan para llegar a la meta</span>${m.estado === "actual" ? '<span><i class="l-proy"></i>Si sigues a este ritmo</span>' : ""}</div>
    <h3>Por semana</h3>
    <table class="tabla-semanas"><thead><tr><th>Semana</th><th class="n">Meta</th><th class="n">Vendido</th><th class="barra-celda">Avance</th><th class="n">Ganancia</th><th class="n">Margen</th></tr></thead>
      <tbody>${m.semanas.map((s) => {
        const p = s.meta ? Math.round((s.vendido / s.meta) * 100) : 0;
        return `<tr class="sem-${s.estado}">
          <td><b>Semana ${s.n}</b> <span class="meta">${fechaCortaDia(s.desde)} – ${fechaCortaDia(s.hasta)}</span>${s.estado === "actual" ? ' <span class="chip vendido">esta semana</span>' : ""}
            ${s.estado !== "pasada" && s.falta_ajustada > 0 ? `<div class="meta">para ir al día: vender ${pesos(s.falta_ajustada)}</div>` : ""}</td>
          <td class="n">${pesos(s.meta)}</td><td class="n">${s.estado === "futura" ? '<span class="meta">—</span>' : pesos(s.vendido)}</td>
          <td class="barra-celda">${s.estado === "futura" ? "" : `<span class="barra-h ${p >= 100 ? "ok" : ""}" style="width:${Math.max(2, Math.min(100, p))}%"></span><span class="meta"> ${p}%</span>`}</td>
          <td class="n">${s.estado === "futura" ? "" : pesos(s.ganancia)}</td>
          <td class="n">${s.margen != null ? `<span class="${claseMargen(s.margen)}">${s.margen}%</span>` : ""}</td></tr>`;
      }).join("")}</tbody></table>
    <h3>Cómo llegar a la meta</h3>
    <ul class="consejos">${m.consejos.map((c) => `<li><b>${esc(c.t)}.</b> ${esc(c.d)}</li>`).join("")}</ul>
    ${m.con_historia ? "" : '<p class="meta">Con más semanas de ventas el plan aprende qué días se vende más y reparte la meta según eso.</p>'}`;
  $("#meta-cambiar").onclick = () => cambiarMeta(m);
  graficoMeta(m);
}

function cambiarMeta(m) {
  modal(`Meta de ${m.etiqueta.toLowerCase()}`,
    campo("monto", "¿Cuánto quieres facturar este mes? *", m.meta, "number", 'required min="1" step="any"') +
    '<p class="meta">Los meses siguientes usan esta misma meta hasta que la cambies.</p>',
    (d) => api.guardar_meta(m.mes, numero(d.monto)).then((r) => { if (r.ok) { aviso("Meta guardada"); pintarReportes(); } return r; }));
}

// Acumulado del mes: lo vendido contra el plan (y hacia dónde va si sigue así)
function graficoMeta(m) {
  const cont = $("#graf-meta");
  const W = cont.clientWidth || 800, H = 220, mL = 56, mB = 22, mT = 10, n = m.dias.length;
  const hoy = hoyISO();
  let accP = 0, accV = 0;
  const pts = m.dias.map((d) => { accP += d.plan; accV += d.vendido; return { f: d.fecha, plan: accP, real: d.fecha <= hoy ? accV : null }; });
  const tope = niceMax(Math.max(m.meta, accV, m.proyeccion || 0) * 1.02);
  const x = (i) => mL + ((W - mL - 8) * (i + 0.5)) / n, y = (v) => mT + (H - mT - mB) * (1 - v / tope);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Avance de la meta">`;
  for (let i = 0; i <= 4; i++) {
    const v = (tope / 4) * i;
    svg += `<line class="grid" x1="${mL}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text class="eje" x="${mL - 8}" y="${y(v) + 4}" text-anchor="end">${abreviar(v)}</text>`;
  }
  svg += `<line class="meta-linea" x1="${mL}" x2="${W}" y1="${y(m.meta)}" y2="${y(m.meta)}"/><text class="eje meta-txt" x="${W - 4}" y="${y(m.meta) - 5}" text-anchor="end">Meta ${abreviar(m.meta)}</text>`;
  svg += `<path class="l-plan" d="${pts.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.plan)}`).join("")}"/>`;
  const reales = pts.filter((p) => p.real != null);
  if (reales.length) {
    svg += `<path class="l-real" pathLength="1" d="${reales.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.real)}`).join("")}"/>`;
    const u = reales.length - 1;
    if (m.estado === "actual" && u < n - 1) svg += `<path class="l-proy" d="M${x(u)},${y(reales[u].real)}L${x(n - 1)},${y(m.proyeccion)}"/>`;
    svg += `<circle class="p-real" cx="${x(u)}" cy="${y(reales[u].real)}" r="4"/>`;
  }
  const cada = Math.ceil(n / 10);
  pts.forEach((p, i) => { if (i % cada === 0 || i === n - 1) svg += `<text class="eje" x="${x(i)}" y="${H - 6}" text-anchor="middle">${+p.f.slice(8)}</text>`; });
  pts.forEach((p, i) => { svg += `<rect class="hit" data-i="${i}" x="${x(i) - (W - mL) / n / 2}" y="${mT}" width="${(W - mL) / n}" height="${H - mT - mB}" fill="transparent"/>`; });
  cont.innerHTML = svg + `</svg><div class="tooltip" hidden></div>`;
  const tip = cont.querySelector(".tooltip");
  cont.querySelectorAll(".hit").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      const i = +el.dataset.i, p = pts[i], d = m.dias[i];
      tip.hidden = false;
      tip.innerHTML = `<b>${fechaCortaDia(p.f)}</b><br>${p.real != null ? `Vendido ese día ${pesos(d.vendido)}<br>Acumulado ${pesos(p.real)}<br>` : ""}Plan acumulado ${pesos(p.plan)}${d.ajustado ? `<br>Meta ajustada del día ${pesos(d.ajustado)}` : ""}`;
      const sx = cont.clientWidth / W;
      tip.style.left = x(i) * sx + "px";
      tip.style.top = y(p.real ?? p.plan) * (cont.querySelector("svg").clientHeight / H) + "px";
    });
    el.addEventListener("mouseleave", () => (tip.hidden = true));
  });
}

/* ---------------------------------------------------------------- tipos y reponer */
/* Azul: lo que ya está en el inventario (con tipo y margen). Naranja: lo vendido en Vender que
 * todavía no se registra en el inventario (sin stock ni margen): al pasarlo, cambia a azul. */
function pintarTipos(tipos, sinReg = []) {
  const max = Math.max(1, ...tipos.map((t) => t.participacion));
  const azul = tipos.map((t) => `<tr class="tipo-reg">
      <td>${t.estrella ? '<span class="estrella" title="Vende mucho y con buen margen">★</span> ' : ""}<b>${esc(t.tipo)}</b>${t.de_rapido ? ` <span class="meta" title="Vendidas en Vender, de productos que ya están en el inventario">· ${t.de_rapido} en ${ico("zap")}</span>` : ""}</td>
      <td class="n">${t.unidades}</td><td class="n">${pesos(t.total)}</td><td class="n">${pesos(t.ganancia)}</td>
      <td class="n"><span class="${claseMargen(t.margen)}">${t.margen}%</span></td>
      <td class="barra-celda"><span class="barra-h" style="width:${Math.max(2, (t.participacion / max) * 100)}%"></span><span class="meta"> ${t.participacion}%</span></td></tr>`).join("");
  const naranja = sinReg.length ? `<tr class="tipo-sin-tit"><td colspan="6">${ico("zap")} Lo más vendido <b>sin registrar en el inventario</b>
      <span class="meta">· vendido en Vender, aún sin stock ni precio proveedor: al pasarlo al inventario cuenta en su tipo (azul)</span></td></tr>` +
    sinReg.slice(0, 10).map((x) => `<tr class="tipo-sin">
      <td><b>${esc(x.nombre)}</b>${x.tipo && norm(x.tipo) !== norm(x.nombre) ? ` <span class="meta">· ${esc(x.tipo)}</span>` : ""}</td>
      <td class="n">${x.unidades}</td><td class="n">${pesos(x.total)}</td><td class="n meta">—</td><td class="n meta">—</td>
      <td class="meta">sin registrar</td></tr>`).join("") : "";
  $("#rep-tipos").innerHTML = azul + naranja || `<tr><td colspan="6" class="vacio">Sin ventas en este periodo</td></tr>`;
}

function pintarReponer(r) {
  $("#rep-reponer-sub").textContent = `según lo vendido en los últimos ${r.dias} días` + (r.factor > 1 ? ` · ×${r.factor} para alcanzar la meta` : "");
  const lista = r.productos.slice(0, 15);
  $("#rep-reponer").innerHTML = lista.length ? lista.map((p) => `<tr class="${p.urgente ? "urgente" : ""}">
      <td><b>${esc(p.nombre)}</b>${p.urgente ? ' <span class="chip pendiente">se acaba pronto</span>' : ""}</td>
      <td class="n">${p.por_semana} <span class="meta">/ semana</span></td>
      <td class="n">${p.stock}</td>
      <td class="n">${p.dias_cubre == null ? "—" : p.dias_cubre < 1 ? '<b class="mal">menos de 1 día</b>' : `${Math.round(p.dias_cubre)} días`}</td>
      <td class="n"><span class="${claseMargen(p.margen)}">${Math.round(p.margen)}%</span></td>
      <td class="n">${p.pedir ? `<b>${p.pedir} und.</b>` : '<span class="ok-txt">Bien ✓</span>'}</td>
      <td class="n">${p.pedir ? pesos(p.inversion) : ""}</td></tr>`).join("")
    + (r.inversion ? `<tr class="total"><td colspan="6">Para tener stock de un mes</td><td class="n"><b>${pesos(r.inversion)}</b></td></tr>` : "")
    : `<tr><td colspan="7" class="vacio">Aún no hay ventas recientes del inventario para calcularlo</td></tr>`;
  $("#rep-sin-inv").innerHTML = r.sin_inventario.length
    ? `<p class="aviso-sin-inv">${ico("zap")} <span>Se venden en Rápido y <b>no están en el inventario</b> (no se sabe cuánto queda):
        ${r.sin_inventario.map((x) => `${esc(x.nombre)} <span class="meta">(${x.unidades} und.)</span>`).join(" · ")}. Pásalos al inventario para seguir su stock.</span></p>` : "";
}

/* Gráfico de barras en SVG: barras con punta redondeada, grilla tenue, el pico resaltado y tooltip. */
function grafico(serie, sel = "#grafico", { pico = -1, alto = 240, fmtK = null } = {}) {
  const cont = $(sel);
  const W = cont.clientWidth || 800, H = alto, mL = 56, mB = 22, mT = 8;
  const max = Math.max(...serie.map((d) => d.v), 0);
  const tope = max > 0 ? niceMax(max) : 1;
  const ancho = (W - mL) / serie.length;
  const bw = Math.max(3, Math.min(28, ancho * 0.6));
  const y = (v) => mT + (H - mT - mB) * (1 - v / tope);
  let svg = `<svg viewBox="0 0 ${W} ${H}" style="height:${H}px" role="img" aria-label="Ventas por intervalo">`;
  for (let i = 0; i <= 4; i++) {
    const v = (tope / 4) * i, yy = y(v);
    svg += `<line class="grid" x1="${mL}" x2="${W}" y1="${yy}" y2="${yy}"/><text class="eje" x="${mL - 8}" y="${yy + 4}" text-anchor="end">${abreviar(v)}</text>`;
  }
  const cadaN = Math.ceil(serie.length / 16);
  const nombre = (d) => (fmtK ? fmtK(d.k) : d.k);
  serie.forEach((d, i) => {
    const cx = mL + ancho * i + ancho / 2, h = H - mB - y(d.v);
    if (d.v > 0) {
      const r = Math.min(4, bw / 2, h), x0 = cx - bw / 2, yb = H - mB, yt = yb - h;
      svg += `<path class="barra ${i === pico ? "pico" : ""}" data-i="${i}" style="--i:${i}" d="M${x0},${yb}V${yt + r}Q${x0},${yt} ${x0 + r},${yt}H${x0 + bw - r}Q${x0 + bw},${yt} ${x0 + bw},${yt + r}V${yb}Z"/>`;
    }
    svg += `<rect class="hit" data-i="${i}" x="${mL + ancho * i}" y="${mT}" width="${ancho}" height="${H - mT - mB}" fill="transparent"/>`;
    if (i % cadaN === 0) svg += `<text class="eje" x="${cx}" y="${H - 6}" text-anchor="middle">${esc(d.eje || nombre(d))}</text>`;
  });
  svg += `</svg><div class="tooltip" hidden></div>`;
  cont.innerHTML = svg;
  const tip = cont.querySelector(".tooltip");
  cont.querySelectorAll(".hit").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      const i = +el.dataset.i, d = serie[i];
      cont.querySelectorAll(".barra").forEach((b) => b.classList.toggle("hov", +b.dataset.i === i));
      tip.hidden = false;
      tip.textContent = `${nombre(d)}: ${pesos(d.v)}`;
      const sx = cont.clientWidth / W;
      tip.style.left = (mL + ancho * i + ancho / 2) * sx + "px";
      tip.style.top = y(d.v) * (cont.querySelector("svg").clientHeight / H) + "px";
    });
    el.addEventListener("mouseleave", () => { tip.hidden = true; cont.querySelectorAll(".barra").forEach((b) => b.classList.remove("hov")); });
  });
}


/* Franjas (10–1, 1–3, 3–6, 6–9 y, si hay, fuera de horario) como serie para la gráfica de barras. */
function serieFranjas(fr) {
  return (fr || []).map((f) => ({ k: f.k, eje: f.corta, nombre: `${f.etiqueta}${f.ventas ? ` · ${f.ventas} venta${f.ventas === 1 ? "" : "s"}` : ""}`, v: f.total }));
}

/* ---------------------------------------------------------------- UN DÍA POR HORAS
 * Las horas del negocio (8 a. m.–8 p. m.) y las que tuvieron ventas por fuera; hoy, hasta la hora actual. */
function horasDelDia(serie, esHoy = false) {
  const con = serie.map((d, i) => (d.v > 0 ? i : -1)).filter((i) => i >= 0);
  let h0 = Math.min(8, ...con.map((i) => i - 1)), h1 = Math.max(20, ...con.map((i) => i + 1));
  if (esHoy) h1 = Math.max(h1, new Date().getHours());
  h0 = Math.max(0, h0); h1 = Math.min(23, h1);
  return serie.slice(h0, h1 + 1).map((d) => ({ ...d, eje: horaCorta(parseInt(d.k, 10)) }));
}

/* Tira con los últimos 14 días: tocar uno muestra ese día por horas. Flechas para ir más atrás. */
async function pintarTiraDias() {
  const caja = $("#rep-dias");
  caja.hidden = estado.periodo !== "dia";
  if (caja.hidden) return;
  const sel = estado.fechaRef;
  // la tira termina en el día elegido (o en hoy si está cerca)
  const fin = (() => { const h = hoyISO(); const d = new Date(sel + "T12:00:00"); d.setDate(d.getDate() + 6); const f = d.toLocaleDateString("en-CA"); return f > h ? h : f; })();
  const r = await api.dias_recientes(fin, 14);
  const max = Math.max(...r.dias.map((d) => d.total), 1);
  caja.innerHTML = `<button class="link rep-flecha" data-rep-mover="-7" title="Una semana antes">${ico("chevron-left")}</button>
    ${r.dias.map((d) => `<button class="rep-dia ${d.fecha === sel ? "activo" : ""} ${d.total ? "" : "vacio"}" data-rep-dia="${d.fecha}"
        title="${d.dia} ${fechaCortaDia(d.fecha)}: ${pesos(d.total)} · ${d.ventas} venta${d.ventas === 1 ? "" : "s"}">
      <span class="rep-dia-b"><i style="height:${Math.max(d.total ? 6 : 0, (d.total / max) * 100)}%"></i></span>
      <span class="rep-dia-n">${d.fecha === hoyISO() ? "Hoy" : d.dia.slice(0, 3)}</span><b>${+d.fecha.slice(8)}</b>
      <span class="rep-dia-t">${d.total ? abreviar(d.total) : "—"}</span></button>`).join("")}
    <button class="link rep-flecha" data-rep-mover="7" title="Una semana después" ${fin >= hoyISO() ? "disabled" : ""}>${ico("chevron-right")}</button>`;
}

function moverDiaReportes(fecha) {
  if (fecha > hoyISO()) fecha = hoyISO();
  estado.fechaRef = fecha;
  $("#fecha-ref").value = fecha;
  pintarReportes();
}

document.addEventListener("click", (e) => {
  const d = e.target.closest("[data-rep-dia]");
  if (d) return moverDiaReportes(d.dataset.repDia);
  const m = e.target.closest("[data-rep-mover]");
  if (m) { const x = new Date(estado.fechaRef + "T12:00:00"); x.setDate(x.getDate() + +m.dataset.repMover); moverDiaReportes(x.toLocaleDateString("en-CA")); }
});

/* La primera vez que se abre Reportes en el día: si hoy no se ha vendido nada, muestra el último día con ventas. */
async function diaInicialReportes() {
  if (estado.repDiaListo) return;
  estado.repDiaListo = true;
  if (estado.periodo !== "dia" || estado.fechaRef !== hoyISO()) return;
  const r = await api.dias_recientes(hoyISO(), 1);
  if (!r.dias[0].ventas && r.ultimo) { estado.fechaRef = r.ultimo; $("#fecha-ref").value = r.ultimo; }
}

/* ---------------------------------------------------------------- VENDER: cómo va el día (por horas) */
document.addEventListener("click", (e) => {
  if (!e.target.closest("#r-dia-rep")) return;
  estado.periodo = "dia"; estado.fechaRef = hoyISO(); estado.repDiaListo = true;
  $("#fecha-ref").value = hoyISO();
  $$("#periodos button").forEach((x) => x.classList.toggle("activo", x.dataset.p === "dia"));
  irA("reportes");
});

async function pintarDiaVender() {
  const caja = $("#r-dia-graf");
  if (rDia()) { caja.hidden = true; return; }   // registrando un día pasado
  const r = await api.resumen("dia", hoyISO());
  const t = r.totales;
  caja.hidden = !t.ventas;
  if (!t.ventas) return;
  const serie = serieFranjas(r.franjas);
  const pico = serie.reduce((a, d, i) => (d.v > (serie[a]?.v || 0) ? i : a), 0);
  const h = new Date().getHours();
  const actual = r.franjas.find((f) => { const [a, b] = f.k.split("-").map(Number); return h >= a && h < b; });
  $("#r-dia-res").innerHTML = `Vas <b>${pesos(t.total)}</b> en ${t.ventas} venta${t.ventas === 1 ? "" : "s"} (${t.unidades} und.)` +
    ` · la mejor franja: <b>${serie[pico].nombre}</b> (${pesos(serie[pico].v)})` +
    (actual ? ` · esta franja (${actual.etiqueta}): <b>${pesos(actual.total)}</b>` : "");
  // espera a que el panel tenga ancho (recién mostrado)
  requestAnimationFrame(() => grafico(serie, "#r-graf-horas", { pico, alto: 170, fmtK: (k) => serie.find((d) => d.k === k)?.nombre || k }));
}
