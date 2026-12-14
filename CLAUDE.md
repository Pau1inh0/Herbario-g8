# CLAUDE.md · HerbarioGraph

Responde y escribe siempre en español. Trabajan cuatro estudiantes de Ingeniería de Sistemas (UNMSM-FISI): Fabrizio Ortiz,
Emerson Palacios, Pablo Suarez y Kevin Gonzales. Usan Windows con PowerShell, VS Code y un entorno virtual en `.venv`.

## Qué es el proyecto

Proyecto "Enterprise Brain" del curso Gestión del Conocimiento (UNMSM, 2026-II, Dr. José Alfredo Herrera Quispe).
Grupo 9, caso 5: Herbario San Marcos. Sistema **HerbarioGraph**: captura información de colectas botánicas con PLN,
la organiza en una ontología OWL y un grafo Neo4j con la fuente de cada hecho, y la consulta con un agente GraphRAG
que cita sus fuentes.

Pregunta demo (múltiples saltos): **¿Qué especies de Polylepis se colectaron sobre 4000 m en Áncash?**

## Entrega inmediata: presentación final (semana 15)

10 minutos de demo desde la URL pública, 5 de propuesta PROCIENCIA y 5 de preguntas. Rúbrica: agente que responde preguntas
**nuevas** de múltiples saltos con citas 5, demo en la nube y dashboard 4, propuesta PROCIENCIA 6, justificación con la teoría
del curso 2, defensa de todos 3. Sin constancia de envío, la propuesta no se califica (el concurso cerró el 07/12/2026).

Decisiones del grupo (2026-12-14): **no** usar Streamlit ni Vercel; desplegar en una VM gratuita de Oracle Cloud, como indicó
el docente (región Brasil o Colombia, no Santiago); el LLM se usa por API; **no** hacer la evaluación de 30 preguntas con RAGAS.

## Estructura

| Archivo | Función |
|---|---|
| `src/01_descargar_gbif.py` | Descarga especímenes de GBIF → `data/gbif_registros.csv` |
| `src/02_extraer_pln.py` | PLN sobre PDF en `data/pdfs/` (GLiNER + reglas) → `data/tripletas.jsonl`, `data/fragmentos.jsonl` |
| `src/03_cargar_neo4j.py` | Carga todo en Neo4j AuraDB con embeddings e índice vectorial `fragmentos` |
| `src/05_ampliar_corpus.py` | Artículos abiertos de Europe PMC/PMC → `data/*_epmc.*`. Se corre antes del paso 3 |
| `src/agente.py` | **Agente final** (LangGraph): planificar → ejecutar → redactar. Lo usan la web y la terminal |
| `src/herramientas.py` | Siete herramientas de solo lectura sobre Neo4j |
| `src/reglas.py` | Respaldo sin LLM: interpreta la pregunta y redacta con plantillas |
| `web/servidor.py`, `web/estatico/` | API FastAPI y página (agente + dashboard), sin librerías de JavaScript |
| `despliegue/GUIA_ORACLE.md`, `docker-compose.yml`, `Dockerfile` | Publicación en Oracle Cloud |
| `src/04_agente_graphrag.py` | Agente del avance 1: pregunta → Cypher + búsqueda semántica → respuesta con citas. `--demo` = consulta fija sin LLM |
| `ontologia/herbariograph.ttl` / `.owl` | Ontología: 11 clases, 11 propiedades de objeto, 6 de datos, alineada a Darwin Core |
| `consultas/consultas_demo.cypher` | Consultas para la demo y las capturas |

Modelo del grafo: `(Especimen)-[:IDENTIFICADO_COMO]->(Especie)-[:PERTENECE_A]->(Genero)`,
`(Especie)-[:ES_SINONIMO_DE]->(Especie)`, `(Especimen)-[:PROVIENE_DE]->(Colecta)-[:COLECTADO_EN]->(Localidad)-[:UBICADA_EN]->(Region)`,
`(Colecta)-[:COLECTADO_POR]->(Colector)`, `(Especimen)-[:DEPOSITADO_EN]->(Herbario)`, `(Especimen)-[:EXTRAIDO_DE]->(Fuente)`,
`(Especimen)-[:CITADO_EN]->(Publicacion)`, `(Publicacion)-[:MENCIONA]->(Especie)`, `(Fragmento)-[:EXTRAIDO_DE]->(Publicacion)`.

## Estado actual

- [x] Avance 1 presentado (2026-10-28): 2944 registros GBIF, 22 PDF, 757 colectas con PLN; grafo de 13 346 nodos y 23 175 relaciones.
- [x] Corpus ampliado (2026-12-14): 270 artículos abiertos procesados (269 con párrafos útiles) más los 22 PDF. Ninguno de los 270 aportó
  colectas: sirven para la búsqueda semántica y para la relación `MENCIONA`.
- [x] Grafo final probado en una Neo4j local: 16 994 nodos, 26 698 relaciones, 3533 registros, 291 artículos con texto, 3983 fragmentos.
  La AuraDB del grupo **no se tocó** en este trabajo: la web de Oracle usa su propia Neo4j.
- [x] Agente final, web y dashboard funcionando en local, en modo reglas (sin LLM).
- [x] Desplegado en Oracle Cloud (2026-12-14): https://147-15-54-39.sslip.io. VM AMD (E5.Flex o E4.Flex, 2 OCPU, 12 GB) pagada con el crédito de prueba,
  que vence el 12/01/2027, porque no había ARM gratuitas. **Borrarla después de la exposición** o pasarla a ARM.
- [x] Agente probado en la web pública con Claude Haiku 5.5 (2026-12-14): 8 preguntas nuevas respondidas en 2 a 5 s y 2 ajenas rechazadas.
  Saldo prepago en Claude Console, sin recarga automática. Gemini gratuito también funciona, pero se satura.
- [ ] Completar los `[COMPLETAR]` de `HerbarioGraph_Final.pptx`: responsable técnico, monto y constancia de envío.

## Reglas

- **Nunca inventar datos, números ni resultados.** Todo número de la presentación debe salir de correr los scripts o del dashboard.
- **Nunca mostrar, copiar ni subir el contenido de `.env`.** No hacer commit de `.env` ni de `.venv/`.
- Antes de instalar paquetes nuevos o borrar datos del grafo, avisar al usuario.
- Mantener los nombres de clases y relaciones de la ontología; si se agrega algo, actualizar también
  `ontologia/herbariograph.ttl`, regenerar el `.owl` y avisar.
- Cada cambio relevante va en la tabla "Declaración de uso de IA" del README (la guía del curso lo exige).
- Explicar cada cambio en lenguaje simple: los cuatro integrantes deben poder defender el código en la exposición.
