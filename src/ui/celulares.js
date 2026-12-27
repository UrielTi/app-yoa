/* CELULARES — panel del PC para emparejar cada celular con nombre y rol (dueño o vendedora),
 * ver cuándo se usó por última vez (en la tienda o de lejos) y desconectar uno perdido.
 * También muestra el estado de Tailscale (conexión de lejos) y el nombre de la tienda. */
"use strict";

const CEL = { codigo: null, timer: null, vence: 0, datos: null };

function celUltimoUso(c) {
  if (!c.activo) return `Desconectado ${c.desconectado_en ? "el " + new Date(c.desconectado_en).toLocaleDateString("es-CO", { day: "numeric", month: "short" }) : ""}`;
  if (!c.ultimo_uso) return "Todavía no se ha usado";
  const d = new Date(c.ultimo_uso), hoy = new Date();
  const h = d.toLocaleTimeString("es-CO", { hour: "numeric", minute: "2-digit" });
  const cuando = d.toDateString() === hoy.toDateString() ? `hoy ${h}` : `${d.toLocaleDateString("es-CO", { day: "numeric", month: "short" })} ${h}`;
  return `Usado ${cuando} · ${c.donde === "lejos" ? "de lejos" : "en la tienda"}`;
}

async function pintarCelulares() {
  const d = (CEL.datos = await api.celulares());
  $("#cel-lista").innerHTML = d.celulares.length ? d.celulares.map((c) => `
    <li class="${c.activo ? "" : "apagado"}"><span class="cel-ic">${ico("smartphone")}</span>
      <div class="n"><b>${esc(c.nombre)}</b> <span class="chip ${c.rol === "dueno" ? "rol-dueno" : ""}">${esc(c.rol_txt)}</span><span class="meta">${esc(celUltimoUso(c))}</span></div>
      ${c.activo ? `<button data-cel-x="${c.id}" data-ico="x">Desconectar</button>` : ""}</li>`).join("")
    : '<li class="meta vacio-cel">Todavía no hay celulares conectados.</li>';
  ponerIconos($("#cel-lista"));
  pintarRemoto(d.remoto);
  pintarEnergia(d.energia);
  if (document.activeElement !== $("#cel-negocio")) $("#cel-negocio").value = d.negocio.nombre;
}

function pintarRemoto(r) {
  const pasos = `<ol class="pasos">
      <li>Instala <b>Tailscale</b> en este PC desde <b>tailscale.com/download</b> y entra con <b>tu cuenta de Tailscale</b>. Si ya está instalado, déjalo con la cuenta que tiene: el PC solo puede estar en una cuenta a la vez.</li>
      <li>En el celular del dueño, instala la app <b>Tailscale</b> y entra con <b>esa misma cuenta</b> (o compártele este PC desde la cuenta).</li>
      <li>En <b>login.tailscale.com/admin/dns</b> activa <b>MagicDNS</b> y <b>HTTPS Certificates</b>.</li>
      <li>Toca <b>Revisar de nuevo</b>.</li></ol>`;
  let html;
  if (r.listo) html = `<p class="ok-txt"><b>Lista.</b> Los celulares con Tailscale prendido entran desde cualquier lugar: <b>${esc(r.direccion)}</b></p>
      <p class="meta">El PC tiene que quedar prendido y con la app abierta. Nada queda abierto a internet.
      Para otro celular: entra a Tailscale con la misma cuenta de este PC, o compártele el equipo desde esa cuenta.</p>`;
  else if (!r.instalado) html = `<p class="meta">Para ver las ventas y registrar desde la casa, sin abrir nada a internet. Es gratis.</p>${pasos}`;
  else if (!r.conectado) html = `<p class="aviso-txt">${{ Stopped: "Tailscale está <b>apagado</b> en este PC: toca su ícono junto al reloj y elige <b>Connect</b>.",
      NeedsLogin: "Falta <b>iniciar sesión</b> en Tailscale en este PC: toca su ícono junto al reloj, elige <b>Log in</b> y entra con la cuenta de Tailscale que ya usas en este PC.",
      Starting: "Tailscale se está conectando… espera unos segundos." }[r.estado] || "Tailscale está instalado pero no conectado en este PC."}</p>`;
  else if (!r.https_activo) html = `<p class="aviso-txt">Tailscale está conectado como <b>${esc(r.nombre)}</b>, pero falta activar los certificados HTTPS: en <b>login.tailscale.com/admin/dns</b> activa <b>MagicDNS</b> y <b>HTTPS Certificates</b>.</p>`;
  else html = `<p class="error-txt">${esc(r.error || "No se pudo abrir la dirección de lejos.")}</p>${pasos}`;
  $("#cel-remoto").innerHTML = html + '<button id="cel-remoto-btn" data-ico="refresh-cw">Revisar de nuevo</button>';
  ponerIconos($("#cel-remoto"));
}

function pintarEnergia(e) {
  if (!e) return;
  const tapa = e.tapa || {};
  let html = e.enchufado
    ? `<p class="ok-txt"><b>Listo:</b> mientras este PC esté enchufado y con la app abierta, Windows no lo dormirá. La pantalla sí se puede apagar.</p>`
    : `<p class="aviso-txt"><b>Está con batería${e.bateria != null ? ` (${e.bateria} %)` : ""}.</b> Así el PC se puede dormir y los celulares se quedan sin datos. Enchúfalo para que siga atendiendo.</p>`;
  if (tapa.hay_tapa) {
    html += tapa.enchufado === "nada"
      ? `<p class="meta">Cerrar la tapa no lo duerme (enchufado).</p>`
      : `<p class="aviso-txt">Si cierras la tapa, el PC se va a <b>${esc({ dormir: "dormir", hibernar: "hibernar", apagar: "apagar" }[tapa.enchufado] || tapa.enchufado)}</b> y los celulares no reciben nada.</p>
         <button id="cel-tapa-btn" data-ico="check">Que cerrar la tapa no lo duerma (enchufado)</button>`;
  }
  $("#cel-energia").innerHTML = html;
  ponerIconos($("#cel-energia"));
}

function celCerrarCodigo() {
  clearInterval(CEL.timer);
  if (CEL.codigo) api.celular_cancelar_codigo(CEL.codigo.codigo);
  CEL.codigo = null;
  $("#cel-codigo").hidden = true;
  $("#cel-nuevo-zona").hidden = false;
}

function celMostrarQR() {
  const c = CEL.codigo, lejos = $("#cel-lejos").checked && c.qr_lejos;
  $("#cel-qr").innerHTML = lejos ? c.qr_lejos : c.qr;
  $("#cel-cod-url").textContent = lejos ? c.url_lejos : c.url;
}

async function celNuevoCodigo(e) {
  e.preventDefault();
  const r = await api.celular_codigo($("#cel-nombre").value, $("#cel-form [name=cel-rol]:checked").value);
  if (!r.ok) return aviso(r.error, true);
  CEL.codigo = r; CEL.vence = Date.now() + r.segundos * 1000;
  $("#cel-form").hidden = true; $("#cel-codigo").hidden = false;
  $("#cel-cod-quien").textContent = `${r.nombre} (${r.rol_txt})`;
  $("#cel-cod").textContent = r.codigo.replace(/(\d{3})(\d{3})/, "$1 $2");
  $("#cel-lejos-zona").hidden = !r.qr_lejos;
  $("#cel-lejos").checked = !!r.qr_lejos && r.rol === "dueno";   // el dueño suele tener Tailscale: la dirección que no cambia
  celMostrarQR();
  clearInterval(CEL.timer);
  CEL.timer = setInterval(async () => {
    const quedan = Math.max(0, Math.round((CEL.vence - Date.now()) / 1000));
    $("#cel-vence").textContent = `el código vence en ${Math.floor(quedan / 60)}:${String(quedan % 60).padStart(2, "0")}`;
    if (!quedan) { celCerrarCodigo(); return aviso("El código venció. Pide uno nuevo.", true); }
    if (!CEL.codigo) return;
    const u = await api.celular_codigo_usado(CEL.codigo.codigo);
    if (u.usado) {
      const nombre = CEL.codigo.nombre;
      CEL.codigo = null; celCerrarCodigo();
      aviso(`✓ Se conectó el celular de ${nombre}`);
      pintarCelulares();
    }
  }, 1500);
}

function enlazarCelulares() {
  $("#abrir-movil").onclick = async () => {
    $("#cel-form").hidden = true; celCerrarCodigo();
    $("#modal-movil").showModal();
    await pintarCelulares();
  };
  $("#cerrar-movil").onclick = () => $("#modal-movil").close();
  $("#modal-movil").addEventListener("close", celCerrarCodigo);
  $("#cel-nuevo").onclick = () => { $("#cel-form").reset(); $("#cel-form").hidden = false; $("#cel-nuevo-zona").hidden = true; $("#cel-nombre").focus(); };
  $("#cel-form-x").onclick = () => { $("#cel-form").hidden = true; $("#cel-nuevo-zona").hidden = false; };
  $("#cel-form").addEventListener("submit", celNuevoCodigo);
  $("#cel-cod-x").onclick = celCerrarCodigo;
  $("#cel-lejos").onchange = celMostrarQR;
  $("#cel-negocio-ok").onclick = async () => {
    const r = await api.guardar_nombre_negocio($("#cel-negocio").value);
    r.ok ? aviso("Nombre guardado: así aparece en los celulares") : aviso(r.error, true);
  };
  $("#modal-movil").addEventListener("click", async (e) => {
    const x = e.target.closest("[data-cel-x]");
    if (x) {
      const c = CEL.datos.celulares.find((y) => y.id === +x.dataset.celX);
      if (!confirm(`¿Desconectar el celular de ${c.nombre}?\n\nDeja de entrar al instante. Lo que registró queda guardado. Para volver a usarlo hay que conectarlo con un código nuevo.`)) return;
      const r = await api.celular_desconectar(c.id);
      r.ok ? aviso(`Se desconectó el celular de ${c.nombre}`) : aviso(r.error, true);
      return pintarCelulares();
    }
    if (e.target.closest("#cel-tapa-btn")) {
      if (!confirm("¿Cambiar la configuración de energía de Windows?\n\nEnchufado, cerrar la tapa no hará nada: el PC sigue prendido y atendiendo a los celulares. Con batería sigue igual que antes.")) return;
      const r = await api.energia_tapa_nada();
      r.ok ? aviso("Listo: enchufado, cerrar la tapa ya no duerme el PC") : aviso(r.error || "No se pudo cambiar", true);
      return pintarEnergia(await api.energia_estado());
    }
    if (e.target.closest("#cel-remoto-btn")) {
      $("#cel-remoto").innerHTML = '<p class="meta">Revisando Tailscale…</p>';
      pintarRemoto(await api.revisar_remoto());
    }
  });
}
