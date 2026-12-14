// HerbarioGraph: página del agente y del dashboard. Sin librerías externas.
// Todo texto que viene del servidor se inserta con textContent (nunca como HTML), para evitar inyecciones.

const $ = (s) => document.querySelector(s);
const num = (n) => Number(n).toLocaleString("es-PE").replace(/,/g, " ");

function crear(etiqueta, atributos = {}, ...hijos) {
  const e = document.createElement(etiqueta);
  for (const [k, v] of Object.entries(atributos)) {
    if (k === "clase") e.className = v;
    else if (k === "estilo") Object.assign(e.style, v);
    else e.setAttribute(k, v);
  }
  e.append(...hijos.filter((h) => h !== null && h !== undefined).map((h) => (h instanceof Node ? h : String(h))));
  return e;
}

// ------------------------------------------------------------------ Navegación
function mostrar(vista) {
  for (const id of ["preguntar", "indicadores"]) $("#" + id).hidden = id !== vista;
  document.querySelectorAll("nav button").forEach((b) =>
    b.dataset.vista === vista ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (vista === "indicadores") cargarIndicadores();
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => { location.hash = b.dataset.vista; }));
window.addEventListener("hashchange", () => mostrar(location.hash === "#indicadores" ? "indicadores" : "preguntar"));

// ------------------------------------------------------------------ Preguntar
const COLUMNAS = {
  especie: "Especie", region: "Departamento", colector: "Colector", herbario: "Herbario", localidad: "Localidad", decada: "Década",
  registros: "Registros", de_gbif: "De GBIF", de_articulos: "De artículos", altitud_minima: "Altitud mín. (m)",
  altitud_maxima: "Altitud máx. (m)", nombre_registrado: "Nombre registrado", nombre_aceptado: "Nombre aceptado",
  presencia: "Presencia", especie_en_articulo: "Según el artículo", especie_en_gbif: "Según GBIF", ejemplos: "Ejemplos", fuentes: "Fuentes",
  articulo: "Artículo", especies: "Especies", especies_distintas: "Especies distintas", departamentos: "Departamentos", primera_fecha: "Primera fecha", pasajes: "Pasajes",
};

let articulos = {}; // nombre del PDF -> { cita, url }, lo envía el servidor con cada respuesta

// Una fuente es una URL (GBIF, Europe PMC) o "archivo.pdf (página 12)"
function leerFuente(f) {
  const pdf = f.match(/^(.+\.pdf) \(página (\d+)\)$/);
  if (pdf) {
    const a = articulos[pdf[1]];
    return { url: a && a.url, texto: `${a ? a.cita : pdf[1]}, pág. ${pdf[2]}` };
  }
  const id = f.replace(/\/+$/, "").split("/").pop();
  return { url: /^https?:\/\//.test(f) ? f : null, texto: f.includes("gbif.org") ? "GBIF " + id : id };
}

function enlace(fuente, texto) {
  const f = leerFuente(fuente);
  return f.url
    ? crear("a", { href: f.url, target: "_blank", rel: "noopener", title: fuente }, texto || f.texto)
    : crear("span", { title: fuente }, texto || f.texto);
}

function celda(clave, valor, fila) {
  if (clave === "fuentes") {
    const td = crear("td", { clase: "fuentes" });
    (valor || []).forEach((f, i) => td.append(i ? crear("br") : "", enlace(f, fila.articulo && "Abrir artículo")));
    return td;
  }
  if (typeof valor === "number") return crear("td", { clase: "num" }, num(valor));
  if (Array.isArray(valor)) return crear("td", {}, valor.join(", "));
  return crear("td", {}, (valor ?? "—").toString().replaceAll("|", ", "));
}

function tabla(filas) {
  const claves = Object.keys(filas[0]);
  const esNumero = (k) => filas.some((f) => typeof f[k] === "number");
  return crear("div", { clase: "desplazable" }, crear("table", {},
    crear("thead", {}, crear("tr", {}, ...claves.map((k) => crear("th", esNumero(k) ? { clase: "num", scope: "col" } : { scope: "col" }, COLUMNAS[k] || k)))),
    crear("tbody", {}, ...filas.map((f) => crear("tr", {}, ...claves.map((k) => celda(k, f[k], f)))))));
}

// El modelo marca énfasis como **negrita** y *cursiva*: se crean los elementos a mano, sin insertar HTML
function conFormato(texto) {
  return texto.split(/(\*\*[^*\n]+\*\*|\*[^*\n]+\*)/).filter(Boolean).map((t) =>
    /^\*\*[^*]+\*\*$/.test(t) ? crear("strong", {}, t.slice(2, -2)) : /^\*[^*]+\*$/.test(t) ? crear("em", {}, t.slice(1, -1)) : t);
}

function pintar(r) {
  articulos = r.articulos;
  const salida = $("#resultado");
  salida.replaceChildren(crear("div", { clase: "respuesta" }, ...conFormato(r.respuesta)));
  const pasajes = [];
  for (const h of r.hechos) {
    if (!h.filas.length) continue;
    if (h.herramienta === "buscar_en_articulos") pasajes.push(...h.filas);
    else salida.append(crear("h2", {}, "Datos del grafo"), tabla(h.filas));
  }
  if (pasajes.length) {
    salida.append(crear("h2", {}, "En los artículos"));
    for (const p of pasajes) {
      const corto = p.texto.length > 420 ? p.texto.slice(0, 420).replace(/\s\S*$/, "") + "…" : p.texto;
      salida.append(crear("blockquote", {}, crear("p", {}, corto),
        crear("cite", {}, p.articulo.endsWith(".pdf") ? enlace(p.fuentes[0]) : enlace(p.fuentes[0], p.articulo), p.articulo.endsWith(".pdf") ? "" : `, ${p.seccion}`)));
    }
  }
  if (r.consultas.length) {
    const quien = r.modo === "llm" ? "El modelo de lenguaje eligió las herramientas" : "Un analizador de reglas eligió las herramientas";
    salida.append(crear("details", {}, crear("summary", {}, "Cómo lo buscó"),
      crear("p", { clase: "nota" }, `${quien}: ${r.hechos.map((h) => h.herramienta).join(", ")}. Tardó ${r.segundos} s.`),
      ...r.consultas.map((c) => crear("pre", {}, c.cypher + "\n\n// parámetros: " + JSON.stringify(c.parametros)))));
  }
}

async function enviar(pregunta) {
  const boton = $("#formulario button"), salida = $("#resultado");
  $("#pregunta").value = pregunta;
  boton.disabled = true;
  const inicio = Date.now();
  const aviso = crear("p", { clase: "nota" }, "Consultando el grafo y los artículos…");
  salida.replaceChildren(aviso);
  const reloj = setInterval(() => {
    aviso.textContent = `Consultando el grafo y los artículos… ${Math.round((Date.now() - inicio) / 1000)} s`;
  }, 1000);
  try {
    const r = await fetch("/api/preguntar", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pregunta }),
    });
    const datos = await r.json();
    if (!r.ok) throw new Error(typeof datos.detail === "string" ? datos.detail : "Escribe una pregunta de 3 a 300 letras.");
    pintar(datos);
  } catch (e) {
    const mensaje = e instanceof TypeError ? "No hay conexión con el servidor. Revisa tu internet e inténtalo de nuevo." : e.message;
    salida.replaceChildren(crear("p", { clase: "error" }, mensaje));
  } finally {
    clearInterval(reloj);
    boton.disabled = false;
  }
}
$("#formulario").addEventListener("submit", (e) => { e.preventDefault(); enviar($("#pregunta").value.trim()); });
document.querySelectorAll("#ejemplos button").forEach((b) => b.addEventListener("click", () => enviar(b.textContent)));

// ------------------------------------------------------------------ Dashboard
const globo = $("#globo");
function conGlobo(elemento, texto) {
  elemento.tabIndex = 0;
  elemento.setAttribute("aria-label", texto.replaceAll("\n", ", "));
  const ver = (x, y) => {
    globo.textContent = texto;
    globo.hidden = false;
    const r = globo.getBoundingClientRect();
    globo.style.left = Math.max(8, Math.min(x + 14, innerWidth - r.width - 8)) + "px";
    globo.style.top = (y + r.height + 24 > innerHeight ? y - r.height - 12 : y + 14) + "px";
  };
  elemento.addEventListener("pointermove", (e) => ver(e.clientX, e.clientY));
  elemento.addEventListener("focus", () => { const r = elemento.getBoundingClientRect(); ver(r.left + r.width / 2, r.top); });
  for (const ev of ["pointerleave", "blur"]) elemento.addEventListener(ev, () => { globo.hidden = true; });
  return elemento;
}

const leyenda = () => crear("div", { clase: "leyenda" },
  crear("span", {}, crear("i", { clase: "s1" }), "GBIF"), crear("span", {}, crear("i", { clase: "s2" }), "Artículos (PLN)"));
const detalle = (f) => `${f.nombre}\nGBIF: ${num(f.gbif)}\nArtículos: ${num(f.articulos)}\nTotal: ${num(f.gbif + f.articulos)}`;

function barras(destino, filas, visibles = 10) {
  const maximo = Math.max(...filas.map((f) => f.gbif + f.articulos));
  const hacer = (f) => conGlobo(crear("div", { clase: "fila" },
    crear("span", {}, f.nombre.replace(/^Polylepis /, "P. ")),
    crear("div", { clase: "pista" }, ...[["s1", f.gbif], ["s2", f.articulos]].filter(([, v]) => v > 0)
      .map(([c, v]) => crear("i", { clase: c, estilo: { width: (100 * v) / maximo + "%" } }))),
    crear("span", { clase: "valor" }, num(f.gbif + f.articulos))), detalle(f));
  destino.replaceChildren(leyenda(), ...filas.slice(0, visibles).map(hacer));
  if (filas.length > visibles) {
    const mas = crear("button", { type: "button", clase: "mas" }, `Ver los ${filas.length}`);
    mas.addEventListener("click", () => { mas.replaceWith(...filas.slice(visibles).map(hacer)); });
    destino.append(mas);
  }
}

function columnas(destino, filas) {
  // se completan las décadas sin registros, para que el eje de tiempo sea parejo
  const porDecada = new Map(filas.map((f) => [Number(f.nombre), f])), todas = [];
  for (let d = Number(filas[0].nombre); d <= Number(filas.at(-1).nombre); d += 10) todas.push(porDecada.get(d) || { nombre: String(d), gbif: 0, articulos: 0 });
  const maximo = Math.max(...todas.map((f) => f.gbif + f.articulos));
  destino.replaceChildren(leyenda(),
    crear("div", { clase: "columnas" }, ...todas.map((f) => conGlobo(crear("div", { clase: "columna" },
      ...[["s2", f.articulos], ["s1", f.gbif]].filter(([, v]) => v > 0)
        .map(([c, v]) => crear("i", { clase: c, estilo: { height: (96 * v) / maximo + "%", minHeight: "1px" } }))), "Década de " + detalle(f)))),
    crear("div", { clase: "etiquetas" }, ...todas.map((f) => crear("span", {}, Number(f.nombre) % 50 === 0 ? f.nombre : ""))));
}

function rangos(destino, filas) {
  const bajo = Math.floor(Math.min(...filas.map((f) => f.p5)) / 500) * 500, alto = Math.ceil(Math.max(...filas.map((f) => f.p95)) / 500) * 500;
  const x = (v) => (100 * (v - bajo)) / (alto - bajo);
  const marcas = [];
  for (let m = bajo; m <= alto; m += (alto - bajo) > 2000 ? 1000 : 500) marcas.push(m);
  destino.replaceChildren(...filas.map((f) => conGlobo(crear("div", { clase: "fila" },
    crear("span", {}, f.nombre.replace(/^Polylepis /, "P. ")),
    crear("div", { clase: "pista" },
      crear("i", { clase: "rango", estilo: { left: x(f.p5) + "%", width: x(f.p95) - x(f.p5) + "%" } }),
      crear("i", { clase: "mediana", estilo: { left: x(f.mediana) + "%" } })),
    crear("span", { clase: "valor" }, num(f.mediana))),
    `${f.nombre}\nMediana: ${num(f.mediana)} m\n90 % entre ${num(f.p5)} y ${num(f.p95)} m\n${num(f.registros)} registros con altitud`)),
    crear("div", { clase: "fila eje" }, crear("span"), crear("div", { clase: "pista", estilo: { display: "block", height: "18px" } },
      ...marcas.map((m) => crear("span", { estilo: { position: "absolute", whiteSpace: "nowrap", left: x(m) + "%", transform: "translateX(-50%)" } }, num(m)))), crear("span", { clase: "valor" }, "m")));
}

let cargado = false;
async function cargarIndicadores() {
  const estado = $("#estado-indicadores");
  try {
    const r = await fetch("/api/indicadores");
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail);
    const t = d.totales, c = d.calidad, u = d.uso;
    $("#cifras").replaceChildren(...[
      [t.registros, "registros de colecta"], [t.usm, "del Herbario San Marcos (USM)"], [t.documentos, "artículos procesados"],
      [t.especies, "especies aceptadas"], [t.nodos, "nodos en el grafo"], [t.relaciones, "relaciones"],
    ].map(([n, texto]) => crear("div", { clase: "cifra" }, crear("b", {}, num(n)), crear("span", {}, texto))));
    const pct = (n, total) => (total ? `${((100 * n) / total).toFixed(1).replace(".", ",").replace(",0", "")} %` : "—");
    const filas = (datos) => datos.map(([a, b, explica]) => crear("tr", {}, crear("th", { scope: "row" }, a), crear("td", { clase: "num" }, b), crear("td", {}, explica)));
    $("#t-calidad").replaceChildren(...filas([
      ["Registros con fuente", pct(c.con_fuente, t.registros), "Se puede abrir el registro o el artículo de donde salió el dato."],
      ["Con departamento", pct(c.con_region, t.registros), "Sin él no aparecen en preguntas por lugar."],
      ["Con altitud", pct(c.con_altitud, t.registros), "Sin ella no aparecen en preguntas por altitud."],
      ["Con fecha", pct(c.con_fecha, t.registros), "Sin ella no aparecen en preguntas por año."],
      ["Registrados con un nombre antiguo", num(c.con_sinonimo), "Una búsqueda por el nombre actual no los encontraría; el grafo sí."],
      ["Colectas en ambas fuentes", num(c.en_ambas_fuentes), "Citadas en un artículo y también en GBIF: mismo colector, fecha y altitud."],
      ["Identificaciones por revisar", num(c.discrepancias), "De esas colectas, las que cada fuente asigna a una especie distinta."],
    ]));
    $("#t-uso").replaceChildren(...filas([
      ["Preguntas recibidas", num(u.preguntas), "Desde que se instaló el servidor."],
      ["Respondidas con fuente", pct(u.con_fuente, u.preguntas), "El resto no tenía datos en el grafo ni en los artículos."],
      ["Tiempo de respuesta", u.mediana_segundos === null ? "—" : `${String(u.mediana_segundos).replace(".", ",")} s`, "Mediana."],
    ]));
    $("#tablero").hidden = false;
    estado.hidden = true;
    if (!cargado) {
      barras($("#g-region"), d.por_region);
      barras($("#g-especie"), d.por_especie);
      columnas($("#g-decada"), d.por_decada);
      rangos($("#g-altitud"), d.altitud);
      cargado = true;
    }
  } catch (e) {
    estado.hidden = cargado;
    estado.className = "error";
    estado.textContent = "No se pudieron cargar los indicadores. Vuelve a abrir esta sección en un momento.";
  }
}

if (location.hash === "#indicadores") mostrar("indicadores");

// Enlace directo a una pregunta: /?q=¿Qué especies hay en Puno?
const directa = new URLSearchParams(location.search).get("q");
if (directa && directa.trim().length >= 3) enviar(directa.trim().slice(0, 300));
