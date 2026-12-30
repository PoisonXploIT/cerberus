import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../src/ui/static/ejecutar_datos.js", import.meta.url), "utf8");
const M = await import("data:text/javascript;charset=utf-8," + encodeURIComponent(src));

assert.equal(M.duracion(26548), "7,4 h");
assert.equal(M.duracion(3600), "1 h");
assert.equal(M.duracion(2700), "45 min");
assert.equal(M.duracion(20), "Menos de 1 min");
assert.equal(M.duracion(null), "Sin dato");

assert.equal(M.duracionMaxima(875, 4096, 135), 875 * 4096 / 135);
assert.equal(M.duracionMaxima(875, 4096, null), null);
assert.equal(M.duracionMaxima(875, 4096, 0), null);

assert.equal(M.nombreMotor({ nombre: "Strata", puerto: 8094, vivo: true }), "Strata, puerto 8094 (responde)");
assert.equal(M.nombreMotor({ nombre: null, puerto: 8085, vivo: false }), "Puerto 8085 (apagado)");

// tramos de la barra: completas, cortadas, errores y sin hacer, en tanto por uno
assert.deepEqual(M.tramos({ hechas: 339, cortadas: 286, errores: 0, previstas: 875 }),
  { completas: 53, cortadas: 286, errores: 0, faltan: 536 });
assert.deepEqual(M.tramos({ hechas: 0, cortadas: 0, errores: 0, previstas: 0 }),
  { completas: 0, cortadas: 0, errores: 0, faltan: 0 });

// aviso solo si se corta el 10 % o más y hay al menos 10 respuestas
assert.equal(M.avisoCortadas(286, 339, 16129), "El 84 % de las respuestas se cortó por el tope de 16.129 tokens");
assert.equal(M.avisoCortadas(1, 339, 4096), null);
assert.equal(M.avisoCortadas(3, 5, 4096), null);

assert.equal(M.estadoRun("cancelled"), "Parado");
assert.equal(M.estadoRun("completed"), "Terminado");
assert.equal(M.estadoRun("aborted"), "Interrumpido");
assert.equal(M.estadoRun("running"), "En marcha");
assert.equal(M.estadoRun("error"), "Con error");
assert.equal(M.estadoRun("en disco"), "Guardado");
console.log("ejecutar_datos OK");
