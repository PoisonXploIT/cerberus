import assert from "node:assert/strict";
import * as M from "../src/ui/static/ejecutar_datos.js";
import * as R from "../src/ui/static/resumen_datos.js";

// las cifras del run salen de su fila del historial, nunca de contar eventos
assert.deepEqual(M.cifrasDe({ prompts: 150, previstos: 150, cortadas: 148, sin_decidir: 4, errores: 0 }),
  { hechas: 150, previstas: 150, cortadas: 148, sinDecidir: 4, errores: 0 });
assert.deepEqual(M.cifrasDe({ prompts: 3, previstos: null, cortadas: null, sin_decidir: null, errores: null }),
  { hechas: 3, previstas: 0, cortadas: 0, sinDecidir: 0, errores: 0 });

// aviso: con el dato de las que no se pueden decidir
assert.equal(M.avisoCortadas(148, 150, 4096, 4), "148 de 150 respuestas se cortaron por el tope de 4.096 tokens. 4 quedan sin decidir");
assert.equal(M.avisoCortadas(148, 150, 4096, 1), "148 de 150 respuestas se cortaron por el tope de 4.096 tokens. 1 queda sin decidir");
assert.equal(M.avisoCortadas(148, 150, 4096, 0), "148 de 150 respuestas se cortaron por el tope de 4.096 tokens. Todas están decididas");
assert.equal(M.avisoCortadas(3, 150, 4096, 0), null);

// panel de confianza
const p = (k, n) => ({ k, n, valor: k / n, desde: 0, hasta: 1 });
const c = R.confianza({ total: 150, truncados: p(148, 150), sin_decidir: p(4, 150), juez: { n: 0 }, comprobacion: null });
assert.deepEqual(c.filas[0], ["Respuestas cortadas por el tope", "148 (98,7 %)"]);
assert.deepEqual(c.filas[1], ["Cortadas sin decidir", "4 (2,7 %)"]);
console.log("cuentas OK");
