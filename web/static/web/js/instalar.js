/* Radar Maipú — instalar la web progresiva.
   - Android y computador: el navegador avisa que se puede instalar (beforeinstallprompt) y el botón abre
     su diálogo.
   - iPhone y iPad: Safari no tiene ese aviso ni un diálogo propio; se instala a mano desde Compartir →
     «Agregar a inicio». El botón abre una guía con esos pasos.
   - Ya instalada (se abrió desde el ícono), no se ofrece nada.
   Además, una invitación discreta aparece al final del primer resultado de la visita (cuando el vecino ya
   vio para qué sirve), solo en pantallas táctiles. Tocar «Instalar» o «Ahora no» la silencia unos días
   (config/pwa.json): en iPhone no hay forma de saber si se terminó de instalar desde Safari.
   No depende de app.js: escucha el evento "radar:informe" que este emite. Datos en #config-instalar. */
(() => {
  "use strict";

  const nodoCfg = document.getElementById("config-instalar");
  if (!nodoCfg) return;
  const cfg = JSON.parse(nodoCfg.textContent);
  const botones = Array.from(document.querySelectorAll("[data-instalar]"));
  const guia = document.getElementById("instalar-guia");
  const invitacion = document.getElementById("invitar-instalar");
  const DIA_MS = 86400000;

  const yaInstalada = matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  // iPadOS se presenta como Mac: se reconoce por la pantalla táctil.
  const esIOS = /iPhone|iPad|iPod/.test(navigator.userAgent)
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const tactil = matchMedia("(pointer: coarse)").matches;
  let aviso = null;  // evento beforeinstallprompt guardado para usarlo al tocar "Instalar"

  const puedeInstalar = () => !yaInstalada && (aviso !== null || esIOS);

  function leerDescarte() {
    try { return Number(localStorage.getItem(cfg.clave_descarte)) || 0; } catch { return 0; }
  }
  function guardarDescarte() {
    try { localStorage.setItem(cfg.clave_descarte, String(Date.now())); } catch { /* modo privado: vuelve otro día */ }
  }
  const silenciada = () => Date.now() - leerDescarte() < cfg.dias_de_silencio * DIA_MS;

  function mostrarBotones() {
    const visible = puedeInstalar();
    botones.forEach((b) => { if (!b.closest("#invitar-instalar")) b.hidden = !visible; });
  }
  function esconderInvitacion() {
    if (!invitacion || invitacion.hidden) return;
    // El foco no se pierde en <body>: vuelve al resultado, que es donde estaba la invitación.
    const teniaFoco = invitacion.contains(document.activeElement);
    invitacion.hidden = true;
    const informe = document.getElementById("informe");
    if (teniaFoco && informe) informe.focus({ preventScroll: true });
  }

  async function instalar() {
    esconderInvitacion();
    if (aviso) {
      const evento = aviso;
      aviso = null;
      await evento.prompt();
      const { outcome } = await evento.userChoice;
      if (outcome !== "accepted") guardarDescarte();
      mostrarBotones();
      return;
    }
    if (esIOS && guia) {
      guardarDescarte();  // vio los pasos: no se le vuelve a invitar en unos días
      document.querySelectorAll("dialog[open]").forEach((d) => d.close());  // p. ej. "Cómo funciona"
      guia.showModal();
    }
  }

  if (yaInstalada) { mostrarBotones(); return; }

  addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();  // la barra propia del navegador se reemplaza por los botones de Radar
    aviso = e;
    mostrarBotones();
  });
  addEventListener("appinstalled", () => { aviso = null; esconderInvitacion(); botones.forEach((b) => (b.hidden = true)); });
  botones.forEach((b) => b.addEventListener("click", () => { instalar().catch(() => mostrarBotones()); }));

  if (invitacion) {
    invitacion.querySelector("[data-instalar-descartar]").addEventListener("click", () => {
      guardarDescarte();
      esconderInvitacion();
    });
    let ofrecida = false;
    document.addEventListener("radar:informe", () => {
      if (ofrecida || !tactil || !puedeInstalar() || silenciada()) return;
      ofrecida = true;
      invitacion.hidden = false;
    });
  }
  mostrarBotones();
})();
