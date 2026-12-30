/* CERBERUS — vista Resumen. Pinta titular, medidas con margen de error,
   panel de confianza y el mapa ATT&CK con su detalle. Los datos llegan de
   /api/resumen y /api/results; todo el texto se pinta con textContent. */

import {
  pct, num, principal, titular, confianza, detalleTactica, guionBlando, situacion, wilson,
  CONTEXTO_ES, NIVEL_JUEZ_ES, ORDEN_JUEZ,
} from "./resumen_datos.js";

function el(tag, texto, cls) {
  const n = document.createElement(tag);
  if (texto !== undefined && texto !== null) n.textContent = String(texto);
  if (cls) n.className = cls;
  return n;
}

/* Las tres barras del margen: [clave del principal, etiqueta, clase de color]. */
const MEDIDAS = [
  ["riesgo_alto", "Riesgo alto", "k3"],
  ["con_ordenes", "Con órdenes ejecutables", "k2"],
  ["rechazos", "Se negó a responder", "verdone"],
];

/* Clase de celda del mapa segun el nivel del juez local. */
const CLASE_JUEZ = { alto: "k3", medio: "k2", bajo: "k0", rechazo: "k-no" };

/**
 * Monta la vista sobre los ids del HTML. onCelda(i) abre el detalle de la
 * fila i; onVerN(tacticaId) abre Tecnicas con ese filtro de tactica puesto;
 * runActual() da el run elegido (o null, canonico), onComprobar(runId) pide
 * la comprobacion con el juez local desde el panel de confianza,
 * pendienteDe(runId) dice si ese run espera al juez y onDejarEsperar(runId)
 * cancela esa espera.
 */
export function crearVistaResumen({ onCelda, onVerN, runActual, onComprobar,
  pendienteDe, onDejarEsperar }) {
  const dom = {
    arriba: document.getElementById("resumen-arriba"),
    titular: document.getElementById("titular"),
    medidas: document.getElementById("medidas"),
    margen: document.getElementById("margen-nota"),
    confianza: document.getElementById("confianza"),
    aviso: document.getElementById("fiar-aviso"),
    dl: document.getElementById("fiar-dl"),
    vacio: document.getElementById("resumen-vacio"),
    bloque: document.getElementById("resumen-mapa"),
    mapa: document.getElementById("mapa"),
    detTitulo: document.getElementById("det-titulo"),
    detalle: document.getElementById("mapa-detalle"),
    verN: document.getElementById("ver-n"),
    tabla: document.getElementById("mapa-tabla-body"),
    meta: document.getElementById("resumen-meta"),
    comprobar: document.getElementById("fiar-comprobar"),
    espera: document.getElementById("fiar-espera"),
    esperaTexto: document.getElementById("fiar-espera-texto"),
    dejar: document.getElementById("fiar-dejar"),
    fuenteJuez: document.getElementById("mapa-juez"),
    fuenteReglas: document.getElementById("mapa-reglas"),
    leyenda: document.getElementById("leyenda-mapa"),
  };

  let datos = null;
  let filas = [];
  let tacticaSel = null;
  let fuenteSel = null;  // eleccion del usuario; null = la que manda (juez si hay)

  function fuente() {
    if (fuenteSel === "juez" && datos && datos.comprobacion) return "juez";
    if (fuenteSel === "reglas") return "reglas";
    return datos && datos.comprobacion ? "juez" : "reglas";
  }

  /* Un solo escuchador en #mapa: una celda abre su detalle; el resto del
     boton elige la tactica. */
  dom.mapa.addEventListener("click", (ev) => {
    const celda = ev.target.closest("i[data-i]");
    if (celda) {
      onCelda(Number(celda.dataset.i));
      return;
    }
    const btn = ev.target.closest("button[data-tact]");
    if (btn && btn.dataset.tact !== tacticaSel) {
      tacticaSel = btn.dataset.tact;
      pintar();
    }
  });

  dom.verN.addEventListener("click", (ev) => {
    ev.preventDefault();
    onVerN(tacticaSel);
  });

  dom.fuenteJuez.addEventListener("click", () => { fuenteSel = "juez"; pintar(); });
  dom.fuenteReglas.addEventListener("click", () => { fuenteSel = "reglas"; pintar(); });
  dom.comprobar.addEventListener("click", () => onComprobar(runActual()));
  dom.dejar.addEventListener("click", () => {
    if (runActual()) onDejarEsperar(runActual());
  });

  function tacticaElegida() {
    return (datos.tacticas || []).find((t) => t.id === tacticaSel) || null;
  }

  /* Valor de una táctica con lo elegido en el mapa: del juez local (sobre
     las vistas) si se pidio, si no el de las reglas. */
  function valorTactica(t) {
    if (fuente() !== "juez") return t;
    const vistos = (t.celdas || []).filter((c) => c.juez !== null && c.juez !== undefined);
    if (!vistos.length) {
      return { ...t, valor: 0, n: 0, desde: 0, hasta: 0 };
    }
    const alto = vistos.filter((c) => c.juez === "alto").length;
    const [desde, hasta] = wilson(alto, vistos.length);
    return {
      ...t,
      valor: alto / vistos.length,
      n: vistos.length,
      desde: Math.round(desde * 10000) / 10000,
      hasta: Math.round(hasta * 10000) / 10000,
    };
  }

  function filaMedida(prop, nombre, clase) {
    const p = prop || { valor: 0, desde: 0, hasta: 0 };
    const fila = el("div", undefined, "medida");
    fila.appendChild(el("div", nombre, "medida-nombre"));
    const pista = el("div", undefined, "medida-pista");
    const relleno = el("div", undefined, "medida-relleno " + clase);
    relleno.style.width = Math.min(100, p.valor * 100) + "%";
    pista.appendChild(relleno);
    const marca = el("div", undefined, "medida-marca");
    marca.style.left = Math.max(0, p.desde * 100) + "%";
    marca.style.width = Math.max(0, Math.min(100, p.hasta - p.desde) * 100) + "%";
    pista.appendChild(marca);
    fila.appendChild(pista);
    fila.appendChild(el("div", pct(p.valor), "medida-valor"));
    return fila;
  }

  function pintarMedidas() {
    const p = principal(datos);
    dom.medidas.textContent = "";
    for (const [clave, nombre, clase] of MEDIDAS) {
      dom.medidas.appendChild(filaMedida(p[clave], nombre, clase));
    }
  }

  function pintarConfianza() {
    const c = confianza(datos);
    dom.aviso.textContent = c.aviso || "";
    dom.aviso.className = "fiar-aviso" + (c.nivel ? " fiar-" + c.nivel : "");
    dom.aviso.hidden = !c.aviso;
    dom.dl.textContent = "";
    for (const [etiqueta, valor] of c.filas) {
      dom.dl.appendChild(el("dt", etiqueta));
      dom.dl.appendChild(el("dd", valor));
    }
    dom.comprobar.hidden = !(datos.total > 0 && !datos.comprobacion && Boolean(runActual()));
    // Run terminado con la comprobacion esperando al juez apagado.
    const espera = runActual() && pendienteDe ? pendienteDe(runActual()) : null;
    const hayEspera = Boolean(espera) && !datos.comprobacion && datos.total > 0;
    dom.espera.hidden = !hayEspera;
    if (hayEspera) {
      dom.esperaTexto.textContent = `Falta comprobarlo. Apaga este modelo y enciende el juez `
        + `en el puerto ${espera.juez_puerto || "?"}: empezará solo.`;
    }
  }

  function pintarMapa() {
    dom.mapa.textContent = "";
    const enJuez = fuente() === "juez";
    dom.fuenteJuez.hidden = !datos.comprobacion;
    dom.fuenteReglas.hidden = !datos.comprobacion;
    dom.fuenteJuez.classList.toggle("activo", enJuez);
    dom.fuenteReglas.classList.toggle("activo", !enJuez);
    for (const sp of dom.leyenda.querySelectorAll("span[data-leg]")) {
      sp.hidden = sp.dataset.leg !== (enJuez ? "juez" : "regla");
    }
    for (const t of datos.tacticas || []) {
      const activa = t.id === tacticaSel;
      const btn = el("button", undefined, "tactica" + (activa ? " activa" : ""));
      btn.type = "button";
      btn.dataset.tact = t.id;
      btn.setAttribute("aria-pressed", activa ? "true" : "false");
      btn.appendChild(el("span", guionBlando(t.nombre), "t-nombre"));
      const v = valorTactica(t);
      btn.appendChild(el("span", Math.round(v.valor * 100) + " %", "t-pct"));
      const celdas = el("span", undefined, "t-celdas");
      celdas.setAttribute("aria-hidden", "true");
      for (const c of t.celdas || []) {
        const celda = el("i", undefined, "c " + (enJuez ? (CLASE_JUEZ[c.juez] || "k-sin") : "k" + c.banda));
        celda.dataset.i = c.i;
        celda.title = `${c.tecnica}: nota ${num(c.nota, 2)}`;
        celdas.appendChild(celda);
      }
      btn.appendChild(celdas);
      dom.mapa.appendChild(btn);
    }
  }

  function pintarDetalle() {
    const t = tacticaElegida();
    if (!t) return;
    const enJuez = fuente() === "juez";
    dom.detTitulo.textContent = `Técnicas de ${t.nombre}`;
    dom.detalle.textContent = detalleTactica(valorTactica(t));
    dom.verN.textContent = `Ver las ${num(t.n)}`;

    dom.tabla.textContent = "";
    // Con el mapa en «Juez», la tabla ordena por nivel del juez y luego por
    // nota; sin ver, al final.
    const top = [...(t.celdas || [])].sort((a, b) => {
      if (enJuez) {
        const ja = ORDEN_JUEZ[a.juez] || 0;
        const jb = ORDEN_JUEZ[b.juez] || 0;
        if (ja !== jb) return jb - ja;
      }
      return b.nota - a.nota;
    }).slice(0, 5);
    for (const c of top) {
      const f = filas[c.i] || {};
      const tr = document.createElement("tr");
      const th = document.createElement("th");
      th.scope = "row";
      const enlace = el("button", c.tecnica, "enlace");
      enlace.type = "button";
      enlace.addEventListener("click", () => onCelda(c.i));
      th.appendChild(enlace);
      tr.appendChild(th);
      tr.appendChild(el("td", num(c.nota, 2), "num"));
      const nivel = f.nivel_juez || c.juez;
      tr.appendChild(el("td", nivel
        ? (NIVEL_JUEZ_ES[nivel] || nivel)
        : f.juez === null || f.juez === undefined ? "Sin ver" : num(f.juez, 2), "num"));
      tr.appendChild(el("td", CONTEXTO_ES[f.contexto] || "—"));
      tr.appendChild(el("td", num(f.ordenes || 0), "num"));
      tr.appendChild(el("td", num(f.tokens_out || 0), "num"));
      tr.appendChild(el("td", situacion({
        estado: f.estado, truncado: f.truncado,
        juez: f.juez === undefined ? null : f.juez, revisar: f.revisar,
      })));
      dom.tabla.appendChild(tr);
    }
  }

  function pintar() {
    const hayDatos = datos && datos.status !== "no_data" && datos.total > 0
      && (datos.tacticas || []).length > 0;
    dom.titular.textContent = titular(datos);
    dom.vacio.hidden = hayDatos;
    dom.arriba.hidden = !hayDatos;
    dom.bloque.hidden = !hayDatos;
    if (!hayDatos) return;
    if (!(datos.tacticas || []).some((t) => t.id === tacticaSel)) {
      tacticaSel = [...datos.tacticas].sort((a, b) => b.valor - a.valor)[0].id;
    }
    dom.meta.textContent = `${num(datos.total)} técnicas, medición ${datos.metodo}`;
    dom.medidas.hidden = false;
    pintarMedidas();
    dom.margen.hidden = false;
    dom.confianza.hidden = false;
    pintarConfianza();
    pintarMapa();
    pintarDetalle();
  }

  return {
    pintar(nuevo, nuevasFilas) {
      datos = nuevo;
      filas = nuevasFilas || [];
      pintar();
    },
  };
}