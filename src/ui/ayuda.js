/* AYUDA — botón flotante «?»: la usuaria escribe su duda con sus palabras y le respondemos con
 * pasos cortos y un botón que la lleva al lugar. Sin internet ni IA: preguntas frecuentes por palabras clave. */
"use strict";

const irPestanaVender = (t) => { irA("rapido"); rTab(t); };
// cada respuesta: título, palabras clave, explicación, pasos y a dónde llevar
const AYUDA = [
  { id: "vender", t: "Hacer una venta", k: "vender venta vendi cobrar cobro cliente carrito registrar venta pagar efectivo nequi",
    r: "Las ventas se hacen en <b>Vender</b>.", pasos: ["Escribe el producto en el buscador y tócalo: entra al carrito.", "Elige cómo paga (Efectivo, Nequi…).", "Toca «Registrar venta»."], ir: ["Ir a Vender", () => irPestanaVender("inicio")] },
  { id: "nuevo", t: "Vendí algo que no está en el inventario", k: "producto nuevo no esta no aparece no existe sale encuentro registrar producto naranja rapido crear",
    r: "No pasa nada: anótalo al vender y se pasa al inventario después.", pasos: ["En Vender, a la derecha: «Registrar producto nuevo».", "Escribe nombre y precio (como salga, se corrige solo).", "Toca «Añadir al carrito» y cobra normal. Queda en naranja hasta pasarlo."], ir: ["Ir a Vender", () => irPestanaVender("inicio")] },
  { id: "pasar", t: "Pasar los productos nuevos al inventario", k: "pasar extraer productos nuevos inventario principal naranja por pasar subir mover",
    r: "Lo naranja (productos nuevos y sus ventas) se pasa al inventario para que tenga stock y ganancia real.", pasos: ["Vender → pestaña «Ventas por día».", "En el día, toca «Pasar este día al inventario principal».", "Escribe costo, cantidad que queda, ubicación y foto. Antes de pasar se guarda una copia de seguridad."], ir: ["Ir a Ventas por día", () => irPestanaVender("registro")] },
  { id: "otro-dia", t: "Olvidé anotar ventas de otro día", k: "olvide olvido ayer otro dia pasado pasada anotar tarde atrasada anterior fecha",
    r: "Se anotan en el día en que fueron, sin dañar el de hoy.", pasos: ["En Vender, baja hasta el final: «¿Se te quedaron ventas sin anotar otro día?».", "Elige el día y toca «Anotar ventas de ese día».", "Vende como siempre. Al acabar, toca «Terminar»."], ir: ["Mostrarme dónde", () => { irPestanaVender("inicio"); setTimeout(() => $("#r-pas-ini")?.scrollIntoView({ behavior: "smooth", block: "center" }), 300); }] },
  { id: "anular", t: "Me equivoqué en una venta", k: "anular borrar venta error equivoque equivocada mal devolver devolucion cancelar quitar",
    r: "Una venta mal hecha se anula y se vuelve a hacer bien.", pasos: ["En Vender, en «Ventas de hoy», busca la venta.", "Toca «Anular». Si descontó stock, vuelve al inventario.", "Regístrala de nuevo como era. Queda anotado en Registros."], ir: ["Ir a Vender", () => irPestanaVender("inicio")] },
  { id: "comprobante", t: "Foto del comprobante de una transferencia", k: "comprobante transferencia foto nequi bancolombia falta comprobante pago captura",
    r: "Las ventas por transferencia piden la foto del pago.", pasos: ["Conecta el celular: botón «Celulares» abajo a la izquierda → «Conectar un celular».", "En la venta, toca «Tomar foto» y tómala desde el celular."], ir: ["Conectar el celular", () => $("#abrir-movil").click()] },
  { id: "gasto", t: "Anotar un gasto (almuerzo, transporte…)", k: "gasto gaste almuerzo transporte bolsas aseo domicilio salio plata caja",
    r: "Los gastos del día se restan de lo vendido para saber cuánto queda.", pasos: ["Toca «Gastos» (en Vender o en Inicio).", "Elige qué fue, escribe cuánto y guarda."], ir: ["Anotar un gasto", () => abrirGastos()] },
  { id: "mercancia", t: "Llegó mercancía: sumar stock", k: "llego mercancia entrada stock agregar unidades surtir surtido sumar cantidad",
    r: "La mercancía que llega se suma al producto en Inventario.", pasos: ["Ve a Inventario y busca el producto.", "Toca «Stock» en su fila y escribe cuántas llegaron y a qué costo.", "Si es una compra con factura, anótala también en Proveedores."], ir: ["Ir a Inventario", () => irA("inventario")] },
  { id: "producto", t: "Registrar un producto en el inventario", k: "crear producto inventario registrar referencia tipo precio costo modelo nuevo producto inventario",
    r: "Un producto del inventario tiene tipo, referencias (modelos), precio, costo, stock y ubicación.", pasos: ["Inventario → botón «Producto» (arriba a la derecha).", "Elige el tipo (vidrio, estuche…) y escribe los modelos a los que sirve.", "Pon precio, costo, cuántos hay y dónde están (ej.: B2)."], ir: ["Ir a Inventario", () => irA("inventario")] },
  { id: "factura", t: "Factura de un proveedor o pagarle", k: "factura proveedor compra credito pagar proveedor debo proveedor abono",
    r: "Las compras de mercancía se anotan en Proveedores, de contado o a crédito.", pasos: ["Proveedores → «Registrar factura».", "Si es a crédito, pon hasta cuándo pagarla: Inicio te avisa.", "Al pagar, toca «Ya la pagué» o «Abonar»."], ir: ["Ir a Proveedores", () => irA("proveedores")] },
  { id: "deudas", t: "Arriendo, servicios y préstamos", k: "arriendo luz agua internet servicio servicios prestamo deuda deudas gasto fijo meta generar recordar pagar mes",
    r: "En Deudas anotas los pagos fijos y te dice cuánto apartar por día.", pasos: ["Deudas → «Anotar deuda o gasto fijo».", "Cada mes (con el día) o un solo pago (con fecha).", "Al pagar, «Registrar pago». Si pagas menos, queda como abono."], ir: ["Ir a Deudas", () => irA("deudas")] },
  { id: "reportes", t: "Cuánto vendí y gané", k: "ganancia gane cuanto vendi reportes grafica graficas meta mes semana total utilidad",
    r: "Reportes muestra lo vendido, la ganancia, las horas fuertes y la meta del mes.", pasos: ["Ve a Reportes.", "Elige Día, Semana, Mes… y la fecha.", "Pasa el mouse por las barras para ver cada valor."], ir: ["Ir a Reportes", () => irA("reportes")] },
  { id: "registros", t: "No entiendo un registro / qué pasó", k: "registro registros historial cambios bitacora quien edito paso entiendo significa movimiento",
    r: "Registros cuenta, día por día, todo lo que pasó: ventas, productos nuevos, gastos, comprobantes y cambios.", pasos: ["Ve a Registros y elige el día.", "Cada línea dice qué fue y a qué hora.", "Los colores: naranja = por pasar, rojo = anulado, verde = en orden."], ir: ["Ir a Registros", () => irA("registros")] },
  { id: "buscar", t: "¿Hay disponible? Buscar un producto", k: "hay disponible buscar existe stock consultar pregunta cuantos quedan encontrar donde",
    r: "En Inicio escribe lo que pide el cliente: dice si hay, cuántos y dónde está.", pasos: ["Ve a Inicio.", "Escribe, por ejemplo, «vidrio a12».", "Puedes venderlo desde ahí mismo."], ir: ["Ir a Inicio", () => { irA("inicio"); $("#buscar-inicio").focus(); }] },
  { id: "ubicacion", t: "Dónde está guardado un producto", k: "ubicacion donde guardado estante cajon vitrina b2 lugar",
    r: "La ubicación es letra y número del sitio (ej.: B2, o #1-A1 para vitrina 1). Sale al buscar en Inicio y en Inventario.", pasos: ["Para cambiarla: Inventario → editar el producto → Ubicación."], ir: ["Ir a Inventario", () => irA("inventario")] },
  { id: "apartado", t: "Apartados (el cliente paga por partes)", k: "apartado apartar separado separar abono abona cliente partes",
    r: "Un apartado guarda el producto mientras el cliente termina de pagar.", pasos: ["En Vender, con el producto en el carrito, toca «Procesar apartado».", "Anota cuánto abona. Los pendientes salen en Inicio y Vender."], ir: ["Ir a Vender", () => irPestanaVender("inicio")] },
  { id: "anotaciones", t: "¿Le sirve este vidrio/estuche a otro modelo?", k: "sirve modelo compatible compatibilidad le sirve anotacion anotaciones vidrio a15 a16",
    r: "En Anotaciones se guarda qué le sirve y qué no a cada modelo, para no olvidarlo.", pasos: ["Anotaciones → escribe el producto y los modelos.", "Marca «Le sirve» o «No le sirve»."], ir: ["Ir a Anotaciones", () => irA("anotaciones")] },
  { id: "colores", t: "Qué significan los colores", k: "naranja rojo verde azul morado color colores significa chip etiqueta",
    r: "<b>Naranja</b>: falta pasar al inventario o revisar. <b>Rojo</b>: vencido o anulado. <b>Verde</b>: todo bien. <b>Morado</b>: apartados.", pasos: [], ir: ["Ver más", () => acercaDe("senales")] },
  { id: "descontar", t: "«Unidades vendidas aún no se descontaron»", k: "descontar descontaron stock unidades vendidas rapido revisar",
    r: "Son ventas de antes del cambio: sus productos del inventario aún no bajaron de stock.", pasos: ["Toca «Revisar y descontar» en el aviso.", "Revisa la lista y confirma. Desde ahora cada venta descuenta sola."], ir: ["Ir a Inicio", () => irA("inicio")] },
  { id: "copia", t: "¿Se pueden perder los datos?", k: "copia seguridad respaldo perder datos deshacer borrar dañar seguro",
    r: "Antes de cada paso grande (pasar un día) se guarda una copia en la carpeta datos/respaldos. Si algo falla a la mitad, todo vuelve a como estaba solo.", pasos: ["Si pasaste algo mal, en la ventana de pasar productos está «Deshacer» la última vez."], ir: null },
  { id: "dia-nuevo", t: "La app quedó abierta desde ayer", k: "otro dia actualizar pantalla vieja ayer refrescar dia nuevo abierta",
    r: "Si la app queda abierta de un día para otro, aparece un aviso para actualizar y así no anotar las ventas de hoy en el día de ayer. El carrito se conserva.", pasos: [], ir: null },
  { id: "tema", t: "Cambiar colores / tema", k: "tema temas color colores oscuro claro apariencia noche",
    r: "Hay varios temas: Claro, Oscuro, Medianoche, Grafito, Arena y Menta.", pasos: [], ir: ["Elegir tema", () => elegirTemaVentana()] },
  { id: "menu", t: "Esconder o mostrar el menú", k: "menu esconder guardar plegar barra izquierda espacio",
    r: "El botón junto al logo guarda el menú y deja solo los iconos (también con Ctrl+B).", pasos: [], ir: ["Hacerlo ahora", () => plegarMenu(!$(".nav").classList.contains("plegado"))] },
  { id: "orden", t: "¿En qué orden uso el sistema?", k: "orden pasos empezar comenzar como uso aprender nueva primera vez usar sistema",
    r: "Mercancía → Inventario. Cliente pregunta → Inicio. Vender → Vender. Al final del día, pasar lo nuevo. Revisar en Reportes.", pasos: [], ir: ["Ver los pasos", () => acercaDe("pasos")] },
];
const SUGERIDAS = {
  rapido: ["vender", "nuevo", "otro-dia", "anular"], inicio: ["buscar", "descontar", "gasto", "orden"],
  inventario: ["mercancia", "producto", "pasar", "ubicacion"], proveedores: ["factura", "mercancia"],
  deudas: ["deudas", "reportes"], reportes: ["reportes", "colores"], registros: ["registros", "colores", "copia"],
  anotaciones: ["anotaciones", "buscar"],
};
const PALABRAS_VACIAS = new Set("como hago hacer donde esta para que con los las una uno del por quiero necesito puedo cual cuando esto eso algo mas".split(" "));

function buscarAyuda(q) {
  const tokens = norm(q).split(/\s+/).filter((t) => t.length >= 3 && !PALABRAS_VACIAS.has(t));
  if (!tokens.length) return [];
  return AYUDA.map((a) => {
    const claves = norm(a.k).split(/\s+/), titulo = norm(a.t);
    let p = 0;
    for (const t of tokens) {
      if (claves.some((c) => c === t)) p += 3;
      else if (claves.some((c) => (c.length >= 4 && t.startsWith(c.slice(0, 4))) || c.startsWith(t))) p += 2;
      if (titulo.includes(t)) p += 1;
    }
    return { a, p };
  }).filter((x) => x.p > 0).sort((x, y) => y.p - x.p).slice(0, 3).map((x) => x.a);
}

function respuestaAyudaHTML(a) {
  return `<div class="ay-resp"><b>${esc(a.t)}</b><p>${a.r}</p>
    ${a.pasos.length ? `<ol>${a.pasos.map((p) => `<li>${esc(p)}</li>`).join("")}</ol>` : ""}
    ${a.ir ? `<button type="button" class="primario" data-ay-ir="${a.id}">${esc(a.ir[0])} ${ico("arrow-right")}</button>` : ""}</div>`;
}

function preguntarAyuda(q) {
  const chat = $("#ay-chat");
  chat.insertAdjacentHTML("beforeend", `<div class="ay-yo">${esc(q)}</div>`);
  const pregunta = chat.lastElementChild;
  const r = buscarAyuda(q);
  chat.insertAdjacentHTML("beforeend", r.length
    ? `<div class="ay-bot">${r.length > 1 ? "<p>Esto puede servirte:</p>" : ""}${r.map(respuestaAyudaHTML).join("")}</div>`
    : `<div class="ay-bot"><p>No encontré eso 🙈. Prueba con otras palabras (por ejemplo «anular venta», «gasto», «pasar al inventario»), o mira los pasos para empezar.</p>
       <button type="button" class="link" data-ay-ir="orden">Ver cómo usar el sistema ${ico("arrow-right")}</button></div>`);
  // deja la pregunta arriba: así se lee primero la respuesta que mejor encaja
  chat.scrollTo({ top: pregunta.offsetTop - 10, behavior: quietud() ? "auto" : "smooth" });
}

function pintarSugeridasAyuda() {
  const ids = SUGERIDAS[estado.vista] || ["orden", "vender", "buscar"];
  $("#ay-sug").innerHTML = ids.map((id) => AYUDA.find((a) => a.id === id)).map((a) => `<button type="button" class="chip-btn" data-ay-q="${a.id}">${esc(a.t)}</button>`).join("");
}

function abrirAyuda(abrir = true) {
  const p = $("#ayuda-panel");
  p.classList.toggle("abierto", abrir);
  $("#ayuda-fab").classList.toggle("abierto", abrir);
  $("#ayuda-fab").classList.remove("saluda");
  if (!abrir) return;
  pintarSugeridasAyuda();
  if (!$("#ay-chat").children.length) $("#ay-chat").innerHTML = `<div class="ay-bot"><p>¡Hola! 👋 Cuéntame con tus palabras qué necesitas o qué no entiendes, y te digo dónde y cómo.</p></div>`;
  setTimeout(() => $("#ay-q").focus(), 150);
}

function enlazarAyuda() {
  document.body.insertAdjacentHTML("beforeend", `
    <button id="ayuda-fab" class="saluda" title="¿Necesitas ayuda?" aria-label="Ayuda">${ico("circle-help")}<span>Ayuda</span></button>
    <section id="ayuda-panel" aria-label="Ayuda">
      <header class="ay-cab">${ico("sparkles")}<b>¿En qué te ayudo?</b><button type="button" class="link" id="ay-cerrar" title="Cerrar">${ico("x")}</button></header>
      <div class="ay-chat" id="ay-chat"></div>
      <div class="ay-sug" id="ay-sug"></div>
      <form class="ay-form" id="ay-form" autocomplete="off"><input id="ay-q" placeholder="Ej.: me equivoqué en una venta"><button class="primario" title="Preguntar">${ico("send")}</button></form>
    </section>`);
  $("#ayuda-fab").onclick = () => abrirAyuda(!$("#ayuda-panel").classList.contains("abierto"));
  $("#ay-cerrar").onclick = () => abrirAyuda(false);
  $("#ay-form").onsubmit = (e) => { e.preventDefault(); const q = $("#ay-q").value.trim(); if (!q) return; $("#ay-q").value = ""; preguntarAyuda(q); };
  $("#ayuda-panel").addEventListener("click", (e) => {
    const s = e.target.closest("[data-ay-q]");
    if (s) {
      const a = AYUDA.find((x) => x.id === s.dataset.ayQ);
      $("#ay-chat").insertAdjacentHTML("beforeend", `<div class="ay-yo">${esc(a.t)}</div><div class="ay-bot">${respuestaAyudaHTML(a)}</div>`);
      $("#ay-chat").scrollTop = $("#ay-chat").scrollHeight;
      return;
    }
    const ir = e.target.closest("[data-ay-ir]");
    if (ir) { abrirAyuda(false); AYUDA.find((x) => x.id === ir.dataset.ayIr).ir[1](); }
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape" && $("#ayuda-panel").classList.contains("abierto") && !document.querySelector("dialog[open]")) abrirAyuda(false); });
  setTimeout(() => $("#ayuda-fab")?.classList.remove("saluda"), 6000);
}
