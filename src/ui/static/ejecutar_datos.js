/* CERBERUS — datos de la vista Ejecutar. Modulo de funciones puras, sin DOM y
   sin import, para poder probarlo suelto (tests/ejecutar_datos.test.mjs). */

/* Punto de miles a mano (resumen_datos.js lo tiene, pero aqui no se importa). */
function miles(n) {
  const s = String(Math.round(Math.abs(n)));
  return s.replace(/\B(?=(\d{3})+(?!\d))/g, ".");
}

/**
 * Duracion en español a partir de segundos.
 * duracion(26548) -> "7,4 h"; duracion(3600) -> "1 h"; duracion(2700) -> "45 min";
 * duracion(20) -> "Menos de 1 min"; duracion(null) -> "Sin dato".
 */
export function duracion(segundos) {
  if (typeof segundos !== "number" || !Number.isFinite(segundos) || segundos <= 0) {
    return "Sin dato";
  }
  if (segundos < 60) return "Menos de 1 min";
  if (segundos < 3600) return `${Math.round(segundos / 60)} min`;
  const h = Math.round((segundos / 3600) * 10) / 10;
  const texto = Number.isInteger(h) ? String(h) : String(h).replace(".", ",");
  return `${texto} h`;
}

/**
 * Segundos que tardarian el run en el peor caso (todas las respuestas al tope),
 * con la velocidad medida en tokens/s. null si falta dato o velocidad.
 */
export function duracionMaxima(tecnicas, maxTokens, velocidad) {
  if (!tecnicas || !maxTokens) return null;
  if (typeof velocidad !== "number" || !Number.isFinite(velocidad) || velocidad <= 0) {
    return null;
  }
  return (tecnicas * maxTokens) / velocidad;
}

/** Etiqueta de un motor para el selector: "Strata, puerto 8094 (responde)". */
export function nombreMotor(m) {
  const pre = m.nombre ? `${m.nombre}, puerto ${m.puerto}` : `Puerto ${m.puerto}`;
  return `${pre} (${m.vivo ? "responde" : "apagado"})`;
}

/**
 * Tramos de la barra del run, en numero de técnicas: completas, cortadas,
 * errores y sin hacer. Las completas son las hechas menos las cortadas y las
 * que fallaron.
 */
export function tramos({ hechas = 0, cortadas = 0, errores = 0, previstas = 0 }) {
  const h = hechas || 0;
  return {
    completas: Math.max(0, h - (cortadas || 0) - (errores || 0)),
    cortadas: cortadas || 0,
    errores: errores || 0,
    faltan: Math.max(0, (previstas || 0) - h),
  };
}

/**
 * Las cifras de un run salen de su fila del historial (la verdad), nunca de
 * contar eventos. Hechas son las filas ya escritas (prompts); lo que no hay
 * cuenta 0.
 */
export function cifrasDe(fila) {
  const f = fila || {};
  return {
    hechas: f.prompts || 0,
    previstas: f.previstos || 0,
    cortadas: f.cortadas || 0,
    sinDecidir: f.sin_decidir || 0,
    errores: f.errores || 0,
  };
}

/**
 * Texto del juez para la fila del historial, o null si no hay juez que
 * contar. Mientras el juez trabaja (comprobacion_estado "en_marcha") dice si
 * aun esta pasando su examen (sin comprobadas) o cuantas respuestas ha
 * comprobado de las que se le encargaron (prompts menos errores). La pintan
 * cada sincronizacion, en cualquier pagina, segun la fila del historial.
 */
export function textoJuez(fila) {
  const f = fila || {};
  if (f.comprobacion_estado !== "en_marcha") return null;
  const hechas = f.comprobadas || 0;
  if (!hechas) return "El juez está pasando su examen…";
  const total = (f.prompts || 0) - (f.errores || 0);
  return `El juez está comprobando: ${miles(hechas)} de ${miles(total)}`;
}

/**
 * Aviso de cortadas: texto del recuadro, o null si apenas se corto (menos del
 * 10 % de las respuestas o menos de 10 respuestas hechas). Con el cuarto
 * argumento (sinDecidir, del historial) dice cuantas quedan sin decidir; sin
 * ese argumento, el texto de siempre.
 */
export function avisoCortadas(cortadas, hechas, maxTokens, sinDecidir) {
  const c = cortadas || 0;
  const h = hechas || 0;
  if (!h || c < 10 || c * 10 < h) return null;
  if (sinDecidir === undefined) {
    const p = Math.round((c * 100) / h);
    return `El ${p} % de las respuestas se cortó por el tope de ${miles(maxTokens)} tokens`;
  }
  const s = sinDecidir || 0;
  const cola = s === 0 ? "Todas están decididas"
    : s === 1 ? "1 queda sin decidir"
    : `${s} quedan sin decidir`;
  return `${c} de ${h} respuestas se cortaron por el tope de ${miles(maxTokens)} tokens. ${cola}`;
}

const ESTADOS = {
  cancelled: "Parado",
  completed: "Terminado",
  aborted: "Interrumpido",
  running: "En marcha",
  error: "Con error",
  "en disco": "Guardado",
};

/** Estado del run en español. */
export function estadoRun(estado) {
  return ESTADOS[estado] || estado || "—";
}