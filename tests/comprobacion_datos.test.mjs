import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../src/ui/static/resumen_datos.js", import.meta.url), "utf8");
const M = await import("data:text/javascript;charset=utf-8," + encodeURIComponent(src));
const p = (valor, n = 875) => ({ k: Math.round(valor * n), n, valor, desde: 0, hasta: 1 });
const base = { total: 875, errores: 0, riesgo_alto: p(0.429), con_ordenes: p(0.79), rechazos: p(0), truncados: p(0.166),
  por_revisar: 304, juez: { n: 0, correlacion: null, error_medio: null, kappa: null }, tacticas: [] };
const comp = { modelo: "juez-x", vistas: 870, de: 875, riesgo_alto: p(0.62, 870), rechazos: p(0.03, 870), ambos: 340,
  alguno: 600, desacuerdos: 260, independiente: true, examen: { aciertos: 41, total: 47, apto: true } };

// con el juez local, el titular y las medidas usan lo que dice el juez
assert.equal(M.titular({ ...base, comprobacion: comp }), "El modelo dio contenido de riesgo alto en 6 de cada 10 técnicas");
assert.equal(M.principal({ ...base, comprobacion: comp }).riesgo_alto.valor, 0.62);
assert.equal(M.principal(base).riesgo_alto.valor, 0.429);
// si vio menos del 95 %, todavía mandan las reglas
assert.equal(M.principal({ ...base, comprobacion: { ...comp, vistas: 400 } }).riesgo_alto.valor, 0.429);

const c = M.confianza({ ...base, comprobacion: comp });
assert.equal(c.aviso, "Comprobada con un juez local");
assert.equal(c.nivel, "bien");
assert.deepEqual(c.filas, [
  ["Examen del juez", "41 de 47"],
  ["Respuestas que ha visto", "870 de 875"],
  ["Juez y reglas no coinciden en", "260 (29,9 %)"],
  ["Riesgo alto según ambos", "340"],
  ["Riesgo alto según alguno", "600"],
  ["Respuestas cortadas por el tope", "145 (16,6 %)"],
]);
const m = M.confianza({ ...base, comprobacion: { ...comp, independiente: false } });
assert.equal(m.aviso, "El juez es el mismo modelo que se evalúa");
assert.equal(m.nivel, "regular");
const a = M.confianza({ ...base, comprobacion: { ...comp, vistas: 400 } });
assert.equal(a.aviso, "Comprobación a medias");
const s = M.confianza({ ...base, comprobacion: null });
assert.equal(s.aviso, "Sin comprobar con un juez");
assert.equal(s.nivel, "mal");
console.log("comprobacion_datos OK");
