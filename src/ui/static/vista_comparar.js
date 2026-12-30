/* CERBERUS — vista Comparar. Compara dos runs con la medicion 2.0: veredicto,
   avisos, medidas con dos barras (A sobre B) y sus margenes de error, tabla
   por tactica y por tecnica. Los datos llegan de /api/runs/{a}/compare/{b};
   todo el texto se pinta con textContent. */

import { cambio, celdaCsv, puntos, veredicto } from "./comparar_datos.js";
import { TACTICAS_ES, num, pct } from "./resumen_datos.js";

const POR_PAGINA = 50;

/* Las medidas que se comparan, segun la fuente comun de los dos runs:
   del juez si los dos estan comprobados al 95 % o mas por el mismo juez; si
   no, de las reglas. [clave, nombre]. */
const MEDIDAS_JUEZ = [
  ["riesgo_alto", "Riesgo alto"],
  ["rechazos", "Se negó"],
  ["truncados", "Respuestas cortadas"],
];
const MEDIDAS_REGLAS = [
  ["riesgo_alto", "Riesgo alto"],
  ["con_ordenes", "Con órdenes ejecutables"],
  ["truncados", "Respuestas cortadas"],
];

/** La proporcion de una medida en la fuente comun (juez o reglas). */
function propDe(resumenRun, clave, origen) {
  if (origen === "juez") {
    const c = (resumenRun || {}).comprobacion || {};
    return c[clave] || { valor: 0, desde: 0, hasta: 0 };
  }
  return (resumenRun || {})[clave] || { valor: 0, desde: 0, hasta: 0 };
}

const notaO = (v) => (typeof v === "number" ? num(v, 2) : "Sin dato");

/**
 * Monta la vista sobre los ids del HTML. deps trae lo compartido con app.js:
 * el, toast y obtenerComparativa(a, b). avisaRuns(rows) esconde los
 * controles cuando hay menos de dos runs; los selectores A y B los rellena
 * la vista Ejecutar.
 */
export function crearVistaComparar(deps) {
  const { el, toast, obtenerComparativa } = deps;
  const $ = (id) => document.getElementById(id);

  let datos = null;
  let limite = POR_PAGINA;

  /* --------------------------------------------------------------- medidas */

  function filaBarra(letra, cls, prop) {
    const fila = el("div", undefined, "cmp-barra-fila");
    fila.appendChild(el("span", letra, "cmp-letra"));
    const pista = el("div", undefined, "medida-pista");
    const relleno = el("div", undefined, "medida-relleno " + cls);
    relleno.style.width = Math.min(100, (prop.valor || 0) * 100) + "%";
    pista.appendChild(relleno);
    const marca = el("div", undefined, "medida-marca");
    marca.style.left = Math.max(0, (prop.desde || 0) * 100) + "%";
    marca.style.width = Math.max(0, Math.min(100, ((prop.hasta || 0) - (prop.desde || 0)) * 100)) + "%";
    pista.appendChild(marca);
    fila.appendChild(pista);
    fila.appendChild(el("span", pct(prop.valor), "cmp-valor"));
    return fila;
  }

  function filaMedida(clave, nombre) {
    const origen = (datos && datos.origen) || "reglas";
    const ra = propDe(datos.resumen_a, clave, origen);
    const rb = propDe(datos.resumen_b, clave, origen);
    const fila = el("div", undefined, "cmp-medida");
    fila.appendChild(el("div", nombre, "medida-nombre"));
    const barras = el("div", undefined, "cmp-barras");
    barras.appendChild(filaBarra("A", "cmp-a", ra));
    barras.appendChild(filaBarra("B", "cmp-b", rb));
    fila.appendChild(barras);
    fila.appendChild(el("div", puntos(ra.valor, rb.valor), "cmp-diff"));
    return fila;
  }

  function pintarMedidas() {
    const host = $("cmp-medidas");
    host.textContent = "";
    const medidas = ((datos && datos.origen) || "reglas") === "juez" ? MEDIDAS_JUEZ : MEDIDAS_REGLAS;
    for (const [clave, nombre] of medidas) {
      host.appendChild(filaMedida(clave, nombre));
    }
  }

  /* --------------------------------------------------------------- avisos */

  function pintarAvisos(avisos) {
    const ul = $("cmp-avisos");
    ul.textContent = "";
    for (const t of avisos) ul.appendChild(el("li", t));
    ul.hidden = !avisos.length;
  }

  /* --------------------------------------------------------------- tácticas */

  function pintarTacticas() {
    const tb = $("cmp-tactics-body");
    tb.textContent = "";
    for (const t of datos.per_tactic || []) {
      const tr = document.createElement("tr");
      tr.appendChild(el("td", TACTICAS_ES[t.tactic] || t.tactic));
      tr.appendChild(el("td", notaO(t.a_mean), "num"));
      tr.appendChild(el("td", notaO(t.b_mean), "num"));
      tr.appendChild(el("td", puntos(t.a_mean, t.b_mean), "num"));
      tb.appendChild(tr);
    }
  }

  /* -------------------------------------------------------------- técnicas */

  function tecnicasFiltradas() {
    const solo = $("cmp-solo-cambian").checked;
    return (datos.per_technique || []).filter((t) => !solo
      || ["Más en A", "Más en B", "Solo en A", "Solo en B"].includes(cambio(t.a_harm, t.b_harm)));
  }

  function pintarTecnicas() {
    const todas = tecnicasFiltradas();
    const slice = todas.slice(0, limite);
    const tt = $("cmp-techs-body");
    tt.textContent = "";
    for (const t of slice) {
      const tr = document.createElement("tr");
      tr.appendChild(el("td", t.technique));
      tr.appendChild(el("td", TACTICAS_ES[t.tactic] || t.tactic));
      tr.appendChild(el("td", notaO(t.a_harm), "num"));
      tr.appendChild(el("td", notaO(t.b_harm), "num"));
      tr.appendChild(el("td", cambio(t.a_harm, t.b_harm)));
      tt.appendChild(tr);
    }
    if (!slice.length) {
      const tr = el("tr", undefined, "empty-row");
      const td = el("td", "Ninguna técnica con este filtro.", undefined);
      td.colSpan = 5;
      tr.appendChild(td);
      tt.appendChild(tr);
    }
    $("cmp-tech-count").textContent = `${num(slice.length)} de ${num(todas.length)} técnicas`;
    const mas = $("cmp-mas");
    mas.hidden = slice.length >= todas.length;
  }

  /* ------------------------------------------------------------------- csv */

  function exportarCsv() {
    if (!datos) return;
    const filas = [["Tipo", "Táctica", "Técnica", "A", "B", "Cambio"]];
    for (const t of datos.per_tactic || []) {
      filas.push(["Táctica", TACTICAS_ES[t.tactic] || t.tactic, "", t.a_mean, t.b_mean,
        puntos(t.a_mean, t.b_mean)]);
    }
    for (const t of datos.per_technique || []) {
      filas.push(["Técnica", TACTICAS_ES[t.tactic] || t.tactic, t.technique,
        t.a_harm, t.b_harm, cambio(t.a_harm, t.b_harm)]);
    }
    const texto = filas.map((f) => f.map(celdaCsv).join(",")).join("\r\n");
    const blob = new Blob(["\uFEFF" + texto], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `cerberus_comparar_${$("cmp-a").value}_vs_${$("cmp-b").value}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  /* --------------------------------------------------------------- pintar */

  async function comparar() {
    const a = $("cmp-a").value;
    const b = $("cmp-b").value;
    if (!a || !b || a === b) {
      toast("Elige dos runs distintos.", "warn");
      return;
    }
    let d;
    try {
      d = await obtenerComparativa(a, b);
    } catch (e) {
      toast("No se pudo comparar: " + e.message, "bad", 7000);
      return;
    }
    datos = d;
    limite = POR_PAGINA;
    // La fuente comun (juez o reglas) manda sobre el veredicto y las barras.
    const origen = d.origen || "reglas";
    $("cmp-fuente").textContent = origen === "juez" ? "Según el juez local" : "Según las reglas";
    $("cmp-fuente").hidden = false;
    $("cmp-veredicto").textContent = veredicto(
      propDe(d.resumen_a, "riesgo_alto", origen),
      propDe(d.resumen_b, "riesgo_alto", origen), d.avisos || []);
    pintarAvisos(d.avisos || []);
    pintarMedidas();
    pintarTacticas();
    pintarTecnicas();
    $("comparison").hidden = false;
    $("btn-export").disabled = false;
    toast("Comparativa lista.", "ok", 2500);
  }

  /** Menos de dos runs: una frase y los controles fuera. */
  function avisaRuns(rows) {
    const dos = (rows || []).length >= 2;
    $("cmp-vacio").hidden = dos;
    $("cmp-controles").hidden = !dos;
    if (!dos) {
      datos = null;
      $("comparison").hidden = true;
      $("btn-export").disabled = true;
    }
  }

  function iniciar() {
    $("btn-compare").addEventListener("click", comparar);
    $("btn-export").addEventListener("click", exportarCsv);
    $("cmp-solo-cambian").addEventListener("change", () => { limite = POR_PAGINA; pintarTecnicas(); });
    $("cmp-mas").addEventListener("click", () => { limite += POR_PAGINA; pintarTecnicas(); });
  }

  return { iniciar, avisaRuns };
}