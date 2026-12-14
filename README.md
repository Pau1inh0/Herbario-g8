# HerbarioGraph

Agente GraphRAG que responde preguntas sobre colecciones botánicas del Perú citando la fuente de cada dato.
Proyecto Enterprise Brain · Gestión del Conocimiento · UNMSM-FISI 2026-II · Grupo 9 · Caso 5 (Herbario San Marcos).

## Flujo

```
GBIF (registros estructurados) ──┐
                                 ├─► Neo4j (grafo + fuente de cada hecho) ─► Agente GraphRAG
Artículos PDF ─► PLN (GLiNER) ───┘          ▲                                  (Cypher + búsqueda semántica)
                                     Ontología OWL (Darwin Core)
```

En la presentación final el agente se usa desde una web con dashboard, publicada en una VM de Oracle Cloud: <https://147-15-54-39.sslip.io>

```
navegador ─► Caddy (HTTPS) ─► FastAPI (web/servidor.py) ─► agente con herramientas (src/agente.py) ─► Neo4j
                                                                   └─► LLM por API (opcional)
```

| Paso | Script | Salida |
|---|---|---|
| 1. Fuente estructurada | `src/01_descargar_gbif.py` | `data/gbif_registros.csv` |
| 2. Captura con PLN | `src/02_extraer_pln.py` | `data/tripletas.jsonl`, `data/fragmentos.jsonl` |
| 3. Documento → grafo | `src/03_cargar_neo4j.py` | Grafo en Neo4j con índice vectorial |
| 4. GraphRAG | `src/04_agente_graphrag.py` | Respuesta con citas (versión del avance 1, en la terminal) |
| 5. Corpus ampliado | `src/05_ampliar_corpus.py` | `data/corpus_epmc.csv`, `data/fragmentos_epmc.jsonl`, `data/tripletas_epmc.jsonl` |
| 6. Agente con herramientas | `src/agente.py`, `src/herramientas.py`, `src/reglas.py` | Respuesta con fuentes, para la web y la terminal |
| 7. Web y dashboard | `web/` | Página pública |
| 8. Despliegue | `despliegue/GUIA_ORACLE.md`, `docker-compose.yml` | Servidor en Oracle Cloud |
| Ontología | `ontologia/herbariograph.ttl` (`.owl` para Protégé) | 11 clases, 11 propiedades de objeto, 6 de datos |
| Consultas | `consultas/consultas_demo.cypher` | Consultas de múltiples saltos para la demo |

## Instalación

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env          # y completar las credenciales
```

Neo4j: crear una instancia gratis en **Neo4j AuraDB Free** (console.neo4j.io) y copiar URI, usuario y contraseña al `.env`.

LLM: `LLM_PROVIDER=ollama` (gratis y local, `ollama pull llama3.1`), `anthropic` u `openai` (requieren API key).
Para la demo se recomienda un modelo con API: los modelos locales pequeños generan Cypher con más errores.

## Ejecución

```bash
python src/01_descargar_gbif.py Polylepis
# Descargar artículos en PDF a data/pdfs/ (ver abajo)
python src/02_extraer_pln.py
python src/03_cargar_neo4j.py --reset
python src/04_agente_graphrag.py "¿Qué especies de Polylepis se colectaron sobre 4000 m en Áncash?"
python src/04_agente_graphrag.py --demo     # respaldo sin LLM
```

Para la versión final, corre el paso 5 antes del 3 y luego abre la web:

```bash
python src/05_ampliar_corpus.py              # ~312 artículos de acceso abierto; tarda cerca de media hora
python src/03_cargar_neo4j.py --reset
python src/agente.py "¿Quién colectó Polylepis incana en Cusco sobre 3500 m?"
python -m uvicorn web.servidor:app --port 8000      # http://localhost:8000
```

Las salidas de los pasos 1, 2 y 5 ya están en `data/`: para ver el sistema basta cargar el grafo (paso 3).
En Windows, clona el repositorio en una carpeta de ruta corta (por ejemplo `C:\herbario`): con rutas muy largas algunas
librerías de Python no cargan.

## El agente

Tres pasos, armados con LangGraph: **planificar** (el LLM elige la herramienta y sus filtros), **ejecutar** (la herramienta
consulta Neo4j) y **redactar** (el LLM resume los hechos). Si una búsqueda sale vacía, prueba otra; máximo 3 vueltas.

| Herramienta | Para qué sirve |
|---|---|
| `buscar_colectas` | Contar registros por especie, región, colector, herbario, localidad o década, con filtros de lugar, altitud, año, colector y herbario |
| `comparar_regiones` | Especies en común y exclusivas de dos departamentos |
| `sinonimos` | Nombres antiguos y su nombre aceptado |
| `discrepancias` | Colectas que un artículo y GBIF identifican con especies distintas |
| `articulos_sobre` | Artículos que mencionan una especie, o las especies colectadas en un lugar |
| `buscar_en_articulos` | Búsqueda semántica en el texto de los artículos |
| `consulta_cypher` | Cypher escrito por el LLM, para lo que no cubren las demás |

- **Los datos y las fuentes salen del grafo, no del LLM.** Toda URL que el LLM escriba se borra.
- **Solo lectura.** Las consultas van en sesiones de lectura; Neo4j rechaza cualquier intento de escribir.
- **Sin LLM también funciona.** Si no hay clave o la API falla, `src/reglas.py` interpreta la pregunta.

Cada script imprime un **RESUMEN** con los números para la presentación.

## Corpus de artículos (PLN)

Artículos de acceso abierto de la **Revista Peruana de Biología** (revistasinvestigacion.unmsm.edu.pe/index.php/rpb)
y de *Arnaldoa*, buscando "Polylepis", "material examinado" o "Áncash". Se priorizan artículos taxonómicos y
florísticos, porque citan colectas con localidad, altitud, colector y herbario.

## Ontología

Clases: Taxón, Género, Especie, Espécimen, Colecta, Localidad, Región, Colector, Herbario, Publicación, Fuente.
Propiedades de objeto: perteneceA, identificadoComo, provieneDe, colectadoPor, colectadoEn, ubicadaEn,
depositadoEn, esSinonimoDe, citadoEn, menciona, extraidoDe.
Alineación: las clases heredan de Darwin Core (`dwc:Taxon`, `dwc:Occurrence`, `dwc:Event`), Dublin Core,
FOAF y PROV-O; las propiedades se relacionan con términos Darwin Core mediante `skos:closeMatch`.

## Limitaciones conocidas

- La extracción con PLN es una línea base (GLiNER + reglas). En dos muestras al azar de 15 colectas revisadas a mano
  se encontraron y corrigieron errores de localidad, colector y departamento; falta una medición formal de precisión.
- Casi todas las colectas extraídas (753 de 757) vienen de la monografía de Boza Espinoza & Kessler (2022). Los artículos
  ecológicos no citan especímenes y aportan solo fragmentos para la búsqueda semántica. Simpson (1979) es un escaneo
  con OCR dañado y no se usa para extraer colectas.
- Los nombres de colectores no se normalizan entre fuentes ("Smith", "D.N. Smith", "David N. Smith").
- Los nombres extraídos de artículos aún no se validan contra el backbone taxonómico de GBIF.
- Los conteos son de **registros**, no de ejemplares distintos: una colecta puede estar en GBIF y también en un artículo.
- Las discrepancias se detectan por colector, fecha y altitud iguales. Es una aproximación: el número de colecta lo
  confirmaría, pero la descarga de GBIF no lo guarda. Que difieran no dice cuál especie es la correcta.
- Los 270 artículos del paso 5 no aportaron colectas nuevas de *Polylepis*: aportan texto para la búsqueda semántica y las
  especies que mencionan. De los 291 artículos con texto en el grafo, 48 mencionan alguna especie de *Polylepis*; el resto
  trata de los Andes o cita ejemplares del herbario USM.
- Tropicos requiere API key; por ahora las sinonimias vienen de GBIF.

## Declaración de uso de IA

Según la guía del curso, se declara el uso de herramientas de IA:

| Herramienta | Uso |
|---|---|
| Claude (Anthropic) | Borrador inicial de los scripts, de la ontología y de las consultas Cypher; revisión de la estructura del avance. |
| Claude Code (Anthropic), 2026-10-28 | Paso 1: `binomio()` ya no cuenta "Polylepis Ruiz & Pav." (solo género) como especie; el resumen no cuenta como sinónimo un registro sin nombre; el nombre registrado conserva la subespecie o variedad ("P. racemosa subsp. lanata"), porque al cortarlo el grafo decía que P. racemosa era sinónimo de P. lanata. |
| Claude Code (Anthropic), 2026-10-28 | Búsqueda y descarga de 22 PDF de acceso abierto (lista en `data/pdfs/FUENTES.md`). |
| Claude Code (Anthropic), 2026-10-28 | Paso 2: la extracción lee el documento completo (las listas de especímenes cruzan páginas), quita cabeceras y pies de figura, toma la especie del encabezado de la monografía, descarta colectas fuera de Perú, segmenta las citas por el paréntesis de herbarios, reconoce colectores tipo "Boza 3032" / "Arce s.n.", cualquier acrónimo de herbario y los ejemplares tipo; filtra párrafos que no son citas y localidades erróneas de GLiNER. Antes: 572 colectas con especies basura ("Peru aprox", "Andean insect"); después: 757. |
| Claude Code (Anthropic), 2026-10-28 | Paso 3: cada colecta de un PDF tiene su propio nodo Fuente (antes las de una misma página compartían uno y se sobrescribía la cita); una sinonimia "pro parte" (un nombre que también es especie aceptada) no se carga como ES_SINONIMO_DE. |
| Claude Code (Anthropic), 2026-10-28 | Agente con Ollama (llama3.1): el corrector de Cypher de langchain-neo4j 0.11 vaciaba consultas válidas, así que si devuelve vacío se usa la consulta original; la pregunta demo va al final de los ejemplos (si va primero, llama3.1 la copia mal); el prompt de respuesta prioriza los hechos del grafo y pide citar sus URL. |
| Claude Code (Anthropic), 2026-12-14 | Paso 5: búsqueda y descarga de artículos con licencia abierta (Europe PMC y PubMed Central) para llegar al mínimo de 200 documentos de la guía. `extraer()` del paso 2 se dividió para reutilizar sus reglas. |
| Claude Code (Anthropic), 2026-12-14 | Paso 3: fechas de los PDF en el mismo formato que GBIF; altitudes mayores a 6768 m (imposibles en el Perú) se descartan; nueva relación `MENCIONA` (artículo → especie), también en la ontología. |
| Claude Code (Anthropic), 2026-12-14 | Agente con siete herramientas y modo de respaldo sin LLM (`src/agente.py`, `herramientas.py`, `reglas.py`). |
| Claude Code (Anthropic), 2026-12-14 | Agente: prueba varios modelos en orden si uno agota su cupo, reutiliza respuestas ya dadas y cuenta especies o departamentos distintos por grupo. |
| Claude Code (Anthropic), 2026-12-14 | Web con dashboard (`web/`), archivos de despliegue y guía para Oracle Cloud, y borrador de la presentación final con notas del orador. |

El grupo revisó, ejecutó y adaptó el código, y es responsable de su funcionamiento.
