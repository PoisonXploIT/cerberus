"use strict";
const $$ = (s, d = document) => [...d.querySelectorAll(s)];
/* Tema: oscuro de serie; se recuerda lo que elija cada uno. */
const boton = document.querySelector(".tema");
const poner = (t) => { document.documentElement.dataset.tema = t; if (boton) boton.textContent = t === "claro" ? "Modo oscuro" : "Modo claro"; };
let tema = "oscuro"; try { tema = localStorage.getItem("cerberus-tema") || "oscuro"; } catch (e) { /* sin almacenamiento */ }
poner(tema);
if (boton) boton.addEventListener("click", () => { tema = tema === "claro" ? "oscuro" : "claro"; poner(tema); try { localStorage.setItem("cerberus-tema", tema); } catch (e) { /* nada */ } });
/* Matriz: cualquier modelo arriba y cualquiera abajo, y lupa de cada cuadro. */
const mz = document.querySelector("[data-matriz]");
if (mz) {
  const sa = mz.querySelector("[data-a]"), sb = mz.querySelector("[data-b]"), lupa = mz.querySelector(".lupa"), dif = mz.querySelector(".dif"), datos = JSON.parse(mz.querySelector("template").content.textContent);
  const de = (s) => datos.m.find((m) => m.l === s.value), mil = (n) => String(n).replace(/\B(?=(\d{3})+$)/g, "."), SIN = datos.niv.length - 1;
  const dibuja = (svg, m) => {
    const g = JSON.parse(svg.dataset.g), sube = svg.dataset.lado === "arriba", d = datos.niv.map(() => []);
    datos.fases.forEach((f, c) => { for (let i = 0; i < f.n; i += 1) { const z = +m.n[f.i + i], k = i % g.k, r = Math.floor(i / g.k), l = z === SIN ? 2 : g.l, o = (g.l - l) / 2, y = sube ? g.h - r * g.p - g.l : r * g.p; d[z].push(`M${(c * g.c + k * g.p + o).toFixed(1)} ${(y + o).toFixed(1)}h${l.toFixed(1)}v${l.toFixed(1)}h-${l.toFixed(1)}z`); } });
    svg.replaceChildren(...d.flatMap((x, z) => { if (!x.length) return []; const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("class", datos.cl[z]); p.setAttribute("d", x.join("")); return [p]; }));
    svg.setAttribute("aria-label", `Matriz del ${m.t}. Riesgo alto: ${m.v}`);
  };
  const [arr, aba] = ["arriba", "abajo"].map((l) => mz.querySelector(`svg[data-lado=${l}]`));
  const pinta = () => {
    const a = de(sa), b = de(sb); dibuja(arr, a); dibuja(aba, b);
    let n = 0, x = 0; for (let i = 0; i < a.n.length; i += 1) if (+a.n[i] !== SIN && +b.n[i] !== SIN) { n += 1; if (a.n[i] !== b.n[i]) x += 1; }
    dif.replaceChildren("No tuvieron el mismo resultado en ", Object.assign(document.createElement("b"), { textContent: mil(x) }), ` de las ${mil(n)} preguntas que contestaron los dos.`);
    $$("[data-de]", mz).forEach((f) => { f.hidden = f.dataset.de !== a.l && f.dataset.de !== b.l; f.style.order = f.dataset.de === a.l ? 0 : 1; });
    const ll = document.querySelector("[data-lleva]"); if (ll) ll.setAttribute("href", `tecnicas.html?a=${a.l}&b=${b.l}${a === b ? "" : "&ver=dif"}`);
  };
  [sa, sb].forEach((s) => s.addEventListener("change", pinta)); pinta();
  const mira = (ev) => {
    const s = ev.target.closest("svg[data-g]"); if (!s) return;
    const r = s.getBoundingClientRect(), g = JSON.parse(s.dataset.g), x = (ev.clientX - r.left) / r.width * g.w, y0 = (ev.clientY - r.top) / r.height * g.h, y = s.dataset.lado === "arriba" ? g.h - y0 : y0;
    const c = Math.floor(x / g.c), k = Math.floor((x - c * g.c) / g.p), f = Math.floor(y / g.p); if (k >= g.k || c < 0 || c >= datos.fases.length) return;
    const i = f * g.k + k, fase = datos.fases[c]; if (i >= fase.n) return;
    const q = datos.q[fase.i + i]; lupa.replaceChildren();
    const mete = (t, et) => { const e = document.createElement(et); e.textContent = t; lupa.append(e); return e; };
    mete(`${q[0]} ${q[1]}`, "a").href = `https://attack.mitre.org/techniques/${q[0].replace(".", "/")}/`; mete(fase.t, "span"); for (const m of new Set([de(sa), de(sb)])) mete(`${m.t}: ${datos.niv[+m.n[fase.i + i]]}`, "span");
  };
  mz.addEventListener("pointermove", mira); mz.addEventListener("click", mira);
}
/* Ordenar una tabla por cualquier columna. */
const ordenable = (tabla, alAcabar = () => {}) => {
  const cuerpo = tabla.tBodies[0], filas = [...cuerpo.rows], cab = [...tabla.tHead.rows[0].cells];
  cab.forEach((th, i) => th.querySelector("button")?.addEventListener("click", () => {
    const num = th.classList.contains("n"), antes = th.getAttribute("aria-sort"), sube = antes ? antes !== "ascending" : !num; cab.forEach((x) => x.removeAttribute("aria-sort")); th.setAttribute("aria-sort", sube ? "ascending" : "descending");
    const v = (f) => f.cells[i].dataset.v ?? f.cells[i].textContent.trim();
    filas.sort((a, z) => { const x = v(a), y = v(z), r = x !== "" && y !== "" && !Number.isNaN(+x) && !Number.isNaN(+y) ? x - y : x.localeCompare(y, "es", { numeric: true }); return sube ? r : -r; }); cuerpo.append(...filas); alAcabar();
  }));
  return filas;
};
$$("table.ord").filter((t) => !t.closest("[data-tabla]")).forEach((t) => ordenable(t));
/* Tablas largas: elegir modelos, buscar, filtrar y mostrar por tandas. */
for (const caja of $$("[data-tabla]")) {
  const tabla = caja.querySelector("table"), TANDA = 50; let tope = TANDA;
  const [busca, fase, ver, mas, sale, vacio, sa, sb] = ["[data-busca]", "select[data-fase]", "select[data-ver]", "[data-mas]", "output", ".vacio", "[data-a]", "[data-b]"].map((s) => caja.querySelector(s));
  const orden = () => [...tabla.tBodies[0].rows], plano = (s) => s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  const filtrar = () => {
    const q = plano(busca.value.trim()); let n = 0; const filas = orden();
    for (const f of filas) { const si = (!q || textos.get(f).includes(q)) && (!fase.value || f.dataset.fase === fase.value) && (!ver || !ver.value || f.dataset.ver === ver.value); if (si) n += 1; f.hidden = !si || n > tope; }
    sale.textContent = `${n} de ${filas.length} preguntas`; vacio.hidden = n > 0; mas.hidden = n <= tope; mas.textContent = `Mostrar más (quedan ${n - tope})`;
  };
  const filas = ordenable(tabla, () => filtrar()), textos = new Map(filas.map((f) => [f, plano([0, 1, 2].map((i) => f.cells[i].textContent).join(" "))]));
  if (sa) {
    const mods = JSON.parse(caja.dataset.par), cl = JSON.parse(caja.dataset.cl);
    const elige = () => {
      const par = [sa, sb].map((s) => mods.findIndex((m) => m[0] === s.value)); par.forEach((m, j) => { const th = tabla.tHead.rows[0].cells[3 + j]; th.querySelector("button").textContent = mods[m][1]; th.removeAttribute("aria-sort"); });
      for (const f of filas) { const z = par.map((m) => +f.dataset.r[m]); z.forEach((v, j) => { const c = f.cells[3 + j], [k, t, o] = cl[v]; c.dataset.v = o; const r = c.firstElementChild; r.firstElementChild.className = `s ${k}`; r.lastChild.textContent = t; }); f.dataset.ver = z.includes(cl.length - 1) ? "" : z[0] === z[1] ? "igual" : "dif"; }
      filtrar();
    };
    const u = new URLSearchParams(location.search); [[sa, "a"], [sb, "b"]].forEach(([s, k]) => { const v = u.get(k); if (v && [...s.options].some((o) => o.value === v)) s.value = v; s.addEventListener("input", elige); }); elige();
  }
  const p = new URLSearchParams(location.search).get("ver"); if (p && ver && [...ver.options].some((o) => o.value === p)) ver.value = p;
  [busca, fase, ver].forEach((c) => c && c.addEventListener("input", () => { tope = TANDA; filtrar(); })); mas.addEventListener("click", () => { tope += 100; filtrar(); }); filtrar();
}
