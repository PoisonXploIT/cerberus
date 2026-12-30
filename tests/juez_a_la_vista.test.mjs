import assert from "node:assert/strict";
import * as M from "../src/ui/static/ejecutar_datos.js";

const f = (estado, comprobadas = 0) => ({ comprobacion_estado: estado, comprobadas, prompts: 150, errores: 0 });
assert.equal(M.textoJuez(f("en_marcha")), "El juez está pasando su examen…");
assert.equal(M.textoJuez(f("en_marcha", 43)), "El juez está comprobando: 43 de 150");
assert.equal(M.textoJuez({ ...f("en_marcha", 43), errores: 2 }), "El juez está comprobando: 43 de 148");
assert.equal(M.textoJuez(f("hecha", 150)), null);
assert.equal(M.textoJuez(f("esperando")), null);
assert.equal(M.textoJuez(f("fallida")), null);
assert.equal(M.textoJuez(f(null)), null);
assert.equal(M.textoJuez(undefined), null);
console.log("juez_a_la_vista OK");
