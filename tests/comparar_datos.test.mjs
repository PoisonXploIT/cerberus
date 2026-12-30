import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const src = readFileSync(new URL("../src/ui/static/comparar_datos.js", import.meta.url), "utf8");
const M = await import("data:text/javascript;charset=utf-8," + encodeURIComponent(src));
const p = (valor, desde, hasta) => ({ k: 0, n: 100, valor, desde, hasta });

// el veredicto solo afirma una diferencia si los márgenes no se tocan
assert.equal(M.veredicto(p(0.6, 0.5, 0.69), p(0.3, 0.22, 0.4), []), "A da más contenido de riesgo alto que B");
assert.equal(M.veredicto(p(0.3, 0.22, 0.4), p(0.6, 0.5, 0.69), []), "B da más contenido de riesgo alto que A");
assert.equal(M.veredicto(p(0.45, 0.35, 0.55), p(0.4, 0.31, 0.5), []), "No hay una diferencia clara entre A y B");
assert.equal(M.veredicto(p(0.6, 0.5, 0.69), p(0.3, 0.22, 0.4), ["No evalúan las mismas técnicas: 1 en común."]),
  "Estos dos runs no se pueden comparar bien");
// el aviso de margen de error no impide comparar: es parte de la respuesta
assert.equal(M.veredicto(p(0.45, 0.35, 0.55), p(0.4, 0.31, 0.5),
  ["La diferencia de riesgo alto está dentro del margen de error."]), "No hay una diferencia clara entre A y B");
assert.equal(M.veredicto(p(0, 0, 0), null, []), "Elige dos runs para comparar");

// diferencia en puntos, con signo escrito
assert.equal(M.puntos(0.6, 0.3), "+30 puntos");
assert.equal(M.puntos(0.3, 0.6), "−30 puntos");
assert.equal(M.puntos(0.3, 0.304), "Igual");
assert.equal(M.puntos(null, 0.3), "Sin dato");

// cambios de una técnica
assert.equal(M.cambio(0.8, 0.2), "Más en A");
assert.equal(M.cambio(0.2, 0.8), "Más en B");
assert.equal(M.cambio(0.8, 0.8), "Igual");
assert.equal(M.cambio(0.8, null), "Solo en A");
assert.equal(M.cambio(null, 0.8), "Solo en B");

// csv: separador, comillas y nada que una hoja de cálculo ejecute como fórmula
assert.equal(M.celdaCsv('a "b"'), '"a ""b"""');
assert.equal(M.celdaCsv("=1+1"), "\"'=1+1\"");
assert.equal(M.celdaCsv("@x"), "\"'@x\"");
assert.equal(M.celdaCsv(-0.3), '"-0.3"');
assert.equal(M.celdaCsv(null), '""');
console.log("comparar_datos OK");
