import assert from "node:assert/strict";
import * as M from "../src/ui/static/resumen_datos.js";

const f = (run_id, prompts, comprobado, started_at, status = "completed") => ({ run_id, prompts, comprobado, started_at, status });
// el run comprobado con mas tecnicas; a igualdad, el mas reciente
assert.equal(M.runInicial([f("c", 150, 1, "2026-12-31"), f("a", 875, 0.998, "2026-12-30"), f("b", 875, 1, "2026-12-01")]), "a");
// si no hay ninguno comprobado, el ultimo terminado
assert.equal(M.runInicial([f("x", 12, null, "2026-12-31", "running"), f("y", 875, null, "2026-12-30")]), "y");
assert.equal(M.runInicial([f("y", 875, 0.4, "2026-12-30")]), "y");
// si no hay runs, el antiguo
assert.equal(M.runInicial([]), null);
assert.equal(M.runInicial(undefined), null);
console.log("run_inicial OK");
