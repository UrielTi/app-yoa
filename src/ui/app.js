/* Inventario — interfaz reactiva.
 * Un pequeño "store": cada cambio de datos llama a refrescar(), que vuelve a
 * pedir la info al backend y re-pinta todas las vistas. Los buscadores filtran
 * mientras escribes. */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const dinero = (n) => "$" + Number(n || 0).toLocaleString("es-CO", { maximumFractionDigits: 2 });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fechaCorta = (iso) => new Date(iso).toLocaleString("es-CO", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
const hoyISO = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
let api;

// ------------------------------------------------------------------ estado
const estado = {
  vista: "inicio",
  productos: [],
  qProd: "",
  qHist: "",
  carrito: [], // {id, nombre, cantidad, precio, stock}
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

function debounce(fn, ms = 150) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// ------------------------------------------------------------------ navegación
function irA(vista) {
  estado.vista = vista;
  $$(".nav button[data-vista]").forEach((b) => b.classList.toggle("activo", b.dataset.vista === vista));
  $$(".vista").forEach((v) => v.classList.toggle("activa", v.id === "v-" + vista));
  refrescar();
  const foco = { inventario: "#buscar-prod", ventas: "#buscar-venta" }[vista];
  if (foco) $(foco).focus();
}

async function refrescar() {
  const tareas = { inicio: pintarInicio, inventario: pintarInventario, ventas: pintarVentas, reportes: pintarReportes };
  await tareas[estado.vista]();
}

// ------------------------------------------------------------------ INICIO
async function pintarInicio() {
  const t = await api.tablero();
  $("#hoy").textContent = new Date().toLocaleDateString("es-CO", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const k = (titulo, v, d) => `<div class="tarjeta"><div class="t">${titulo}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
  $("#kpis").innerHTML =
    k("Ventas de hoy", dinero(t.dia.total), `${t.dia.ventas} ventas · ${t.dia.unidades} unidades`) +
    k("Ganancia de hoy", dinero(t.dia.ganancia), t.dia.total ? `margen ${Math.round((t.dia.ganancia / t.dia.total) * 100)}%` : "—") +
    k("Invertido en inventario", dinero(t.invertido), `${t.unidades} unidades · valdría ${dinero(t.a_precio)} vendido`);
  $("#recordatorios").innerHTML = t.recordatorios.length
    ? t.recordatorios.map((r) => `<li><span>${esc(r.texto)}${r.nota ? `<br><span class="meta">${esc(r.nota)}</span>` : ""}</span>
        <span class="acc"><button class="link" data-rec-reg="${r.id}" title="Ya llegó: registrarlo en el inventario">Registrar</button><button class="link peligro" data-rec-x="${r.id}" title="Descartar">✕</button></span></li>`).join("")
    : `<li class="meta">Nada pendiente</li>`;
  estado.recordatorios = t.recordatorios;
  $("#bajo-stock").innerHTML = t.bajo_stock.length
    ? t.bajo_stock.map((p) => `<li><span>${esc(p.nombre)}</span><span class="stock-bajo">${p.stock} / mín ${p.stock_min}</span></li>`).join("")
    : `<li class="meta">Todo en orden ✓</li>`;
  const hoy = hoyISO();
  const ult = (await api.listar_ventas("", 50)).filter((v) => !v.anulada && v.fecha.startsWith(hoy));
  $("#ultimas-ventas").innerHTML = ult.length
    ? ult.slice(0, 8).map((v) => `<li><span>${esc(v.items.map((i) => i.nombre).join(", "))}<br><span class="meta">${fechaCorta(v.fecha)}</span></span><strong>${dinero(v.total)}</strong></li>`).join("")
    : `<li class="meta">Aún no hay ventas hoy</li>`;
  await buscarEnInicio();
}

/* Consulta rápida de disponibilidad: muestra precio, stock y foto; desde aquí se vende,
 * se registra el producto si no existe o se deja un recordatorio para conseguirlo. */
async function buscarEnInicio() {
  const q = $("#buscar-inicio").value.trim();
  const caja = $("#resultados-inicio");
  $("#ini-registrar").classList.remove("resaltar");
  $("#ini-recordar").classList.remove("resaltar");
  if (!q) { caja.innerHTML = ""; estado.resInicio = []; return; }
  const ps = (estado.resInicio = (await api.listar_productos(q)).slice(0, 6));
  if (!ps.length) {
    const recs = await api.listar_recordatorios(q);
    $("#ini-registrar").classList.add("resaltar");
    $("#ini-recordar").classList.add("resaltar");
    caja.innerHTML = `<div class="no-hay"><span><b>«${esc(q)}»</b> no está en el inventario.
      ${recs.length ? `<br>Ya tienes un recordatorio: ${recs.map((r) => esc(r.texto)).join(", ")}` : ""}</span>
      <button class="primario" data-ini="registrar">＋ Registrar producto</button>
      <button data-ini="recordar">🔔 Recordar conseguirlo</button></div>`;
    return;
  }
  const disp = (p) => p.stock <= 0 ? `<span class="disp no">Agotado</span>`
    : p.stock <= p.stock_min ? `<span class="disp poco">Quedan ${p.stock}</span>`
    : `<span class="disp si">${p.stock} disponibles</span>`;
  caja.innerHTML = ps.map((p, i) => `
    <div class="resultado">
      ${p.foto && estado.movil?.ok ? `<img class="thumb" src="${estado.movil.base}/fotos/${p.foto}?t=${estado.movil.token}" alt="">` : '<div class="thumb vacia"></div>'}
      <div class="info"><b>${esc(p.nombre)}</b><br>
        <span class="meta">${esc(p.codigo || "sin referencia")}${p.categoria ? " · " + esc(p.categoria) : ""}</span></div>
      ${disp(p)}
      <span class="precio">${dinero(p.precio)}</span>
      <button class="primario" data-vender="${i}" ${p.stock <= 0 ? "disabled" : ""}>Vender</button>
      <button class="link" data-ini-stock="${i}" title="Registrar entrada de mercancía">+ Stock</button>
    </div>`).join("");
}

function formRecordatorio(texto = "") {
  modal("Recordatorio: producto por conseguir",
    campo("texto", "Producto / referencia *", texto, "text", "required") +
    campo("nota", "Nota", "", "text", 'placeholder="Quién lo pidió, teléfono, proveedor…"'),
    (d) => { const r = api.crear_recordatorio(d.texto, d.nota); r.then((x) => x.ok && aviso("Recordatorio guardado")); return r; },
    "Guardar recordatorio");
}

// ------------------------------------------------------------------ INVENTARIO
async function pintarInventario() {
  estado.productos = await api.listar_productos(estado.qProd);
  const filas = estado.productos.map((p) => `
    <tr>
      <td>${p.foto && estado.movil ? `<img class="thumb" src="${estado.movil.base}/fotos/${p.foto}?t=${estado.movil.token}" alt="">` : '<div class="thumb vacia"></div>'}</td>
      <td>${esc(p.codigo || "—")}</td>
      <td>${esc(p.nombre)}</td>
      <td>${p.categoria ? `<span class="chip">${esc(p.categoria)}</span>` : ""}</td>
      <td class="n">${dinero(p.costo)}</td>
      <td class="n">${dinero(p.precio)}</td>
      <td class="n ${p.stock <= p.stock_min ? "stock-bajo" : ""}">${p.stock}</td>
      <td class="acc">
        <button class="link" data-acc="entrada" data-id="${p.id}" title="Registrar entrada de mercancía">+ Stock</button>
        <button class="link" data-acc="editar" data-id="${p.id}">Editar</button>
        <button class="link peligro" data-acc="borrar" data-id="${p.id}">Eliminar</button>
      </td>
    </tr>`).join("");
  $("#tabla-prod").innerHTML = filas;
  $("#prod-vacio").hidden = estado.productos.length > 0;
  $("#prod-vacio").textContent = estado.qProd ? `Sin resultados para «${estado.qProd}».` : "No hay productos. Crea el primero con «+ Producto».";
}

function modal(titulo, camposHTML, onOk, textoOk = "Guardar") {
  const dlg = $("#modal");
  $("#modal-titulo").textContent = titulo;
  $("#modal-campos").innerHTML = camposHTML;
  $("#modal-error").textContent = "";
  $("#modal-ok").textContent = textoOk;
  const form = $("#form-modal");
  form.onsubmit = async (e) => {
    if (e.submitter?.value !== "ok") return;
    e.preventDefault();
    const datos = Object.fromEntries(new FormData(form));
    const r = await onOk(datos);
    if (r && !r.ok) { $("#modal-error").textContent = r.error; return; }
    dlg.close();
    refrescar();
  };
  dlg.showModal();
  dlg.querySelector("input")?.focus();
}

const campo = (name, label, v = "", tipo = "text", extra = "") =>
  `<div class="campo"><label>${label}</label><input name="${name}" type="${tipo}" value="${esc(v)}" ${extra}></div>`;

function formProducto(p = {}, alGuardar) {
  const nuevo = !p.id;
  modal(nuevo ? "Nuevo producto" : "Editar producto",
    campo("nombre", "Nombre *", p.nombre, "text", "required") +
    `<div class="campos2">${campo("codigo", "Código / SKU", p.codigo)}${campo("categoria", "Categoría", p.categoria, "text", 'list="cats"')}</div>` +
    `<datalist id="cats">${[...new Set(estado.productos.map((x) => x.categoria).filter(Boolean))].map((c) => `<option value="${esc(c)}">`).join("")}</datalist>` +
    `<div class="campos2">${campo("costo", "Costo unitario", p.costo ?? "", "number", 'step="any" min="0"')}${campo("precio", "Precio de venta", p.precio ?? "", "number", 'step="any" min="0"')}</div>` +
    `<div class="campos2">${nuevo ? campo("stock", "Stock inicial", 0, "number", 'step="1" min="0"') : ""}${campo("stock_min", "Alerta de stock mínimo", p.stock_min ?? 0, "number", 'step="1" min="0"')}</div>`,
    (d) => {
      const r = api.guardar_producto({ ...d, id: p.id });
      r.then((x) => { if (x.ok) { aviso(nuevo ? "Producto creado" : "Producto actualizado"); alGuardar?.(x); } });
      return r;
    });
}

function formEntrada(p) {
  modal(`Entrada de stock — ${p.nombre}`,
    `<p class="meta">Stock actual: <strong>${p.stock}</strong>. Usa un número negativo para ajustes (merma, pérdida).</p>` +
    `<div class="campos2">${campo("cantidad", "Cantidad", "", "number", 'step="1" required')}${campo("costo", "Costo unitario", p.costo, "number", 'step="any" min="0"')}</div>` +
    campo("nota", "Nota", "", "text", 'placeholder="Proveedor, factura…"'),
    (d) => { const r = api.entrada_stock(p.id, d.cantidad, d.costo, d.nota); r.then((x) => x.ok && aviso("Stock actualizado")); return r; },
    "Registrar");
}

// ------------------------------------------------------------------ VENTAS
let sugeridos = [];
let selSug = 0;

async function buscarParaVenta() {
  const q = $("#buscar-venta").value.trim();
  sugeridos = q ? (await api.listar_productos(q)).slice(0, 8) : [];
  selSug = 0;
  pintarSugerencias();
}

function pintarSugerencias() {
  $("#sugerencias").innerHTML = sugeridos.map((p, i) => `
    <li data-i="${i}" class="${i === selSug ? "sel" : ""} ${p.stock <= 0 ? "agotado" : ""}">
      <span>${esc(p.nombre)} <span class="meta">${esc(p.codigo || "")}</span></span>
      <span class="meta">${p.stock > 0 ? `${p.stock} disp. · ${dinero(p.precio)}` : "Agotado"}</span>
    </li>`).join("");
}

function agregarAlCarrito(p) {
  if (!p || p.stock <= 0) return aviso("Producto agotado", true);
  const ya = estado.carrito.find((x) => x.id === p.id);
  if (ya) {
    if (ya.cantidad >= p.stock) return aviso(`Solo hay ${p.stock} de «${p.nombre}»`, true);
    ya.cantidad++;
  } else estado.carrito.push({ id: p.id, nombre: p.nombre, cantidad: 1, precio: p.precio, stock: p.stock });
  $("#buscar-venta").value = "";
  sugeridos = [];
  pintarSugerencias();
  pintarCarrito();
  $("#buscar-venta").focus();
}

function pintarCarrito() {
  $("#carrito").innerHTML = estado.carrito.map((it, i) => `
    <tr>
      <td>${esc(it.nombre)}</td>
      <td class="n"><input type="number" min="1" max="${it.stock}" step="1" value="${it.cantidad}" data-i="${i}" data-k="cantidad"></td>
      <td class="n"><input class="precio" type="number" min="0" step="any" value="${it.precio}" data-i="${i}" data-k="precio"></td>
      <td class="n">${dinero(it.cantidad * it.precio)}</td>
      <td class="acc"><button class="link peligro" data-quitar="${i}">✕</button></td>
    </tr>`).join("");
  $("#carrito-vacio").hidden = estado.carrito.length > 0;
  pintarTotal();
}

function pintarTotal() {
  $("#total-venta").textContent = dinero(estado.carrito.reduce((s, it) => s + it.cantidad * it.precio, 0));
}

async function pintarVentas() {
  pintarCarrito();
  const ventas = await api.listar_ventas(estado.qHist, 200);
  $("#historial").innerHTML = ventas.length ? ventas.map((v) => `
    <li class="${v.anulada ? "anulada" : ""}">
      <div class="fila"><span><span class="meta">#${v.id} · ${fechaCorta(v.fecha)}</span></span>
        <span><strong>${dinero(v.total)}</strong>${v.anulada ? ' <span class="chip">anulada</span>' : ` <button class="link peligro" data-anular="${v.id}" title="Anular y devolver stock">Anular</button>`}</span></div>
      <div>${v.items.map((i) => `${i.cantidad}× ${esc(i.nombre)}`).join(" · ")}</div>
      ${v.nota ? `<div class="meta">${esc(v.nota)}</div>` : ""}
    </li>`).join("") : `<li class="meta">${estado.qHist ? "Sin resultados" : "Aún no hay ventas"}</li>`;
}

function venderDesdeInicio(p) {
  $("#buscar-inicio").value = "";
  irA("ventas");
  agregarAlCarrito(p);
}

async function cobrar() {
  if (!estado.carrito.length) return aviso("Agrega productos a la venta", true);
  const r = await api.registrar_venta(estado.carrito.map(({ id, cantidad, precio }) => ({ id, cantidad, precio })), $("#nota-venta").value);
  if (!r.ok) return aviso(r.error, true);
  estado.carrito = [];
  $("#nota-venta").value = "";
  aviso(`Venta #${r.id} registrada · ${dinero(r.total)}`);
  refrescar();
}

// ------------------------------------------------------------------ REPORTES
async function pintarReportes() {
  const r = await api.resumen(estado.periodo, estado.fechaRef);
  const t = r.totales;
  $("#etiqueta-periodo").textContent = r.etiqueta;
  const k = (titulo, v, d = "") => `<div class="tarjeta"><div class="t">${titulo}</div><div class="v">${v}</div>${d ? `<div class="d">${d}</div>` : ""}</div>`;
  const margen = t.total ? Math.round((t.ganancia / t.total) * 100) : 0;
  $("#rep-kpis").innerHTML =
    k("Total vendido", dinero(t.total)) +
    k("Ganancia bruta", dinero(t.ganancia), `margen ${margen}%`) +
    k("Ventas", t.ventas) + k("Unidades", t.unidades) + k("Ticket promedio", dinero(t.ticket));
  $("#top").innerHTML = r.top.length
    ? r.top.map((p) => `<tr><td>${esc(p.nombre)}</td><td class="n">${p.unidades}</td><td class="n">${dinero(p.total)}</td></tr>`).join("")
    : `<tr><td colspan="3" class="vacio">Sin ventas en este periodo</td></tr>`;
  grafico(r.serie);
}

/* Gráfico de barras en SVG: una sola serie, barras finas con punta redondeada,
 * grilla tenue y tooltip al pasar el mouse. */
function grafico(serie) {
  const cont = $("#grafico");
  const W = cont.clientWidth || 800, H = 240, mL = 56, mB = 22, mT = 8;
  const max = Math.max(...serie.map((d) => d.v), 0);
  const tope = max > 0 ? niceMax(max) : 1;
  const ancho = (W - mL) / serie.length;
  const bw = Math.max(3, Math.min(28, ancho * 0.6));
  const y = (v) => mT + (H - mT - mB) * (1 - v / tope);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Ventas por intervalo">`;
  for (let i = 0; i <= 4; i++) {
    const v = (tope / 4) * i, yy = y(v);
    svg += `<line class="grid" x1="${mL}" x2="${W}" y1="${yy}" y2="${yy}"/><text class="eje" x="${mL - 8}" y="${yy + 4}" text-anchor="end">${abreviar(v)}</text>`;
  }
  const cadaN = Math.ceil(serie.length / 16);
  serie.forEach((d, i) => {
    const cx = mL + ancho * i + ancho / 2, h = H - mB - y(d.v);
    if (d.v > 0) {
      const r = Math.min(4, bw / 2, h), x0 = cx - bw / 2, yb = H - mB, yt = yb - h;
      svg += `<path class="barra" data-i="${i}" d="M${x0},${yb}V${yt + r}Q${x0},${yt} ${x0 + r},${yt}H${x0 + bw - r}Q${x0 + bw},${yt} ${x0 + bw},${yt + r}V${yb}Z"/>`;
    }
    svg += `<rect class="hit" data-i="${i}" x="${mL + ancho * i}" y="${mT}" width="${ancho}" height="${H - mT - mB}" fill="transparent"/>`;
    if (i % cadaN === 0) svg += `<text class="eje" x="${cx}" y="${H - 6}" text-anchor="middle">${d.k}</text>`;
  });
  svg += `</svg><div class="tooltip" hidden></div>`;
  cont.innerHTML = svg;
  const tip = cont.querySelector(".tooltip");
  cont.querySelectorAll(".hit").forEach((el) => {
    el.addEventListener("mouseenter", () => {
      const i = +el.dataset.i, d = serie[i];
      cont.querySelectorAll(".barra").forEach((b) => b.classList.toggle("hov", +b.dataset.i === i));
      tip.hidden = false;
      tip.textContent = `${d.k}: ${dinero(d.v)}`;
      const sx = cont.clientWidth / W;
      tip.style.left = (mL + ancho * i + ancho / 2) * sx + "px";
      tip.style.top = y(d.v) * (cont.querySelector("svg").clientHeight / H) + "px";
    });
    el.addEventListener("mouseleave", () => { tip.hidden = true; cont.querySelectorAll(".barra").forEach((b) => b.classList.remove("hov")); });
  });
}
const niceMax = (m) => { const p = 10 ** Math.floor(Math.log10(m)); return Math.ceil(m / p) * p; };
const abreviar = (v) => v >= 1e6 ? (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M" : v >= 1e3 ? (v / 1e3).toFixed(1).replace(/\.0$/, "") + "k" : Math.round(v);

// ------------------------------------------------------------------ eventos
function enlazar() {
  $$(".nav button[data-vista]").forEach((b) => b.addEventListener("click", () => irA(b.dataset.vista)));

  // tema claro/oscuro (se recuerda)
  const tema = localStorage.getItem("tema") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  document.documentElement.dataset.theme = tema;
  $("#tema").onclick = () => {
    const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    localStorage.setItem("tema", t);
  };

  // inicio: consulta de disponibilidad
  const bi = $("#buscar-inicio");
  bi.addEventListener("input", debounce(buscarEnInicio, 150));
  bi.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { bi.value = ""; buscarEnInicio(); }
    if (e.key === "Enter" && estado.resInicio?.length === 1 && estado.resInicio[0].stock > 0) venderDesdeInicio(estado.resInicio[0]);
  });
  const registrarDesdeInicio = () => formProducto({ nombre: bi.value.trim() });
  const recordarDesdeInicio = () => formRecordatorio(bi.value.trim());
  $("#ini-registrar").onclick = registrarDesdeInicio;
  $("#ini-recordar").onclick = recordarDesdeInicio;
  $("#resultados-inicio").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.ini === "registrar") registrarDesdeInicio();
    if (b.dataset.ini === "recordar") recordarDesdeInicio();
    if (b.dataset.vender) venderDesdeInicio(estado.resInicio[+b.dataset.vender]);
    if (b.dataset.iniStock) formEntrada(estado.resInicio[+b.dataset.iniStock]);
  });
  $("#recordatorios").addEventListener("click", async (e) => {
    const reg = e.target.closest("[data-rec-reg]"), x = e.target.closest("[data-rec-x]");
    if (reg) {
      const r = estado.recordatorios.find((r) => r.id === +reg.dataset.recReg);
      // al guardar el producto, el recordatorio se da por resuelto
      formProducto({ nombre: r.texto }, () => api.resolver_recordatorio(r.id).then(refrescar));
    }
    if (x && confirm("¿Descartar este recordatorio?")) { await api.resolver_recordatorio(+x.dataset.recX); refrescar(); }
  });

  // inventario
  $("#buscar-prod").addEventListener("input", debounce((e) => { estado.qProd = e.target.value; pintarInventario(); }));
  $("#nuevo-prod").onclick = () => formProducto();
  $("#tabla-prod").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-acc]");
    if (!b) return;
    const p = estado.productos.find((x) => x.id === +b.dataset.id);
    if (b.dataset.acc === "editar") formProducto(p);
    if (b.dataset.acc === "entrada") formEntrada(p);
    if (b.dataset.acc === "borrar" && confirm(`¿Eliminar «${p.nombre}»? El historial de ventas se conserva.`)) {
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
  $("#buscar-hist").addEventListener("input", debounce((e) => { estado.qHist = e.target.value; pintarVentas(); }));
  $("#historial").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-anular]");
    if (b && confirm(`¿Anular la venta #${b.dataset.anular}? El stock se devolverá al inventario.`)) {
      const r = await api.anular_venta(+b.dataset.anular);
      r.ok ? aviso("Venta anulada") : aviso(r.error, true);
      refrescar();
    }
  });

  // reportes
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
    if (e.altKey && "1234".includes(e.key)) irA(["inicio", "inventario", "ventas", "reportes"][+e.key - 1]);
  });
}

// ------------------------------------------------------------------ celular, reactividad y actualizaciones
function enlazarExtras() {
  $("#abrir-movil").onclick = async () => {
    const m = estado.movil || (estado.movil = await api.info_movil());
    if (!m.ok) return aviso(m.error, true);
    $("#qr-wrap").innerHTML = m.qr;
    $("#url-movil").textContent = m.url;
    $("#modal-movil").showModal();
  };
  $("#cerrar-movil").onclick = () => $("#modal-movil").close();

  // Reactividad: si el celular sube una foto o crea un producto, la PC se actualiza sola.
  let ultimo = null;
  setInterval(async () => {
    const n = await api.ping();
    if (ultimo !== null && n !== ultimo && !document.querySelector("dialog[open]")) {
      refrescar();
      aviso("📱 Cambios recibidos del celular");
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

window.addEventListener("pywebviewready", async () => {
  api = window.pywebview.api;
  enlazar();
  enlazarExtras();
  api.version().then((v) => ($("#version").textContent = "v" + v));
  estado.movil = await api.info_movil();
  irA("inicio");
  api.buscar_actualizacion().then((u) => {
    if (!u.hay) return;
    $("#update-txt").textContent = `Hay una versión nueva disponible: ${u.version}`;
    $("#update").hidden = false;
  });
});
