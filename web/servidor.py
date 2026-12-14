"""
Servidor web de HerbarioGraph: la página con el agente y el dashboard de indicadores.

    POST /api/preguntar    -> responde una pregunta con el agente
    GET  /api/indicadores  -> números y gráficos del dashboard
    GET  /api/salud        -> "ok" si Neo4j responde (lo usa Docker para vigilar el servicio)

Uso en tu PC (con Neo4j y el .env listos):
    python -m uvicorn web.servidor:app --port 8000      ->  http://localhost:8000
"""
import json
import os
import re
import statistics
import sys
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "src"))

from agente import obtener_llm, preguntar  # noqa: E402
from herramientas import CYPHER_MISMA_COLECTA, consultar, modelo_embeddings  # noqa: E402

ESTATICO = Path(__file__).parent / "estatico"
REGISTRO = Path(os.getenv("REGISTRO_CONSULTAS") or RAIZ / "data" / "registro_consultas.jsonl")  # preguntas hechas: no guarda quién preguntó
MAX_POR_MINUTO = 12
LLM_MAX_DIA = int(os.getenv("LLM_MAX_DIA", "300"))  # tope de preguntas al día con LLM: protege el saldo de la API

app = FastAPI(title="HerbarioGraph", docs_url=None, redoc_url=None)
turno = threading.Semaphore(2)        # como máximo 2 preguntas a la vez: la VM gratuita tiene 2 núcleos
visitas: dict = defaultdict(deque)    # momento de las últimas preguntas de cada IP (solo en memoria)
candado = threading.Lock()
guardadas: dict = {}                  # respuestas del LLM ya dadas: repetir una pregunta no gasta cupo (se borran al reiniciar)


def leer_articulos() -> dict:
    """Nombre del PDF -> cita corta y enlace, desde data/pdfs/FUENTES.md: así la cita de un PDF también se puede abrir."""
    tabla = (RAIZ / "data/pdfs/FUENTES.md").read_text(encoding="utf-8")
    filas = re.findall(r"^\| `(.+?\.pdf)` \| (.+?\(\d{4}\)).* \| (https?://\S+) \|$", tabla, re.MULTILINE)
    return {pdf: {"cita": cita, "url": url} for pdf, cita, url in filas}


ARTICULOS = leer_articulos()


class Pregunta(BaseModel):
    pregunta: str = Field(min_length=3, max_length=300)


def limitar(ip: str) -> None:
    ahora = time.time()
    with candado:
        if len(visitas) > 5000:
            visitas.clear()
        recientes = visitas[ip]
        while recientes and ahora - recientes[0] > 60:
            recientes.popleft()
        if len(recientes) >= MAX_POR_MINUTO:
            raise HTTPException(429, "Demasiadas preguntas seguidas. Espera un minuto.")
        recientes.append(ahora)


def queda_saldo() -> bool:
    """False si hoy ya se usaron todas las preguntas con LLM: desde ahí se responde con reglas."""
    if not REGISTRO.exists():
        return True
    hoy = datetime.now(timezone.utc).date().isoformat()
    with candado:
        lineas = REGISTRO.read_text(encoding="utf-8").splitlines()
    return sum(f'"fecha": "{hoy}' in linea and '"modo": "llm"' in linea for linea in lineas) < LLM_MAX_DIA


@app.on_event("startup")
def precalentar() -> None:
    """Carga el modelo de embeddings al arrancar, para que la primera pregunta no demore."""
    threading.Thread(target=modelo_embeddings, daemon=True).start()


@app.post("/api/preguntar")
def api_preguntar(p: Pregunta, request: Request) -> dict:
    limitar(request.client.host if request.client else "?")
    if not turno.acquire(timeout=60):
        raise HTTPException(503, "Hay muchas preguntas en cola. Inténtalo en un momento.")
    try:
        clave = " ".join(p.pregunta.lower().split())
        r = guardadas.get(clave) or preguntar(p.pregunta.strip(), usar_llm=queda_saldo())
        if r["modo"] == "llm" and len(guardadas) < 500:
            guardadas[clave] = r
    except Exception as e:
        print(f"Error al responder: {e!r}", file=sys.stderr)
        raise HTTPException(503, "No se pudo consultar el grafo. Inténtalo de nuevo.") from e
    finally:
        turno.release()
    with candado, REGISTRO.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"fecha": datetime.now(timezone.utc).isoformat(timespec="seconds"), "pregunta": r["pregunta"],
                             "modo": r["modo"], "segundos": r["segundos"], "fuentes": len(r["fuentes"])},
                            ensure_ascii=False) + "\n")
    usados = {f.split(" (página")[0] for f in r["fuentes"]}
    return {**r, "articulos": {pdf: a for pdf, a in ARTICULOS.items() if pdf in usados}}


# ------------------------------------------------------------------ Dashboard
POR_ORIGEN = ("count(DISTINCT CASE WHEN f.tipo = 'GBIF' THEN s END) AS gbif, "
              "count(DISTINCT CASE WHEN f.tipo = 'PLN' THEN s END) AS articulos")
ACEPTADA = "(:Especie)-[:ES_SINONIMO_DE*0..1]->(e:Especie)"

_cache: dict = {"hasta": 0.0, "datos": None}


def uso() -> dict:
    """Indicadores de uso del agente, calculados con las preguntas reales que recibió."""
    if not REGISTRO.exists():
        return {"preguntas": 0, "con_fuente": 0, "mediana_segundos": None}
    filas = [json.loads(linea) for linea in REGISTRO.read_text(encoding="utf-8").splitlines() if linea.strip()]
    return {"preguntas": len(filas), "con_fuente": sum(f["fuentes"] > 0 for f in filas),
            "mediana_segundos": round(statistics.median(f["segundos"] for f in filas), 1) if filas else None}


def calcular_indicadores() -> dict:
    nodos = {f["t"]: f["n"] for f in consultar("MATCH (n) RETURN labels(n)[0] AS t, count(*) AS n")}
    uno = lambda cypher: consultar(cypher)[0]["n"]  # noqa: E731
    return {
        "totales": {
            "nodos": sum(nodos.values()),
            "relaciones": uno("MATCH ()-[r]->() RETURN count(r) AS n"),
            "registros": nodos.get("Especimen", 0),
            "documentos": nodos.get("Publicacion", 0),
            "especies": uno("MATCH (e:Especie) WHERE NOT (e)-[:ES_SINONIMO_DE]->() RETURN count(e) AS n"),
            "usm": uno("MATCH (s:Especimen)-[:DEPOSITADO_EN]->(:Herbario {codigo: 'USM'}) RETURN count(s) AS n"),
        },
        "calidad": {
            "con_fuente": uno("MATCH (s:Especimen) WHERE (s)-[:EXTRAIDO_DE]->(:Fuente) RETURN count(s) AS n"),
            "con_altitud": uno("MATCH (c:Colecta) WHERE c.altitudMetros IS NOT NULL RETURN count(c) AS n"),
            "con_region": uno("MATCH (c:Colecta) WHERE (c)-[:COLECTADO_EN]->(:Localidad) RETURN count(c) AS n"),
            "con_fecha": uno("MATCH (c:Colecta) WHERE c.fechaColecta IS NOT NULL RETURN count(c) AS n"),
            "con_sinonimo": uno("MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->(x:Especie) WHERE (x)-[:ES_SINONIMO_DE]->() RETURN count(s) AS n"),
            "en_ambas_fuentes": uno(CYPHER_MISMA_COLECTA + "RETURN count(DISTINCT sa) AS n"),
            "discrepancias": uno(CYPHER_MISMA_COLECTA + "WHERE NOT ea.nombre IN especies_gbif RETURN count(DISTINCT sa) AS n"),
        },
        "por_region": consultar(f"""MATCH (r:Region)<-[:UBICADA_EN]-(:Localidad)<-[:COLECTADO_EN]-(:Colecta)<-[:PROVIENE_DE]-(s:Especimen)
            MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
            RETURN r.nombre AS nombre, {POR_ORIGEN} ORDER BY gbif + articulos DESC"""),
        "por_especie": consultar(f"""MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->{ACEPTADA} WHERE NOT (e)-[:ES_SINONIMO_DE]->()
            MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
            RETURN e.nombre AS nombre, {POR_ORIGEN} ORDER BY gbif + articulos DESC"""),
        "por_decada": consultar(f"""MATCH (s:Especimen)-[:PROVIENE_DE]->(c:Colecta) WHERE c.fechaColecta =~ '[12][0-9]{{3}}.*'
            MATCH (s)-[:EXTRAIDO_DE]->(f:Fuente)
            RETURN left(c.fechaColecta, 3) + '0' AS nombre, {POR_ORIGEN} ORDER BY nombre"""),
        "altitud": consultar(f"""MATCH (s:Especimen)-[:IDENTIFICADO_COMO]->{ACEPTADA} WHERE NOT (e)-[:ES_SINONIMO_DE]->()
            MATCH (s)-[:PROVIENE_DE]->(c:Colecta) WHERE c.altitudMetros IS NOT NULL
            WITH e.nombre AS nombre, count(c) AS registros, percentileCont(c.altitudMetros, 0.05) AS p5,
                 percentileCont(c.altitudMetros, 0.5) AS mediana, percentileCont(c.altitudMetros, 0.95) AS p95
            WHERE registros >= 20 RETURN nombre, registros, round(p5) AS p5, round(mediana) AS mediana, round(p95) AS p95
            ORDER BY mediana DESC"""),
    }


@app.get("/api/indicadores")
def api_indicadores() -> dict:
    with candado:
        if time.time() > _cache["hasta"]:
            try:
                _cache.update(datos=calcular_indicadores(), hasta=time.time() + 600)  # se recalcula cada 10 min
            except Exception as e:
                print(f"Error en indicadores: {e!r}", file=sys.stderr)
                raise HTTPException(503, "No se pudo leer el grafo.") from e
    return {**_cache["datos"], "uso": uso(), "llm": obtener_llm() is not None}


@app.get("/api/salud")
def api_salud() -> dict:
    try:
        consultar("RETURN 1 AS n")
    except Exception as e:
        raise HTTPException(503, "Neo4j no responde") from e
    return {"estado": "ok"}


@app.middleware("http")
async def sin_copias_viejas(request: Request, siguiente):
    """El navegador pregunta siempre si la página cambió: así una actualización se ve sin borrar la caché."""
    respuesta = await siguiente(request)
    respuesta.headers["Cache-Control"] = "no-cache"
    return respuesta


@app.get("/")
def inicio() -> FileResponse:
    return FileResponse(ESTATICO / "index.html")


app.mount("/", StaticFiles(directory=ESTATICO), name="estatico")
