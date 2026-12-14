"""
Modo sin LLM del agente: traduce la pregunta a herramientas con reglas y redacta con plantillas.

Es el respaldo de la demo. Busca en la pregunta palabras clave ("quién", "sobre 4000 m", "sinónimos") y
nombres que existen en el grafo (especies, regiones, herbarios).
"""
import re

from herramientas import REGIONES, especies_conocidas, herbarios_conocidos, region_canonica, sin_tildes

METROS = r"\s*(?:m\b|msnm|metros|m\.s\.n\.m)"
ANIO = r"(?:el\s+)?(?:ano\s+)?(1[789]\d\d|20[0-3]\d)\b"
NOMBRE_PROPIO = r"((?:[A-ZÁÉÍÓÚÑ][\w.áéíóúñ-]*\s?){1,3})"

# Qué pide la pregunta -> cómo agrupar. Gana la primera que coincida.
AGRUPACIONES = [
    ("colector", r"\bquien|\bcolectores|\bcolector\b|\bbotanicos?\b|\binvestigadores"),
    ("herbario", r"(?:que|cuales|cuantos|otros)\s+(?:son\s+(?:los\s+)?)?herbarios?"),
    ("especie", r"(?:que|cuales|cuantas)\s+(?:son\s+(?:las\s+)?)?(?:otras\s+)?especies?|especies\s+(?:hay|existen)"),
    ("localidad", r"\blocalidad|\blugares|\bsitios"),
    ("region", r"\bdonde\b|\bregion|\bdepartamento"),
    ("decada", r"\bdecada|\bpor ano|a lo largo|en el tiempo|\bcuando\b"),
]


def altitudes(t: str) -> dict:
    """'sobre 4000 m' -> {altitud_min: 4000}. Un número es altitud solo si lleva metros."""
    if m := re.search(rf"entre\s+(?:los\s+)?(\d{{3,4}})(?:{METROS})?\s+(?:y|a)\s+(?:los\s+)?(\d{{3,4}}){METROS}", t):
        return {"altitud_min": float(m[1]), "altitud_max": float(m[2])}
    salida = {}
    encima = r"sobre|encima de|mas de|mayor(?:es)? (?:a|de|que)|arriba de|desde|superior(?:es)? a|supera\w*"
    debajo = r"bajo|debajo de|menos de|menor(?:es)? (?:a|de|que)|hasta|inferior(?:es)? a"
    if m := re.search(rf"(?:{encima})\s+(?:los\s+)?(\d{{3,4}}){METROS}", t):
        salida["altitud_min"] = float(m[1])
    if m := re.search(rf"(?:{debajo})\s+(?:los\s+)?(\d{{3,4}}){METROS}", t):
        salida["altitud_max"] = float(m[1])
    return salida


def anios(t: str) -> dict:
    """'entre 1980 y 2000' -> {anio_desde: 1980, anio_hasta: 2000}."""
    t = re.sub(rf"\d{{3,4}}{METROS}", " ", t)  # quita las altitudes
    if m := re.search(rf"entre\s+{ANIO}\s+y\s+{ANIO}", t):
        return {"anio_desde": int(m[1]), "anio_hasta": int(m[2])}
    if m := re.search(rf"antes\s+del?\s+{ANIO}", t):
        return {"anio_hasta": int(m[1]) - 1}
    if m := re.search(rf"despues\s+del?\s+{ANIO}", t):
        return {"anio_desde": int(m[1]) + 1}
    if m := re.search(rf"hasta\s+{ANIO}", t):
        return {"anio_hasta": int(m[1])}
    if m := re.search(rf"(?:desde|a partir del?)\s+{ANIO}", t):
        return {"anio_desde": int(m[1])}
    if m := re.search(rf"\ben\s+{ANIO}", t):
        return {"anio_desde": int(m[1]), "anio_hasta": int(m[1])}
    return {}


def buscar_especie(t: str) -> str | None:
    """'polylepis incana' o solo 'incana'."""
    for e in especies_conocidas():  # vienen de la más larga a la más corta
        if sin_tildes(e) in t:
            return e
    for e in especies_conocidas():
        if len(e.split()) == 2 and re.search(rf"\b{sin_tildes(e.split()[1])}\b", t):
            return e
    return None


def buscar_colector(pregunta: str) -> str | None:
    """Nombre propio junto al verbo: '¿Qué colectó Weberbauer?', 'colectadas por Óscar Tovar'."""
    m = re.search(rf"(?:[Cc]olect(?:ó|o|aron)|[Cc]olect[oa]r(?:a)?|\bpor)\s+{NOMBRE_PROPIO}", pregunta)
    if not m:
        return None
    nombre = m[1].strip()
    no_es = (sin_tildes(nombre).split()[0] in {"polylepis", "peru", "herbario"} or region_canonica(nombre)
             or nombre in herbarios_conocidos())
    return None if no_es else nombre.split()[-1]


def planificar_con_reglas(pregunta: str) -> list[dict]:
    t = re.sub(r"(?<=\d)[.,\s](?=\d{3}\b)", "", sin_tildes(pregunta))  # "4.000 m" y "4 000 m" -> "4000 m"
    t = t.replace("cuzco", "cusco").replace("herbario san marcos", "herbario usm")
    regiones = sorted((r for r in REGIONES if re.search(rf"\b{sin_tildes(r)}\b", t)),
                      key=lambda r: t.find(sin_tildes(r)))
    especie = buscar_especie(t)
    articulos = {"name": "buscar_en_articulos", "args": {"texto": pregunta}}

    if re.search(r"sinonim|otros? nombres?|nombres? antiguos?|antes llamad", t):
        return [{"name": "sinonimos", "args": {"nombre": especie or "Polylepis"}}]
    if re.search(r"contradi|discrepan|no coincid|desacuerdo|inconsisten", t):
        return [{"name": "discrepancias", "args": {"especie": especie}}]
    if re.search(r"\b(?:que|cuales|cuantos|hay)\s+(?:\w+\s+)?(?:articulos|estudios|publicaciones|papers|investigaciones)\b", t):
        if not especie and not regiones and not re.search(r"especies", t):  # sin filtro la lista no responde nada
            return [articulos]
        return [{"name": "articulos_sobre", "args": {"especie": especie, "region": regiones[0] if regiones else None,
                                                     **{k: v for k, v in altitudes(t).items() if k == "altitud_min"}}}]
    if len(regiones) == 2:
        return [{"name": "comparar_regiones", "args": {"region_a": regiones[0], "region_b": regiones[1]}}]

    args: dict = {"taxon": especie or "Polylepis", **altitudes(t), **anios(t)}
    if regiones:
        args["region"] = regiones[0]
    codigo = next((c for c in re.findall(r"\b[A-Z]{2,5}\b", pregunta) if c in herbarios_conocidos()), None)
    if codigo or "herbario usm" in t:
        args["herbario"] = codigo or "USM"
    if colector := buscar_colector(pregunta):
        args["colector"] = colector
    filtros = len(args) - 1 + bool(especie)
    for grupo, palabras in AGRUPACIONES:
        if re.search(palabras, t):
            args["agrupar_por"] = grupo
            break

    de_texto = re.search(r"por que|\bcomo\b|amenaz|conserva|clima|\buso|suelo|fauna|\baves?\b|incendi|importan", t)
    de_colectas = re.search(r"colect|especimen|ejemplar|registr|herbario|especie", t)
    if re.search(r"que (?:altitud|altura)|rango altitudinal|(?:mas|mayor|menor) (?:alta|alto|baja|bajo|altitud|altura)", t):
        de_texto, filtros = None, 1  # la herramienta devuelve la altitud mínima y máxima de cada especie
        args.setdefault("agrupar_por", "especie")
        if re.search(r"(?:mas|mayor) (?:alta|alto|altitud|altura)", t):
            args["ordenar_por"] = "mayor_altitud"
        elif re.search(r"(?:mas baj[ao]|menor) (?:altitud|altura)?", t):
            args["ordenar_por"] = "menor_altitud"
    if re.search(r"mas (?:numero de )?(?:departamentos|regiones)|(?:\d+|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|varios|varias)"
                 r" (?:departamentos|regiones)", t):  # "¿quién colectó en al menos ocho departamentos?"
        args.update(agrupar_por="colector" if re.search(r"colector|quien", t) else "especie", ordenar_por="mas_departamentos")
        de_texto = None
    elif args.get("agrupar_por", "especie") != "especie" and re.search(r"(?:mas|mayor) (?:\w+ de )?especies|diversidad", t):
        args["ordenar_por"], de_texto = "mas_especies", None
    if re.search(r"mas antigu|(?:primera|primer) (?:colecta|registro|colector|ejemplar|especimen)", t):
        args.update(agrupar_por="colector", ordenar_por="mas_antigua")
        de_texto = None
    if "decada" in args.values():
        de_texto = None  # "¿cómo evolucionaron por década?" es un conteo, aunque diga "cómo"
    if not de_texto and ((de_colectas and filtros) or "agrupar_por" in args):
        return [{"name": "buscar_colectas", "args": args}]  # ejecutar() agrega los pasajes de artículos
    return [articulos]


# ------------------------------------------------------------------ Redacción con plantillas
PLURAL = {"especie": "especies", "region": "regiones", "colector": "colectores", "herbario": "herbarios",
          "localidad": "localidades", "decada": "décadas"}


def enumerar(nombres: list[str]) -> str:
    return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " y " + nombres[-1]


def describir_filtros(a: dict) -> str:
    partes = [f"de {a.get('taxon') or 'Polylepis'}"]
    if a.get("colector"):
        partes.append(f"colectados por {a['colector']}")
    if a.get("region"):
        partes.append(f"en {region_canonica(a['region']) or a['region']}")
    bajo, alto = a.get("altitud_min"), a.get("altitud_max")
    if bajo and alto:
        partes.append(f"entre {bajo:.0f} y {alto:.0f} m")
    elif bajo or alto:
        partes.append(f"sobre {bajo:.0f} m" if bajo else f"bajo {alto:.0f} m")
    desde, hasta = a.get("anio_desde"), a.get("anio_hasta")
    if desde and desde == hasta:
        partes.append(f"en {desde}")
    elif desde or hasta:
        partes.append(" ".join(filter(None, [desde and f"desde {desde}", hasta and f"hasta {hasta}"])))
    if a.get("herbario"):
        partes.append(f"depositados en {a['herbario']}")
    return " ".join(partes)


def redactar_con_plantilla(hechos: list[dict]) -> str:
    """Una frase armada con los hechos de la primera herramienta que trajo datos."""
    h = hechos[0]
    filas, a, nombre = h["filas"], h["argumentos"], h["herramienta"]
    if nombre == "buscar_colectas":
        # "registros" y no "especímenes": una misma colecta puede estar en GBIF y citada en un artículo
        grupo = a.get("agrupar_por") or "especie"
        extremo = {"mayor_altitud": "altitud_maxima", "menor_altitud": "altitud_minima"}.get(a.get("ordenar_por"))
        if extremo and filas:
            return (f"{filas[0][grupo]}, con un registro a {filas[0][extremo]:.0f} m. Le siguen "
                    + enumerar([f"{f[grupo]} ({f[extremo]:.0f} m)" for f in filas[1:5]] or ["ninguna más"]) + ".")
        cuenta = {"mas_especies": ("especies_distintas", "especies distintas"),
                  "mas_departamentos": ("departamentos", "departamentos")}.get(a.get("ordenar_por"))
        if cuenta:
            primero = f"{filas[0][grupo]}".replace("|", ", ")
            return (f"{primero}, con {filas[0][cuenta[0]]} {cuenta[1]}. Le siguen "
                    + enumerar([f"{f[grupo]} ({f[cuenta[0]]})".replace("|", ", ") for f in filas[1:8]] or ["ninguno más"]) + ".")
        if a.get("ordenar_por") == "mas_antigua":
            f = filas[0]
            return f"El registro más antiguo {describir_filtros(a)} es de {f['primera_fecha']}: {f[grupo]}.".replace("|", ", ")
        mostrar = filas if grupo == "decada" else filas[:8]
        lista = enumerar([f"{f[grupo]} ({f['registros']})" for f in mostrar])
        if len(filas) == 1 and grupo == "especie" and filas[0]["altitud_minima"]:
            return (f"Registros {describir_filtros(a)}: {filas[0]['registros']}, entre "
                    f"{filas[0]['altitud_minima']:.0f} y {filas[0]['altitud_maxima']:.0f} m.")
        if len(filas) == 1:
            return f"Registros {describir_filtros(a)}: {lista}."
        total = "25 o más" if len(filas) == 25 else len(filas)
        principales = "Con más registros: " if len(filas) > len(mostrar) else ""
        return f"Hay {total} {PLURAL[grupo]} con registros {describir_filtros(a)}. {principales}{lista}."
    if nombre == "sinonimos":
        return "Nombres antiguos en los especímenes: " + enumerar(
            [f"{f['nombre_registrado']}, hoy {f['nombre_aceptado']} ({f['registros']})" for f in filas]) + "."
    if nombre == "comparar_regiones":
        grupos: dict = {}
        for f in filas:
            grupos.setdefault(f["presencia"], []).append(f["especie"])
        primero = f"solo en {region_canonica(a['region_a']) or a['region_a']}"  # lo que se preguntó va al inicio
        orden = sorted(grupos, key=lambda k: (k != primero, k != "en ambas"))
        return " ".join(f"{k[0].upper()}{k[1:]}: {enumerar(grupos[k])}." for k in orden)
    if nombre == "discrepancias":
        total = sum(f["registros"] for f in filas)
        return (f"Encontré {total} colectas que el artículo y GBIF identifican con especies distintas, aunque coinciden en "
                f"fecha, altitud y colector. El caso más frecuente: {filas[0]['especie_en_articulo']} en el artículo y "
                f"{filas[0]['especie_en_gbif']} en GBIF ({filas[0]['registros']}). Puede ser una "
                "reidentificación o un criterio taxonómico distinto: conviene que un especialista las revise.")
    if nombre == "articulos_sobre":
        total = "al menos 15" if len(filas) == 15 else len(filas)
        return f"Encontré {total} artículos. El que más especies trata es: {filas[0]['articulo']}."
    if nombre == "buscar_en_articulos":
        return "Estos son los pasajes de los artículos más cercanos a tu pregunta."
    return f"La consulta devolvió {len(filas)} filas."
