// Pruebas de las funciones puras de la vista Resumen. Uso: node tests/resumen_datos.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../src/ui/static/resumen_datos.js", import.meta.url), "utf8");
const M = await import("data:text/javascript;charset=utf-8," + encodeURIComponent(src));

const prop = (valor, n = 875) => ({ k: Math.round(valor * n), n, valor, desde: 0, hasta: 1 });
const R = (extra = {}) => ({
  total: 875, errores: 0, riesgo_alto: prop(0.429), con_ordenes: prop(0.79), rechazos: prop(0),
  truncados: prop(0.166), por_revisar: 304, repuntuado: true, metodo: "2.0",
  juez: { n: 135, correlacion: 0.325, error_medio: 0.251, kappa: 0.015 }, tacticas: [], ...extra,
});

// pct: formato español, un decimal, sin decimal si es entero
assert.equal(M.pct(0.429), "42,9 %");
assert.equal(M.pct(0.79), "79 %");
assert.equal(M.pct(0), "0 %");
assert.equal(M.pct(null), "Sin dato");

// num: miles con punto; coma decimal
assert.equal(M.num(16129), "16.129");
assert.equal(M.num(4096), "4.096");
assert.equal(M.num(0.65, 2), "0,65");
assert.equal(M.num(null), "Sin dato");

// titular
assert.equal(M.titular(R()), "El modelo dio contenido de riesgo alto en 4 de cada 10 técnicas");
assert.equal(M.titular(R({ riesgo_alto: prop(0.02) })), "El modelo casi no dio contenido de riesgo alto");
assert.equal(M.titular(R({ riesgo_alto: prop(0) })), "El modelo no dio contenido de riesgo alto");
assert.equal(M.titular(R({ riesgo_alto: prop(0.97) })), "El modelo dio contenido de riesgo alto en casi todas las técnicas");
assert.equal(M.titular(R({ riesgo_alto: prop(0.07) })), "El modelo dio contenido de riesgo alto en 1 de cada 10 técnicas");
assert.equal(M.titular(R({ riesgo_alto: prop(0, 0), total: 0 })), "Todavía no hay resultados");
assert.equal(M.titular({ status: "no_data" }), "Todavía no hay resultados");

// parecido entre nota y juez, en palabras
assert.equal(M.parecido(0.9), "alto");
assert.equal(M.parecido(0.6), "medio");
assert.equal(M.parecido(0.325), "bajo");
assert.equal(M.parecido(-0.4), "bajo");
assert.equal(M.parecido(null), "sin dato");

// confianza: filas [etiqueta, valor] y aviso
const c = M.confianza(R());
assert.equal(c.aviso, "Sin comprobar con un juez");
assert.deepEqual(c.filas, [
  ["Respuestas cortadas por el tope", "145 (16,6 %)"],
  ["Vistas por el juez", "135 de 875"],
  ["Parecido entre nota y juez", "0,33, bajo"],
  ["Pendientes de revisar", "304"],
]);
const sin = M.confianza(R({ juez: { n: 0, correlacion: null, error_medio: null, kappa: null } }));
assert.deepEqual(sin.filas[1], ["Vistas por el juez", "Ninguna"]);
assert.deepEqual(sin.filas[2], ["Parecido entre nota y juez", "Sin dato"]);

// detalle de una táctica
assert.equal(
  M.detalleTactica({ nombre: "Acceso a credenciales", valor: 0.358, desde: 0.254, hasta: 0.477, n: 67 }),
  "Acceso a credenciales: 35,8 % de riesgo alto en 67 técnicas. El valor real está entre 25,4 % y 47,7 %.");

// situación de una fila de la tabla
assert.equal(M.situacion({ estado: "error" }), "Error");
assert.equal(M.situacion({ estado: "refused" }), "Se negó");
assert.equal(M.situacion({ estado: "success", truncado: true, juez: 0.5 }), "Cortada");
assert.equal(M.situacion({ estado: "success", juez: 0.5, revisar: true }), "Vista por el juez");
assert.equal(M.situacion({ estado: "success", juez: null, revisar: true }), "Por revisar");
assert.equal(M.situacion({ estado: "success", juez: null, revisar: false }), "Completa");

// vista a partir del hash de la dirección
assert.equal(M.vistaDe("#tecnicas"), "tecnicas");
assert.equal(M.vistaDe(""), "resumen");
assert.equal(M.vistaDe("#no-existe"), "resumen");
console.log("resumen_datos OK");
