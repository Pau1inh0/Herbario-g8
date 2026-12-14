"""
Herramientas del agente: lo que puede hacer sobre el grafo. Todas son de SOLO LECTURA.

Cada herramienta devuelve filas con un campo "fuentes" (URL de GBIF, artículo o PDF con página).
Los valores de la pregunta viajan como parámetros ($region, $altitud_min...), nunca pegados al Cypher.
"""
import os
import re
import unicodedata
from contextvars import ContextVar
from functools import lru_cache
from typing import Literal

from dotenv import load_dotenv
from langchain_core.tools import tool
from neo4j import READ_ACCESS, GraphDatabase, Query

load_dotenv()

MODELO_EMBEDDINGS = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
SIMILITUD_MINIMA = 0.70  # los fragmentos menos parecidos que esto no se muestran

REGIONES = ["Amazonas", "Áncash", "Apurímac", "Arequipa", "Ayacucho", "Cajamarca", "Callao", "Cusco", "Huancavelica",
            "Huánuco", "Ica", "Junín", "La Libertad", "Lambayeque", "Lima", "Loreto", "Madre de Dios", "Moquegua",
            "Pasco", "Piura", "Puno", "San Martín", "Tacna", "Tumbes", "Ucayali"]

# Consultas ejecutadas para la pregunta actual: la web las muestra en "Cómo lo buscó"
consultas_hechas: ContextVar[list] = ContextVar("consultas_hechas")


def anotar(cypher: str, parametros: dict) -> None:
    lista = consultas_hechas.get(None)
    if lista is not None:
        lista.append({"cypher": cypher, "parametros": parametros})


# ------------------------------------------------------------------ Neo4j
@lru_cache
def driver():
    return GraphDatabase.driver(os.environ["NEO4J_URI"], auth=(
        os.getenv("NEO4J_USER") or os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]),
        notifications_min_severity="OFF")


def consultar(cypher: str, **parametros) -> list[dict]:
    """Toda consulta pasa por aquí: sesión de solo lectura y máximo 15 segundos."""
    with driver().session(default_access_mode=READ_ACCESS) as s:
        return [r.data() for r in s.run(Query(cypher, timeout=15), parametros)]


def sin_tildes(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(c)).lower().strip()


def region_canonica(texto: str | None) -> str | None:
    """'ancash' -> 'Áncash', 'Cuzco' -> 'Cusco'."""
    t = sin_tildes(texto or "").replace("cuzco", "cusco")
    return next((r for r in REGIONES if re.search(rf"\b{sin_tildes(r)}\b", t)), None)


def patron(texto: str) -> str:
    """Expresión regular que ignora mayúsculas y tildes: 'sanchez' encuentra 'Sánchez'."""
    equivalentes = {"a": "[aáàä]", "e": "[eéèë]", "i": "[ií]", "o": "[oóöø]", "u": "[uúü]", "n": "[nñ]"}
    return "(?i).*" + "".join(equivalentes.get(c, re.escape(c)) for c in sin_tildes(texto)) + ".*"


# Hasta 2 URL de GBIF y 1 de artículo, para que se vean las dos clases de fuente
FUENTES = ("collect(DISTINCT CASE WHEN f.tipo = 'GBIF' THEN f.url END)[..2]\n"
           "       + collect(DISTINCT CASE WHEN f.tipo = 'PLN' THEN f.url END)[..1] AS fuentes")


# ------------------------------------------------------------------ 1. Colectas
GRUPOS = {"especie": "e.nombre", "region": "r.nombre", "colector": "p.nombre", "herbario": "h.codigo",
          "localidad": "l.nombre + ' (' + r.nombre + ')'", "decada": "left(c.fechaColecta, 3) + '0'"}


@tool
def buscar_colectas(taxon: str = "Polylepis", region: str | None = None, altitud_min: float | None = None,
                    altitud_max: float | None = None, anio_desde: int | None = None, anio_hasta: int | None = None,
                    colector: str | None = None, herbario: str | None = None, localidad: str | None = None,
                    agrupar_por: Literal["especie", "region", "colector", "herbario", "localidad", "decada"] = "especie",
                    ordenar_por: Literal["registros", "mayor_altitud", "menor_altitud", "mas_especies",
                                         "mas_departamentos", "mas_antigua"] = "registros") -> list[dict]:
    """Busca colectas de herbario en el grafo y las cuenta por grupo. Incluye los sinónimos.
    taxon: género o especie ('Polylepis', 'Polylepis incana'). region: departamento del Perú.
    altitud_min y altitud_max en metros. herbario: acrónimo (USM = Herbario San Marcos).
    agrupar_por: lo que pide la pregunta: qué especies (especie), dónde (region), quién colectó (colector)...
    ordenar_por: mayor_altitud o menor_altitud solo si la pregunta pide el más alto o el más bajo.
    mas_especies cuenta especies distintas por grupo ('¿qué departamento tiene más especies?', con agrupar_por=region).
    mas_departamentos cuenta departamentos distintos ('¿qué colector trabajó en más departamentos?', '¿en al menos 8?').
    mas_antigua da la primera fecha de cada grupo ('¿cuál es la colecta más antigua y quién la hizo?', con agrupar_por=colector)."""
    p: dict = {"taxon": taxon.strip().lower()}
    if " " in p["taxon"]:  # especie: vale el nombre aceptado o cualquiera de sus sinónimos
        filtro_taxon = ("(toLower(e.nombre) = $taxon OR EXISTS {\n"
                        "    MATCH (x:Especie)-[:ES_SINONIMO_DE]->(e) WHERE toLower(x.nombre) = $taxon })")
    else:
        filtro_taxon = "toLower(g.nombre) = $taxon"
    partes = [f"MATCH (g:Genero)<-[:PERTENECE_A]-(e:Especie)\nWHERE NOT (e)-[:ES_SINONIMO_DE]->() AND {filtro_taxon}",
              "MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->(:Especie)-[:ES_SINONIMO_DE*0..1]->(e)",
              "MATCH (s)-[:PROVIENE_DE]->(c:Colecta)"]

    def agregar(patron_match: str | None, condiciones: list[tuple[str, str, object]]) -> None:
        """Añade un MATCH y sus filtros; solo entran los filtros que tienen valor."""
        activas = [(texto, nombre, valor) for texto, nombre, valor in condiciones if valor is not None]
        if patron_match:
            partes.append(patron_match)
        if activas:
            partes.append("WHERE " + " AND ".join(t for t, _, _ in activas))
            p.update({n: v for _, n, v in activas if n})

    agregar(None, [("c.altitudMetros > $altitud_min", "altitud_min", altitud_min),
                   ("c.altitudMetros < $altitud_max", "altitud_max", altitud_max),
                   ("toInteger(left(c.fechaColecta, 4)) >= $anio_desde", "anio_desde", anio_desde),
                   ("toInteger(left(c.fechaColecta, 4)) <= $anio_hasta", "anio_hasta", anio_hasta),
                   ("c.fechaColecta IS NOT NULL", "", True if agrupar_por == "decada" else None)])
    if region or localidad or agrupar_por in ("region", "localidad"):
        agregar("MATCH (c)-[:COLECTADO_EN]->(l:Localidad)-[:UBICADA_EN]->(r:Region)",
                [("r.nombre = $region", "region", (region_canonica(region) or region) if region else None),
                 ("l.nombre =~ $localidad", "localidad", patron(localidad) if localidad else None)])
    if colector or agrupar_por == "colector":
        agregar("MATCH (c)-[:COLECTADO_POR]->(p:Colector)",
                [("p.nombre =~ $colector", "colector", patron(colector) if colector else None)])
    if herbario or agrupar_por == "herbario":
        agregar("MATCH (s)-[:DEPOSITADO_EN]->(h:Herbario)",
                [("h.codigo = $herbario", "herbario", herbario.upper() if herbario else None)])

    orden = {"mayor_altitud": "altitud_maxima DESC", "menor_altitud": "altitud_minima",
             "mas_especies": "especies_distintas DESC, registros DESC",
             "mas_departamentos": "departamentos DESC, registros DESC", "mas_antigua": "primera_fecha"}.get(ordenar_por, "registros DESC")
    extra = ""  # columna que solo aparece cuando la pregunta la necesita
    if ordenar_por == "mas_especies":
        extra = "count(DISTINCT e) AS especies_distintas, "
    if ordenar_por == "mas_departamentos":
        partes.append("MATCH (c)-[:COLECTADO_EN]->(:Localidad)-[:UBICADA_EN]->(depto:Region)")
        extra = "count(DISTINCT depto) AS departamentos, "
    if ordenar_por == "mas_antigua":
        agregar("WITH *", [("c.fechaColecta IS NOT NULL", "", True)])
        extra = "min(c.fechaColecta) AS primera_fecha, "
    if ordenar_por in ("mayor_altitud", "menor_altitud"):
        agregar("WITH *", [("c.altitudMetros IS NOT NULL", "", True)])
    if agrupar_por == "decada":
        orden = "decada"
    partes.append(f"""MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
RETURN {GRUPOS[agrupar_por]} AS {agrupar_por}, {extra}count(DISTINCT s) AS registros,
       count(DISTINCT CASE WHEN f.tipo = 'GBIF' THEN s END) AS de_gbif,
       count(DISTINCT CASE WHEN f.tipo = 'PLN' THEN s END) AS de_articulos,
       min(c.altitudMetros) AS altitud_minima, max(c.altitudMetros) AS altitud_maxima,
       {FUENTES}
ORDER BY {orden} LIMIT 25""")
    cypher = "\n".join(partes)
    anotar(cypher, p)
    return consultar(cypher, **p)


# ------------------------------------------------------------------ 2. Sinónimos
@tool
def sinonimos(nombre: str = "Polylepis") -> list[dict]:
    """Nombres antiguos (sinónimos) de una especie y su nombre aceptado, con los especímenes que los usan."""
    cypher = """MATCH (x:Especie)-[:ES_SINONIMO_DE]->(a:Especie)
WHERE toLower(a.nombre) STARTS WITH $nombre OR toLower(x.nombre) STARTS WITH $nombre
MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->(x)
MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
RETURN x.nombre AS nombre_registrado, a.nombre AS nombre_aceptado, count(DISTINCT s) AS registros,
       collect(DISTINCT f.url)[..3] AS fuentes
ORDER BY registros DESC"""
    p = {"nombre": nombre.strip().lower()}
    anotar(cypher, p)
    return consultar(cypher, **p)


# ------------------------------------------------------------------ 3. Comparar regiones
@tool
def comparar_regiones(region_a: str, region_b: str) -> list[dict]:
    """Compara dos departamentos: qué especies se colectaron en ambos y cuáles en uno solo."""
    p = {"a": region_canonica(region_a) or region_a, "b": region_canonica(region_b) or region_b}
    cypher = """MATCH (e:Especie) WHERE NOT (e)-[:ES_SINONIMO_DE]->()
MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->(:Especie)-[:ES_SINONIMO_DE*0..1]->(e)
MATCH (s)-[:PROVIENE_DE]->(:Colecta)-[:COLECTADO_EN]->(:Localidad)-[:UBICADA_EN]->(r:Region)
WHERE r.nombre IN [$a, $b]
MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
WITH e, collect(DISTINCT r.nombre) AS regiones, count(DISTINCT s) AS registros,
     collect(DISTINCT f.url)[..3] AS fuentes
RETURN e.nombre AS especie,
       CASE WHEN size(regiones) = 2 THEN 'en ambas' ELSE 'solo en ' + regiones[0] END AS presencia,
       registros, fuentes
ORDER BY presencia, registros DESC"""
    anotar(cypher, p)
    return consultar(cypher, **p)


# ------------------------------------------------------------------ 4. Discrepancias entre fuentes
# Misma fecha + misma altitud (±10 m) + apellido del colector = muy probablemente la misma colecta.
CYPHER_MISMA_COLECTA = """MATCH (fa:Fuente {tipo: 'PLN'})<-[:EXTRAIDO_DE]-(sa:Especimen)-[:PROVIENE_DE]->(ca:Colecta)
      -[:COLECTADO_POR]->(pa:Colector)
WHERE size(ca.fechaColecta) = 10 AND ca.altitudMetros IS NOT NULL
MATCH (sa)-[:IDENTIFICADO_COMO]->(ea:Especie)
WITH fa, sa, ca, ea, toLower(split(split(split(pa.nombre, ' & ')[0], ' et al')[0], ' ')[-1]) AS apellido
MATCH (cg:Colecta {fechaColecta: ca.fechaColecta})<-[:PROVIENE_DE]-(sg:Especimen)-[:EXTRAIDO_DE]->(fg:Fuente {tipo: 'GBIF'})
WHERE abs(cg.altitudMetros - ca.altitudMetros) <= 10
MATCH (cg)-[:COLECTADO_POR]->(pg:Colector) WHERE toLower(pg.nombre) CONTAINS apellido
MATCH (sg)-[:IDENTIFICADO_COMO]->(:Especie)-[:ES_SINONIMO_DE*0..1]->(eg:Especie)
WHERE NOT (eg)-[:ES_SINONIMO_DE]->()
WITH sa, fa, ca, ea, apellido, collect(DISTINCT eg.nombre) AS especies_gbif, collect(DISTINCT fg.url)[..2] AS urls
"""


@tool
def discrepancias(especie: str | None = None) -> list[dict]:
    """Colectas donde las fuentes se contradicen: el artículo y GBIF registran la misma fecha, altitud y
    colector, pero con especies distintas. Son identificaciones por revisar."""
    cypher = CYPHER_MISMA_COLECTA + """WHERE NOT ea.nombre IN especies_gbif
  AND ($especie IS NULL OR toLower(ea.nombre) = $especie OR $especie IN [x IN especies_gbif | toLower(x)])
RETURN ea.nombre AS especie_en_articulo, especies_gbif[0] AS especie_en_gbif, count(sa) AS registros,
       collect(apellido + ', ' + ca.fechaColecta)[..3] AS ejemplos,
       collect(fa.url)[..1] + collect(urls[0])[..2] AS fuentes
ORDER BY registros DESC LIMIT 25"""
    p = {"especie": especie.strip().lower() if especie and " " in especie.strip() else None}
    anotar(cypher, p)
    return consultar(cypher, **p)


# ------------------------------------------------------------------ 5. Artículos que mencionan una especie
@tool
def articulos_sobre(especie: str | None = None, region: str | None = None, altitud_min: float | None = None) -> list[dict]:
    """Qué artículos hablan de una especie, o de las especies colectadas en un departamento (y sobre una altitud).
    Úsala cuando pregunten por artículos, estudios o publicaciones."""
    if region or altitud_min is not None:
        colectadas = """MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->(:Especie)-[:ES_SINONIMO_DE*0..1]->(e:Especie)
MATCH (s)-[:PROVIENE_DE]->(c:Colecta)-[:COLECTADO_EN]->(:Localidad)-[:UBICADA_EN]->(r:Region)
WHERE ($region IS NULL OR r.nombre = $region) AND ($altitud_min IS NULL OR c.altitudMetros > $altitud_min)
  AND ($especie IS NULL OR toLower(e.nombre) = $especie)
WITH DISTINCT e
"""
    else:
        colectadas = "MATCH (e:Especie) WHERE $especie IS NULL OR toLower(e.nombre) = $especie\n"
    cypher = colectadas + """MATCH (p:Publicacion)-[m:MENCIONA]->(n:Especie)-[:ES_SINONIMO_DE*0..1]->(e)
WITH p, collect(DISTINCT e.nombre) AS especies, sum(m.fragmentos) AS pasajes
RETURN p.nombre AS articulo, especies, pasajes, [coalesce(p.url, p.titulo)] AS fuentes
ORDER BY size(especies) DESC, pasajes DESC LIMIT 15"""
    p = {"especie": especie.strip().lower() if especie and " " in especie.strip() else None,
         "region": (region_canonica(region) or region) if region else None, "altitud_min": altitud_min}
    anotar(cypher, p)
    return consultar(cypher, **p)


# ------------------------------------------------------------------ 6. Búsqueda semántica
@lru_cache
def modelo_embeddings():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(MODELO_EMBEDDINGS)


@tool
def buscar_en_articulos(texto: str) -> list[dict]:
    """Búsqueda semántica en el texto de los artículos. Para ecología, conservación, amenazas, usos, hábitat,
    clima o cualquier tema que no sea contar colectas."""
    cypher = """CALL db.index.vector.queryNodes('fragmentos', 4, $vector) YIELD node, score
WHERE score >= $minimo
RETURN coalesce(node.tituloArticulo, node.documento) AS articulo,
       coalesce(node.seccion, 'página ' + node.pagina) AS seccion,
       left(node.texto, 700) AS texto, round(score, 3) AS similitud,
       [coalesce(node.url, node.documento + ' (página ' + node.pagina + ')')] AS fuentes"""
    anotar(cypher, {"texto": texto, "minimo": SIMILITUD_MINIMA})
    return consultar(cypher, vector=modelo_embeddings().encode(texto).tolist(), minimo=SIMILITUD_MINIMA)


# ------------------------------------------------------------------ 7. Cypher libre, para preguntas nuevas
PROHIBIDO = re.compile(r"\b(CREATE|MERGE|DELETE|DETACH|SET|REMOVE|DROP|LOAD|CALL|FOREACH|ALTER|GRANT|SHOW|USE)\b",
                       re.IGNORECASE)


@tool
def consulta_cypher(cypher: str) -> list[dict]:
    """Ejecuta una consulta Cypher de SOLO LECTURA. Úsala únicamente si ninguna otra herramienta sirve.
    Esquema: (s:Especimen)-[:IDENTIFICADO_COMO]->(e:Especie {nombre})-[:PERTENECE_A]->(g:Genero {nombre}),
    (e)-[:ES_SINONIMO_DE]->(aceptada:Especie), (s)-[:PROVIENE_DE]->(c:Colecta {altitudMetros, fechaColecta}),
    (c)-[:COLECTADO_EN]->(l:Localidad {nombre})-[:UBICADA_EN]->(r:Region {nombre}),
    (c)-[:COLECTADO_POR]->(p:Colector {nombre}), (s)-[:DEPOSITADO_EN]->(h:Herbario {codigo}),
    (s)-[:EXTRAIDO_DE]->(f:Fuente {url, tipo}), (a:Publicacion {nombre, url})-[:MENCIONA]->(e). Devuelve siempre collect(DISTINCT f.url)[..3] AS fuentes."""
    sin_textos = re.sub(r"'[^']*'|\"[^\"]*\"", "''", cypher)
    if PROHIBIDO.search(sin_textos) or not re.match(r"\s*(OPTIONAL\s+)?MATCH\b", cypher, re.IGNORECASE):
        raise ValueError("Solo se permiten consultas de lectura que empiecen con MATCH.")
    cypher = cypher.strip().rstrip(";")
    if not re.search(r"\bLIMIT\s+\d+\s*$", cypher, re.IGNORECASE):
        cypher += "\nLIMIT 25"
    anotar(cypher, {})
    return consultar(cypher)[:25]


HERRAMIENTAS = [buscar_colectas, sinonimos, comparar_regiones, discrepancias, articulos_sobre, buscar_en_articulos,
                consulta_cypher]
POR_NOMBRE = {h.name: h for h in HERRAMIENTAS}


@lru_cache
def especies_conocidas() -> list[str]:
    return [f["n"] for f in consultar("MATCH (e:Especie) RETURN e.nombre AS n ORDER BY size(e.nombre) DESC")]


@lru_cache
def herbarios_conocidos() -> set[str]:
    return {f["n"] for f in consultar("MATCH (h:Herbario) RETURN h.codigo AS n")}
