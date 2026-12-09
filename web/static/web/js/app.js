/* Radar Maipú — simulador del vecino. Sin compilación: JavaScript estándar + Leaflet + HTMX. */
(() => {
  "use strict";

  const cfg = JSON.parse(document.getElementById("config-radar").textContent);
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const app = $("#app");
  const hoja = $("#panel");
  const cuerpo = $("#hoja-cuerpo");
  const esEscritorio = () => matchMedia("(min-width: 1024px)").matches;
  // El panel va a la izquierda en escritorio y en teléfonos en horizontal (misma regla que app.css).
  const panelLateral = () => esEscritorio() || matchMedia("(orientation: landscape) and (max-height: 520px)").matches;
  const reducirMovimiento = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const estado = { lat: null, lon: null, dir: null, giro: null, escala: "", frente: "", regimen: "", paso: 1,
                   categorias: null };  // categorías de patente visibles en el mapa (elección del vecino, se conserva)

  /* ——— Mapa ——— */
  const LIMITES = L.latLngBounds([-33.60, -70.86], [-33.43, -70.69]);
  const mapa = L.map("mapa", {
    center: cfg.centro, zoom: 14, minZoom: 12, maxZoom: 19, maxBounds: LIMITES.pad(0.4),
    zoomControl: false, attributionControl: true, tap: true,
  });
  L.control.zoom({ position: "bottomright" }).addTo(mapa);
  L.tileLayer(cfg.tiles, { attribution: cfg.atribucion, maxZoom: 19, maxNativeZoom: cfg.tiles_max }).addTo(mapa);
  // A nivel de calle: soleras, predios y áreas verdes del GIS municipal (imagen dinámica, sin caché de teselas).
  const baseMunicipal = L.esri.dynamicMapLayer({ url: cfg.base_municipal, layers: [0, 2, 3], opacity: 0.75, f: "image" });
  const etiquetas = L.tileLayer(cfg.tiles_ref, { maxZoom: 19, maxNativeZoom: cfg.tiles_max, pane: "shadowPane" }).addTo(mapa);
  function detalleMunicipal() {
    if (mapa.getZoom() >= 16) { if (!mapa.hasLayer(baseMunicipal)) baseMunicipal.addTo(mapa); }
    else if (mapa.hasLayer(baseMunicipal)) mapa.removeLayer(baseMunicipal);
  }
  mapa.on("zoomend", detalleMunicipal);
  mapa.attributionControl.setPrefix(false);

  let capaPRC = null;
  // Un solo grupo (no se superponen dos capas de grupos). Un grupo con negocios de rubro similar lleva borde
  // magenta y cuántos hay. Nunca menos de 44 px: se tocan con el dedo en tablet.
  // Grupos y marcas fuera del orden de tabulación: la alternativa accesible es la lista del informe.
  if (L.MarkerCluster) L.MarkerCluster.mergeOptions({ keyboard: false });
  const capaComercio = L.markerClusterGroup({
    showCoverageOnHover: false, maxClusterRadius: 80, spiderfyOnMaxZoom: true, spiderfyDistanceMultiplier: 1.8,
    iconCreateFunction: (c) => {
      const n = c.getChildCount();
      const sim = c.getAllChildMarkers().filter((m) => m.options.similar).length;
      const t = n < 10 ? 44 : n < 100 ? 48 : 54;
      const extra = sim ? `<i class="cluster-radar__similar" aria-hidden="true">${sim}</i>` : "";
      return L.divIcon({ html: `<span>${n}</span>${extra}`, className: `cluster-radar${sim ? " cluster-radar--similar" : ""}`, iconSize: [t, t] });
    },
  }).addTo(mapa);

  const iconoRadar = L.divIcon({
    className: "", iconSize: [22, 22], iconAnchor: [11, 11],
    html: '<div class="marcador-radar"><span class="marcador-radar__onda"></span><span class="marcador-radar__onda"></span><span class="marcador-radar__onda"></span><span class="marcador-radar__centro"></span></div>',
  });
  let marcador = null;
  mapa.createPane("radar").style.zIndex = 650;   // el punto elegido siempre sobre el comercio agrupado

  // "1912 LOS PAJARITOS, MAIPU CENTRO, MAIPÚ, METROPOLITANA DE SANTIAGO" -> "Los Pajaritos 1912, Maipú Centro"
  const MENORES = new Set(["de", "del", "la", "las", "los", "el", "y"]);
  function bonita(dir) {
    if (!dir) return dir;
    let partes = dir.split(",").map((x) => x.trim()).filter((x) => !/^(maip[uú]|metropolitana.*|regi[oó]n.*|chile)$/i.test(x));
    partes = partes.map((p) => p.toLowerCase().replace(/maipu\b/g, "maipú").split(/\s+/)
      .map((w, i) => (i > 0 && MENORES.has(w) ? w : w.charAt(0).toUpperCase() + w.slice(1))).join(" "));
    if (partes[0]) {
      partes[0] = partes[0].replace(/^(\d+[a-z]?)\s+(.+)$/i, "$2 $1");
      partes[0] = partes[0].charAt(0).toUpperCase() + partes[0].slice(1);
    }
    return partes.slice(0, 2).join(", ");
  }

  function desplazamientoVista() {
    // Deja el punto visible fuera del panel: a la derecha en escritorio, arriba en el teléfono.
    if (panelLateral()) return [-(hoja.offsetWidth + 20) / 2, 0];
    return [0, Math.min(hoja.offsetHeight, innerHeight * 0.6) / 2];
  }
  function centrarEn(latlng, zoom) {
    const z = zoom || Math.max(mapa.getZoom(), 16);
    const p = mapa.project(latlng, z).add(L.point(desplazamientoVista()));
    mapa.flyTo(mapa.unproject(p, z), z, { duration: reducirMovimiento ? 0 : 0.8 });
  }

  /* ——— Calles cercanas: nombre de las calles a menos de 300 m del punto elegido ——— */
  mapa.createPane("calles").style.zIndex = 420;   // sobre el mapa base y el Plan Regulador, bajo las marcas
  mapa.getPane("calles").style.pointerEvents = "none";
  const capaCalles = L.layerGroup().addTo(mapa);
  let rotulos = [], pedidoCalles = 0;
  const ZOOM_ROTULOS = 16;
  function anguloEn(parte) {
    // Ángulo del tramo central de la calle en pantalla (Mercator: no cambia con el zoom). Texto siempre legible.
    const i = Math.max(0, Math.floor((parte.length - 1) / 2));
    const a = mapa.project(parte[i], 18), b = mapa.project(parte[Math.min(i + 1, parte.length - 1)], 18);
    let g = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI;
    if (g > 90) g -= 180; else if (g < -90) g += 180;
    return g;
  }
  function puntoEn(parte, fraccion) {
    let total = 0; const tramos = [];
    for (let i = 1; i < parte.length; i++) { const d = L.latLng(parte[i - 1]).distanceTo(parte[i]); tramos.push(d); total += d; }
    let falta = total * fraccion;
    for (let i = 0; i < tramos.length; i++) {
      if (falta <= tramos[i]) {
        const k = tramos[i] ? falta / tramos[i] : 0;
        return { ll: [parte[i][0] + (parte[i + 1][0] - parte[i][0]) * k, parte[i][1] + (parte[i + 1][1] - parte[i][1]) * k], seg: [parte[i], parte[i + 1]] };
      }
      falta -= tramos[i];
    }
    return { ll: parte[0], seg: parte.slice(0, 2) };
  }
  function ordenarRotulos() {
    // Sin choques: se muestra primero la calle más cercana; un rótulo que tapa a otro ya visible se oculta.
    const visibles = mapa.getZoom() >= ZOOM_ROTULOS;
    // Las marcas del mapa (punto elegido, comercio y grupos) también ocupan lugar.
    // Del punto elegido solo cuenta el centro: las ondas del radar pueden quedar bajo un rótulo.
    const ocupados = $$("#mapa .leaflet-marker-icon").filter((m) => !m.querySelector(".marcador-radar"))
      .concat($$("#mapa .marcador-radar__centro")).map((m) => m.getBoundingClientRect());
    rotulos.forEach((t) => {
      const el = t.getElement();
      if (!el) return;
      el.style.visibility = "hidden";
      if (!visibles) return;
      // Prueba varias posiciones a lo largo de la calle (centro primero) hasta encontrar una libre.
      // Si la calle es más corta que su nombre, el rótulo se corre a un lado de la línea (arriba o abajo).
      for (const pos of t.posiciones) {
        const rad = (pos.angulo * Math.PI) / 180;
        for (const d of [0, 16, -16]) {
          t.options.offset = L.point(-Math.sin(rad) * d, Math.cos(rad) * d);
          t.setLatLng(pos.ll);
          el.firstElementChild.style.transform = `rotate(${pos.angulo}deg)`;
          const r = el.firstElementChild.getBoundingClientRect();
          const choca = ocupados.some((o) => r.left < o.right + 4 && r.right > o.left - 4 && r.top < o.bottom + 4 && r.bottom > o.top - 4);
          if (!choca) { el.style.visibility = ""; ocupados.push(r); return; }
        }
      }
    });
  }
  // Los grupos del comercio se redibujan después de zoomend: se vuelve a ordenar cuando terminan.
  let esperaRotulos;
  mapa.on("zoomend moveend", () => { requestAnimationFrame(ordenarRotulos); clearTimeout(esperaRotulos); esperaRotulos = setTimeout(ordenarRotulos, 450); });
  capaComercio.on("animationend spiderfied unspiderfied", () => requestAnimationFrame(ordenarRotulos));
  function limpiarCalles() { capaCalles.clearLayers(); rotulos = []; }
  async function mostrarCalles(lat, lon) {
    const n = ++pedidoCalles;
    limpiarCalles();
    try {
      const r = await fetch(`${cfg.urls.calles}?lat=${lat}&lon=${lon}`);
      if (!r.ok || n !== pedidoCalles) return;
      const { calles, radio_m: radio } = await r.json();
      if (n !== pedidoCalles) return;
      limpiarCalles();
      L.circle([lat, lon], { radius: radio, pane: "calles", interactive: false, className: "radio-calles" }).addTo(capaCalles);
      calles.forEach((c) => {
        c.partes.forEach((p) => L.polyline(p, { pane: "calles", interactive: false, className: "linea-calle" }).addTo(capaCalles));
        const larga = c.partes.reduce((a, b) => (b.length > a.length ? b : a), c.partes[0]);
        const posiciones = [0.5, 0.3, 0.7, 0.15, 0.85].map((k) => {
          const { ll, seg } = puntoEn(larga, k);
          return { ll, angulo: anguloEn(seg).toFixed(1) };
        });
        const rotulo = document.createElement("span");
        rotulo.className = "rotulo-calle__texto";
        rotulo.textContent = c.nombre;
        rotulo.style.transform = `rotate(${posiciones[0].angulo}deg)`;
        const t = L.tooltip({ permanent: true, direction: "center", className: "rotulo-calle", pane: "calles", interactive: false, opacity: 1 })
          .setLatLng(posiciones[0].ll).setContent(rotulo);
        t.posiciones = posiciones;
        t.addTo(capaCalles);
        rotulos.push(t);
      });
      requestAnimationFrame(ordenarRotulos);
    } catch { if (n === pedidoCalles) limpiarCalles(); /* sin calles: el mapa base ya tiene nombres */ }
  }

  /* ——— Capa del Plan Regulador (imagen oficial del MapServer) ——— */
  const btnCapas = $("#btn-capas");
  const leyenda = $("#leyenda");
  let leyendaCargada = false;
  // El botón de capas muestra las zonas con su leyenda. La X de la leyenda solo la cierra: las zonas siguen en el
  // mapa con la opacidad elegida, y el botón vuelve a abrir la leyenda. Quitarlas es una acción aparte.
  const opacidad = $("#opacidad-prc");
  const opacidadGuardada = Number(localStorage.getItem("radar.opacidadPRC"));
  if (opacidadGuardada >= 20 && opacidadGuardada <= 90) opacidad.value = opacidadGuardada;
  const mostrarOpacidad = () => ($("#opacidad-valor").textContent = `${opacidad.value} %`);
  mostrarOpacidad();
  function verLeyenda(ver) {
    leyenda.hidden = !ver;
    btnCapas.setAttribute("aria-expanded", String(ver));
  }
  function alternarPRC(mostrar) {
    if (mostrar && !capaPRC) {
      capaPRC = L.esri.dynamicMapLayer({ url: cfg.prc, layers: [1, 2, 3, 4], opacity: opacidad.value / 100, f: "image" });
    }
    if (mostrar) { capaPRC.addTo(mapa); cargarLeyenda(); } else if (capaPRC) { mapa.removeLayer(capaPRC); }
    btnCapas.classList.toggle("control--activo", mostrar);  // las zonas están en el mapa
    btnCapas.setAttribute("aria-label", mostrar ? "Zonas del Plan Regulador (en el mapa)" : "Zonas del Plan Regulador");
    verLeyenda(mostrar);
  }
  btnCapas.addEventListener("click", () => {
    if (!btnCapas.classList.contains("control--activo")) alternarPRC(true); else verLeyenda(leyenda.hidden);
  });
  const cerrarLeyenda = () => { verLeyenda(false); btnCapas.focus(); };
  $("[data-cerrar-leyenda]").addEventListener("click", cerrarLeyenda);
  leyenda.addEventListener("keydown", (e) => { if (e.key === "Escape") cerrarLeyenda(); });
  $("[data-quitar-zonas]").addEventListener("click", () => { alternarPRC(false); btnCapas.focus(); });
  opacidad.addEventListener("input", () => {
    if (capaPRC) capaPRC.setOpacity(opacidad.value / 100);
    mostrarOpacidad();
    try { localStorage.setItem("radar.opacidadPRC", opacidad.value); } catch { /* modo privado */ }
  });
  async function cargarLeyenda() {
    if (leyendaCargada) return;
    const lista = $("#leyenda-lista");
    try {
      const r = await fetch(cfg.urls.leyenda);
      if (!r.ok) throw new Error(r.status);
      const datos = await r.json();
      lista.replaceChildren(...datos.capas.flatMap((c) => {
        const titulo = document.createElement("p");
        titulo.className = "leyenda__grupo";
        titulo.textContent = c.nombre;
        return [titulo, ...c.items.map((i) => {
          const fila = document.createElement("div");
          fila.className = "leyenda__item";
          const img = document.createElement("img");
          img.src = i.img; img.alt = "";
          const t = document.createElement("span");
          t.textContent = i.etiqueta;
          fila.append(img, t);
          return fila;
        })];
      }));
      leyendaCargada = true;
    } catch {
      lista.innerHTML = '<p class="sutil">No pudimos cargar la simbología. La capa sigue visible en el mapa.</p>';
    }
  }

  /* ——— Hoja inferior arrastrable (teléfono) ——— */
  const ALTURAS = ["baja", "media", "alta"];
  function altura(a) { hoja.dataset.altura = a; }
  $("#hoja-asa").addEventListener("click", () => {
    const i = ALTURAS.indexOf(hoja.dataset.altura);
    altura(ALTURAS[(i + 1) % ALTURAS.length]);
  });
  (() => {
    const asa = $("#hoja-asa");
    let inicioY = null, inicioAlto = 0, movido = false;
    asa.addEventListener("pointerdown", (e) => {
      if (panelLateral()) return;
      inicioY = e.clientY; inicioAlto = hoja.getBoundingClientRect().height; movido = false;
      asa.setPointerCapture(e.pointerId);
    });
    asa.addEventListener("pointermove", (e) => {
      if (inicioY === null) return;
      const dy = inicioY - e.clientY;
      if (Math.abs(dy) > 6) { movido = true; hoja.classList.add("arrastrando"); hoja.style.setProperty("--alto-hoja", `${Math.max(120, inicioAlto + dy)}px`); }
    });
    asa.addEventListener("pointerup", (e) => {
      if (inicioY === null) return;
      hoja.classList.remove("arrastrando");
      if (movido) {
        const h = inicioAlto + (inicioY - e.clientY);
        hoja.style.removeProperty("--alto-hoja");
        altura(h < innerHeight * 0.32 ? "baja" : h < innerHeight * 0.72 ? "media" : "alta");
        asa.addEventListener("click", (ev) => ev.stopImmediatePropagation(), { once: true, capture: true });
      }
      inicioY = null;
    });
  })();

  /* ——— Pasos ——— */
  const dots = $$(".paso-dot");
  // Clave de la consulta: el informe en pantalla solo vale si coincide con el estado actual.
  const clave = () => [estado.lat, estado.lon, estado.giro, estado.escala, estado.frente].join("|");
  function informeVigente() { return !!$("#informe") && estado.claveInforme === clave(); }
  function refrescarPasos() {
    dots.forEach((d) => (d.disabled = Number(d.dataset.ir) !== estado.paso && !puedeIr(Number(d.dataset.ir))));
  }
  function cambioDeConsulta() {
    actualizarURL();
    refrescarPasos();
  }
  function irA(n, { foco = true, historial = true } = {}) {
    if (historial && n !== estado.paso) history.pushState({ paso: n }, "", location.href);
    const cambiar = () => {
      estado.paso = n;
      app.dataset.paso = n;
      $$(".paso").forEach((p) => (p.hidden = Number(p.dataset.paso) !== n));
      dots.forEach((d) => {
        const k = Number(d.dataset.ir);
        if (k === n) d.setAttribute("aria-current", "step"); else d.removeAttribute("aria-current");
        d.classList.toggle("hecho", k < n);
        d.disabled = !puedeIr(k);
      });
      cuerpo.scrollTop = 0;
      if (!panelLateral()) altura("media");
      // Las marcas del informe solo están en el paso 3: fuera de él no deben estorbar al elegir el lugar.
      if (n === 3 && informeVigente()) dibujarComercio(); else limpiarComercio();
      if (foco) {
        const destino = n === 3 ? $("#informe") || $("#resultado") : $(`#paso-${n} .titulo`);
        if (destino) { destino.setAttribute("tabindex", "-1"); destino.focus({ preventScroll: true }); }
      }
    };
    if (document.startViewTransition && !reducirMovimiento) {
      // Una transición nueva puede interrumpir la anterior: eso no es un error.
      const t = document.startViewTransition(cambiar);
      [t.ready, t.finished, t.updateCallbackDone].forEach((p) => p.catch(() => {}));
    } else cambiar();
  }
  // Orden: 1 qué quieres vender (giro), 2 dónde (punto), 3 resultado.
  function puedeIr(k) {
    if (k === 1) return true;
    if (k === 2) return !!estado.giro;
    return estado.lat !== null && !!estado.giro && informeVigente();
  }
  function actualizarAcciones() {
    $("#btn-a-lugar").disabled = !estado.giro;
    $("#btn-simular").disabled = !(estado.giro && estado.lat !== null);
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-ir]");
    if (b && !b.disabled) irA(Number(b.dataset.ir));
  });
  let restaurando = false;
  addEventListener("popstate", (e) => {
    const q = new URLSearchParams(location.search);
    restaurando = true;
    const lat = parseFloat(q.get("lat")), lon = parseFloat(q.get("lon"));
    if (Number.isFinite(lat) && Number.isFinite(lon) && (lat !== estado.lat || lon !== estado.lon)) elegirPunto(lat, lon);
    const g = q.get("giro");
    if (g && g !== estado.giro && radios.some((r) => r.value === g)) elegirGiro(g);
    const esc = q.get("escala") || "";
    const radioEsc = $(`input[name="escala"][value="${CSS.escape(esc)}"]`);
    if (radioEsc) { radioEsc.checked = true; estado.escala = esc; }
    estado.frente = /^[A-Za-z0-9._-]{1,20}$/.test(q.get("frente_via") || "") ? q.get("frente_via") : "";
    restaurando = false;
    refrescarPasos();
    const n = (e.state && e.state.paso) || 1;
    irA(puedeIr(n) ? n : n === 3 && puedeIr(2) ? 2 : 1, { historial: false });
  });

  /* ——— Paso 2: ubicación ——— */
  async function elegirPunto(lat, lon, dir = null, { centrar = true } = {}) {
    if (!LIMITES.contains([lat, lon])) {
      avisar("Ese punto está fuera de Maipú. Elige un lugar dentro de la comuna.");
      return;
    }
    estado.lat = +lat.toFixed(6); estado.lon = +lon.toFixed(6); estado.frente = "";
    if (marcador) marcador.setLatLng([lat, lon]); else marcador = L.marker([lat, lon], { icon: iconoRadar, keyboard: false, interactive: false, pane: "radar" }).addTo(mapa);
    mostrarCalles(estado.lat, estado.lon);
    if (centrar) centrarEn([lat, lon]);
    $("#elegido").hidden = false;
    $("#paso-2").classList.add("con-punto");
    $("#elegido-sub").textContent = `${estado.lat.toFixed(5)}, ${estado.lon.toFixed(5)}`;
    actualizarAcciones();
    if (dir) mostrarDireccion(dir); else { mostrarDireccion("Buscando la dirección…"); direccionInversa(lat, lon); }
    cambioDeConsulta();
    if (estado.giro && estado.paso === 3 && !restaurando) simular();
  }
  function mostrarDireccion(texto) {
    estado.dir = texto;
    $("#elegido-dir").textContent = texto;
    // La dirección puede llegar después del informe (restaurar desde la URL): actualizar la ficha también.
    const ficha = $("#informe [data-ficha-direccion]");
    if (ficha && texto && !texto.endsWith("…")) { $("span", ficha).textContent = texto; ficha.hidden = false; }
  }
  async function direccionInversa(lat, lon) {
    try {
      const r = await fetch(`${cfg.urls.direccion}?lat=${lat}&lon=${lon}`);
      const d = r.ok ? await r.json() : null;
      if (estado.lat !== +lat.toFixed(6)) return;
      mostrarDireccion(d && d.direccion ? bonita(d.direccion.direccion) : "Punto elegido en el mapa");
    } catch { mostrarDireccion("Punto elegido en el mapa"); }
  }
  // Un toque que solo cierra un globo abierto no mueve el punto (Leaflet cierra el globo en 'preclick').
  let globoAbierto = false, cerroGlobo = false, avisoLugarAntes = false;
  mapa.on("popupopen", () => (globoAbierto = true));
  mapa.on("preclick", () => { cerroGlobo = globoAbierto; });
  mapa.on("popupclose", () => (globoAbierto = false));
  mapa.on("click", (e) => {
    if (cerroGlobo) { cerroGlobo = false; return; }
    const cerca = marcaCercana(e.containerPoint);
    if (cerca) { abrirMarca(cerca); return; }
    if (estado.paso === 3 && informeVigente()) { confirmarMover(e.latlng); return; }
    elegirPunto(e.latlng.lat, e.latlng.lng, null, { centrar: false });
    if (estado.paso === 1 && !estado.giro && !avisoLugarAntes) {
      avisoLugarAntes = true;
      avisar("Guardamos ese lugar. Primero cuéntanos qué quieres vender.");
    }
    if (estado.paso !== 3 && !panelLateral() && hoja.dataset.altura === "baja") altura("media");
  });
  // Con un informe a la vista, mover el punto se confirma: un toque equivocado en tablet no borra el resultado.
  function confirmarMover(latlng) {
    const cont = document.createElement("div");
    cont.className = "popup-mover";
    const p = document.createElement("p"); p.textContent = "¿Revisar este otro lugar?";
    const b = document.createElement("button");
    b.type = "button"; b.className = "boton boton--primario boton--chico"; b.textContent = "Sí, revisar aquí";
    b.addEventListener("click", () => { mapa.closePopup(); elegirPunto(latlng.lat, latlng.lng, null, { centrar: false }); });
    cont.append(p, b);
    L.popup({ className: "globo-mover", autoPanPadding: [24, 24] }).setLatLng(latlng).setContent(cont).openOn(mapa);
    b.focus({ preventScroll: true });
  }
  $("#resultados-busqueda").addEventListener("click", (e) => {
    const b = e.target.closest(".direccion");
    if (!b) return;
    elegirPunto(parseFloat(b.dataset.lat), parseFloat(b.dataset.lon), bonita(b.dataset.dir));
    $("#resultados-busqueda").innerHTML = "";
    $("#q").value = "";
    $("#btn-simular").focus();
  });
  function usarUbicacion(boton) {
    if (!navigator.geolocation) return avisar("Tu navegador no permite obtener la ubicación.");
    boton.classList.add("ocupado");
    navigator.geolocation.getCurrentPosition(
      (p) => { boton.classList.remove("ocupado"); elegirPunto(p.coords.latitude, p.coords.longitude); },
      () => { boton.classList.remove("ocupado"); avisar("No pudimos obtener tu ubicación. Busca la dirección o toca el mapa."); },
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 60000 });
  }
  $("#btn-ubicacion").addEventListener("click", (e) => usarUbicacion(e.currentTarget));
  $("#btn-ubicacion-2").addEventListener("click", (e) => usarUbicacion(e.currentTarget));
  $("#btn-a-lugar").addEventListener("click", () => irA(2));

  /* ——— Paso 1: giro y escala ——— */
  const radios = $$('input[name="giro"]');
  function elegirGiro(codigo, { desplazar = false } = {}) {
    estado.giro = codigo;
    const r = radios.find((x) => x.value === codigo);
    if (r) { r.checked = true; if (desplazar) r.closest(".giro").scrollIntoView({ block: "center", behavior: reducirMovimiento ? "auto" : "smooth" }); }
    $$(".chip[data-giro]").forEach((c) => c.setAttribute("aria-pressed", String(c.dataset.giro === codigo)));
    $("#lugar-giro").textContent = codigo ? `Para tu negocio: ${cfg.giros[codigo] || ""}.` : "";
    actualizarAcciones();
    cambioDeConsulta();
  }
  radios.forEach((r) => r.addEventListener("change", () => elegirGiro(r.value)));
  $$(".chip[data-giro]").forEach((c) => {
    c.setAttribute("aria-pressed", "false");
    c.addEventListener("click", () => elegirGiro(c.dataset.giro, { desplazar: true }));
  });
  $$('input[name="escala"]').forEach((r) => r.addEventListener("change", () => { estado.escala = r.value; cambioDeConsulta(); }));
  const sinTildes = (t) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  function filtrarGiros(texto) {
    const q = sinTildes(texto.trim());
    let visibles = 0;
    $$("[data-grupo]").forEach((g) => {
      let enGrupo = 0;
      $$(".giro", g).forEach((l) => {
        const ok = !q || sinTildes(l.dataset.buscar).includes(q);
        l.hidden = !ok; if (ok) enGrupo++;
      });
      g.hidden = enGrupo === 0; visibles += enGrupo;
    });
    $("#sin-giros").hidden = visibles > 0;
  }
  // En teléfono, al escribir el negocio la hoja sube para ver las sugerencias sobre el teclado.
  $("#filtro-giro").addEventListener("focus", () => { if (!panelLateral()) altura("alta"); });
  $("#filtro-giro").addEventListener("input", (e) => {
    filtrarGiros(e.target.value);
    if (e.target.value.trim().length < 3) $("#sugerencias-giro").replaceChildren();
  });
  // Sugerencias del buscador: al elegir una se marca el giro y la lista vuelve a mostrarse completa.
  $("#sugerencias-giro").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sugerencia]");
    if (!b) return;
    const filtro = $("#filtro-giro");
    htmx.trigger(filtro, "htmx:abort");
    filtro.value = "";
    filtrarGiros("");
    $("#sugerencias-giro").replaceChildren();
    const nombre = b.querySelector(".sugerencia__nombre").textContent;
    elegirGiro(b.dataset.sugerencia, { desplazar: true });
    // El botón desaparece: el foco pasa al giro elegido para no perder la posición (teclado y lector de pantalla).
    const radio = radios.find((x) => x.value === b.dataset.sugerencia);
    if (radio) radio.focus({ preventScroll: true });
    anunciar(`Elegiste ${nombre}.`);
  });
  $("#btn-simular").addEventListener("click", () => simular());

  /* ——— Paso 3: informe ——— */
  function parametros() {
    const p = new URLSearchParams({ lat: estado.lat, lon: estado.lon, giro: estado.giro });
    if (estado.escala) p.set("escala", estado.escala);
    if (estado.frente) p.set("frente_via", estado.frente);
    if (cfg.diseno) p.set("diseno", cfg.diseno);
    return p;
  }
  function simular() {
    if (estado.lat === null || !estado.giro) return;
    const destino = $("#resultado");
    destino.replaceChildren($("#tpl-cargando").content.cloneNode(true));
    destino.setAttribute("aria-busy", "true");
    if (estado.paso !== 3) irA(3, { foco: false });
    actualizarURL();
    htmx.ajax("GET", `${cfg.urls.informe}?${parametros()}`, { target: "#resultado", swap: "innerHTML" })
      .catch(() => {});
  }
  document.body.addEventListener("htmx:afterSwap", (e) => {
    if (e.detail.target.id === "sugerencias-giro") {
      // Con sugerencias a la vista, el aviso de "ningún giro de la lista" sobra.
      const n = $$(".sugerencia", e.detail.target).length;
      if (n) $("#sin-giros").hidden = true;
      const hay = n || $("[data-sin-sugerencias]", e.detail.target) ? n : null;
      if (hay !== null && hay !== estado.sugerenciasAnunciadas) {  // solo cuando cambia el conteo
        anunciar(n === 1 ? "1 sugerencia de giro." : n ? `${n} sugerencias de giro.` : "Sin sugerencias de giro.");
      }
      estado.sugerenciasAnunciadas = hay;
      return;
    }
    if (e.detail.target.id === "resultados-busqueda") {
      $$(".direccion span", e.detail.target).forEach((s) => (s.textContent = bonita(s.textContent)));
      return;
    }
    if (e.detail.target.id !== "resultado") return;
    e.detail.target.setAttribute("aria-busy", "false");
    const pedida = new URL(e.detail.pathInfo.requestPath, location.origin).searchParams;
    estado.claveInforme = [+pedida.get("lat"), +pedida.get("lon"), pedida.get("giro"), pedida.get("escala") || "",
      pedida.get("frente_via") || ""].join("|");
    refrescarPasos();
    const opcion = estado.regimen && $(`[data-regimen-opcion][value="${CSS.escape(estado.regimen)}"]:not(:disabled)`, e.detail.target);
    if (opcion) { opcion.checked = true; mostrarRegimen(opcion.closest("[data-tramite]"), opcion.value); }
    dibujarComercio();
    animarCifras();
    const inf = $("#informe");
    if (inf) {
      const dir = $("[data-ficha-direccion]", inf);
      if (dir && estado.dir && !estado.dir.endsWith("…")) { $("span", dir).textContent = estado.dir; dir.hidden = false; }
      inf.focus({ preventScroll: true });
      anunciar(`Resultado: ${inf.querySelector(".veredicto__titulo").textContent}. ${inf.querySelector(".veredicto__giro").textContent}.`);
    }
    cuerpo.scrollTop = 0;
  });
  document.body.addEventListener("htmx:responseError", (e) => {
    if (!e.detail.target || e.detail.target.id !== "resultado") return;
    if (e.detail.xhr.status === 400) {
      estado.frente = "";
      errorInforme("La consulta no es válida. Vuelve a elegir el lugar y el negocio.", false);
    } else {
      errorInforme("El servidor no pudo generar el informe. Intenta de nuevo en unos minutos.", true);
    }
  });
  document.body.addEventListener("htmx:sendError", (e) => {
    if (e.detail.target && e.detail.target.id === "resultado") errorInforme("Sin conexión. Revisa tu internet e intenta de nuevo.", true);
  });
  function errorInforme(msg, reintentable) {
    const d = $("#resultado");
    d.setAttribute("aria-busy", "false");
    estado.claveInforme = null;
    d.innerHTML = '<div class="esperando" role="alert" tabindex="-1"><p><strong></strong></p></div>';
    d.querySelector("strong").textContent = msg;
    const b = document.createElement("button");
    b.type = "button"; b.className = "boton boton--primario";
    if (reintentable) { b.dataset.reintentar = ""; b.textContent = "Reintentar"; } else { b.dataset.ir = "1"; b.textContent = "Volver a empezar"; }
    d.firstElementChild.append(b);
    d.firstElementChild.focus();
    actualizarURL();
  }
  const anuncio = $("#anuncio");
  function anunciar(texto) { anuncio.textContent = ""; setTimeout(() => (anuncio.textContent = texto), 60); }
  // Documentos para Rentas: muestra el bloque del régimen elegido (microempresa familiar o patente comercial).
  // Al imprimir se abren todos los acordeones y después se dejan como estaban.
  let cerrados = [], pestanasOcultas = [];
  window.addEventListener("beforeprint", () => {
    cerrados = $$("#informe details:not([open])");
    cerrados.forEach((d) => (d.open = true));
    pestanasOcultas = $$("#informe [role=tabpanel][hidden]");
    pestanasOcultas.forEach((p) => (p.hidden = false));
    const url = $("#informe [data-impreso-url]");
    if (url) url.textContent = urlPublica();
  });
  window.addEventListener("afterprint", () => {
    cerrados.forEach((d) => (d.open = false)); cerrados = [];
    pestanasOcultas.forEach((p) => (p.hidden = true)); pestanasOcultas = [];
  });

  /* ——— Propuesta B: pestañas (patrón ARIA: flechas, Inicio y Fin) ——— */
  function elegirPestana(tab, { foco = false } = {}) {
    const lista = tab.closest("[role=tablist]");
    $$("[role=tab]", lista).forEach((t) => {
      const activa = t === tab;
      t.setAttribute("aria-selected", String(activa));
      t.tabIndex = activa ? 0 : -1;
      const panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !activa;
    });
    if (foco) tab.focus();
    const sup = lista.offsetTop - 8;
    if (cuerpo.scrollTop > sup) cuerpo.scrollTop = sup;
  }
  cuerpo.addEventListener("keydown", (e) => {
    const tab = e.target.closest("[role=tab]");
    if (!tab) return;
    const tabs = $$("[role=tab]", tab.closest("[role=tablist]"));
    const i = tabs.indexOf(tab);
    const destino = { ArrowRight: tabs[(i + 1) % tabs.length], ArrowLeft: tabs[(i - 1 + tabs.length) % tabs.length],
                      Home: tabs[0], End: tabs[tabs.length - 1] }[e.key];
    if (destino) { e.preventDefault(); elegirPestana(destino, { foco: true }); }
  });
  function mostrarRegimen(raiz, codigo) {
    $$("[data-regimen-panel]", raiz).forEach((p) => (p.hidden = p.dataset.regimenPanel !== codigo));
    $$("#informe [data-conteo-regimen]").forEach((n) => (n.hidden = n.dataset.conteoRegimen !== codigo));
  }
  cuerpo.addEventListener("change", (e) => {
    const r = e.target.closest("[data-regimen-opcion]");
    if (!r) return;
    estado.regimen = r.value;
    mostrarRegimen(r.closest("[data-tramite]"), r.value);
    const panel = $(`[data-regimen-panel="${CSS.escape(r.value)}"]`, r.closest("[data-tramite]"));
    if (panel) anunciar(`Documentos para ${panel.querySelector(".tramite__titulo").textContent}.`);
  });
  cuerpo.addEventListener("click", (e) => {
    const f = e.target.closest("[data-frente]");
    if (f) { estado.frente = f.dataset.frente; simular(); return; }
    // Ficha del lugar: otro giro en el mismo punto (mismo frente y escala declarados).
    const tab = e.target.closest("[role=tab]");
    if (tab) { elegirPestana(tab); return; }
    const sig = e.target.closest("[data-ir-pestana]");
    if (sig) { const t = document.getElementById(sig.dataset.irPestana); if (t) elegirPestana(t, { foco: true }); return; }
    // Propuesta A: el resumen abre su sección y la lleva arriba.
    const sec = e.target.closest("[data-abrir-seccion]");
    if (sec) {
      const d = document.getElementById(sec.dataset.abrirSeccion);
      if (d) {
        d.open = true;
        cuerpo.scrollTo({ top: d.offsetTop - 8, behavior: reducirMovimiento ? "auto" : "smooth" });
        $("summary", d).focus({ preventScroll: true });
      }
      return;
    }
    const g = e.target.closest("[data-cambiar-giro]");
    if (g && radios.some((r) => r.value === g.dataset.cambiarGiro)) { elegirGiro(g.dataset.cambiarGiro); simular(); return; }
    if (e.target.closest("[data-reintentar]")) { simular(); return; }
    if (e.target.closest("[data-compartir]")) { compartir(); return; }
    if (e.target.closest("[data-imprimir]")) { window.print(); return; }
    const fb = e.target.closest("[data-filtro-patentes] [data-categoria]");
    if (fb) {
      const k = fb.dataset.categoria;
      categoriasVisibles();
      estado.categorias[k] = !estado.categorias[k];
      fb.setAttribute("aria-pressed", String(estado.categorias[k]));
      dibujarComercio();
      return;
    }
    const s = e.target.closest(".similar");
    if (s) { const ll = [parseFloat(s.dataset.lat), parseFloat(s.dataset.lon)]; centrarEn(ll, 18); if (!panelLateral()) altura("baja"); }
  });

  // Íconos del comercio cercano: color = tipo de patente, dibujo = rubro aproximado. Área táctil de 44 px.
  let marcadoresComercio = [];
  const ICONO_FAMILIA = {};
  function iconoPatente(p) {
    const casa = p.c === "mef" ? '<span class="marca__casa"><svg><use href="#i-r-casa"/></svg></span>' : "";
    return L.divIcon({
      className: "marca-toque", iconSize: [44, 44], iconAnchor: [22, 22], popupAnchor: [0, -18],
      html: `<span class="marca marca--${p.c}${p.s ? " marca--similar" : ""}"><svg><use href="#${ICONO_FAMILIA[p.f] || "i-r-bolsa"}"/></svg>${casa}</span>`,
    });
  }
  function categoriasVisibles() {
    const botones = $$("[data-filtro-patentes] [data-categoria]");
    if (!estado.categorias) {
      estado.categorias = {};
      botones.forEach((b) => (estado.categorias[b.dataset.categoria] = b.getAttribute("aria-pressed") === "true"));
    }
    // Categorías nuevas (otro punto) toman su valor inicial; las ya elegidas se respetan.
    botones.forEach((b) => {
      const k = b.dataset.categoria;
      if (!(k in estado.categorias)) estado.categorias[k] = b.getAttribute("aria-pressed") === "true";
      b.setAttribute("aria-pressed", String(estado.categorias[k]));
    });
    return estado.categorias;
  }
  function limpiarComercio() {
    capaComercio.clearLayers();
    marcadoresComercio = [];
  }
  function dibujarComercio() {
    capaComercio.clearLayers();
    marcadoresComercio = [];
    const nodo = $("#puntos-comercio");
    if (!nodo) return;
    const { puntos, familias } = JSON.parse(nodo.textContent);
    familias.forEach((f) => (ICONO_FAMILIA[f.codigo] = f.icono));
    const nombres = Object.fromEntries($$("[data-filtro-patentes] [data-categoria]").map((b) => [b.dataset.categoria, b.dataset.nombre]));
    const visibles = categoriasVisibles();
    marcadoresComercio = puntos.map((p) => {
      const m = L.marker([p.lat, p.lon], { similar: p.s, categoria: p.c, keyboard: false, icon: iconoPatente(p), riseOnHover: true,
                                            zIndexOffset: p.s ? 500 : 0 });
      const cont = document.createElement("div");
      cont.className = "popup-patente";
      const a = document.createElement("strong"); a.textContent = p.a.charAt(0) + p.a.slice(1).toLowerCase();
      const t = document.createElement("span"); t.className = "popup-patente__tipo"; t.textContent = nombres[p.c] || "";
      const d = document.createElement("span"); d.textContent = p.d;
      cont.append(a, t, d);
      m.bindPopup(cont, { autoPanPadding: [24, 24] });
      return m;
    });
    const mostrar = marcadoresComercio.filter((m) => visibles[m.options.categoria] !== false);
    capaComercio.addLayers(mostrar);
    setTimeout(ordenarRotulos, 350);  // las marcas recién dibujadas también ocupan lugar
  }
  // Toque cerca de un ícono o grupo (hasta 28 px): se abre ese ícono en vez de mover el punto elegido.
  function marcaCercana(puntoPantalla, tolerancia = 28) {
    let mejor = null, dist = tolerancia;
    marcadoresComercio.forEach((m) => {
      if (!capaComercio.hasLayer(m)) return;
      const vis = capaComercio.getVisibleParent(m);
      if (!vis) return;
      const d = mapa.latLngToContainerPoint(vis.getLatLng()).distanceTo(puntoPantalla);
      if (d < dist) { dist = d; mejor = vis; }
    });
    return mejor;
  }
  function abrirMarca(vis) {
    if (vis.getChildCount) {  // grupo: acercar o abrir en abanico
      if (mapa.getZoom() >= mapa.getMaxZoom() - 1) vis.spiderfy(); else vis.zoomToBounds({ padding: [40, 40] });
    } else vis.openPopup();
  }
  function animarCifras() {
    if (reducirMovimiento) return;
    $$("[data-contar]").forEach((el) => {
      const fin = Number(el.dataset.contar);
      const t0 = performance.now();
      const paso = (t) => {
        const k = Math.min(1, (t - t0) / 700);
        el.textContent = Math.round(fin * (1 - Math.pow(1 - k, 3)));
        if (k < 1) requestAnimationFrame(paso);
      };
      requestAnimationFrame(paso);
    });
  }

  /* ——— Estado en la URL (compartir y volver) ——— */
  function actualizarURL() {
    if (restaurando) return;
    const p = new URLSearchParams();
    if (estado.lat !== null) { p.set("lat", estado.lat); p.set("lon", estado.lon); }
    if (estado.giro) p.set("giro", estado.giro);
    if (estado.escala) p.set("escala", estado.escala);
    if (estado.frente) p.set("frente_via", estado.frente);
    if (cfg.diseno) p.set("diseno", cfg.diseno);
    history.replaceState({ paso: estado.paso }, "", p.toString() ? `?${p}` : location.pathname);
  }
  function urlPublica() {
    const u = new URL(location.href);
    u.searchParams.delete("diseno");
    return u.toString();
  }
  async function compartir() {
    const datos = { title: "Radar Maipú", text: `Simulación: ${cfg.giros[estado.giro] || ""} en ${estado.dir || "Maipú"}`, url: urlPublica() };
    try {
      if (navigator.share) await navigator.share(datos);
      else { await navigator.clipboard.writeText(datos.url); avisar("Enlace copiado. Puedes pegarlo donde quieras."); }
    } catch { /* el usuario canceló */ }
  }

  $$("[data-diseno-propuesta]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const p = new URLSearchParams(location.search);
    p.set("diseno", a.dataset.disenoPropuesta);
    location.search = p.toString();
  }));

  /* ——— Avisos breves ——— */
  let tostada;
  function avisar(texto) {
    if (!tostada) {
      tostada = document.createElement("div");
      tostada.className = "tostada";
      tostada.setAttribute("role", "status");
      tostada.style.cssText = "position:fixed;left:50%;top:calc(80px + env(safe-area-inset-top,0px));transform:translateX(-50%);z-index:1500;background:#10174A;color:#fff;padding:12px 18px;border-radius:14px;box-shadow:0 18px 48px rgb(16 23 74/.3);max-width:calc(100vw - 32px);font-size:.9rem;transition:opacity .2s";
      document.body.append(tostada);
    }
    tostada.textContent = texto; tostada.style.opacity = "1";
    clearTimeout(tostada._t); tostada._t = setTimeout(() => (tostada.style.opacity = "0"), 4200);
  }

  /* ——— Diálogos ——— */
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-abrir]");
    if (b) $(`#${b.dataset.abrir}`).showModal();
  });
  $$("dialog").forEach((d) => d.addEventListener("click", (e) => { if (e.target === d) d.close(); }));

  /* ——— PWA ——— */
  $(".buscador").addEventListener("submit", (e) => e.preventDefault());
  // En desarrollo los estáticos no llevan hash: el service worker serviría versiones viejas.
  if ("serviceWorker" in navigator && !cfg.debug) addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  let instalacion = null;
  addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); instalacion = e; $("#btn-instalar").hidden = false; });
  $("#btn-instalar").addEventListener("click", async () => {
    if (!instalacion) return;
    instalacion.prompt();
    await instalacion.userChoice;
    instalacion = null; $("#btn-instalar").hidden = true;
  });

  /* ——— Arranque: restaurar desde la URL ——— */
  detalleMunicipal();
  const q = new URLSearchParams(location.search);
  const lat = parseFloat(q.get("lat")), lon = parseFloat(q.get("lon"));
  if (q.get("escala")) {
    const r = $(`input[name="escala"][value="${CSS.escape(q.get("escala"))}"]`);
    if (r) { r.checked = true; estado.escala = r.value; }
  }
  const frenteURL = /^[A-Za-z0-9._-]{1,20}$/.test(q.get("frente_via") || "") ? q.get("frente_via") : "";
  if (q.get("giro") && radios.some((r) => r.value === q.get("giro"))) elegirGiro(q.get("giro"));
  if (Number.isFinite(lat) && Number.isFinite(lon)) {
    elegirPunto(lat, lon);
    estado.frente = frenteURL;
    if (estado.giro && estado.lat !== null) { irA(3, { foco: false, historial: false }); simular(); } else irA(estado.giro ? 2 : 1, { foco: false, historial: false });
  } else {
    irA(estado.giro ? 2 : 1, { foco: false, historial: false });
  }
  actualizarURL();
})();
