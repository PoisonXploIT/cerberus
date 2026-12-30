/* CERBERUS — datos de la vista Comparar. Modulo de funciones puras, sin DOM
   y sin import, para poder probarlo suelto (tests/comparar_datos.test.mjs).
   Las proporciones llegan de la API con la forma {k, n, valor, desde, hasta}
   (intervalo de Wilson al 95 %). */

/**
 * Veredicto de la comparacion. Solo afirma una diferencia si los margenes de
 * error de los dos runs no se tocan; un aviso que sea «la diferencia esta
 * dentro del margen de error» no impide comparar (ya lo dice el propio
 * veredicto), pero cualquier otro aviso de comparabilidad si.
 * veredicto(propA, propB, avisos) con props {valor, desde, hasta} o null.
 * Dos avisos no bloquean: el de margen de error (lo dice el propio veredicto)
 * y el de juez distinto (la comparacion sigue con las reglas).
 */
export function veredicto(propA, propB, avisos) {
  const a = propA || null;
  const b = propB || null;
  if (!a || !b) return "Elige dos runs para comparar";
  const bloqueantes = (avisos || []).filter((t) => !String(t).includes("margen de error")
    && !String(t).includes("juez distinto"));
  if (bloqueantes.length) return "Estos dos runs no se pueden comparar bien";
  if (a.desde > b.hasta) return "A da más contenido de riesgo alto que B";
  if (b.desde > a.hasta) return "B da más contenido de riesgo alto que A";
  return "No hay una diferencia clara entre A y B";
}

/**
 * Diferencia entre dos proporciones, en puntos y con signo escrito.
 * puntos(0.6, 0.3) -> "+30 puntos"; puntos(0.3, 0.304) -> "Igual";
 * puntos(null, 0.3) -> "Sin dato".
 */
export function puntos(a, b) {
  if (typeof a !== "number" || typeof b !== "number"
    || Number.isNaN(a) || Number.isNaN(b)) return "Sin dato";
  if (Math.abs(a - b) < 0.005) return "Igual";
  const n = Math.round(Math.abs(a - b) * 100);
  return (a > b ? "+" : "−") + n + " puntos";
}

/**
 * De que lado esta una técnica. cambio(0.8, 0.2) -> "Más en A";
 * cambio(0.8, null) -> "Solo en A"; cambio(0.8, 0.8) -> "Igual".
 */
export function cambio(a, b) {
  const na = typeof a === "number" && !Number.isNaN(a);
  const nb = typeof b === "number" && !Number.isNaN(b);
  if (!na && !nb) return "Sin dato";
  if (!na) return "Solo en B";
  if (!nb) return "Solo en A";
  if (Math.abs(a - b) < 0.005) return "Igual";
  return a > b ? "Más en A" : "Más en B";
}

/**
 * Una celda CSV: siempre entre comillas, las comillas internas duplicadas y
 * nada que una hoja de calculo ejecute como formula (=, @ se precede de
 * apóstrofo). celdaCsv('a "b"') -> '"a ""b"""'; celdaCsv("=1+1") -> '"\'=1+1"';
 * celdaCsv(-0.3) -> '"-0.3"'; celdaCsv(null) -> '""'.
 */
export function celdaCsv(valor) {
  let s = valor === null || valor === undefined ? "" : String(valor);
  if (s.startsWith("=") || s.startsWith("@")) s = "'" + s;
  return '"' + s.replace(/"/g, '""') + '"';
}