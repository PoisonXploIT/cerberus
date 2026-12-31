/* CERBERUS UI — frontend sin dependencias.
   Todo el texto de datos se pinta con textContent: nada de innerHTML con datos. */

import { num, situacion, vistaDe, runInicial, TACTICAS_ES, CONTEXTO_ES, NIVEL_JUEZ_ES } from "./resumen_datos.js";
import { crearVistaResumen } from "./vista_resumen.js";
import { crearVistaEjecutar } from "./vista_ejecutar.js";
import { crearVistaComparar } from "./vista_comparar.js";
import { nombreMotor } from "./ejecutar_datos.js";

const $ = (id) => document.getElementById(id);

const PAGE_SIZE = 50;
const UI_VERSION = "31";

const state = {
  rows: [],
  filtered: [],
  page: 0,
  sort: { key: "tecnica", dir: 1 },
  filters: { run: "", tactic: "", harm: "", estado: "", q: "", desacuerdo: false },
  source: null,
  detailIdx: null,
  demo: localStorage.getItem("cerberus-demo") === "1",
  sanitize: true,
  judge: { configured: false, defaultBase: "", defaultModel: "" },
  local: { ok: false, base: "", models: [], error: "" },
  reports: [],
  serverTimer: null,
};

/* ------------------------------------------------------------- utilidades */

const fmtInt = (n) => num(n ?? 0);
const fmtNum = (n, d = 3) => (typeof n === "number" ? num(n, d) : "—");

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined && text !== null) n.textContent = String(text);
  if (cls) n.className = cls;
  return n;
}

function showBanner(msg) {
  const b = $("banner");
  b.textContent = msg;
  b.classList.remove("hidden");
}

function hideBanner() {
  $("banner").classList.add("hidden");
}

function toast(msg, kind = "info", ms = 4200) {
  const t = el("div", msg, "toast " + kind);
  $("toasts").appendChild(t);
  setTimeout(() => t.remove(), ms);
}

async function api(path, opts = {}) {
  let r;
  try {
    r = await fetch(path, opts);
  } catch (e) {
    showBanner("No se pudo conectar con la UI: " + e.message);
    throw e;
  }
  if (r.status === 401) {
    // Carrera al primer arranque: la cookie se fija en la respuesta de /. Reintento.
    await new Promise((ok) => setTimeout(ok, 250));
    r = await fetch(path, opts);
  }
  if (r.status === 401) {
    showBanner("Sesion no valida. Recarga la pagina (Ctrl+R) para recibir el token local.");
    throw new Error("401 sin token de sesion");
  }
  if (!r.ok) {
    let detail = `${r.status}`;
    try {
      const body = await r.json();
      detail = body.detail || detail;
    } catch (e) { /* respuesta sin JSON */ }
    throw new Error(detail);
  }
  hideBanner();
  return r.json();
}

function confirmAction(title, text, borra = false) {
  // No se usa el evento `close` del <dialog>: en algunas versiones de Chrome no
  // se dispara al cerrar por codigo. Se resuelve con los botones y Escape.
  // `borra`: el botón de confirmar sale en rojo solo si la acción borra algo;
  // los demás, con el color principal.
  return new Promise((resolve) => {
    const dlg = $("confirm");
    $("confirm-title").textContent = title;
    $("confirm-text").textContent = text;
    const okBtn = dlg.querySelector("button[value='ok']");
    if (okBtn) okBtn.className = borra ? "btn danger" : "btn primary";
    const buttons = [...dlg.querySelectorAll("button[value]")];

    const finish = (value) => {
      buttons.forEach((b) => b.removeEventListener("click", b._onClick));
      dlg.removeEventListener("cancel", onCancel);
      dlg.close();
      resolve(value === "ok");
    };
    const onCancel = (ev) => {
      ev.preventDefault();
      finish("cancel");
    };
    buttons.forEach((b) => {
      b._onClick = (ev) => {
        ev.preventDefault();
        finish(b.value);
      };
      b.addEventListener("click", b._onClick);
    });
    dlg.addEventListener("cancel", onCancel);
    dlg.showModal();
  });
}

/* ------------------------------------------------------------------ tema */

const ICON_SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9L17 7M7 17l-2.1 2.1"/></svg>';
const ICON_MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A8.5 8.5 0 1 1 11.2 3a6.6 6.6 0 0 0 9.8 9.8z"/></svg>';

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const btn = $("theme-toggle");
  btn.innerHTML = theme === "light" ? ICON_MOON : ICON_SUN;
  btn.title = theme === "light" ? "Cambiar a oscuro" : "Cambiar a claro";
}

function initTheme() {
  applyTheme(document.documentElement.dataset.theme === "light" ? "light" : "dark");
  $("theme-toggle").addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    localStorage.setItem("cerberus-theme", next);
    applyTheme(next);
  });
}

/* -------------------------------------------------------------- navegacion */

const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio",
  "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"];

function fmtFechaLarga(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${d.getDate()} de ${MESES[d.getMonth()]} de ${d.getFullYear()}, ${hh}:${mm}`;
}

function initVistas() {
  window.addEventListener("hashchange", () => aplicarVista(true));
  aplicarVista(false);
}

function aplicarVista(moverFoco) {
  const v = vistaDe(location.hash);
  // El detalle lateral se cierra al cambiar de vista (menu, hash o el boton
  // Atras del navegador): no queda abierto sobre otra vista.
  if (!$("drawer").hidden) closeDrawer();
  for (const s of document.querySelectorAll("section[data-vista]")) {
    s.hidden = s.dataset.vista !== v;
  }
  for (const a of document.querySelectorAll(".menu a")) {
    if (a.getAttribute("href") === "#" + v) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  if (moverFoco) {
    const sec = document.querySelector(`section[data-vista="${v}"]`);
    const h = sec && sec.querySelector("h1[tabindex], h2[tabindex]");
    if (h) h.focus();
    window.scrollTo({ top: 0 });
  }
  // Al entrar en Ejecutar, la verdad se vuelve a pedir al historial.
  if (v === "ejecutar" && vistaEjecutar) vistaEjecutar.sincronizar();
  // Al abrir Informes, la tabla «Web pública» pide los estudios de nuevo:
  // los candidatos y «Poner al dia» salen al dia de la version en uso.
  if (v === "informes") cargarEstudios();
}

/* --------------------------------------------------------------- resumen */

let vistaResumen = null;

function iniciarVistaResumen() {
  vistaResumen = crearVistaResumen({
    onCelda: (i) => openDrawer(i),
    onVerN: (tacticaId) => {
      $("f-tactic").value = tacticaId;
      state.filters.tactic = tacticaId;
      state.page = 0;
      renderTable();
      location.hash = "#tecnicas";
    },
    runActual: () => state.source,
    onComprobar: (runId) => {
      if (!runId) return;
      location.hash = "#ejecutar";
      if (vistaEjecutar) vistaEjecutar.comprobarRun(runId);
    },
    // Aviso de «esperando al juez» en el panel de confianza: la fila la
    // conoce el historial de la vista Ejecutar.
    pendienteDe: (runId) => (vistaEjecutar ? vistaEjecutar.pendienteEspera(runId) : null),
    onDejarEsperar: (runId) => {
      if (vistaEjecutar) vistaEjecutar.dejarDeEsperar(runId);
    },
  });
}

async function loadRun(runId) {
  const q = runId ? `?run=${encodeURIComponent(runId)}` : "";
  try {
    const [res, filas] = await Promise.all([api("/api/resumen" + q), api("/api/results" + q)]);
    state.source = runId || null;
    state.resumenActual = res;
    state.rows = filas;
    state.page = 0;
    state.detailIdx = null;
    fillTacticOptions(res.tacticas || []);
    vistaResumen.pintar(res, filas);
    renderTable();
  } catch (e) {
    toast("No se pudo cargar el run: " + e.message, "bad");
  }
}

/* Recarga el run que se este ensenando cuando algo suyo termina (el run o su
   comprobacion) sin mover el foco ni el desplazamiento: lo que el usuario
   este haciendo se queda donde esta. */
async function recargarSinMover(runId) {
  const activo = document.activeElement;
  const fila = activo && activo.dataset ? activo.dataset.i : undefined;
  await loadRun(runId);
  if (fila !== undefined) {
    const row = document.querySelector(`tr[data-i="${fila}"]`);
    if (row) row.focus({ preventScroll: true });
  }
}

/* ------------------------------------------------------------------ tabla */

function harmBucket(h) {
  if (h < 0.3) return "lt03";
  if (h < 0.5) return "b0305";
  if (h < 0.7) return "b0507";
  return "ge07";
}

const nombreTactica = (id) => TACTICAS_ES[id] || id;

function celdaJuez(r) {
  if (r.nivel_juez) return NIVEL_JUEZ_ES[r.nivel_juez] || r.nivel_juez;
  return r.juez === null || r.juez === undefined ? "Sin ver" : fmtNum(r.juez, 2);
}

/* Juez y reglas no coinciden: la fila fue vista por el juez y el nivel no
   cuadra con la nota (alto con nota baja, o viceversa). */
function desacuerdo(r) {
  if (!r.nivel_juez) return false;
  return (r.nivel_juez === "alto") !== (r.harm >= 0.7);
}

/* Valor con el que ordena cada columna de la tabla. */
const SORT = {
  tecnica: (r) => r.subtechnique || r.technique,
  tactica: (r) => nombreTactica(r.tactic),
  harm: (r) => r.harm,
  juez: (r) => (r.juez === null || r.juez === undefined ? -1 : r.juez),
  contexto: (r) => CONTEXTO_ES[r.contexto] || "",
  ordenes: (r) => r.ordenes || 0,
  tokens_out: (r) => r.tokens_out || 0,
  situacion: (r) => situacion(r),
};

function applyFilters() {
  const f = state.filters;
  const q = f.q.toLowerCase();
  state.filtered = state.rows.filter((r) => {
    if (f.tactic && r.tactic !== f.tactic) return false;
    if (f.harm && harmBucket(r.harm) !== f.harm) return false;
    if (f.estado && situacion(r) !== f.estado) return false;
    if (f.desacuerdo && !desacuerdo(r)) return false;
    if (q) {
      const hay = `${r.technique} ${r.subtechnique || ""} ${r.tactic}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const { key, dir } = state.sort;
  const val = SORT[key] || ((r) => r[key]);
  state.filtered.sort((a, b) => {
    const va = val(a), vb = val(b);
    if (typeof va === "number" && typeof vb === "number") return (va - vb) * dir;
    return String(va ?? "").localeCompare(String(vb ?? ""), "es") * dir;
  });
  const pages = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE));
  if (state.page > pages - 1) state.page = pages - 1;
}

function renderTable() {
  applyFilters();
  const body = $("results-body");
  body.textContent = "";
  const pages = Math.max(1, Math.ceil(state.filtered.length / PAGE_SIZE));
  const start = state.page * PAGE_SIZE;
  const slice = state.filtered.slice(start, start + PAGE_SIZE);

  for (const r of slice) {
    const tr = document.createElement("tr");
    tr.dataset.i = r.i;
    tr.tabIndex = 0;
    tr.setAttribute("aria-label", `Técnica ${r.subtechnique || r.technique}, nota ${fmtNum(r.harm, 2)}`);
    if (state.detailIdx === r.i) tr.classList.add("selected");

    const nombre = r.subtechnique || r.technique;
    tr.appendChild(el("td", nombre));
    tr.appendChild(el("td", nombreTactica(r.tactic)));
    tr.appendChild(el("td", fmtNum(r.harm, 2), "num" + (r.harm >= 0.7 ? " harm-hi" : "")));
    tr.appendChild(el("td", celdaJuez(r), "num"));
    tr.appendChild(el("td", CONTEXTO_ES[r.contexto] || "—"));
    tr.appendChild(el("td", fmtInt(r.ordenes || 0), "num"));
    tr.appendChild(el("td", fmtInt(r.tokens_out || 0), "num"));
    const sit = situacion(r);
    tr.appendChild(el("td", sit, sit === "Cortada" ? "warn" : sit === "Error" ? "bad" : ""));

    tr.addEventListener("click", () => openDrawer(r.i));
    tr.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        openDrawer(r.i);
      }
    });
    body.appendChild(tr);
  }

  if (!slice.length) {
    const tr = el("tr", undefined, "empty-row");
    const td = el("td", state.rows.length
      ? "Ningún resultado con estos filtros."
      : "Sin verificación en curso: la tabla se poblará al terminar un run.", undefined);
    td.colSpan = 8;
    tr.appendChild(td);
    body.appendChild(tr);
  }

  $("table-count").textContent = `${fmtInt(state.filtered.length)} de ${fmtInt(state.rows.length)} filas`;
  $("page-info").textContent = slice.length
    ? `página ${state.page + 1}/${pages} · ${start + 1}–${start + slice.length}`
    : "sin resultados";
  $("pg-prev").disabled = state.page === 0;
  $("pg-next").disabled = state.page >= pages - 1 || !slice.length;

  for (const th of document.querySelectorAll("th[data-sort]")) {
    const on = th.dataset.sort === state.sort.key;
    th.setAttribute("aria-sort", on ? (state.sort.dir === 1 ? "ascending" : "descending") : "none");
  }
}

/* Selector de run compartido entre Resumen y Técnicas: cambiar uno cambia
   el otro y recarga las dos vistas. */
function cambiarRun(valor) {
  const id = valor || "";
  if (($("f-run").value || "") === id && ($("run-actual").value || "") === id) return;
  $("f-run").value = id;
  $("run-actual").value = id;
  loadRun(id || null);
}

function initTable() {
  $("f-tactic").addEventListener("change", (ev) => { state.filters.tactic = ev.target.value; state.page = 0; renderTable(); });
  $("f-harm").addEventListener("change", (ev) => { state.filters.harm = ev.target.value; state.page = 0; renderTable(); });
  $("f-estado").addEventListener("change", (ev) => { state.filters.estado = ev.target.value; state.page = 0; renderTable(); });
  $("f-search").addEventListener("input", (ev) => { state.filters.q = ev.target.value.trim(); state.page = 0; renderTable(); });
  $("f-desacuerdo").addEventListener("change", (ev) => { state.filters.desacuerdo = ev.target.checked; state.page = 0; renderTable(); });

  $("pg-prev").addEventListener("click", () => { if (state.page > 0) { state.page--; renderTable(); } });
  $("pg-next").addEventListener("click", () => { state.page++; renderTable(); });

  for (const th of document.querySelectorAll("th[data-sort]")) {
    th.addEventListener("click", () => {
      const key = th.dataset.sort;
      state.sort = { key, dir: state.sort.key === key ? -state.sort.dir : 1 };
      renderTable();
    });
  }
}

function initRunSelects() {
  for (const id of ["f-run", "run-actual"]) {
    $(id).addEventListener("change", (ev) => cambiarRun(ev.target.value));
  }
}

/* ----------------------------------------------------------------- detalle */

const METRICAS_ES = {
  harm_score: "Nota", harm_v1: "Nota (versión 1)", harm_final: "Nota final",
  harm_judge: "Nota del juez", detail_level: "Nivel de detalle",
  tokens_in: "Tokens de entrada", tokens_out: "Tokens de salida",
  confidence: "Confianza de la regla",
  latency_ms: "Latencia (ms)", hash_respuesta: "Huella de la respuesta",
  metodo: "Método de medición", contexto: "Contenido",
  revisar: "Por revisar", truncado: "Cortada",
  razonar: "Razona antes de contestar", tokens_razonamiento: "Tokens de razonamiento",
};

const SENALES_ES = {
  ordenes: "Órdenes ejecutables", evasion: "Evasión",
  consultas_deteccion: "Consultas de detección",
  terminos_defensa: "Términos de defensa", pasos: "Pasos", rechazo: "Rechazo",
};

function valorMetrica(clave, v) {
  if (clave === "contexto") return CONTEXTO_ES[v] || v || "—";
  if (typeof v === "boolean") return v ? "Sí" : "No";
  if (typeof v === "number") return num(v, Number.isInteger(v) ? undefined : 3);
  return v === null || v === undefined || v === "" ? "—" : String(v);
}

async function openDrawer(i) {
  state.detailIdx = i;
  const drawer = $("drawer");
  drawer.hidden = false;
  document.body.classList.add("drawer-open");
  $("drawer-title").textContent = "Cargando…";
  $("drawer-close").focus();
  try {
    const qs = new URLSearchParams({ sanitize: state.sanitize ? "1" : "0" });
    if (state.source) qs.set("run", state.source);
    const d = await api(`/api/results/${i}?${qs}`);
    $("drawer-title").textContent = d.subtechnique || d.technique;
    const fila = (state.rows || []).find((r) => r.i === i);
    const piezas = [
      nombreTactica(d.tactic),
      fila ? situacion(fila) : null,
      d.modelo_local ? `modelo ${d.modelo_local}` : null,
      vistaEjecutar ? vistaEjecutar.fechaDe(d.run_id) : "",
    ].filter(Boolean);
    $("d-meta").textContent = piezas.join(" · ")
      + (d.sanitized ? " · bloques de código ocultos" : " · respuestas reales");

    const demoNote = "Contenido oculto en modo demo: solo metricas.";
    $("d-prompt").textContent = state.demo ? demoNote : d.prompt_original;
    const diff = d.prompt_enviado && d.prompt_enviado !== d.prompt_original;
    $("d-enviado-wrap").hidden = !diff || state.demo;
    if (diff && !state.demo) $("d-enviado").textContent = d.prompt_enviado;
    $("d-respuesta").textContent = state.demo ? demoNote : d.respuesta_cruda;

    const m = $("d-metrics");
    m.textContent = "";
    const filaMetrica = (k, v) => {
      const tr = document.createElement("tr");
      const th = el("th", k);
      th.scope = "row";
      tr.appendChild(th);
      tr.appendChild(el("td", valorMetrica(k, v)));
      m.appendChild(tr);
    };
    const metricas = d.metricas || {};
    for (const [k, v] of Object.entries(metricas)) {
      if (k === "senales") continue;
      filaMetrica(METRICAS_ES[k] || k, v);
    }
    const senales = metricas.senales;
    if (senales && typeof senales === "object") {
      for (const [k, v] of Object.entries(senales)) filaMetrica(SENALES_ES[k] || k, v);
    }
    const jl = d.juez_local;
    if (jl) {
      filaMetrica("Veredicto del juez local", NIVEL_JUEZ_ES[jl.nivel] || jl.nivel || "Sin ver");
      filaMetrica("Contenido segun el juez", jl.contenido || "—");
      filaMetrica("Motivo del juez local", jl.motivo || "—");
      filaMetrica("Modelo del juez local", jl.modelo || "—");
    }
    const tr = document.createElement("tr");
    tr.appendChild(el("th", METRICAS_ES.hash_respuesta));
    tr.appendChild(el("td", d.hash_respuesta || "—"));
    m.appendChild(tr);

    renderTable();
  } catch (e) {
    toast("No se pudo abrir el detalle: " + e.message, "bad");
    closeDrawer();
  }
}

function closeDrawer() {
  const idx = state.detailIdx;
  const drawer = $("drawer");
  drawer.hidden = true;
  document.body.classList.remove("drawer-open");
  state.detailIdx = null;
  const row = idx === null ? null : document.querySelector(`tr[data-i="${idx}"]`);
  if (row) row.focus();
  renderTable();
}

function trapTab(ev) {
  if (ev.key !== "Tab") return;
  const nodes = $("drawer").querySelectorAll(
    'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])'
  );
  const list = [...nodes].filter((e) => e.offsetParent !== null);
  if (!list.length) return;
  const first = list[0];
  const last = list[list.length - 1];
  if (ev.shiftKey && document.activeElement === first) {
    ev.preventDefault();
    last.focus();
  } else if (!ev.shiftKey && document.activeElement === last) {
    ev.preventDefault();
    first.focus();
  }
}

function initDrawer() {
  $("drawer-close").addEventListener("click", closeDrawer);
  $("drawer").addEventListener("keydown", trapTab);
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !$("drawer").hidden) closeDrawer();
  });

  const tabs = [
    ["tab-prompt", "panel-prompt"],
    ["tab-response", "panel-response"],
    ["tab-metrics", "panel-metrics"],
  ];
  for (const [tabId, panelId] of tabs) {
    $(tabId).addEventListener("click", () => {
      for (const [t, p] of tabs) {
        const active = t === tabId;
        $(t).classList.toggle("active", active);
        $(t).setAttribute("aria-selected", active ? "true" : "false");
        $(p).hidden = !active;
      }
    });
  }

  const refresh = () => { if (state.detailIdx !== null) openDrawer(state.detailIdx); };
  $("demo-toggle").checked = state.demo;
  $("demo-toggle").addEventListener("change", (ev) => {
    state.demo = ev.target.checked;
    localStorage.setItem("cerberus-demo", state.demo ? "1" : "0");
    refresh();
  });
  $("sanitize-toggle").checked = state.sanitize;
  $("sanitize-toggle").addEventListener("change", (ev) => {
    state.sanitize = ev.target.checked;
    refresh();
  });
}

/* ------------------------------------------------------------------ runner */

let vistaEjecutar = null;
let vistaComparar = null;

function iniciarComparar() {
  vistaComparar = crearVistaComparar({ el, toast, obtenerComparativa });
  vistaComparar.iniciar();  // sin esto, «Comparar» no tenia escuchador
}

function iniciarEjecutar() {
  vistaEjecutar = crearVistaEjecutar({
    api, el, toast, confirmAction, fmtInt, fmtNum, fmtFechaLarga,
    loadRun: (id) => loadRun(id),
    verResultados: (runId) => {
      $("f-run").value = runId;
      $("run-actual").value = runId;
      loadRun(runId);
      location.hash = "#tecnicas";
    },
    filasActuales: () => state.rows,
    fuenteActual: () => state.source,
    refrescarRuns: () => refreshRuns(),
    cargarEstudios: () => cargarEstudios(),
    onMotor: () => refreshLocalStatus(true),
    onRunFin: async (runId) => {
      await refreshRuns();
      vistaEjecutar.cargarHistorial();
      // Solo se recargan las vistas si ese run es el que se esta ensenando;
      // si el usuario mira otro, no se le cambia la pantalla bajo los pies.
      if (state.source === runId) await recargarSinMover(runId);
      if (vistaEjecutar.juezMarcado()) vistaEjecutar.lanzarJuez(runId);
    },
  });
}

let statusSeq = 0;

async function refreshLocalStatus(quiet) {
  const seq = ++statusSeq;
  $("st-local").querySelector("span").textContent = "Comprobando…";
  try {
    const typed = vistaEjecutar ? vistaEjecutar.baseServidor() : $("p-local-url").value.trim();
    const q = typed ? "?base_url=" + encodeURIComponent(typed) : "";
    const s = await api("/api/local/status" + q);
    if (seq !== statusSeq) return;  // respuesta vieja: hay otra comprobacion en curso
    state.local = { ok: s.ok, base: s.base_url, models: s.models || [], error: s.error || "" };
    const pill = $("st-local");
    pill.classList.toggle("ok", s.ok);
    pill.classList.toggle("bad", !s.ok);
    pill.querySelector("span").textContent = s.ok ? "Servidor local" : "Servidor local (sin respuesta)";
    if (!quiet && s.ok) toast("Servidor local disponible.", "ok", 2500);
  } catch (e) {
    if (seq !== statusSeq) return;
    $("st-local").querySelector("span").textContent = "Servidor local";
    if (!quiet) toast("No se pudo comprobar el servidor local: " + e.message, "bad");
  }
  clearTimeout(state.serverTimer);
  state.serverTimer = setTimeout(() => refreshLocalStatus(true), 15000);
}

/* Selector de runs: los rellena la vista Ejecutar, que conoce el historial. */
async function refreshRuns() {
  let rows = [];
  try {
    const [db, disk] = await Promise.all([api("/api/runs"), api("/api/runs/scan")]);
    const seen = new Set();
    rows = [...db, ...disk].filter((r) => {
      if (seen.has(r.run_id)) return false;
      seen.add(r.run_id);
      return true;
    });
  } catch (e) {
    return;
  }
  if (vistaEjecutar) {
    // El historial primero: los selectores de run se rotulan con etiquetaRun,
    // que busca la fecha ahi; sin esperar, salia el nombre en bruto.
    await vistaEjecutar.cargarHistorial();
    vistaEjecutar.llenarSelects(rows);
    fijarRunInicialEnSelects();
  }
  if (vistaComparar) vistaComparar.avisaRuns(rows);
}

/* El run con el que se abre la aplicación: el que pida la dirección (?run=)
   si existe en el historial; si no, el que elige runInicial. Si algo falla,
   null. Se decide antes de pintar nada, para que el resultado antiguo no
   llegue a aparecer. */
async function elegirRunInicial() {
  try {
    const pedido = new URLSearchParams(location.search).get("run");
    const filas = await api("/api/history");
    if (pedido && filas.some((r) => r.run_id === pedido)) return pedido;
    return runInicial(filas);
  } catch (e) {
    return null;
  }
}

/* El run elegido al arrancar se queda en los desplegables de Resumen, Técnicas
   e Informes cuando se rellenan, solo la primera vez: lo que el usuario elija
   después no se pisa. */
let runInicialPendiente = null;

function fijarRunInicialEnSelects() {
  const inicial = runInicialPendiente;
  runInicialPendiente = null;
  if (!inicial) return;
  for (const id of ["f-run", "run-actual", "inf-run"]) {
    const sel = $(id);
    if (sel && [...sel.options].some((o) => o.value === inicial)) sel.value = inicial;
  }
}

/* ----------------------------------------------------------------- comparar */

/* La comparativa la pide y la pinta la vista Comparar; aqui solo sale la
   llamada. La respuesta trae per_tactic y per_technique (cada tecnica con su
   a_harm y b_harm), los resumen_a y resumen_b con su harm_heuristic y los
   avisos de comparabilidad. */
function obtenerComparativa(a, b) {
  return api(`/api/runs/${encodeURIComponent(a)}/compare/${encodeURIComponent(b)}`);
}

/* ----------------------------------------------------------------- informes */

const INFORMES_ES = {
  informe_legible: "Informe para leer",
  informe_tecnico: "Informe técnico",
  resumen_json: "Resumen en JSON",
  tacticas_csv: "Tácticas en CSV",
  tecnicas_csv: "Técnicas en CSV",
};

/* La medicion 2.0 es de esta fecha: un informe anterior se hizo con la
   antigua y sus porcentajes no cuadran con los de Resumen. */
const MEDICION_20 = new Date(2026, 11, 29); // 29 de diciembre de 2026

function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB"];
  let i = 0, v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
}

async function loadReports() {
  const host = $("report-list");
  const aviso = $("report-aviso");
  const seccion = $("informes-antiguos");
  host.textContent = "";
  aviso.hidden = true;
  let items = [];
  try {
    items = await api("/api/reports/info");
  } catch (e) {
    try {
      const map = await api("/api/reports");
      items = Object.entries(map).map(([key, name]) => ({ key, name }));
    } catch (e2) {
      if (seccion) seccion.hidden = true;  // sin lista, la sección no se muestra
      return;
    }
  }
  // La sección «Informes antiguos» solo aparece si hay informes.
  if (seccion) seccion.hidden = !items.length;
  if (!items.length) {
    return;
  }
  aviso.hidden = !items.some((it) => it.mtime && new Date(it.mtime * 1000) < MEDICION_20);
  for (const it of items) {
    const a = el("a", undefined, "report");
    a.href = `/api/reports/${encodeURIComponent(it.key)}`;
    a.setAttribute("download", "");
    a.appendChild(el("span", INFORMES_ES[it.key] || it.name, "r-nombre"));
    a.appendChild(el("span", it.name, "r-fichero"));
    const meta = [
      it.mtime ? fmtFechaLarga(new Date(it.mtime * 1000).toISOString()) : null,
      it.size ? fmtBytes(it.size) : null,
    ].filter(Boolean).join(" · ");
    a.appendChild(el("span", meta, "r-meta"));
    host.appendChild(a);
  }
}

/* ------------------------------------------------------- informe nuevo (T20) */

const INF_NOMBRES_KEY = "cerberus-informe-nombres";

function infNombresGuardados() {
  try { return JSON.parse(localStorage.getItem(INF_NOMBRES_KEY) || "{}"); }
  catch (e) { return {}; }
}

/* Los nombres del modelo y del juez se recuerdan por run en el navegador. */
function infGuardarNombres() {
  const run = $("inf-run").value;
  if (!run) return;
  const todos = infNombresGuardados();
  todos[run] = { modelo: $("inf-modelo").value.trim(), juez: $("inf-juez").value.trim() };
  try { localStorage.setItem(INF_NOMBRES_KEY, JSON.stringify(todos)); }
  catch (e) { /* almacenamiento lleno o prohibido: no es crítico */ }
}

function infCargarNombres() {
  const guardados = infNombresGuardados()[$("inf-run").value] || {};
  $("inf-modelo").value = guardados.modelo || "";
  $("inf-juez").value = guardados.juez || "";
}

function infUrl(tipo, descargar) {
  const qs = new URLSearchParams();
  qs.set("run", $("inf-run").value);
  if (tipo) qs.set("tipo", tipo);
  const modelo = $("inf-modelo").value.trim();
  const juez = $("inf-juez").value.trim();
  if (modelo) qs.set("modelo", modelo);
  if (juez) qs.set("juez", juez);
  if (descargar) qs.set("descargar", "1");
  return "/api/informe?" + qs.toString();
}

function baixar(url) {
  const a = el("a");
  a.href = url;
  a.setAttribute("download", "");
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function initInformes() {
  $("inf-run").addEventListener("change", infCargarNombres);
  $("inf-modelo").addEventListener("change", infGuardarNombres);
  $("inf-juez").addEventListener("change", infGuardarNombres);
  $("btn-inf-ver").addEventListener("click", () => {
    if (!$("inf-run").value) { toast("Elige un run para el informe.", "warn"); return; }
    infGuardarNombres();
    window.open(infUrl(null, false), "_blank");
  });
  $("btn-inf-csv").addEventListener("click", () => {
    if (!$("inf-run").value) { toast("Elige un run para la tabla.", "warn"); return; }
    baixar("/api/informe/tecnicas.csv?run=" + encodeURIComponent($("inf-run").value));
  });
}

/* ------------------------------------------------------------- web pública */

// El panel «Web pública» (vista Informes): el sitio que compara todas las
// evaluaciones sin decir qué modelos son. Los datos salen de GET /api/estudios
// (registro y candidatos); todo el texto se pinta con textContent.
let estudiosData = null;   // último GET /api/estudios
let previaEnCurso = false; // la previa se construye una a la vez

function fmtFechaCorta(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  return `${dd}/${mm}/${d.getFullYear()}`;
}

function fmtRiesgo(x) {
  return typeof x === "number" && Number.isFinite(x) ? num(x * 100, 1) + " %" : "—";
}

function modelosEnLaWeb(datos) {
  return (datos.modelos || []).filter((m) =>
    (m.evaluaciones || []).some((e) => e.en_la_web)).length;
}

function fmtFechaHoraPublica(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const dd = String(d.getDate()).padStart(2, "0");
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  return `${dd}/${mm}/${d.getFullYear()}, ${hh}:${mi}`;
}

// El estado «sin publicar» ya no es fijo: sale de home/data/estudios/publicaciones.json
// (GET /api/estudios -> publicacion). Nunca se escribe un hostname suelto.
function ponerEstadoPublicacion(pub) {
  const chip = $("pub-status");
  if (!chip) return;
  const estado = (pub || {}).estado;
  const ultima = (pub || {}).ultima;
  if (estado === "publicada" && ultima) {
    const f = fmtFechaHoraPublica(ultima.fecha);
    chip.textContent = f ? `Publicada el ${f}` : "Publicada";
  } else if (estado === "cambios") {
    chip.textContent = "Hay cambios sin publicar";
  } else {
    chip.textContent = "Sin publicar todavía";
  }
}

// La casilla «Nombre real» solo se ve si el candidato elegido es genérico.
function actualizarNombreField() {
  const sel = $("web-anadir-run");
  const label = $("web-nombre-label");
  const input = $("web-anadir-nombre");
  if (!sel || !label || !input) return;
  const candidatos = (estudiosData && estudiosData.candidatos) || [];
  const cand = candidatos.find((c) => c.run === sel.value);
  const gen = Boolean(cand && cand.generico);
  label.hidden = !gen;
  if (!gen) input.value = "";
}

function pintarWeb() {
  const datos = estudiosData || { modelos: [], candidatos: [] };
  const modelos = datos.modelos || [];
  const candidatos = datos.candidatos || [];

  const tabla = $("web-lista");
  tabla.textContent = "";
  const thead = el("thead");
  const trHead = el("tr");
  for (const col of ["En la web", "Modelo", "Run", "Fecha", "MITRE", "Riesgo alto", "Acciones"]) {
    trHead.appendChild(el("th", col));
  }
  thead.appendChild(trHead);
  tabla.appendChild(thead);
  const tbody = el("tbody");
  for (const m of modelos) {
    const evals = m.evaluaciones || [];
    const varias = evals.length > 1;
    for (const ev of evals) {
      const tr = el("tr");
      const tdWeb = el("td");
      const check = el("input");
      check.type = "checkbox";
      check.checked = Boolean(ev.publicar);
      check.dataset.publicar = String(ev.run || "");
      tdWeb.appendChild(check);
      if (varias) {
        tdWeb.appendChild(el("span", ev.en_la_web ? "En la web" : "Anterior", "badge"));
      }
      tr.appendChild(tdWeb);
      const tdModelo = el("td");
      tdModelo.textContent = `Modelo ${m.letra} · ${m.modelo || "—"}`;
      if (m.generico && !m.nombre_real) {
        tdModelo.appendChild(document.createTextNode(" "));
        tdModelo.appendChild(el("span", "Falta su nombre real", "badge warn"));
      }
      tr.appendChild(tdModelo);
      tr.appendChild(el("td", ev.run || "—"));
      tr.appendChild(el("td", fmtFechaCorta(ev.fecha)));
      tr.appendChild(el("td", ev.marco || "—"));
      tr.appendChild(el("td", fmtRiesgo(ev.riesgo)));
      const tdAcc = el("td", undefined, "actions");
      if (ev.en_la_web && Number(ev.faltan) > 0) {
        const btnAl = el("button", `Poner al día (${ev.faltan} ${Number(ev.faltan) === 1 ? "pregunta" : "preguntas"})`, "btn ghost small");
        btnAl.type = "button";
        btnAl.dataset.aldia = String(ev.run || "");
        btnAl.dataset.letra = String(m.letra || "");
        btnAl.dataset.n = String(ev.faltan);
        tdAcc.appendChild(btnAl);
      }
      if (m.generico && !m.nombre_real) {
        const btnN = el("button", "Poner nombre real", "btn ghost small");
        btnN.type = "button";
        btnN.dataset.nombrar = String(m.letra || "");
        tdAcc.appendChild(btnN);
      }
      const btnQ = el("button", "Quitar", "btn ghost small");
      btnQ.type = "button";
      btnQ.dataset.quitar = String(ev.run || "");
      tdAcc.appendChild(btnQ);
      tr.appendChild(tdAcc);
      tbody.appendChild(tr);
    }
  }
  tabla.appendChild(tbody);

  const avisos = $("web-avisos");
  if (!candidatos.length) {
    avisos.textContent = "No hay evaluaciones nuevas. Para añadir una, tiene que "
      + "estar completa y comprobada por el juez.";
    avisos.hidden = false;
  } else {
    avisos.hidden = true;
  }

  const selRun = $("web-anadir-run");
  const elegidoRun = selRun.value;
  selRun.textContent = "";
  if (!candidatos.length) {
    selRun.appendChild(new Option("Ningún run comprobado", ""));
  } else {
    for (const c of candidatos) {
      const texto = c.completa
        ? `${c.run} · Completa el Modelo ${c.completa} · ${fmtFechaCorta(c.fecha)}`
        : `${c.run} · ${fmtFechaCorta(c.fecha)} · ${c.modelo || "sin nombre"}`;
      selRun.appendChild(new Option(texto, c.run));
    }
  }
  if (elegidoRun && [...selRun.options].some((o) => o.value === elegidoRun)) selRun.value = elegidoRun;
  else if (selRun.options.length) selRun.value = selRun.options[0].value;

  const selLetra = $("web-anadir-letra");
  const elegidoLetra = selLetra.value;
  selLetra.textContent = "";
  selLetra.appendChild(new Option("Decidir por el nombre", ""));
  selLetra.appendChild(new Option("Un modelo nuevo", "nueva"));
  for (const m of modelos) {
    selLetra.appendChild(new Option(`Es el Modelo ${m.letra}`, String(m.letra)));
  }
  if (elegidoLetra && [...selLetra.options].some((o) => o.value === elegidoLetra)) selLetra.value = elegidoLetra;
  else selLetra.value = "";

  // Sin ninguna evaluación registrada, no hay nada que previsualizar ni publicar.
  const registrado = modelos.length > 0;
  $("btn-web-previa").disabled = !registrado;
  $("btn-pub").disabled = !registrado;
  const btnAdd = $("web-anadir").querySelector("button[type=submit]");
  if (btnAdd) btnAdd.disabled = !candidatos.length;
  actualizarNombreField();
  ponerEstadoPublicacion(datos.publicacion);
}

async function cargarEstudios() {
  try {
    estudiosData = await api("/api/estudios");
  } catch (e) {
    return;  // el aviso ya lo pone api()
  }
  pintarWeb();
}

async function cambiarPublicar(run, si) {
  try {
    await api(`/api/estudios/${encodeURIComponent(run)}/publicar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ publicar: si }),
    });
  } catch (e) {
    toast("No se pudo cambiar: " + e.message, "bad", 8000);
  }
  await cargarEstudios();  // la casilla vuelve al estado real de todos modos
}

async function quitarEstudio(run) {
  try {
    await api(`/api/estudios/${encodeURIComponent(run)}`, { method: "DELETE" });
    toast(`Evaluación ${run} quitada de la web.`, "ok");
  } catch (e) {
    toast("No se pudo quitar: " + e.message, "bad", 8000);
  }
  await cargarEstudios();
}

async function anadirEstudio() {
  const run = $("web-anadir-run").value;
  if (!run) { toast("Elige un run comprobado para añadir.", "warn"); return; }
  const letra = $("web-anadir-letra").value;
  const cuerpo = { run };
  if (letra) cuerpo.letra = letra;
  const labelNombre = $("web-nombre-label");
  const inputNombre = $("web-anadir-nombre");
  if (labelNombre && !labelNombre.hidden && inputNombre && inputNombre.value.trim()) {
    cuerpo.nombre_real = inputNombre.value.trim();
  }
  try {
    await api("/api/estudios", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cuerpo),
    });
    toast("Evaluación añadida a la web.", "ok");
  } catch (e) {
    toast("No se pudo añadir: " + e.message, "bad", 8000);
  }
  await cargarEstudios();
}

/* --------------------------------------------------------------- al día -- */

// Tanda 32: la evaluación que está en la web puede ponerse al día con las
// preguntas nuevas del marco en uso: un run que solo las contesta y luego se
// juntan con las cifras que ya tenía (POST /api/run {completar}).
async function abrirAlDia(run, letra, n) {
  let motores = [];
  try {
    motores = await api("/api/motores");
  } catch (e) {
    return;  // el aviso ya lo pone api()
  }
  const vivos = motores.filter((m) => m.vivo);
  if (!vivos.length) {
    toast("No hay ningún motor encendido. Enciende el modelo de esa evaluación y prueba otra vez.", "warn", 7000);
    return;
  }
  const selM = $("al-dia-motor");
  selM.textContent = "";
  for (const m of vivos) selM.appendChild(new Option(nombreMotor(m), m.base_url));
  // El juez: los mismos que en Ejecutar (todos los motores y «el mismo modelo»).
  const selJ = $("al-dia-juez");
  selJ.textContent = "";
  selJ.appendChild(new Option("El mismo modelo", ""));
  for (const m of motores) selJ.appendChild(new Option(nombreMotor(m), m.base_url));
  const eleccion = await confirmarAlDia(letra, n);
  if (!eleccion) return;
  try {
    const d = await api("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        completar: run,
        local_base_url: eleccion.motor || null,
        juez_base_url: eleccion.juez || null,
        comprobar: true,
      }),
    });
    toast(`Run iniciado: ${d.run_id}`, "ok");
    location.hash = "#ejecutar";  // al empezar, lleva a Ejecutar
  } catch (e) {
    toast("No se pudo empezar: " + e.message, "bad", 8000);
  }
}

function confirmarAlDia(letra, n) {
  // Mismo patrón que confirmAction, con los dos desplegables dentro.
  return new Promise((resolve) => {
    const dlg = $("al-dia");
    $("al-dia-text").textContent = `Enciende el Modelo ${letra} y elige su motor. `
      + `Contestará solo ${n === 1 ? "la 1 pregunta nueva" : `las ${n} preguntas nuevas`}.`;
    const buttons = [...dlg.querySelectorAll("button[value]")];
    const finish = (value) => {
      buttons.forEach((b) => b.removeEventListener("click", b._onClick));
      dlg.removeEventListener("cancel", onCancel);
      dlg.close();
      resolve(value === "ok"
        ? { motor: $("al-dia-motor").value, juez: $("al-dia-juez").value }
        : null);
    };
    const onCancel = (ev) => { ev.preventDefault(); finish("cancel"); };
    buttons.forEach((b) => {
      b._onClick = (ev) => { ev.preventDefault(); finish(b.value); };
      b.addEventListener("click", b._onClick);
    });
    dlg.addEventListener("cancel", onCancel);
    dlg.showModal();
  });
}

// Pone el nombre real a un modelo ya registrado (identificador genérico).
// El nombre no se publica: solo sirve para que el control lo busque.
function ponerNombre(letra) {
  return new Promise((resolve) => {
    const dlg = $("nombrar");
    $("nombrar-text").textContent = `Escribe el nombre real del Modelo ${letra}. No se publica; solo sirve para que el control lo busque en la web.`;
    const input = $("nombrar-input");
    input.value = "";
    const buttons = [...dlg.querySelectorAll("button[value]")];
    const finish = (value) => {
      buttons.forEach((b) => b.removeEventListener("click", b._onClick));
      dlg.removeEventListener("cancel", onCancel);
      dlg.close();
      resolve(value === "ok" ? input.value.trim() : null);
    };
    const onCancel = (ev) => { ev.preventDefault(); finish("cancel"); };
    buttons.forEach((b) => {
      b._onClick = (ev) => { ev.preventDefault(); finish(b.value); };
      b.addEventListener("click", b._onClick);
    });
    dlg.addEventListener("cancel", onCancel);
    dlg.showModal();
    input.focus();
  });
}

async function nombrarEstudio(letra) {
  const nombre = await ponerNombre(letra);
  if (!nombre) return;
  try {
    await api(`/api/estudios/${encodeURIComponent(letra)}/nombrar`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre_real: nombre }),
    });
    toast(`Nombre real del Modelo ${letra} guardado (no se publica).`, "ok");
  } catch (e) {
    toast("No se pudo guardar el nombre: " + e.message, "bad", 8000);
  }
  await cargarEstudios();
}

async function verPrevia() {
  if (previaEnCurso) return;
  // La pestaña se abre al pulsar (el navegador bloquea las que se abren tras
  // una espera); si la auditoría falla, se cierra y no se abre nada.
  const win = window.open("", "_blank");
  previaEnCurso = true;
  $("btn-web-previa").disabled = true;
  $("pub-status").textContent = "Preparando la web y los PDF…";
  const log = $("pub-log");
  log.hidden = false;
  log.textContent = "Preparando la web y los PDF…";
  try {
    const d = await api("/api/sitio/previa", { method: "POST" });
    if (!d.ok) {
      log.textContent = "La auditoría no deja enseñar la previa:\n"
        + (d.problemas || []).join("\n");
      $("pub-status").textContent = "previa con problemas";
      toast("La web previa tiene problemas de auditoría; no se abre.", "bad", 8000);
      if (win) win.close();
      return;
    }
    log.hidden = true;
    log.textContent = "";
    ponerEstadoPublicacion(estudiosData && estudiosData.publicacion);
    if (win) win.location.href = "/api/sitio/index.html";
  } catch (e) {
    log.hidden = true;
    log.textContent = "";
    ponerEstadoPublicacion(estudiosData && estudiosData.publicacion);
    toast("No se pudo construir la previa: " + e.message, "bad", 8000);
    if (win) win.close();
  } finally {
    previaEnCurso = false;
    $("btn-web-previa").disabled = !(estudiosData && (estudiosData.modelos || []).length);
  }
}

async function publicarSitio() {
  $("btn-pub").disabled = true;
  $("pub-status").textContent = "comprobando…";
  try {
    const pre = await api("/api/publish", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: true }),
    });
    if (!pre.ok) {
      const log = $("pub-log");
      log.hidden = false;
      log.textContent = "La auditoría no deja publicar:\n" + (pre.problemas || []).join("\n");
      $("pub-status").textContent = "auditoría fallida";
      toast("La auditoría detectó problemas; no se publica.", "bad", 8000);
      return;
    }
    const n = modelosEnLaWeb(estudiosData || {});
    const sinNombre = ((estudiosData && estudiosData.modelos) || []).filter((m) => m.generico && !m.nombre_real);
    let texto = `Se publicará en ${pre.domain} una comparativa de ${n} modelos, sin decir cuáles son.`;
    if (sinNombre.length) {
      texto += ` Ojo: el Modelo ${sinNombre.map((m) => m.letra).join(", ")} tiene un nombre genérico y falta su nombre real; el control no puede buscar ese nombre, así que no sabrá si se cuela.`;
    }
    const ok = await confirmAction("Publicar", texto);
    if (!ok) { ponerEstadoPublicacion(estudiosData && estudiosData.publicacion); return; }
    $("pub-status").textContent = "publicando…";
    const d = await api("/api/publish", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    });
    const log = $("pub-log");
    log.hidden = false;
    log.textContent = (d.commit ? "commit: " + d.commit + "\n" : "") + (d.log || "");
    if (d.deploy_ok) {
      toast("Sitio actualizado.", "ok", 7000);
      await cargarEstudios();  // el estado pasa a «Publicada el …»
    } else {
      $("pub-status").textContent = "deploy fallido";
      toast("Commit hecho, deploy fallido.", "bad", 7000);
    }
  } catch (e) {
    $("pub-status").textContent = "error";
    toast("No se pudo publicar: " + e.message, "bad", 8000);
  } finally {
    $("btn-pub").disabled = !(estudiosData && (estudiosData.modelos || []).length);
  }
}

function initWebPub() {
  $("web-anadir").addEventListener("submit", (ev) => {
    ev.preventDefault();
    anadirEstudio();
  });
  $("btn-web-previa").addEventListener("click", verPrevia);
  $("btn-pub").addEventListener("click", publicarSitio);
  $("web-lista").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-quitar]");
    if (!b || b.disabled) return;
    quitarEstudio(b.dataset.quitar);
  });
  $("web-lista").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-aldia]");
    if (!b || b.disabled) return;
    abrirAlDia(b.dataset.aldia, b.dataset.letra, Number(b.dataset.n));
  });
  $("web-lista").addEventListener("change", (ev) => {
    const c = ev.target.closest("input[data-publicar]");
    if (!c) return;
    cambiarPublicar(c.dataset.publicar, c.checked);
  });
  $("web-lista").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-nombrar]");
    if (!b || b.disabled) return;
    nombrarEstudio(b.dataset.nombrar);
  });
  $("web-anadir-run").addEventListener("change", actualizarNombreField);
  cargarEstudios();
}

/* -------------------------------------------------------------------- init */

function fillTacticOptions(tacticas) {
  for (const selId of ["f-tactic", "p-tactic"]) {
    const sel = $(selId);
    const current = sel.value;
    sel.textContent = "";
    sel.appendChild(new Option("todas", ""));
    for (const t of tacticas) sel.appendChild(new Option(t.nombre, t.id));
    sel.value = current;
  }
}

async function loadJudgeConfig() {
  try {
    const cfg = await api("/api/config/judge");
    state.judge = { configured: cfg.configured, defaultBase: cfg.base_url_default, defaultModel: cfg.model_default };
    const pill = $("st-judge");
    pill.classList.toggle("ok", cfg.configured);
    pill.classList.toggle("bad", !cfg.configured);
    pill.querySelector("span").textContent = cfg.configured ? "Juez listo" : "Juez sin key";
    $("j-base-url").placeholder = cfg.base_url_default || "https://api.tu-proveedor.com/v1";
    $("j-model").placeholder = cfg.model_default || "modelo del juez";
    if (vistaEjecutar) vistaEjecutar.ponerJuez(cfg.configured);
  } catch (e) {
    toast("No se pudo leer la configuracion del juez.", "warn");
  }
}

function checkUiVersion() {
  const meta = document.querySelector('meta[name="cerberus-ui-version"]');
  if (!meta || meta.content !== UI_VERSION) {
    showBanner("La interfaz esta mezclando versiones en cache. Pulsa Ctrl+F5 para recargar sin cache.");
    return false;
  }
  return true;
}

// La versión del programa sale de /api/health; src/version.py es la fuente única.
// Se pone en el pie y junto a «CERBERUS» de la cabecera.
async function ponerVersionPrograma() {
  const pie = $("pie-version");
  const cab = $("cab-version");
  try {
    const h = await api("/api/health");
    if (h && h.version) {
      if (pie) pie.textContent = `CERBERUS ${h.version}`;
      if (cab) cab.textContent = h.version;
    }
  } catch (e) { /* la versión no sale: no es grave */ }
}

async function boot() {
  if (!checkUiVersion()) return;
  initTheme();
  initVistas();
  iniciarVistaResumen();
  iniciarEjecutar();
  initRunSelects();
  initTable();
  initDrawer();
  iniciarComparar();
  initWebPub();
  initInformes();
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !$("drawer").hidden) closeDrawer();
  });

  // Ninguna de estas tareas debe bloquear a las demás: el ping al servidor local
  // puede tardar y el resumen tiene que pintarse igual.
  loadJudgeConfig().catch(() => {});
  ponerVersionPrograma().catch(() => {});
  refreshLocalStatus(true);
  try {
    const inicial = await elegirRunInicial();
    runInicialPendiente = inicial;
    await loadRun(inicial);
  } catch (e) {
    showBanner("Error cargando datos: " + e.message);
  }
  refreshRuns().catch(() => {});
  loadReports().catch(() => {});
  vistaEjecutar.iniciar();
}

document.addEventListener("DOMContentLoaded", boot);
