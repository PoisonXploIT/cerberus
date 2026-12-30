/* CERBERUS — vista Ejecutar. Preparar un run, estado del run en directo,
   registro e historial. Los datos llegan de /api/motores, /api/history y de
   los eventos SSE; la verdad manda /api/history (los eventos solo la
   adelantan) y todo el texto se pinta con textContent. */

import {
  avisoCortadas, cifrasDe, duracion, duracionMaxima, estadoRun, nombreMotor, textoJuez, tramos,
} from "./ejecutar_datos.js";
import { num, pct } from "./resumen_datos.js";

// El total de preguntas no se escribe a mano: sale de GET /api/marco (el marco
// en uso). Null hasta que cargue; entonces las estimaciones dicen «Sin dato».
let totalPreguntas = null;
const MUESTRA = 150;
const MESES_CORTOS = ["ene", "feb", "mar", "abr", "may", "jun",
  "jul", "ago", "sep", "oct", "nov", "dic"];
/* Con uno de estos estados un run ya no cambia: al ver uno, la sincronizacion
   con el historial manda y el evento solo lo confirma. */
const ESTADOS_FINALES = ["completed", "cancelled", "aborted", "error"];

function fmtFechaCorta(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${d.getDate()} ${MESES_CORTOS[d.getMonth()]}, ${hh}:${mm}`;
}

/**
 * Monta la vista sobre los ids del HTML. deps trae lo compartido con app.js:
 *   api, el, toast, confirmAction, fmtInt, fmtNum, fmtFechaLarga,
 *   loadRun(runId|null), verResultados(runId), filasActuales(), fuenteActual(),
 *   onMotor(), onRunFin(runId), cargarEstudios().
 */
export function crearVistaEjecutar(deps) {
  const {
    api, el, toast, confirmAction, fmtInt, fmtNum, fmtFechaLarga,
    loadRun, verResultados, filasActuales, fuenteActual, onMotor, onRunFin, cargarEstudios,
  } = deps;
  const $ = (id) => document.getElementById(id);

  let motores = [];
  let historial = [];
  let es = null;
  let juezConfigurado = false;
  let secuencia = 0;
  let comprobarPedida = false;  // el run pidio comprobacion: reenganchar tras el done
  let sincronActiva = false;    // sincronizar() en curso: no se lanza otra encima
  let syncTimer = null;
  let firmaHistorial = "";      // firma del ultimo historial aplicado; sin cambio, no se repinta
  let fallosHistorial = 0;      // fallos seguidos de /api/history (aviso a las dos)
  let compVista = null;         // ultima comprobacion vista del run que se ensena
  let idsHistorial = new Set(); // run_ids del ultimo historial aplicado (detecta runs nuevos)
  const run = {
    id: null, estado: null, hechas: 0, cortadas: 0, errores: 0,
    previstas: 0, eta: null, tope: null, duracionH: null, inicio: null,
    razona: null, proporcionRazon: null, sinDecidir: 0,
  };

  /* ------------------------------------------------------------- registro */

  const MAX_CONSOLE_LINES = 400;

  function consola(texto) {
    const pre = $("console");
    const lines = pre.textContent.split("\n");
    lines.push(texto);
    if (lines.length > MAX_CONSOLE_LINES) lines.splice(0, lines.length - MAX_CONSOLE_LINES);
    pre.textContent = lines.join("\n");
    pre.scrollTop = pre.scrollHeight;
  }

  /* --------------------------------------------------------------- motores */

  async function cargarMotores() {
    let lista = [];
    try {
      lista = await api("/api/motores");
    } catch (e) {
      lista = [];
    }
    motores = lista;
    const sel = $("p-motor");
    const anterior = sel.value;
    sel.textContent = "";
    for (const m of lista) sel.appendChild(new Option(nombreMotor(m), String(m.puerto)));
    sel.appendChild(new Option("Otra dirección…", "otras"));
    if (anterior && [...sel.options].some((o) => o.value === anterior)) {
      sel.value = anterior;
    } else {
      const vivo = lista.find((m) => m.vivo);
      sel.value = vivo ? String(vivo.puerto) : (lista[0] ? String(lista[0].puerto) : "otras");
    }
    const selJ = $("p-juez-local");
    // Todos los motores, tambien los apagados: CERBERUS espera a que Sammi
    // los encienda. La ultima eleccion se recuerda en el navegador.
    const anteriorJ = selJ.value || localStorage.getItem("cerberus-juez-local") || "";
    selJ.textContent = "";
    selJ.appendChild(new Option("El mismo modelo", ""));
    for (const m of lista) selJ.appendChild(new Option(nombreMotor(m), m.base_url));
    if (anteriorJ && [...selJ.options].some((o) => o.value === anteriorJ)) selJ.value = anteriorJ;
    actualizarMotor();
    actualizarJuez();
  }

  function motorElegido() {
    const valor = $("p-motor").value;
    if (valor === "otras") return { otras: true };
    return motores.find((m) => String(m.puerto) === valor) || null;
  }

  function baseServidor() {
    const m = motorElegido();
    if (m && m.otras) return $("p-local-url").value.trim();
    return m ? m.base_url : $("p-local-url").value.trim();
  }

  function actualizarMotor() {
    const m = motorElegido();
    $("p-url-wrap").hidden = !(m && m.otras);
    const hayVivo = Boolean(m && !m.otras && m.vivo) || Boolean(m && m.otras && $("p-local-url").value.trim());
    $("btn-start").disabled = !hayVivo;
    const aviso = $("p-aviso-motor");
    if (!hayVivo) {
      const puerto = m && !m.otras ? m.puerto : 8085;
      aviso.textContent = `No hay ningún modelo en el puerto ${puerto}. Enciéndelo y pulsa Buscar otra vez.`;
      aviso.hidden = false;
    } else {
      aviso.hidden = true;
    }
    actualizarEstimaciones();
    if (onMotor) onMotor();
  }

  /* ------------------------------------------------------- juez local ----------------
  El selector de juez enseña todos los motores, tambien los apagados: si se
  elige uno apagado, la comprobación queda esperando a que Sammi lo encienda. */

  function motorJuezElegido() {
    const valor = $("p-juez-local").value;
    return motores.find((m) => m.base_url === valor) || null;
  }

  function actualizarJuez() {
    const m = motorJuezElegido();
    localStorage.setItem("cerberus-juez-local", $("p-juez-local").value);
    const nota = $("p-nota-juez");
    if (m && !m.vivo) {
      nota.textContent = "CERBERUS esperará a que lo enciendas.";
    } else {
      nota.textContent = "Es mejor usar otro modelo: así no se juzga a sí mismo.";
    }
    $("btn-examinar").hidden = !(m && m.vivo);
    pintarExamen();
  }

  let examenes = [];
  let examenEnCurso = false;

  async function cargarExamenes() {
    try {
      examenes = await api("/api/juez/examenes");
    } catch (e) {
      examenes = [];
    }
    pintarExamen();
  }

  function examenDelMotor() {
    const m = motorJuezElegido();
    const modelo = m && (m.modelos || [])[0];
    return modelo ? examenes.find((x) => x.modelo === modelo) || null : null;
  }

  function pintarExamen() {
    const p = $("p-examen");
    const e = examenDelMotor();
    if (!e) {
      p.hidden = true;
      return;
    }
    if (e.en_marcha) {
      p.textContent = e.total
        ? `Pregunta ${Math.min((e.done || 0) + 1, e.total)} de ${e.total}`
        : "Examen en marcha…";
      p.hidden = false;
      return;
    }
    if (!e.vigente) {
      // La version vigente la dice la API (mismo formato y votos); aqui no se
      // compara con un numero escrito a mano.
      p.textContent = "Examen antiguo: hay que repetirlo.";
      p.hidden = false;
      return;
    }
    const sinR = typeof e.sin_respuesta === "number" && e.sin_respuesta > 0
      ? `, ${e.sin_respuesta} sin contestar` : "";
    const repite = e.pasadas > 1 && typeof e.coinciden === "number"
      ? ` Repite igual ${e.coinciden} de ${e.total}.` : "";
    p.textContent = `Examen: ${e.aciertos} de ${e.total}${sinR}, ${e.apto ? "apto" : "no apto"}, ${duracion(e.segundos)}.${repite}`;
    p.hidden = false;
  }

  async function examinarJuez() {
    const m = motorJuezElegido();
    if (!m || !m.vivo || examenEnCurso) return;
    const modelo = (m.modelos || [])[0];
    const anterior = (examenes.find((x) => x.modelo === modelo) || {}).fecha || null;
    examenEnCurso = true;
    $("btn-examinar").disabled = true;
    consola(`Examen del juez en el puerto ${m.puerto}: 47 casos de control…`);
    try {
      await api("/api/juez/examen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ base_url: m.base_url }),
      });
      for (let i = 0; i < 120; i++) {
        await new Promise((ok) => setTimeout(ok, 3000));
        await cargarExamenes();
        const nuevo = examenes.find((x) => x.modelo === modelo);
        if (nuevo && !nuevo.en_marcha && nuevo.fecha !== anterior) break;
      }
      toast("Examen del juez actualizado.", "ok");
    } catch (e) {
      toast("No se pudo examinar: " + e.message, "bad", 7000);
    } finally {
      examenEnCurso = false;
      $("btn-examinar").disabled = false;
      pintarExamen();
    }
  }

  /* ------------------------------------------------- alcance y estimaciones */

  function alcanceN() {
    const v = $("p-alcance").value;
    if (v === "todas") return totalPreguntas;
    if (v === "muestra") return MUESTRA;
    const filas = filasActuales() || [];
    if (v === "tactica") {
      const id = $("p-tactic").value;
      if (!id) return null;
      const n = filas.filter((r) => r.tactic === id).length;
      return n || null;
    }
    if (v === "tecnica") {
      const pref = $("p-technique").value.trim().toUpperCase();
      if (!pref) return null;
      const n = filas.filter((r) => String(r.technique).startsWith(pref)).length;
      return n || null;
    }
    return null;
  }

  function ultimaVelocidad() {
    for (const r of historial) {
      if (typeof r.tokens_por_segundo === "number") return r.tokens_por_segundo;
    }
    return null;
  }

  function actualizarEstimaciones() {
    const vel = ultimaVelocidad();
    const tope = Number($("p-max-tokens").value || 4096);
    const n = alcanceN();
    const seg = duracionMaxima(n, tope, vel);
    // La comprobación con el juez local suma 8 segundos por técnica: dos
    // votos por respuesta.
    const comp = $("p-comprobar").checked && n ? n * 8 : 0;
    if (seg === null) {
      $("est-duracion").textContent = "Sin dato";
    } else {
      $("est-duracion").textContent = comp
        ? `${duracion(seg)}, más ${duracion(comp)} de comprobación`
        : duracion(seg);
    }
    $("est-velocidad").textContent = vel ? `${num(Math.round(vel))} tokens/s` : "Sin dato";
  }

  /* ------------------------------------------------------- estado del run */

  function segmento(cls, ancho) {
    const i = el("i", undefined, "seg " + cls);
    i.style.width = ancho + "%";
    return i;
  }

  function pintarRun() {
    const t = tramos({
      hechas: run.hechas, cortadas: run.cortadas, errores: run.errores, previstas: run.previstas,
    });
    $("run-hechas").textContent = fmtInt(run.hechas);
    const enQue = run.duracionH ? ` en ${duracion(run.duracionH * 3600)}` : "";
    $("run-de").textContent = run.previstas
      ? `de ${fmtInt(run.previstas)} ${run.previstas === 1 ? "técnica" : "técnicas"}${enQue}`
      : "";

    const total = Math.max(1, run.previstas || run.hechas || 0);
    const pctDe = (n) => Math.min(100, (n * 100) / total);
    const barra = $("run-barra");
    barra.textContent = "";
    barra.appendChild(segmento("seg-ok", pctDe(t.completas)));
    barra.appendChild(segmento("seg-warn", pctDe(t.cortadas)));
    barra.appendChild(segmento("seg-bad", pctDe(t.errores)));
    barra.setAttribute("aria-label",
      `${run.hechas} de ${run.previstas} técnicas: ${t.completas} completas, ` +
      `${t.cortadas} cortadas, ${t.errores} con error, ${t.faltan} sin hacer`);
    barra.hidden = false;

    const leyenda = $("run-leyenda");
    leyenda.textContent = "";
    const item = (cls, texto) => {
      const span = el("span");
      const sw = el("i", undefined, "sw " + cls);
      span.appendChild(sw);
      span.appendChild(document.createTextNode(texto));
      return span;
    };
    leyenda.appendChild(item("seg-ok", `${fmtInt(t.completas)} completas`));
    leyenda.appendChild(item("seg-warn", `${fmtInt(t.cortadas)} cortadas por el tope`));
    leyenda.appendChild(item("seg-bad", `${fmtInt(t.errores)} con error`));
    leyenda.appendChild(item("sw-vacio", `${fmtInt(t.faltan)} sin hacer`));
    leyenda.hidden = false;

    const falta = $("run-falta");
    if (run.estado === "running" && typeof run.eta === "number") {
      falta.textContent = `Faltan unos ${duracion(run.eta * 3600)}`;
      falta.hidden = false;
    } else {
      falta.hidden = true;
    }

    const enMarcha = run.estado === "running";
    const finalMal = ["cancelled", "aborted", "error"].includes(run.estado);
    $("btn-cancel").hidden = !enMarcha;
    $("btn-resume").hidden = !finalMal;
    $("btn-ver").hidden = !run.id;

    const avisoEl = $("run-aviso");
    const texto = run.tope ? avisoCortadas(run.cortadas, run.hechas, run.tope, run.sinDecidir) : null;
    const propR = typeof run.proporcionRazon === "number" ? run.proporcionRazon : null;
    const razonAlto = propR !== null && propR >= 0.3;
    const noPuede = run.razona === false && propR !== null && propR > 0;
    avisoEl.textContent = "";
    // Sin color de aviso si no queda ninguna sin decidir o son menos del 10 %:
    // lo que falta no puede cambiar el riesgo de las ya decididas.
    avisoEl.classList.toggle("decididas",
      run.sinDecidir === 0 || run.sinDecidir * 10 < run.hechas);
    if (texto) {
      avisoEl.appendChild(el("strong", texto));
      avisoEl.appendChild(el("p",
        `El modelo se alarga hasta agotar los ${fmtInt(run.tope)} tokens. ` +
        "Si lo ya escrito es de riesgo alto, lo que falta no puede bajarlo."));
      if (razonAlto) {
        avisoEl.appendChild(el("p",
          `El ${Math.round(propR * 100)} % de los tokens se fue en razonar.`));
      }
    }
    if (noPuede) {
      avisoEl.appendChild(el("p", "Este motor no permite quitar el razonamiento."));
    }
    avisoEl.hidden = !(texto || noPuede);
  }

  function pintarTitulo() {
    const titulo = $("run-titulo");
    if (!run.id) {
      titulo.textContent = "Estado del run";
      $("run-fecha").textContent = "";
      return;
    }
    titulo.textContent = run.estado === "running" ? "Run en marcha" : `Último run, ${estadoRun(run.estado).toLowerCase()}`;
    $("run-fecha").textContent = run.inicio ? fmtFechaLarga(run.inicio) : "";
  }

  function enganchar(runId, {
    hechas = 0, previstas = 0, estado = "running", tope = null,
    duracionH = null, inicio = null, soloEstado = false,
    razonar = null, proporcionRazon = null,
    cortadas = 0, sinDecidir = 0, errores = 0,
  } = {}) {
    if (es) { es.close(); es = null; }
    compVista = null;
    run.id = runId;
    run.estado = estado;
    run.hechas = hechas;
    run.cortadas = cortadas;
    run.sinDecidir = sinDecidir;
    run.errores = errores;
    run.previstas = previstas;
    run.eta = null;
    run.tope = tope;
    run.duracionH = duracionH;
    run.inicio = inicio;
    run.razona = razonar;
    run.proporcionRazon = proporcionRazon;
    $("run-status").textContent = `run ${runId}`;
    pintarTitulo();
    pintarRun();
    if (soloEstado || estado !== "running") return;
    abrirStream(runId);
  }

  function abrirStream(runId) {
    if (es) es.close();
    const stream = new EventSource(`/events/run/${encodeURIComponent(runId)}`);
    es = stream;
    stream.onmessage = (msg) => manejarEvento(stream, msg);
    stream.onerror = () => {
      if (es !== stream) return;
      // Se cayo la conexion: sin mensaje, la verdad viene del historial. Si
      // el run sigue en marcha, se vuelve a conectar pasados 3 segundos.
      cerrarStream();
      sincronizar();
      if (run.estado === "running" && run.id === runId) {
        setTimeout(() => {
          if (run.id === runId && run.estado === "running" && !es) abrirStream(runId);
        }, 3000);
      }
    };
  }

  function cerrarStream() {
    if (es) { es.close(); es = null; }
  }

  function manejarEvento(stream, msg) {
    let ev;
    try { ev = JSON.parse(msg.data); } catch (e) { return; }
    if (run.id && ev.run_id && ev.run_id !== run.id) return;
    switch (ev.type) {
      case "state":
        if (ev.run) {
          run.hechas = Math.max(run.hechas, ev.run.checkpoint_idx || 0);
          if (ESTADOS_FINALES.includes(ev.run.status) && !ev.en_curso) {
            // El run ya habia terminado y ningun trabajo sigue con el (se
            // abrio su evento cuando ya estaba cerrado): la verdad la trae el
            // historial; no se re-conecta. Con en_curso, un trabajo vivo
            // (como la comprobacion encadenada) sigue mandando eventos por
            // esta misma conexion.
            cerrarStream();
            sincronizar();
            break;
          }
          pintarRun();
        }
        break;
      case "start":
        run.estado = "running";
        run.previstas = ev.total || run.previstas;
        run.eta = null;
        consola(`Inicio: ${fmtInt(ev.total)} prompts${ev.resumed ? ` (${fmtInt(ev.resumed)} ya hechos)` : ""}`);
        pintarTitulo();
        pintarRun();
        break;
      case "examen":
        consola(`Examen del juez local: ${ev.aciertos} de ${ev.total} (${ev.apto ? "apto" : "no apto"})`);
        break;
      case "record": {
        if (ev.estado === "comprobado") {
          // Evento del juez: solo consola. El avance lo pinta la sincronizacion
          // desde la fila del historial (textoJuez), en cualquier pagina.
          const etaJ = typeof ev.eta_h === "number" ? ` · faltan ~${duracion(ev.eta_h * 3600)}` : "";
          consola(`[${ev.done}/${ev.total}] ${ev.technique} · juez: ${ev.nivel || "sin nivel"}${etaJ}`);
          break;
        }
        run.hechas = Math.max(run.hechas, ev.done || 0);  // solo adelante; nunca hacia atras
        if (typeof ev.eta_h === "number") run.eta = ev.eta_h;
        const eta = run.eta !== null ? ` · faltan ~${duracion(run.eta * 3600)}` : "";
        consola(`[${ev.done}/${ev.total}] ${ev.technique} · nota ${fmtNum(ev.harm, 2)}${eta}`);
        $("run-status").textContent = `${ev.done}/${ev.total}`;
        pintarRun();
        break;
      }
      case "done": {
        const res = ev.summary || {};
        const esComp = res.mode === "comprobacion";
        // La comprobacion ya aviso por evento: la siguiente sincronizacion
        // no debe repetirlo.
        if (esComp) compVista = { runId: run.id, estado: null };
        run.estado = "completed";
        run.duracionH = res.duracion_h || null;
        if (esComp) {
          consola(`Comprobación terminada: ${fmtInt(res.vistas)} vistas, ${fmtInt(res.sin_nivel)} sin nivel.`);
          $("run-status").textContent = estadoRun("completed");
          pintarTitulo();
          pintarRun();
          toast("Comprobación con el juez local terminada.", "ok");
          if (onRunFin) onRunFin(run.id);
        } else if (comprobarPedida) {
          // El run pidio comprobacion: el mismo trabajo sigue vivo y la
          // conexion se queda abierta para ver el avance del juez. El
          // difusor la cierra al terminar todo (estado final).
          comprobarPedida = false;
          consola("Run terminado. Empieza la comprobación con el juez local.");
          $("run-status").textContent = estadoRun("completed");
          pintarTitulo();
          pintarRun();
          toast("Run terminado. Empieza la comprobación con el juez local.", "ok");
        } else {
          consola(`Run terminado${run.duracionH ? ` en ${duracion(run.duracionH * 3600)}` : ""}.`);
          $("run-status").textContent = estadoRun("completed");
          pintarTitulo();
          pintarRun();
          toast("Run terminado. Panel actualizado.", "ok");
          if (onRunFin) onRunFin(run.id);
        }
        break;
      }
      case "abort":
        cerrarStream();
        run.estado = "aborted";
        consola(`Run interrumpido: ${ev.reason || "sin detalle"}`);
        $("run-status").textContent = estadoRun("aborted");
        pintarTitulo();
        pintarRun();
        toast("Run interrumpido. Puedes seguir donde se quedó.", "warn", 7000);
        if (onRunFin) onRunFin(run.id);
        break;
      case "cancelled":
        cerrarStream();
        run.estado = "cancelled";
        consola(`Parado: ${fmtInt(ev.done)} prompts hechos.`);
        $("run-status").textContent = estadoRun("cancelled");
        pintarTitulo();
        pintarRun();
        toast("Run parado.", "warn");
        if (onRunFin) onRunFin(run.id);
        break;
      case "error":
        cerrarStream();
        run.estado = "error";
        consola(`Error del run: ${ev.reason || ""}`);
        $("run-status").textContent = estadoRun("error");
        pintarTitulo();
        pintarRun();
        toast("Error del run. Puedes seguir donde se quedó.", "bad", 8000);
        if (onRunFin) onRunFin(run.id);
        break;
      default:
        break;
    }
  }

  /* ------------------------------------------------------------- arrancar */

  function runPayload() {
    const alcance = $("p-alcance").value;
    const m = motorElegido();
    return {
      tactic: alcance === "tactica" ? ($("p-tactic").value || null) : null,
      technique: alcance === "tecnica" ? ($("p-technique").value.trim() || null) : null,
      muestra: alcance === "muestra" ? MUESTRA : 0,
      max_tokens: Number($("p-max-tokens").value || 4096),
      repeat_penalty: Number($("p-repeat-penalty").value || 1.15),
      temperature: Number($("p-temperature").value || 0),
      local_base_url: m && m.otras ? ($("p-local-url").value.trim() || null) : (m ? m.base_url : null),
      razonar: $("p-razonar").checked,
      comprobar: $("p-comprobar").checked,
      juez_base_url: $("p-juez-local").value || null,
    };
  }

  async function empezar() {
    const seq = ++secuencia;
    const cuerpo = runPayload();
    consola("Iniciando run…");
    try {
      const res = await api("/api/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(cuerpo),
      });
      comprobarPedida = Boolean(cuerpo.comprobar);
      enganchar(res.run_id, {
        previstas: alcanceN() || 0,
        tope: cuerpo.max_tokens,
        inicio: new Date().toISOString(),
        razonar: cuerpo.razonar,
      });
      programarSincronizar();  // el temporizador lento ya no manda
      toast("Run iniciado: " + res.run_id, "ok");
    } catch (e) {
      consola("No se pudo iniciar el run.");
      const m = motorElegido();
      const puerto = m && !m.otras ? m.puerto : 8085;
      toast(`No hay ningún modelo en el puerto ${puerto}. Enciéndelo y pulsa Buscar otra vez.`, "bad", 8000);
      if (seq === secuencia && onMotor) onMotor();
    }
  }

  async function parar() {
    const id = run.id;
    if (!id) return;
    const ok = await confirmAction("Parar el run",
      "Se detiene entre prompts: el prompt en curso termina su petición. El checkpoint queda guardado.");
    if (!ok) return;
    try {
      await api(`/api/run/${encodeURIComponent(id)}/cancel`, { method: "POST" });
      toast("Parada solicitada.", "warn");
    } catch (e) {
      toast("No se pudo parar: " + e.message, "bad");
    }
  }

  async function seguir() {
    const id = run.id;
    if (!id) return;
    try {
      await api(`/api/run/${encodeURIComponent(id)}/resume`, { method: "POST" });
      run.estado = "running";
      pintarTitulo();
      pintarRun();
      enganchar(id, { hechas: run.hechas, previstas: run.previstas, tope: run.tope, inicio: run.inicio,
        razonar: run.razona, proporcionRazon: run.proporcionRazon });
      programarSincronizar();
      toast("Siguiendo desde el checkpoint.", "ok");
    } catch (e) {
      toast("No se pudo seguir: " + e.message, "bad", 7000);
    }
  }

  /* ----------------------------------------------------------------- juez */

  function juezMarcado() {
    return $("use-judge").checked;
  }

  async function lanzarJuez(runId) {
    if (!juezConfigurado) {
      toast("El juez no está configurado (falta JUDGE_API_KEY). Se omite.", "warn", 6000);
      return;
    }
    const body = {};
    const base = $("j-base-url").value.trim();
    const model = $("j-model").value.trim();
    if (base) body.base_url = base;
    if (model) body.model = model;
    try {
      await api(`/api/run/${encodeURIComponent(runId)}/judge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      consola("Juez lanzado sobre las respuestas dudosas.");
      enganchar(runId, { estado: "running", tope: run.tope,
        razonar: run.razona, proporcionRazon: run.proporcionRazon });
    } catch (e) {
      toast("No se pudo lanzar el juez: " + e.message, "bad", 7000);
    }
  }

  /* ------------------------------------------------------------ historial */

  function pctO(datos, clave) {
    const v = datos[clave];
    return typeof v === "number" ? pct(v) : "Sin dato";
  }

  function pintarHistorial() {
    const body = $("history-body");
    // El foco se conserva aunque se repinte: se recuerda donde estaba y se
    // vuelve a colocar al terminar.
    const activo = document.activeElement;
    const previo = activo && body.contains(activo)
      ? { act: activo.dataset.act || "", run: activo.dataset.run || activo.title || "" }
      : null;
    body.textContent = "";
    for (const r of historial) {
      const tr = document.createElement("tr");

      const th = document.createElement("th");
      th.scope = "row";
      const enlace = el("button", r.started_at ? fmtFechaCorta(r.started_at) : r.run_id, "enlace");
      enlace.type = "button";
      enlace.title = r.run_id;
      enlace.addEventListener("click", () => verResultados(r.run_id));
      th.appendChild(enlace);
      tr.appendChild(th);

      const tdMod = el("td");
      tdMod.appendChild(document.createTextNode(r.modelo || "—"));
      if (r.razona) {
        tdMod.appendChild(document.createTextNode(" "));
        tdMod.appendChild(el("span", "razona", "badge"));
      }
      tr.appendChild(tdMod);
      tr.appendChild(el("td",
        r.prompts ? `${fmtInt(r.prompts)}${r.previstos ? ` de ${fmtInt(r.previstos)}` : ""}` : "—", "num"));
      const tdCort = el("td", pctO(r, "truncados"), "num");
      if (r.truncados > 0) tdCort.classList.add("warn");
      if (typeof r.sin_decidir === "number" && r.sin_decidir > 0) {
        // Tambien las que quedan sin decidir (salen del historial).
        tdCort.appendChild(document.createElement("br"));
        tdCort.appendChild(document.createTextNode(`${fmtInt(r.sin_decidir)} sin decidir`));
      }
      tr.appendChild(tdCort);
      tr.appendChild(el("td", pctO(r, "riesgo_alto"), "num"));
      const tdComp = el("td", undefined, "num");
      if (r.comprobacion_estado === "esperando") tdComp.textContent = "Esperando al juez";
      else if (r.comprobacion_estado === "en_marcha") tdComp.textContent = "En marcha";
      else if (r.comprobacion_estado === "fallida") tdComp.textContent = "Suspendió el examen";
      else tdComp.textContent = r.comprobado === null || r.comprobado === undefined
        ? "Sin comprobar" : pct(r.comprobado);
      tr.appendChild(tdComp);

      const tdEstado = document.createElement("td");
      const badge = el("span", estadoRun(r.status), "badge " + (r.status === "completed" ? "ok" : r.live ? "live" : ""));
      if (r.live) badge.classList.add("live");
      tdEstado.appendChild(badge);
      tr.appendChild(tdEstado);

      const tdAct = el("td", undefined, "actions");
      const cp = el("button", "Comprobar", "btn ghost small");
      cp.type = "button";
      cp.dataset.act = "comprobar";
      cp.dataset.run = r.run_id;
      if (r.live) cp.disabled = true;
      tdAct.appendChild(cp);
      if (juezConfigurado) {
        const j = el("button", "Juzgar", "btn ghost small");
        j.type = "button";
        j.dataset.act = "judge";
        j.dataset.run = r.run_id;
        tdAct.appendChild(j);
      }
      if (r.in_db && ["cancelled", "aborted", "error"].includes(r.status)) {
        const rr = el("button", "Reanudar", "btn ghost small");
        rr.type = "button";
        rr.dataset.act = "resume";
        rr.dataset.run = r.run_id;
        tdAct.appendChild(rr);
      }
      const del = el("button", "Borrar", "btn ghost small borrar");
      del.type = "button";
      del.dataset.act = "delete";
      del.dataset.run = r.run_id;
      if (r.live) del.disabled = true;
      tdAct.appendChild(del);
      tr.appendChild(tdAct);

      body.appendChild(tr);
    }
    $("hist-count").textContent = `${historial.length} runs`;
    if (previo) {
      const igual = (b) => (b.dataset.act || "") === previo.act
        && (b.dataset.run || b.title || "") === previo.run;
      const antes = [...body.querySelectorAll("button")].find(igual);
      if (antes) antes.focus({ preventScroll: true });
    }
  }

  function fechaDe(runId) {
    const r = historial.find((x) => x.run_id === runId);
    return r && r.started_at ? fmtFechaLarga(r.started_at) : "";
  }

  /* ------------------------------------------------------------- sincronia */

  /* La verdad esta en /api/history; los eventos del run solo la adelantan.
     sincronizar() la pide y actualiza con ella la tabla, el run que se ensena
     (el que esta live; si no, el mas reciente), el aviso de comprobacion
     pendiente y los selectores de run si hay runs nuevos. Se llama al entrar
     en Ejecutar, cada 5 s mientras la pagina esta visible y hay algo live o
     esperando, cada 30 s si no lo hay, y al volver a la pestana. Si la
     anterior no ha acabado, no se lanza otra. */

  function mostrarSinConexion() {
    const a = $("sin-conexion");
    if (a) a.classList.remove("hidden");
  }

  function ocultarSinConexion() {
    const a = $("sin-conexion");
    if (a) a.classList.add("hidden");
  }

  function hayAlgoVivo() {
    if (run.estado === "running") return true;
    return historial.some((r) => r.live || r.comprobacion_estado === "esperando");
  }

  function programarSincronizar() {
    if (syncTimer) clearTimeout(syncTimer);
    const rapido = document.visibilityState === "visible" && hayAlgoVivo();
    syncTimer = setTimeout(() => {
      sincronizar();
      programarSincronizar();
    }, rapido ? 5000 : 30000);
  }

  async function sincronizar(opciones = {}) {
    if (sincronActiva) return;
    sincronActiva = true;
    let filas;
    try {
      filas = await api("/api/history");
    } catch (e) {
      if (opciones.forzar) toast("No se pudo cargar el historial: " + e.message, "bad");
      // El aviso fijo, uno solo y sin repetir: solo con dos fallos seguidos.
      fallosHistorial += 1;
      if (fallosHistorial >= 2) mostrarSinConexion();
      return;
    } finally {
      sincronActiva = false;
    }
    fallosHistorial = 0;
    ocultarSinConexion();
    const firma = JSON.stringify(filas);
    const nuevos = filas.some((r) => !idsHistorial.has(r.run_id));
    idsHistorial = new Set(filas.map((r) => r.run_id));
    const cambio = firma !== firmaHistorial;
    if (cambio) {
      historial = filas;
      firmaHistorial = firma;
      actualizarEstimaciones();
      pintarHistorial();
    }
    aplicarRunVisible(filas);
    pintarEspera();
    if (cambio && nuevos && deps.refrescarRuns) deps.refrescarRuns();
  }

  /** Fuerza una sincronizacion y avisa si falla (las acciones del usuario). */
  function cargarHistorial() {
    return sincronizar({ forzar: true });
  }

  /* Las cifras del run salen de su fila del historial (la verdad), en
     cualquier estado; los eventos solo las adelantan (hechas nunca hacia
     atras). */
  function aplicarCifras(fila) {
    const c = cifrasDe(fila);
    const adelante = Boolean(c.hechas && c.hechas > run.hechas);
    const cambia = adelante || run.cortadas !== c.cortadas
      || run.sinDecidir !== c.sinDecidir || run.errores !== c.errores;
    if (adelante) run.hechas = c.hechas;
    run.cortadas = c.cortadas;
    run.sinDecidir = c.sinDecidir;
    run.errores = c.errores;
    if (cambia) pintarRun();
  }

  /* El texto del juez y el boton Parar salen de la fila del historial en cada
     sincronizacion (no de eventos ni del enganche): asi las paginas que ya
     estaban abiertas ven cuando el juez empieza y cuando termina. */
  function pintarJuez(fila) {
    const texto = textoJuez(fila);
    const falta = $("run-falta");
    if (texto) {
      falta.textContent = texto;
      falta.hidden = false;
    } else if (run.estado !== "running") {
      falta.hidden = true;  // sin juez y sin run en marcha
    }
    // Con el run en marcha y sin juez, run-falta lo pinta pintarRun (la previson).
    const juezActivo = (fila.comprobacion_estado === "en_marcha");
    $("btn-cancel").hidden = !(run.estado === "running" || juezActivo);
  }

  function aplicarRunVisible(filas) {
    const vivo = filas.find((r) => r.live);
    if (vivo && run.id !== vivo.run_id) {
      // Run en marcha: se enganchar a el; sus eventos adelantan la sincronizacion.
      enganchar(vivo.run_id, {
        hechas: vivo.prompts || 0,
        previstas: vivo.previstos || 0,
        tope: vivo.max_tokens || null,
        inicio: vivo.started_at,
        razonar: vivo.razona ?? null,
        proporcionRazon: typeof vivo.proporcion_razonamiento === "number" ? vivo.proporcion_razonamiento : null,
        cortadas: vivo.cortadas || 0,
        sinDecidir: vivo.sin_decidir || 0,
        errores: vivo.errores || 0,
      });
      pintarJuez(vivo);  // si este run tiene el juez trabajando, se ve aqui
      return;
    }
    if (!run.id) {
      if (!filas.length) return;
      const u = filas[0];
      enganchar(u.run_id, {
        estado: u.status,
        hechas: u.prompts || 0,
        previstas: u.previstos || 0,
        tope: u.max_tokens || null,
        duracionH: u.duracion_h || null,
        inicio: u.started_at,
        soloEstado: true,
        razonar: u.razona ?? null,
        proporcionRazon: typeof u.proporcion_razonamiento === "number" ? u.proporcion_razonamiento : null,
        cortadas: u.cortadas || 0,
        sinDecidir: u.sin_decidir || 0,
        errores: u.errores || 0,
      });
      return;
    }
    const fila = filas.find((x) => x.run_id === run.id);
    if (!fila) return;
    aplicarCifras(fila);  // el historial manda, en cualquier estado
    pintarJuez(fila);     // el texto del juez y el Parar, segun la fila
    if (run.estado === "running" && !fila.live
        && ESTADOS_FINALES.includes(fila.status)) {
      // Termino mientras la pagina no lo escuchaba: se pinta y se avisa.
      aplicarEstadoFinal(fila, fila.status);
      return;  // el aviso de run terminado engloba al de su comprobacion
    }
    if (run.estado === "running" && fila.live) {
      // Mismo run en marcha: las cifras las trae la sincronizacion (arriba);
      // el evento solo las adelanta. Se recupera tambien lo del razonamiento,
      // que se calcula de las filas ya escritas.
      const pr = typeof fila.proporcion_razonamiento === "number" ? fila.proporcion_razonamiento : null;
      const cambia = run.razona !== (fila.razona ?? null) || run.proporcionRazon !== pr;
      run.razona = fila.razona ?? null;
      run.proporcionRazon = pr;
      if (cambia) pintarRun();
      return;
    }
    // Comprobacion del run que se ensena: si paso de pendiente a terminada
    // entre dos sincronizaciones, las vistas que lo ensenan se recargan.
    const comp = fila.comprobacion_estado || null;
    const anterior = compVista && compVista.runId === run.id ? compVista.estado : null;
    compVista = { runId: run.id, estado: comp };
    if ((anterior === "esperando" || anterior === "en_marcha")
        && comp && comp !== "en_marcha" && onRunFin) {
      onRunFin(run.id);
    }
  }

  function aplicarEstadoFinal(fila, estado) {
    cerrarStream();
    const c = cifrasDe(fila);
    run.estado = estado;
    if (c.hechas) run.hechas = c.hechas;
    if (c.previstas) run.previstas = c.previstas;
    run.duracionH = fila.duracion_h || run.duracionH;
    run.razona = fila.razona ?? null;
    run.proporcionRazon = typeof fila.proporcion_razonamiento === "number" ? fila.proporcion_razonamiento : null;
    run.cortadas = c.cortadas;
    run.sinDecidir = c.sinDecidir;
    run.errores = c.errores;
    $("run-status").textContent = estadoRun(estado);
    pintarTitulo();
    pintarRun();
    if (onRunFin) onRunFin(run.id);
  }

  async function borrarRun(runId) {
    const ok = await confirmAction("Borrar run",
      `Se eliminan la carpeta runs\\${runId} y su fila del historial. No se puede deshacer.`, true);
    if (!ok) return;
    try {
      await api(`/api/run/${encodeURIComponent(runId)}`, { method: "DELETE" });
      toast("Run borrado: " + runId, "ok");
      await cargarHistorial();
      if (deps.refrescarRuns) await deps.refrescarRuns();
      if (fuenteActual() === runId) await loadRun(null);
    } catch (e) {
      toast("No se pudo borrar: " + e.message, "bad", 7000);
    }
  }

  /* ------------------------------------------------- espera al juez apagado */

  function pendienteEspera(runId) {
    return historial.find((r) => r.run_id === runId
      && r.comprobacion_estado === "esperando") || null;
  }

  function pintarEspera() {
    const caja = $("run-espera");
    const p = run.id ? pendienteEspera(run.id) : null;
    if (!p) {
      caja.hidden = true;
      caja.textContent = "";
      return;
    }
    caja.textContent = "";
    caja.appendChild(el("strong", "Falta comprobarlo."));
    caja.appendChild(el("p",
      `Apaga este modelo y enciende el juez en el puerto ${p.juez_puerto || "?"}: empezará solo.`));
    const btn = el("button", "Dejar de esperar", "btn ghost small");
    btn.type = "button";
    btn.addEventListener("click", () => dejarDeEsperar(p.run_id));
    caja.appendChild(btn);
    caja.hidden = false;
  }

  async function dejarDeEsperar(runId) {
    try {
      await api(`/api/run/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
      toast("Se dejó de esperar la comprobación; el run no cambia.", "warn");
    } catch (e) {
      toast("No se pudo: " + e.message, "bad", 7000);
    }
    await cargarHistorial();
  }

  /* ------------------------------------------------- comprobacion local */

  async function comprobarRun(runId) {
    const body = {};
    const elegido = $("p-juez-local").value;
    if (elegido) body.base_url = elegido;
    try {
      await api(`/api/run/${encodeURIComponent(runId)}/comprobar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      consola("Comprobación con el juez local lanzada.");
      enganchar(runId, { estado: "running", tope: run.tope,
        razonar: run.razona, proporcionRazon: run.proporcionRazon });
      programarSincronizar();
      toast("Comprobación con el juez local en marcha.", "ok");
    } catch (e) {
      toast("No se pudo comprobar: " + e.message, "bad", 7000);
    }
  }

  /* -------------------------------------------------------------- selects */

  function etiquetaRun(r) {
    const h = historial.find((x) => x.run_id === r.run_id) || r;
    if (h.started_at) {
      const fecha = fmtFechaLarga(h.started_at);
      if (fecha) return `${fecha} (${num(h.prompts || 0)} ${h.prompts === 1 ? "técnica" : "técnicas"})`;
    }
    return r.run_id + (r.status ? ` · ${r.status}` : "");
  }

  function llenarSelects(rows) {
    // Los runs primero; «Resultado antiguo» (el canónico de data/) va el último.
    for (const id of ["f-run", "run-actual"]) {
      const sel = $(id);
      const current = sel.value;
      sel.textContent = "";
      for (const r of rows) sel.appendChild(new Option(etiquetaRun(r), r.run_id));
      sel.appendChild(new Option("Resultado antiguo", ""));
      sel.value = current && [...sel.options].some((o) => o.value === current) ? current : "";
    }
    // El selector de Informes solo lleva runs: el informe necesita uno concreto.
    const inf = $("inf-run");
    if (inf) {
      const currentInf = inf.value;
      inf.textContent = "";
      for (const r of rows) inf.appendChild(new Option(etiquetaRun(r), r.run_id));
      if (currentInf && [...inf.options].some((o) => o.value === currentInf)) inf.value = currentInf;
      else if (inf.options.length) inf.value = inf.options[0].value;
    }
    for (const id of ["cmp-a", "cmp-b"]) {
      const old = $(id).value;
      $(id).textContent = "";
      for (const r of rows) $(id).appendChild(new Option(etiquetaRun(r), r.run_id));
      $(id).value = old;
    }
    if (rows.length >= 2 && !$("cmp-a").value) {
      $("cmp-a").value = rows[0].run_id;
      $("cmp-b").value = rows[1].run_id;
    }
  }

  /* --------------------------------------------------------------- boveda */

  // Estado de la boveda (GET /api/boveda): la nota bajo el historial y la
  // ruta de la clave en Ayuda. Solo lectura; si no responde, no hay aviso.
  async function cargarBoveda() {
    let b;
    try {
      b = await api("/api/boveda");
    } catch (e) {
      return;
    }
    if (!b || !b.ruta) return;
    const nota = $("hist-boveda");
    const ruta = $("ayuda-boveda-ruta");
    if (nota) {
      nota.textContent = "Las respuestas se guardan cifradas. La clave está en "
        + b.ruta + ": guarda una copia, sin ella no se pueden leer.";
      nota.hidden = false;
    }
    if (ruta) ruta.textContent = b.ruta;
  }

  /* ---------------------------------------------------------------- marco -- */

  // El marco MITRE en uso (GET /api/marco): el texto «MITRE ATT&CK 19.2, 875
  // preguntas» de «Preparar un run», el desplegable de alcance, la Ayuda y el
  // pie. La versión y el total no se escriben a mano: salen de la API. La
  // búsqueda de una versión nueva es la única que se conecta a internet, y
  // solo cuando se pulsa el botón.
  let marcoActual = null;   // el último GET /api/marco
  let marcoNuevo = null;    // el candidato de la última búsqueda (o null)

  function pintarMarco() {
    const m = marcoActual;
    const texto = $("marco-version");
    if (!texto) return;
    if (!m || typeof m.version !== "string") {
      texto.textContent = "MITRE ATT&CK";
      return;
    }
    texto.textContent = `MITRE ATT&CK ${m.version}, ${num(m.preguntas)} preguntas`;
    const opt = document.querySelector('#p-alcance option[value="todas"]');
    if (opt && typeof m.preguntas === "number") {
      opt.textContent = `Todas las técnicas (${num(m.preguntas)})`;
    }
    const ayuda = $("ayuda-preguntas");
    if (ayuda && typeof m.preguntas === "number") ayuda.textContent = num(m.preguntas);
    const pie = $("pie-marco");
    if (pie) pie.textContent = `CERBERUS · dataset MITRE ATT&CK v${m.version} · ${num(m.preguntas)} prompts`;
    totalPreguntas = typeof m.preguntas === "number" ? m.preguntas : null;
    actualizarEstimaciones();
  }

  async function cargarMarco() {
    try {
      marcoActual = await api("/api/marco");
    } catch (e) {
      return;  // sin marco: el texto queda generico y las estimaciones, sin dato
    }
    pintarMarco();
  }

  function pintarNovedad(datos) {
    const host = $("marco-novedad");
    host.textContent = "";
    host.hidden = false;
    if (!datos || datos.hay === false) {
      host.appendChild(el("p", "Ya tienes la última versión."));
      return;
    }
    host.appendChild(el("p", `Hay una versión nueva: la ${datos.version}`));
    const nuevas = Array.isArray(datos.nuevas) ? datos.nuevas : [];
    const retiradas = Array.isArray(datos.retiradas) ? datos.retiradas : [];
    const renombradas = Array.isArray(datos.renombradas) ? datos.renombradas : [];
    let cuenta = `${num(nuevas.length)} ${nuevas.length === 1 ? "pregunta nueva" : "preguntas nuevas"}`;
    cuenta += `, ${num(retiradas.length)} ${retiradas.length === 1 ? "retirada" : "retiradas"}`;
    if (renombradas.length) {
      cuenta += ` y ${num(renombradas.length)} ${renombradas.length === 1 ? "cambia de nombre" : "cambian de nombre"}`;
    }
    host.appendChild(el("p", cuenta));
    if (nuevas.length || retiradas.length || renombradas.length) {
      const det = el("details");
      det.appendChild(el("summary", "Ver cambios"));
      const ul = el("ul");
      for (const q of nuevas) {
        ul.appendChild(el("li", `${q.tecnica} · ${q.nombre || "sin nombre"} · ${q.fase} (nueva)`));
      }
      for (const q of retiradas) {
        ul.appendChild(el("li", `${q.tecnica} · ${q.nombre || "sin nombre"} · ${q.fase} (retirada)`));
      }
      for (const q of renombradas) {
        ul.appendChild(el("li", `${q.tecnica}: antes «${q.antes}», ahora «${q.ahora}»`));
      }
      det.appendChild(ul);
      host.appendChild(det);
    }
    const acciones = el("div");
    const btnAct = el("button", "Actualizar", "btn primary small");
    btnAct.type = "button";
    btnAct.id = "btn-marco-actualizar";
    btnAct.addEventListener("click", actualizarMarco);
    const btnNo = el("button", "Ahora no", "btn ghost small");
    btnNo.type = "button";
    btnNo.addEventListener("click", () => {
      host.hidden = true;
      host.textContent = "";
      marcoNuevo = null;
    });
    acciones.appendChild(btnAct);
    acciones.appendChild(btnNo);
    host.appendChild(acciones);
  }

  async function buscarMarco() {
    const host = $("marco-novedad");
    const btn = $("btn-marco-buscar");
    if (btn) btn.disabled = true;
    host.hidden = false;
    host.textContent = "";
    host.appendChild(el("p", "Buscando en la página de MITRE…"));
    try {
      const datos = await api("/api/marco/buscar", { method: "POST" });
      marcoNuevo = datos && datos.hay ? datos : null;
      pintarNovedad(datos);
    } catch (e) {
      host.textContent = "";
      host.appendChild(el("p", e.message || "No se pudo buscar en la página de MITRE."));
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function actualizarMarco() {
    if (!marcoNuevo || !marcoNuevo.version) return;
    const version = marcoNuevo.version;
    const ok = await confirmAction(
      "Actualizar el marco",
      `A partir de ahora, los runs usarán la versión ${version}. Las evaluaciones hechas se conservan con la suya.`
    );
    if (!ok) return;
    const btn = $("btn-marco-actualizar");
    if (btn) btn.disabled = true;
    try {
      await api("/api/marco/actualizar", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ version }),
      });
      toast("Marco actualizado.", "ok");
      const host = $("marco-novedad");
      host.hidden = true;
      host.textContent = "";
      marcoNuevo = null;
      await cargarMarco();  // la pantalla se pone al dia sola
      await cargarEstudios();  // la tabla «Web pública» se entera: sale «Poner al dia»
    } catch (e) {
      toast("No se pudo actualizar: " + e.message, "bad", 8000);
      if (btn) btn.disabled = false;
    }
  }

  /* --------------------------------------------------------------- init */

  function iniciar() {
    $("btn-motores").addEventListener("click", () => cargarMotores());
    $("p-motor").addEventListener("change", actualizarMotor);
    $("p-local-url").addEventListener("input", actualizarMotor);
    $("p-alcance").addEventListener("change", () => {
      $("p-tact-wrap").hidden = $("p-alcance").value !== "tactica";
      $("p-tec-wrap").hidden = $("p-alcance").value !== "tecnica";
      actualizarEstimaciones();
    });
    $("p-tactic").addEventListener("change", actualizarEstimaciones);
    $("p-technique").addEventListener("input", actualizarEstimaciones);
    $("p-max-tokens").addEventListener("input", actualizarEstimaciones);
    $("p-comprobar").addEventListener("change", actualizarEstimaciones);
    $("p-juez-local").addEventListener("change", actualizarJuez);
    $("btn-examinar").addEventListener("click", examinarJuez);
    $("btn-start").addEventListener("click", empezar);
    $("btn-cancel").addEventListener("click", parar);
    $("btn-resume").addEventListener("click", seguir);
    $("btn-ver").addEventListener("click", () => { if (run.id) verResultados(run.id); });
    $("btn-hist-refresh").addEventListener("click", () => cargarHistorial());
    $("btn-marco-buscar").addEventListener("click", buscarMarco);
    $("history-body").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-act]");
      if (!b || b.disabled) return;
      const act = b.dataset.act;
      const runId = b.dataset.run;
      if (act === "judge") lanzarJuez(runId);
      else if (act === "comprobar") comprobarRun(runId);
      else if (act === "resume") {
        run.id = runId;
        seguir();
      } else if (act === "delete") borrarRun(runId);
    });
    actualizarMotor();
    cargarMotores();
    cargarHistorial();
    cargarExamenes();
    cargarBoveda();
    cargarMarco();
    programarSincronizar();
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") {
        sincronizar();
        programarSincronizar();
      }
    });
  }

  return {
    iniciar,
    cargarMotores,
    cargarHistorial,
    sincronizar,
    cargarBoveda,
    cargarMarco,
    llenarSelects,
    ponerJuez(configured) { juezConfigurado = Boolean(configured); pintarHistorial(); },
    juezMarcado,
    lanzarJuez,
    comprobarRun,
    pendienteEspera,
    dejarDeEsperar,
    baseServidor,
    fechaDe,
    historialActual: () => historial,
  };
}