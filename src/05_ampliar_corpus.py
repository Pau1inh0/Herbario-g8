"""
Paso 5 · Ampliación del corpus con artículos de acceso abierto (Europe PMC).

La guía del curso pide procesar de 200 a 500 documentos. Este script busca en la API pública de
Europe PMC artículos con licencia abierta (CC) que hablan de Polylepis en los Andes o que citan
ejemplares del Herbario San Marcos (acrónimo USM), baja su texto completo
(viene en XML, más limpio que un PDF) y aplica la misma captura con PLN del paso 2.

No modifica las salidas del paso 2: escribe archivos propios, y el paso 3 carga todos.

Salida:
  data/corpus_epmc.csv        -> un artículo por fila: título, año, licencia, URL
  data/fragmentos_epmc.jsonl  -> párrafos para la búsqueda semántica
  data/tripletas_epmc.jsonl   -> colectas extraídas con PLN

Uso:
    python src/05_ampliar_corpus.py
    python src/05_ampliar_corpus.py --sin-gliner
"""
import argparse
import csv
import html
import importlib
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

pln = importlib.import_module("02_extraer_pln")  # reutiliza las reglas y GLiNER del paso 2

API = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_ABIERTO = "https://pmc-oa-opendata.s3.amazonaws.com"  # copia oficial de los artículos abiertos de PubMed Central
CONSULTA = ('((Polylepis AND (Peru OR Andes OR Andean)) OR (USM AND herbarium AND Peru)) AND OPEN_ACCESS:y AND IN_EPMC:y '
            'AND (LICENSE:"cc by" OR LICENSE:"cc0" OR LICENSE:"cc by-nc" OR LICENSE:"cc by-nc-nd" OR LICENSE:"cc by-nc-sa")')
CACHE = Path("data/epmc_xml")           # no se sube a GitHub
SALIDA_CORPUS = Path("data/corpus_epmc.csv")
SALIDA_FRAGMENTOS = Path("data/fragmentos_epmc.jsonl")
SALIDA_TRIPLETAS = Path("data/tripletas_epmc.jsonl")

# Solo se guardan párrafos que aportan al tema: evita llenar el índice con estadística o métodos generales
RE_TEMA = re.compile(r"polylepis|que[ñn]u?al|quen[uñ]a|\bperu|\bperú|\bandes\b|\bandean\b", re.IGNORECASE)
MAX_PARRAFOS = 40
FUENTES_PASO_2 = Path("data/pdfs/FUENTES.md")


def pedir(url: str, **params) -> requests.Response:
    """La API a veces tarda o falla: se reintenta con espera creciente."""
    for intento in range(5):
        try:
            r = requests.get(url, params=params, timeout=90)
            if r.status_code == 404:
                return r
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            error = e
            time.sleep(3 * (intento + 1))
    raise error


def buscar(maximo: int) -> list[dict]:
    articulos, cursor = [], "*"
    while len(articulos) < maximo:
        d = pedir(f"{API}/search", query=CONSULTA, format="json", pageSize=100, cursorMark=cursor, resultType="core").json()
        lote = d["resultList"]["result"]
        articulos += [a for a in lote if a.get("pmcid")]
        print(f"  {len(articulos)} de {d['hitCount']} artículos encontrados")
        if not lote or d.get("nextCursorMark") in (None, cursor):
            break
        cursor = d["nextCursorMark"]
    return articulos[:maximo]


def ya_esta(a: dict, fuentes: str) -> bool:
    """Evita repetir un artículo que ya se procesó como PDF en el paso 2 (por PMCID, DOI o número de artículo)."""
    doi = (a.get("doi") or "").lower()
    numero = doi.split(".")[-1]
    return a["pmcid"] in fuentes or bool(doi) and (doi in fuentes or f"article/{numero}/" in fuentes)


def leer_xml(pmcid: str) -> str | None:
    ruta = CACHE / f"{pmcid}.xml"
    if not ruta.exists():
        r = pedir(f"{PMC_ABIERTO}/{pmcid}.1/{pmcid}.1.xml")  # 1 s por artículo; Europe PMC tarda ~30 s
        if r.status_code == 404:
            r = pedir(f"{API}/{pmcid}/fullTextXML")
        if r.status_code == 404:
            return None
        ruta.write_bytes(r.content)
    return ruta.read_text(encoding="utf-8")


def descargar(pmcid: str) -> None:
    try:
        leer_xml(pmcid)
    except requests.RequestException as e:
        print(f"  {pmcid}: no se pudo descargar ({e})")


def parrafos(xml: str) -> list[tuple[str, str]]:
    """(sección, texto) de cada párrafo del resumen y del cuerpo; la bibliografía queda fuera."""
    raiz = ET.fromstring(xml)
    salida = []
    for zona in raiz.iterfind(".//abstract"):
        for p in zona.iter("p"):
            salida.append(("Abstract", p))
    cuerpo = raiz.find(".//body")

    def recorrer(nodo, seccion):
        for hijo in nodo:
            if hijo.tag == "sec":
                titulo = hijo.find("title")
                recorrer(hijo, " ".join("".join(titulo.itertext()).split()) if titulo is not None else seccion)
            elif hijo.tag == "p":
                salida.append((seccion, hijo))
            elif hijo.tag not in ("table-wrap", "fig", "ref-list", "title"):
                recorrer(hijo, seccion)

    if cuerpo is not None:
        recorrer(cuerpo, "Texto")
    limpios = [(s, " ".join("".join(p.itertext()).split())) for s, p in salida]
    return [(s[:120], t) for s, t in limpios if len(t) > 60]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=500)
    ap.add_argument("--sin-gliner", action="store_true")
    args = ap.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)

    print("Buscando en Europe PMC...")
    articulos = buscar(args.max)
    fuentes = FUENTES_PASO_2.read_text(encoding="utf-8")
    repetidos = [a for a in articulos if ya_esta(a, fuentes)]
    articulos = [a for a in articulos if not ya_esta(a, fuentes)]
    print(f"  {len(repetidos)} ya estaban en los PDF del paso 2")
    print("Descargando textos completos (si se corta, vuelve a ejecutar y continúa)...")
    with ThreadPoolExecutor(4) as hilos:  # 4 a la vez, para no saturar el servicio
        for i, _ in enumerate(hilos.map(descargar, [a["pmcid"] for a in articulos]), 1):
            if i % 25 == 0:
                print(f"  {i}/{len(articulos)}", flush=True)
    modelo = pln.cargar_gliner(args.sin_gliner)
    generos = pln.generos_conocidos()

    corpus, fragmentos, colectas = [], [], []
    sin_texto = sin_tema = 0
    for i, a in enumerate(articulos, 1):
        pmcid = a["pmcid"]
        try:
            xml = leer_xml(pmcid)
            pars = parrafos(xml) if xml else []
        except (ET.ParseError, requests.RequestException) as e:
            print(f"  {pmcid}: omitido ({e})")
            pars = []
        if not pars:
            sin_texto += 1
            continue
        if not any("polylepis" in t.lower() or re.search(r"\bUSM\b", t) for _, t in pars):
            sin_tema += 1  # solo lo nombra en la bibliografía o en una tabla
            continue
        url = f"https://europepmc.org/article/PMC/{pmcid}"
        titulo = re.sub(r"<[^>]+>", "", html.unescape(a["title"])).strip().rstrip(".")
        # primero los párrafos que nombran Polylepis; luego los que solo hablan de los Andes o del Perú
        utiles = sorted([(n, s, t) for n, (s, t) in enumerate(pars, 1) if RE_TEMA.search(t)],
                        key=lambda x: "polylepis" not in x[2].lower() and "USM" not in x[2])[:MAX_PARRAFOS]
        for n, seccion, texto in utiles:
            fragmentos.append({"documento": pmcid, "pagina": n, "seccion": seccion, "texto": texto[:2000], "url": url,
                               "titulo": titulo})
        texto = "\n\n".join(t for _, t in pars)  # la doble separación marca los párrafos para las reglas del paso 2
        # las reglas solo aceptan especies de los géneros del grafo: si el texto no los nombra, no hay qué extraer
        hay_genero = any(g.lower() in texto.lower() for g in generos)
        nuevas = pln.extraer_de_texto(pmcid, texto, [0], modelo, generos) if hay_genero else []
        for c in nuevas:
            c.update(pagina=None, url=url, titulo=titulo)
        colectas += nuevas
        corpus.append({"pmcid": pmcid, "titulo": titulo, "anio": a.get("pubYear"), "licencia": a.get("license"),
                       "fragmentos": len(utiles), "colectas": len(nuevas), "url": url})
        if i % 25 == 0:
            print(f"  {i}/{len(articulos)} revisados · {len(corpus)} aceptados · {len(colectas)} colectas")

    with SALIDA_CORPUS.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(corpus[0]))
        w.writeheader()
        w.writerows(corpus)
    for ruta, datos in [(SALIDA_FRAGMENTOS, fragmentos), (SALIDA_TRIPLETAS, colectas)]:
        with ruta.open("w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in datos)

    print("\n=== RESUMEN (anótalo para la presentación) ===")
    print(f"Artículos encontrados: {len(articulos)} · sin texto completo: {sin_texto} · "
          f"nombran Polylepis o USM solo en bibliografía o tablas: {sin_tema}")
    print(f"Artículos procesados: {len(corpus)}  ·  párrafos guardados: {len(fragmentos)}")
    print(f"Colectas extraídas: {len(colectas)}")


if __name__ == "__main__":
    main()
