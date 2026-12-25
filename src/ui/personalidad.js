/* PERSONALIDAD — SCMoviltec: temas, menú plegable con iconos de color, animaciones (páginas,
 * cifras, botones) y la ventana «Acerca de» con los pasos y el flujo de los datos. */
"use strict";

// iconos extra (Lucide, ISC) que usa esta parte
Object.assign(ICONOS, {
  "info": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  "circle-help": '<circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  "palette": '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
  "panel-left-close": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/><path d="m16 15-3-3 3-3"/>',
  "panel-left-open": '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M9 3v18"/><path d="m14 9 3 3-3 3"/>',
  "sparkles": '<path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/><path d="M20 3v4"/><path d="M22 5h-4"/><path d="M4 17v2"/><path d="M5 18H3"/>',
  "git-branch": '<line x1="6" x2="6" y1="3" y2="15"/><circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M18 9a9 9 0 0 1-9 9"/>',
  "calendar": '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
  "user": '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
  "send": '<path d="M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 3.18a2 2 0 0 1 1.112 1.11z"/><path d="m21.854 2.147-10.94 10.939"/>',
  "lightbulb": '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
});

const NOMBRE_APP = "SCMoviltec";
const AUTOR_APP = "Alessandro Brito";
const INICIO_APP = "6 de diciembre de 2026";
const REPO_APP = "github.com/UrielTi/app-yoa";

/* ---------------------------------------------------------------- TEMAS */
// base: claro u oscuro (los detalles de cada pantalla siguen esa base); paleta: los colores propios
const TEMAS = [
  { id: "claro", base: "light", nombre: "Claro", desc: "El de siempre, limpio", c: ["#f6f6f4", "#ffffff", "#257de0"] },
  { id: "oscuro", base: "dark", nombre: "Oscuro", desc: "Descansa la vista de noche", c: ["#121212", "#191919", "#338ced"] },
  { id: "medianoche", base: "dark", nombre: "Medianoche", desc: "Azul profundo", c: ["#0b1220", "#111a2e", "#4f8cff"] },
  { id: "grafito", base: "dark", nombre: "Grafito", desc: "Gris con violeta", c: ["#141416", "#1c1c20", "#a78bfa"] },
  { id: "arena", base: "light", nombre: "Arena", desc: "Cálido, tonos tierra", c: ["#f7f1e8", "#fffaf3", "#d0632f"] },
  { id: "menta", base: "light", nombre: "Menta", desc: "Fresco y verde", c: ["#f1f7f4", "#ffffff", "#0f9d6b"] },
];

function aplicarTema(id, suave = true) {
  const viejo = { dark: "oscuro", light: "claro" }[id];   // preferencia guardada antes de existir los temas
  const t = TEMAS.find((x) => x.id === (viejo || id)) || TEMAS.find((x) => x.id === (matchMedia("(prefers-color-scheme: dark)").matches ? "oscuro" : "claro"));
  const raiz = document.documentElement;
  if (suave) raiz.classList.add("cambiando-tema");   // transición suave de colores, solo al elegir otro tema
  raiz.dataset.theme = t.base;
  raiz.dataset.paleta = t.id;
  clearTimeout(aplicarTema.t);
  aplicarTema.t = setTimeout(() => raiz.classList.remove("cambiando-tema"), 450);
  return t;
}

function elegirTemaVentana() {
  const actual = document.documentElement.dataset.paleta;
  ventana({
    titulo: "Elige un tema", icono: "palette",
    cuerpo: `<p class="meta">Se ve al instante y queda guardado. Los colores de las señales (naranja, rojo, verde) no cambian.</p>
      <div class="temas">${TEMAS.map((t) => `<button type="button" class="tema-op ${t.id === actual ? "activo" : ""}" data-tema="${t.id}">
        <span class="tema-muestra" style="background:${t.c[0]}"><i style="background:${t.c[1]}"></i><i style="background:${t.c[2]}"></i><b style="background:${t.c[2]}"></b></span>
        <span><b>${t.nombre}</b><small>${t.desc}</small></span></button>`).join("")}</div>`,
    botones: [{ texto: "Listo", clase: "primario", ico: "check" }],
    alAbrir: () => {
      $(".temas").onclick = (e) => {
        const b = e.target.closest("[data-tema]");
        if (!b) return;
        aplicarTema(b.dataset.tema);
        ponerPref("tema", b.dataset.tema);
        $$(".tema-op").forEach((x) => x.classList.toggle("activo", x === b));
      };
    },
  });
}

/* ---------------------------------------------------------------- MENÚ */
const SECCIONES = {
  rapido: { c: "#f59e0b", d: "Cobrar y anotar ventas" },
  inicio: { c: "#3b82f6", d: "Resumen del día y avisos" },
  inventario: { c: "#14b8a6", d: "Productos, stock y ubicación" },
  ventas: { c: "#06b6d4", d: "Historial de ventas" },
  proveedores: { c: "#6366f1", d: "Facturas de compra" },
  deudas: { c: "#ef4444", d: "Arriendo, servicios, préstamos" },
  reportes: { c: "#8b5cf6", d: "Gráficas, metas y ganancia" },
  registros: { c: "#0ea5e9", d: "Todo lo que pasó, día a día" },
  anotaciones: { c: "#22c55e", d: "Qué le sirve a cada modelo" },
};

function prepararMenu() {
  $$(".nav button[data-vista]").forEach((b) => {
    const s = SECCIONES[b.dataset.vista] || { c: "var(--acento)", d: "" };
    const svg = b.querySelector(":scope > svg.ico");
    const texto = b.textContent.trim();
    b.style.setProperty("--c", s.c);
    b.innerHTML = `<span class="nav-ico">${svg ? svg.outerHTML : ""}</span><span class="nav-txt"><span>${esc(texto)}</span><small>${esc(s.d)}</small></span>`;
    b.dataset.titulo = `${texto} · ${s.d}`;
  });
  $$(".nav-pie button").forEach((b) => {
    const svg = b.querySelector(":scope > svg.ico");
    if (!svg) return;
    const texto = b.textContent.trim();
    b.innerHTML = `<span class="nav-ico">${svg.outerHTML}</span><span class="nav-txt"><span>${esc(texto)}</span></span>`;
    b.dataset.titulo = b.title || texto;
  });
  plegarMenu(!!pref("menu_plegado"), false);
}

function plegarMenu(plegar, guardar = true) {
  const nav = $(".nav");
  nav.classList.toggle("plegado", plegar);
  const b = $("#nav-plegar");
  b.innerHTML = ico(plegar ? "panel-left-open" : "panel-left-close");
  b.title = plegar ? "Mostrar el menú completo (Ctrl+B)" : "Guardar el menú (Ctrl+B)";
  // plegado: el nombre y la descripción quedan en el globito al pasar el mouse
  $$(".nav button[data-titulo]").forEach((x) => (x.title = plegar ? x.dataset.titulo : (x.closest(".nav-pie") ? x.dataset.titulo : "")));
  if (guardar) ponerPref("menu_plegado", plegar || null);
}

/* ---------------------------------------------------------------- ANIMACIONES */
const quietud = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Las cifras de las tarjetas suben contando hasta su valor (solo si cambió desde la última vez). */
const CIFRAS = new Map();
function animarCifras(caja) {
  caja.querySelectorAll(".tarjeta .v").forEach((el, i) => {
    const m = el.textContent.trim().match(/^([−-]?\$?)([\d.]+)$/);
    const clave = `${caja.id}:${i}`;
    if (!m) { CIFRAS.delete(clave); return; }
    const fin = Number(m[2].replace(/\./g, "")), signo = m[1];
    const desde = CIFRAS.get(clave) ?? 0;
    CIFRAS.set(clave, fin);
    if (desde === fin || quietud() || !Number.isFinite(fin)) return;
    const t0 = performance.now(), dur = 650, fmt = (n) => signo + Math.round(n).toLocaleString("es-CO");
    const paso = (t) => {
      if (!el.isConnected) return;
      const k = Math.min(1, (t - t0) / dur), e = 1 - (1 - k) ** 3;
      el.textContent = fmt(desde + (fin - desde) * e);
      if (k < 1) requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
  });
}

/* Onda al tocar un botón principal: la sensación de que «sí respondió». */
function ondaBoton(e) {
  const b = e.target.closest("button.primario, .nav button, .metodos button, .chip-btn");
  if (!b || b.disabled || quietud()) return;
  const r = b.getBoundingClientRect(), d = Math.max(r.width, r.height);
  const o = document.createElement("span");
  o.className = "onda";
  o.style.cssText = `width:${d}px;height:${d}px;left:${e.clientX - r.left - d / 2}px;top:${e.clientY - r.top - d / 2}px`;
  b.appendChild(o);
  setTimeout(() => o.remove(), 600);
}

/* ---------------------------------------------------------------- ACERCA DE */
function diagramaFlujoSVG() {
  const caja = (x, y, w, h, tit, sub, color, extra = "") =>
    `<g class="fl-caja ${extra}" style="--c:${color}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="12"/>
      <text x="${x + w / 2}" y="${y + (sub ? h / 2 - 3 : h / 2 + 5)}" text-anchor="middle" class="fl-t">${tit}</text>
      ${sub ? `<text x="${x + w / 2}" y="${y + h / 2 + 15}" text-anchor="middle" class="fl-s">${sub}</text>` : ""}</g>`;
  const flecha = (d, etiqueta = "", lx = 0, ly = 0, cls = "") => `<path class="fl-f ${cls}" d="${d}" marker-end="url(#fl-punta)"/>${etiqueta ? `<text class="fl-e" x="${lx}" y="${ly}" text-anchor="middle">${etiqueta}</text>` : ""}`;
  return `<svg class="flujo" viewBox="0 0 760 470" role="img" aria-label="Cómo se mueven los datos en SCMoviltec">
    <defs><marker id="fl-punta" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="fl-punta"/></marker></defs>
    ${caja(20, 20, 180, 58, "Llega mercancía", "Proveedores · factura", "#6366f1")}
    ${caja(280, 20, 200, 58, "Inventario", "stock, precio, ubicación", "#14b8a6")}
    ${caja(540, 20, 200, 58, "Cliente pregunta", "Inicio · ¿hay disponible?", "#3b82f6")}
    ${flecha("M200,49 H274", "entra stock", 237, 40)}
    ${flecha("M540,49 H486", "consulta", 513, 40)}
    ${caja(280, 130, 200, 58, "Vender", "carrito → cobrar", "#f59e0b")}
    ${flecha("M380,78 V124")}
    <g class="fl-rombo" style="--c:#f59e0b"><path d="M380,222 L470,262 L380,302 L290,262 Z"/><text x="380" y="258" text-anchor="middle" class="fl-t">¿Ya está en</text><text x="380" y="275" text-anchor="middle" class="fl-t">el inventario?</text></g>
    ${flecha("M380,188 V216")}
    ${caja(560, 233, 180, 58, "Descuenta stock", "en el mismo momento", "#14b8a6")}
    ${flecha("M470,262 H554", "Sí", 512, 254)}
    ${caja(20, 233, 200, 58, "Producto nuevo", "queda en naranja", "#f59e0b", "naranja")}
    ${flecha("M290,262 H226", "No", 258, 254)}
    ${caja(20, 340, 200, 64, "Pasar al inventario", "costo, cantidad, foto · copia", "#f59e0b")}
    ${flecha("M120,291 V334")}
    ${caja(280, 390, 200, 64, "Ventas por día · Reportes", "todo cuadra, con ganancia", "#8b5cf6")}
    ${flecha("M220,380 Q250,420 274,420")}
    ${flecha("M610,291 C610,360 560,398 486,404")}
    ${caja(560, 402, 180, 44, "Deudas · meta por día", "", "#ef4444")}
    ${flecha("M480,432 H554", "", 0, 0, "fina")}
  </svg>`;
}

function acercaDe(pestana = "acerca") {
  const version = $("#version").textContent.replace(/^v/, "");
  const paso = (n, tit, txt, vista) => `<li><span class="ac-num">${n}</span><span><b>${tit}</b><br><span class="meta">${txt}</span>${vista ? ` <button type="button" class="link" data-ac-ir="${vista}">Ir ${ico("arrow-right")}</button>` : ""}</span></li>`;
  const secciones = {
    acerca: `<div class="ac-cabeza">
        <span class="logo grande">${$(".marca .logo").innerHTML}</span>
        <div><h3>${NOMBRE_APP} <span class="meta">· Ventas e inventario</span></h3>
          <p class="meta">Versión ${esc(version)} · para el local de accesorios de celular</p></div></div>
      <ul class="ac-datos">
        <li>${ico("user")}<span><b>Creado por</b><br>${AUTOR_APP}</span></li>
        <li>${ico("sparkles")}<span><b>Hecho con</b><br>Claude Code · Claude Opus 5.5 (Anthropic)</span></li>
        <li>${ico("calendar")}<span><b>Empezó</b><br>${INICIO_APP}</span></li>
        <li>${ico("git-branch")}<span><b>Repositorio</b><br><button type="button" class="link ac-repo" data-ac-repo>${REPO_APP}</button></span></li>
      </ul>
      <h4>¿Qué soluciona?</h4>
      <ul class="ac-lista">
        <li><b>Saber al instante si hay un producto</b> cuando el cliente pregunta, y dónde está guardado.</li>
        <li><b>Vender rápido sin perder nada</b>: lo que ya está en el inventario descuenta su stock solo; lo nuevo se anota con nombre y precio y se pasa después.</li>
        <li><b>Cuadrar la caja</b>: efectivo, transferencias con su comprobante, gastos del día y lo que queda.</li>
        <li><b>Ver la ganancia real</b> y si vas bien con la meta del mes, en gráficas.</li>
        <li><b>No olvidar pagos</b>: facturas de proveedores, arriendo, servicios y préstamos, con cuánto apartar por día.</li>
        <li><b>Cuidar los datos</b>: copia de seguridad antes de cada paso grande y todo queda anotado en Registros.</li>
      </ul>`,
    pasos: `<p>El sistema funciona como una cadena: cada paso alimenta al siguiente. <b>Si se respeta el orden, todo cuadra solo</b> (stock, caja, reportes). Si se salta, aparecen avisos en naranja para que nada se pierda.</p>
      <ol class="ac-pasos">
        ${paso(1, "Al llegar mercancía", "Regístrala en Inventario (o la factura en Proveedores). Así hay stock y se sabe cuánto costó.", "inventario")}
        ${paso(2, "Cuando el cliente pregunta", "Búscalo en Inicio: dice si hay, cuántos y dónde está.", "inicio")}
        ${paso(3, "Al vender", "Usa Vender: busca, toca, elige cómo paga y registra. Si no existe, anótalo a la derecha con nombre y precio.", "rapido")}
        ${paso(4, "Si pagan por transferencia", "Toma la foto del comprobante con el celular (botón Celular).", "")}
        ${paso(5, "Al final del día (o cuando puedas)", "Pasa lo nuevo al inventario: Vender → Ventas por día → «Pasar este día». Pide costo, cantidad, ubicación y foto.", "rapido")}
        ${paso(6, "Para revisar", "Reportes: cuánto se vendió y ganó. Registros: todo lo que pasó. Deudas: qué hay que pagar.", "reportes")}
      </ol>
      <div class="ac-tip">${ico("lightbulb")}<span><b>En pocas horas te adaptas:</b> el primer día solo usa <b>Vender</b> e <b>Inicio</b>. El segundo, pasa lo nuevo al inventario. Después, mira Reportes. Si te pierdes, toca el botón <b>?</b> de abajo a la derecha.</span></div>`,
    flujo: `<p class="meta">Cómo viaja cada venta, desde que llega la mercancía hasta los reportes. Lo naranja es lo que todavía falta pasar al inventario.</p>
      ${diagramaFlujoSVG()}`,
    senales: `<ul class="ac-senales">
        <li><span class="sen" style="--c:var(--aviso)"></span><span><b>Naranja</b> · producto nuevo o venta que aún no se pasa al inventario, o algo que conviene revisar.</span></li>
        <li><span class="sen" style="--c:var(--peligro)"></span><span><b>Rojo</b> · vencido, anulado o un error. Míralo pronto.</span></li>
        <li><span class="sen" style="--c:var(--ok)"></span><span><b>Verde</b> · todo bien: pagado, en el inventario, ganancia.</span></li>
        <li><span class="sen" style="--c:var(--acento)"></span><span><b>Azul</b> · botones principales y lo que ya está registrado.</span></li>
        <li><span class="sen" style="--c:var(--apartado)"></span><span><b>Morado</b> · apartados: lo que el cliente está pagando por partes.</span></li>
      </ul>
      <h4>Palabras que verás</h4>
      <ul class="ac-lista">
        <li><b>Por pasar</b>: se vendió o se anotó en Vender pero aún no está en el inventario.</li>
        <li><b>Stock descontado</b>: esa venta ya restó unidades del inventario.</li>
        <li><b>Falta comprobante</b>: venta por transferencia sin la foto del pago.</li>
        <li><b>Franja</b>: el rango de horas en que se vendió (10–1, 1–3…). Sirve para ver las horas fuertes.</li>
        <li><b>Abono</b>: un pago parcial (de una deuda, una factura o un apartado).</li>
        <li><b>Copia de seguridad</b>: antes de pasar un día al inventario se guarda una copia de todo en la carpeta datos/respaldos.</li>
      </ul>`,
  };
  const tabs = [["acerca", "Acerca de"], ["pasos", "Cómo usarlo"], ["flujo", "Flujo de datos"], ["senales", "Colores y palabras"]];
  ventana({
    titulo: `Acerca de ${NOMBRE_APP}`, icono: "info", ancha: true,
    cuerpo: `<div class="segmentado ac-tabs">${tabs.map(([k, t]) => `<button type="button" data-ac="${k}">${t}</button>`).join("")}</div><div class="ac-cuerpo" id="ac-cuerpo"></div>`,
    botones: [{ texto: "Cerrar", clase: "primario" }],
    alAbrir: (dlg) => {
      const ver = (k) => {
        $$(".ac-tabs button").forEach((b) => b.classList.toggle("activo", b.dataset.ac === k));
        const c = $("#ac-cuerpo");
        c.innerHTML = secciones[k];
        c.classList.remove("entra"); void c.offsetWidth; c.classList.add("entra");
        ponerIconos(c);
      };
      ver(pestana);
      $("#ml-cuerpo").onclick = (e) => {
        const t = e.target.closest("[data-ac]");
        if (t) return ver(t.dataset.ac);
        const ir = e.target.closest("[data-ac-ir]");
        if (ir) { dlg.close(); return irA(ir.dataset.acIr); }
        if (e.target.closest("[data-ac-repo]")) api.abrir_repositorio();
      };
    },
  });
}

/* ---------------------------------------------------------------- arranque */
function enlazarPersonalidad() {
  aplicarTema(pref("tema"), false);
  $("#tema").onclick = elegirTemaVentana;
  $("#acerca").onclick = () => acercaDe();
  $("#nav-plegar").onclick = () => plegarMenu(!$(".nav").classList.contains("plegado"));
  addEventListener("keydown", (e) => {
    if (e.ctrlKey && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") { e.preventDefault(); plegarMenu(!$(".nav").classList.contains("plegado")); }
  });
  prepararMenu();
  document.addEventListener("pointerdown", ondaBoton);
  // las tarjetas de cifras (Inicio, Reportes, Proveedores, Deudas…) cuentan al cambiar
  const obs = new MutationObserver((ms) => new Set(ms.map((m) => m.target.closest(".tarjetas"))).forEach((c) => c && animarCifras(c)));
  $$(".tarjetas").forEach((c) => obs.observe(c, { childList: true }));
}
