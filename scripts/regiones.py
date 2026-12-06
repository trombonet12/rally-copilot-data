"""Regiones de España (comunidades autónomas): catálogo, contornos, índice `regiones.json` y matriz del workflow.

Contrato: docs/investigacion/espana.md § «Contrato de regiones v1» del repo de la app. Solo librería estándar.

Catálogo estático `datos/regiones-es.json` (los 17 comunidades + Ceuta y Melilla; lo rellena `scripts/contornos.py` con el
recuadro y el contorno, el resto está escrito a mano):
  {"v": 1, "regiones": [{"id": "es-ib", "nombre": "Illes Balears", "iso": "ES-IB", "osm_rel": 348981,
    "geofabrik": "europe/spain/islas-baleares/islas-baleares-latest.osm.pbf", "provincias": ["07"],
    "latitud": 39.6, "xmx": "6g", "relieve": true, "minimos": {"celdas": 200, "hitos": 20, "fijos": 5},
    "altura": {"dem": [1300, 1600], "vias": [300, 1600], "max_valida": 2500},
    "mdt": {"cobertura": "Elevacion4083_5", "epsg": 4083}   (solo si no es la cobertura por defecto Elevacion25830_5 / 25830)
    "bbox": [oeste, sur, este, norte], "contorno": "<polyline 1e5 simplificado>"}]}
`contorno`: anillos exteriores de la comunidad como polylines de Google con precisión 1e5, separados por `;` (un anillo por
isla o parte; el `;` no es un carácter de polyline). Es solo para saber «¿estoy en esta región?»: huecos ignorados y
simplificado a ~100 m (Douglas-Peucker).

Archivos de una región (`<dato>-<region>.<ext>`, ver DATOS): `mapa` y `vias` obligatorios; el resto, opcionales. Un archivo de
más de 2 GiB se parte en `<nombre>.part1…N` (límite de GitHub: 2 GiB por asset).

`regiones.json` lista TODAS las regiones del catálogo: las que no se han generado en la release llevan `"disponible": false` y
`"archivos": []` (la app las pinta como «Pronto»); las demás, `"disponible": true` (si el campo falta, la app debe asumir true).

Uso:
  python -I scripts/regiones.py matriz --regiones es-ib,es-ct                 # JSON {"include": [...]} (región x componente)
  python -I scripts/regiones.py matriz --tipo relieve-partes --regiones todas # una entrada por parte de relieve de cada región
  python -I scripts/regiones.py matriz --tipo relieve-unir --regiones todas   # una entrada por región con relieve (une sus partes)
  python -I scripts/regiones.py matriz --tipo pbf --regiones todas           # una entrada por región: el PBF se baja UNA vez
  python -I scripts/regiones.py ids --regiones es-ct --siempre es-ib            # es-ib,es-ct (orden del catálogo)
  python -I scripts/regiones.py extractos --regiones todas --siempre es-ib --directorio trabajo/pbf --config e.json [--canarias sin]
                                                                              # config de `osmium extract` (contornos)
  python -I scripts/regiones.py matriz --publicacion --regiones es-ib --previo regiones-previo.json  # nuevas + reutilizadas
  python -I scripts/regiones.py archivos --carpeta salida --region es-ib --salida fragmento-es-ib.json [--partir]
  python -I scripts/regiones.py indice --fragmentos carpeta --salida regiones.json [--base carpeta-con-relays.json]
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys

ESQUEMA = 1
CATALOGO_DEFECTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "datos", "regiones-es.json")
PARTE_BYTES = 2_000_000_000  # < 2 GiB (2 147 483 648): límite de un asset de GitHub
LIMITE_ASSET = 2 * 1024**3
SEPARADOR_ANILLOS = ";"
PRECISION = 1e5
TOLERANCIA_GRADOS = 0.001  # ~100 m
AREA_MIN_GRADOS2 = 0.0003  # ~3,5 km²: islotes menores se descartan del contorno
MINIMOS_DEFECTO = {"celdas": 200, "hitos": 20, "fijos": 5}

# Provincias INE: ISO 3166-2 -> código INE de dos dígitos.
PROVINCIAS_ISO = {
    "ES-VI": "01", "ES-AB": "02", "ES-A": "03", "ES-AL": "04", "ES-AV": "05", "ES-BA": "06", "ES-PM": "07",
    "ES-B": "08", "ES-BU": "09", "ES-CC": "10", "ES-CA": "11", "ES-CS": "12", "ES-CR": "13", "ES-CO": "14",
    "ES-C": "15", "ES-CU": "16", "ES-GI": "17", "ES-GR": "18", "ES-GU": "19", "ES-SS": "20", "ES-H": "21",
    "ES-HU": "22", "ES-J": "23", "ES-LE": "24", "ES-L": "25", "ES-LO": "26", "ES-LU": "27", "ES-M": "28",
    "ES-MA": "29", "ES-MU": "30", "ES-NA": "31", "ES-OR": "32", "ES-O": "33", "ES-P": "34", "ES-GC": "35",
    "ES-PO": "36", "ES-SA": "37", "ES-TF": "38", "ES-S": "39", "ES-SG": "40", "ES-SE": "41", "ES-SO": "42",
    "ES-T": "43", "ES-TE": "44", "ES-TO": "45", "ES-V": "46", "ES-VA": "47", "ES-BI": "48", "ES-ZA": "49",
    "ES-Z": "50", "ES-CE": "51", "ES-ML": "52",
}

# (id del dato, plantilla del nombre, opcional). El nombre de archivo lleva el id de la región: `vias-es-ib.tsv.gz`.
DATOS = [
    ("mapa", "mapa-{r}.pmtiles", False),
    ("vias", "vias-{r}.tsv.gz", False),
    ("valhalla", "valhalla-{r}.tar", True),
    ("busqueda", "busqueda-{r}.sqlite", True),
    ("vias-notas", "vias-notas-{r}.tsv.gz", True),
    ("pk", "pk-{r}.tsv", True),
    ("rejilla", "rejilla-{r}.tsv.gz", True),
    ("cinemometros", "cinemometros-{r}.tsv", True),
    ("relieve", "relieve-{r}.pmtiles", True),
    ("curvas", "curvas-{r}.pmtiles", True),
]
PLANTILLAS = {d: pl for d, pl, _ in DATOS}
# Se publican con la región pero no van en `archivos` (no los lee la app; la siguiente release los hereda).
AUXILIARES = ["rejilla-estado-{r}.json"]
# Archivos del pack base nacional `es-base` (id, nombre, opcional): el mapa a poco zoom de toda España y las teselas de
# Valhalla de la red principal (job `base`, solo si se pide) y `relays.json`, que se copia de datos/relays.json al publicar.
BASE = [("mapa", "mapa-es-base.pmtiles", True), ("valhalla", "valhalla-es-base.tar", True), ("relays", "relays.json", True)]
BASE_GENERADOS = ("mapa-es-base.pmtiles", "valhalla-es-base.tar")
ID_REGION = re.compile(r"^es-[a-z]{2}$")


# --- Polylines y contornos ------------------------------------------------------------------------------------------


def codificar_polyline(puntos, precision: float = PRECISION) -> str:
    """Polyline de Google; `puntos` = [(lat, lon)] en grados."""
    sb = []
    plat = plon = 0
    for lat, lon in puntos:
        ilat, ilon = round(lat * precision), round(lon * precision)
        for delta in (ilat - plat, ilon - plon):
            v = ~(delta << 1) if delta < 0 else delta << 1
            while v >= 0x20:
                sb.append(chr(((v & 0x1F) | 0x20) + 63))
                v >>= 5
            sb.append(chr(v + 63))
        plat, plon = ilat, ilon
    return "".join(sb)


def decodificar_polyline(texto: str, precision: float = PRECISION):
    pts = []
    i = lat = lon = 0
    while i < len(texto):
        valores = []
        for _ in range(2):
            resultado = desplazamiento = 0
            while True:
                v = ord(texto[i]) - 63
                i += 1
                resultado |= (v & 0x1F) << desplazamiento
                desplazamiento += 5
                if not v & 0x20:
                    break
            valores.append(~(resultado >> 1) if resultado & 1 else resultado >> 1)
        lat += valores[0]
        lon += valores[1]
        pts.append((lat / precision, lon / precision))
    return pts


def simplificar(pts, tolerancia: float = TOLERANCIA_GRADOS):
    """Douglas-Peucker (iterativo) sobre [(lat, lon)] en grados (plano); conserva los extremos."""
    n = len(pts)
    if n <= 2:
        return list(pts)
    keep = [False] * n
    keep[0] = keep[-1] = True
    pila = [(0, n - 1)]
    while pila:
        i, j = pila.pop()
        (ay, ax), (by, bx) = pts[i], pts[j]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        mejor, k = -1.0, -1
        for m in range(i + 1, j):
            py, px = pts[m]
            if l2 == 0:
                d = math.hypot(px - ax, py - ay)
            else:
                t = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
                d = math.hypot(px - (ax + dx * t), py - (ay + dy * t))
            if d > mejor:
                mejor, k = d, m
        if mejor > tolerancia:
            keep[k] = True
            pila.append((i, k))
            pila.append((k, j))
    return [p for p, mantener in zip(pts, keep) if mantener]


def area_anillo(pts) -> float:
    """Área (grados², con signo) de un anillo [(lat, lon)] por la fórmula del cordón."""
    s = 0.0
    for (y1, x1), (y2, x2) in zip(pts, pts[1:] + pts[:1]):
        s += x1 * y2 - x2 * y1
    return s / 2


def anillos_exteriores(geom: dict) -> list[list[tuple[float, float]]]:
    """Anillos exteriores de un GeoJSON Polygon/MultiPolygon como [(lat, lon)] sin repetir el primer punto al final."""
    if geom["type"] == "Polygon":
        poligonos = [geom["coordinates"]]
    elif geom["type"] == "MultiPolygon":
        poligonos = geom["coordinates"]
    else:
        raise ValueError(f"geometría no soportada: {geom['type']}")
    res = []
    for poligono in poligonos:
        anillo = [(lat, lon) for lon, lat in poligono[0]]
        if len(anillo) > 1 and anillo[0] == anillo[-1]:
            anillo.pop()
        res.append(anillo)
    return res


def contorno_de_geojson(geom: dict, tolerancia: float = TOLERANCIA_GRADOS, area_min: float = AREA_MIN_GRADOS2):
    """(bbox [oeste, sur, este, norte], contorno) de un GeoJSON: anillos simplificados, los mayores primero."""
    anillos = []
    for a in anillos_exteriores(geom):
        if abs(area_anillo(a)) < area_min or len(a) < 3:
            continue
        s = simplificar(a + [a[0]], tolerancia)[:-1]
        if len(s) >= 3:
            anillos.append((abs(area_anillo(a)), s))
    if not anillos:
        raise ValueError("contorno vacío")
    anillos.sort(key=lambda t: -t[0])
    lats = [p[0] for _, a in anillos for p in a]
    lons = [p[1] for _, a in anillos for p in a]
    bbox = [round(min(lons), 5), round(min(lats), 5), round(max(lons), 5), round(max(lats), 5)]
    contorno = SEPARADOR_ANILLOS.join(codificar_polyline(a) for _, a in anillos)
    return bbox, contorno


def anillos_de_contorno(contorno: str) -> list[list[tuple[float, float]]]:
    return [decodificar_polyline(t) for t in contorno.split(SEPARADOR_ANILLOS) if t]


class Anillo:
    """Anillo cerrado [(lat, lon)] con las aristas indexadas por bandas de latitud (punto en polígono rápido)."""

    def __init__(self, puntos):
        self.puntos = puntos
        self.min_lat = min(p[0] for p in puntos)
        self.max_lat = max(p[0] for p in puntos)
        self.min_lon = min(p[1] for p in puntos)
        self.max_lon = max(p[1] for p in puntos)
        n = len(puntos)
        self.n_bandas = max(1, min(256, n // 8))
        self.alto = (self.max_lat - self.min_lat) or 1e-12
        self.bandas: list[list] = [[] for _ in range(self.n_bandas)]
        for i in range(n):
            y1, x1 = puntos[i]
            y2, x2 = puntos[(i + 1) % n]
            if y1 == y2:
                continue
            b0, b1 = sorted((self._banda(y1), self._banda(y2)))
            for b in range(b0, b1 + 1):
                self.bandas[b].append((y1, x1, y2, x2))

    def _banda(self, lat: float) -> int:
        return min(self.n_bandas - 1, max(0, int((lat - self.min_lat) / self.alto * self.n_bandas)))

    def contiene(self, lat: float, lon: float) -> bool:
        if not (self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon):
            return False
        dentro = False
        for y1, x1, y2, x2 in self.bandas[self._banda(lat)]:
            if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                dentro = not dentro
        return dentro


class Poligono:
    """Varias partes (anillo exterior + huecos): isla por isla, o un municipio con enclaves."""

    def __init__(self, partes: list[tuple[list, list[list]]]):
        self.partes = [(Anillo(ext), [Anillo(h) for h in huecos if len(h) >= 3]) for ext, huecos in partes if len(ext) >= 3]

    def contiene(self, lat: float, lon: float) -> bool:
        return any(e.contiene(lat, lon) and not any(h.contiene(lat, lon) for h in hs) for e, hs in self.partes)


def _dist_borde_m(lat: float, lon: float, anillo) -> float:
    ky = math.radians(1.0) * 6371000.0
    kx = ky * math.cos(math.radians(lat))
    px, py = lon * kx, lat * ky
    mejor = float("inf")
    n = len(anillo)
    for i in range(n):
        ay, ax = anillo[i]
        by, bx = anillo[(i + 1) % n]
        ax, ay, bx, by = ax * kx, ay * ky, bx * kx, by * ky
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 == 0 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        mejor = min(mejor, math.hypot(px - (ax + dx * t), py - (ay + dy * t)))
    return mejor


def contiene(region: dict, lat: float, lon: float, margen_m: float = 0.0) -> bool:
    """¿Está el punto dentro del contorno de la región (o a ≤ `margen_m` de su borde)?"""
    anillos = region.get("_anillos")
    if anillos is None:
        crudos = anillos_de_contorno(region["contorno"])
        anillos = region["_anillos"] = [Anillo(a) for a in crudos]
    oeste, sur, este, norte = region["bbox"]
    m_lat = margen_m / 111_000.0
    m_lon = margen_m / (111_000.0 * max(0.2, math.cos(math.radians(lat))))
    if not (sur - m_lat <= lat <= norte + m_lat and oeste - m_lon <= lon <= este + m_lon):
        return False
    if any(a.contiene(lat, lon) for a in anillos):
        return True
    return margen_m > 0 and any(_dist_borde_m(lat, lon, a.puntos) <= margen_m for a in anillos)


# --- Catálogo -------------------------------------------------------------------------------------------------------


def cargar_catalogo(ruta: str = CATALOGO_DEFECTO) -> dict:
    with open(ruta, encoding="utf-8") as f:
        cat = json.load(f)
    if cat.get("v") != 1 or not isinstance(cat.get("regiones"), list):
        raise ValueError(f"catálogo de regiones no válido: {ruta}")
    ids = [r["id"] for r in cat["regiones"]]
    if len(ids) != len(set(ids)) or not all(ID_REGION.match(i) for i in ids):
        raise ValueError("ids de región repetidos o con formato incorrecto (es-xx)")
    for r in cat["regiones"]:
        for p in r.get("provincias", []):
            if p not in PROVINCIAS_ISO.values():
                raise ValueError(f"{r['id']}: provincia INE desconocida {p}")
    return cat


def region_de(cat: dict, id_: str) -> dict:
    for r in cat["regiones"]:
        if r["id"] == id_:
            return r
    raise KeyError(f"región desconocida: {id_}")


def minimos_de(region: dict) -> dict:
    return {**MINIMOS_DEFECTO, **region.get("minimos", {})}


def seleccionar(cat: dict, texto: str | None) -> list[dict]:
    """«es-ib,es-ct» -> esas regiones; «todas» -> las 19; vacío o «ninguna» -> ninguna. Mantiene el orden del catálogo."""
    texto = (texto or "").strip().lower()
    if texto in ("", "ninguna", "ninguno", "-"):
        return []
    if texto == "todas":
        return list(cat["regiones"])
    pedidas = [t.strip() for t in re.split(r"[,\s]+", texto) if t.strip()]
    for t in pedidas:
        region_de(cat, t)  # KeyError si no existe
    return [r for r in cat["regiones"] if r["id"] in pedidas]


COMPONENTES = ("mapa", "valhalla", "datos")  # cada uno es un job de la matriz `region` (límite de 6 h por job)


def _peso(r: dict) -> float:
    """Superficie aproximada del recuadro (grados² corregidos por la latitud): las regiones grandes van primero en la matriz."""
    oeste, sur, este, norte = r["bbox"]
    return (este - oeste) * (norte - sur) * math.cos(math.radians((sur + norte) / 2))


def _con_relieve(r: dict) -> bool:
    """¿Genera relieve? Solo con rango de altura verificado (`altura`) y sin `"relieve": false`."""
    return bool(r.get("relieve", True)) and r.get("altura") is not None


def _datos_mdt(r: dict) -> dict:
    altura = r["altura"]  # rango de sanidad del DEM y de las vías (VERIFICAR por región antes de activar el relieve)
    return {
        "id": r["id"],
        "geofabrik": "",  # se rellena por quien llama (depende de url_base)
        "bbox": ",".join(f"{v:g}" for v in r["bbox"]),
        "dem_esperada": f"{altura['dem'][0]},{altura['dem'][1]}",
        "vias_min": altura["vias"][0],
        "vias_max": altura["vias"][1],
        "altura_max_valida": altura["max_valida"],
        # MDT05 del IGN: la península y Baleares van en UTM 30 (ETRS89); Canarias, en REGCAN95 / UTM 28 (EPSG:4083)
        "wcs_cobertura": r.get("mdt", {}).get("cobertura", "Elevacion25830_5"),
        "epsg_mdt": str(r.get("mdt", {}).get("epsg", 25830)),
    }


def matriz(regiones: list[dict], url_base: str = "https://download.geofabrik.de/") -> dict:
    """Matriz del workflow: una entrada por región y componente (mapa, valhalla, datos).

    Los componentes van en jobs distintos para que el más lento de una región grande no pase de 6 h ni de la RAM y
    el disco del runner. El relieve va aparte (`matriz_relieve`, `matriz_relieve_unir`): por partes de trozos.
    Las regiones grandes van primero (GitHub lanza las entradas en orden y así el último job no es el más largo)."""
    include = []
    for r in sorted(regiones, key=lambda r: -_peso(r)):
        for componente in COMPONENTES:
            include.append({
                "id": r["id"],
                "componente": componente,
                "geofabrik": url_base + r["geofabrik"],
                "xmx": r.get("xmx", "6g"),
                "bbox": ",".join(f"{v:g}" for v in r["bbox"]),
            })
    return {"include": include}


def trozos_por_region(regiones: list[dict]) -> dict[str, int]:
    """Nº de trozos de relieve (z9 que cortan el contorno) de cada región con relieve."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `python -I` no añade la carpeta del script
    import relieve_plan

    return {r["id"]: len(relieve_plan.trozos_de_region(r)) for r in regiones if _con_relieve(r)}


def matriz_relieve(regiones: list[dict], url_base: str = "https://download.geofabrik.de/",
                   trozos: dict[str, int] | None = None) -> dict:
    """Partes de relieve: una entrada por parte (`parte` de `partes`, como mucho TROZOS_POR_PARTE trozos cada una) y región.

    Cada parte es un job (MDT05 por WCS de sus trozos, teselas, curvas y perfil de altura parcial); `matriz_relieve_unir` las une."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relieve_plan

    n_trozos = trozos if trozos is not None else trozos_por_region(regiones)
    include = []
    for r in sorted((r for r in regiones if _con_relieve(r)), key=lambda r: -n_trozos[r["id"]]):
        partes = relieve_plan.numero_de_partes(n_trozos[r["id"]])
        for parte in range(1, partes + 1):
            include.append({**_datos_mdt(r), "geofabrik": url_base + r["geofabrik"], "parte": parte, "partes": partes})
    return {"include": include}


def matriz_relieve_unir(regiones: list[dict], url_base: str = "https://download.geofabrik.de/",
                        trozos: dict[str, int] | None = None) -> dict:
    """Una entrada por región con relieve: el job que une sus partes (relieve, curvas y `vias-notas`)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import relieve_plan

    n_trozos = trozos if trozos is not None else trozos_por_region(regiones)
    include = []
    for r in sorted((r for r in regiones if _con_relieve(r)), key=lambda r: -n_trozos[r["id"]]):
        include.append({**_datos_mdt(r), "geofabrik": url_base + r["geofabrik"],
                        "partes": relieve_plan.numero_de_partes(n_trozos[r["id"]])})
    return {"include": include}


def matriz_publicacion(cat: dict, construidas: list[dict], previo: dict | None) -> dict:
    """Regiones que hay que subir a la release: las construidas (`nuevo`) y las que solo estaban en el índice de la
    release anterior (`reutilizar`: se copian tal cual, verificando su sha256). Orden del catálogo. Una región que el
    índice previo marcaba `"disponible": false` no tiene archivos que reutilizar."""
    nuevas = {r["id"] for r in construidas}
    antes = {r["id"] for r in (previo or {}).get("regiones", []) if r.get("disponible", True)}
    conocidas = {r["id"] for r in cat["regiones"]}
    include = []
    for r in cat["regiones"]:
        if r["id"] in nuevas:
            include.append({"id": r["id"], "modo": "nuevo"})
        elif r["id"] in antes and r["id"] in conocidas:
            include.append({"id": r["id"], "modo": "reutilizar"})
    return {"include": include}


# --- Archivos, partes y sha256 -------------------------------------------------------------------------------------


def sha256_de(rutas: list[str]) -> str:
    """SHA-256 de uno o varios archivos concatenados (las partes en orden)."""
    h = hashlib.sha256()
    for ruta in rutas:
        with open(ruta, "rb") as f:
            for bloque in iter(lambda: f.read(1 << 20), b""):
                h.update(bloque)
    return h.hexdigest()


def partir(ruta: str, parte_bytes: int = PARTE_BYTES) -> list[str]:
    """Parte `ruta` en `ruta.part1…N` de ≤ parte_bytes y borra el original. Devuelve las rutas de las partes."""
    partes = []
    with open(ruta, "rb") as f:
        n = 0
        while True:
            bloque_restante = parte_bytes
            n += 1
            destino = f"{ruta}.part{n}"
            escrito = 0
            with open(destino, "wb") as out:
                while bloque_restante > 0:
                    trozo = f.read(min(1 << 20, bloque_restante))
                    if not trozo:
                        break
                    out.write(trozo)
                    bloque_restante -= len(trozo)
                    escrito += len(trozo)
            if escrito == 0:
                os.remove(destino)
                break
            partes.append(destino)
            if escrito < parte_bytes:
                break
    os.remove(ruta)
    return partes


def _partes_existentes(carpeta: str, nombre: str) -> list[str]:
    encontradas = []
    for archivo in os.listdir(carpeta):
        m = re.fullmatch(re.escape(nombre) + r"\.part(\d+)", archivo)
        if m:
            encontradas.append((int(m.group(1)), archivo))
    encontradas.sort()
    if [n for n, _ in encontradas] != list(range(1, len(encontradas) + 1)):
        raise ValueError(f"{nombre}: partes incompletas {[a for _, a in encontradas]}")
    return [a for _, a in encontradas]


def archivos_de_region(carpeta: str, id_region: str, partir_si_hace_falta: bool = False,
                       parte_bytes: int = PARTE_BYTES) -> list[dict]:
    """`archivos` de la región según lo que haya en `carpeta`. Falta un obligatorio -> FileNotFoundError."""
    res = []
    for id_dato, plantilla, opcional in DATOS:
        nombre = plantilla.format(r=id_region)
        ruta = os.path.join(carpeta, nombre)
        if os.path.isfile(ruta) and partir_si_hace_falta and os.path.getsize(ruta) >= LIMITE_ASSET:
            partir(ruta, parte_bytes)
        if os.path.isfile(ruta):
            if os.path.getsize(ruta) >= LIMITE_ASSET:
                raise ValueError(f"{nombre} supera 2 GiB: usa --partir")
            res.append({"id": id_dato, "nombre": nombre, "bytes": os.path.getsize(ruta),
                        "sha256": sha256_de([ruta]), "opcional": opcional})
            continue
        partes = _partes_existentes(carpeta, nombre)
        if partes:
            rutas = [os.path.join(carpeta, p) for p in partes]
            res.append({"id": id_dato, "nombre": nombre, "bytes": sum(os.path.getsize(r) for r in rutas),
                        "sha256": sha256_de(rutas), "opcional": opcional,
                        "partes": [{"nombre": p, "bytes": os.path.getsize(r), "sha256": sha256_de([r])}
                                   for p, r in zip(partes, rutas)]})
        elif not opcional:
            raise FileNotFoundError(f"falta {nombre} (obligatorio)")
    return res


def archivos_base(carpeta: str) -> list[dict]:
    """`base.archivos` según lo que haya en `carpeta` (hoy solo `relays.json`; opcional y ausente = se omite)."""
    res = []
    for id_dato, nombre, opcional in BASE:
        ruta = os.path.join(carpeta, nombre)
        if os.path.isfile(ruta):
            res.append({"id": id_dato, "nombre": nombre, "bytes": os.path.getsize(ruta),
                        "sha256": sha256_de([ruta]), "opcional": opcional})
        elif not opcional:
            raise FileNotFoundError(f"falta {nombre} (obligatorio)")
    return res


def verificar_base(carpeta: str, previo: dict) -> list[str]:
    """Errores si algún archivo generado del pack base de `carpeta` (copiado de la release anterior) no coincide con el
    sha256 que declara `base.archivos` del regiones.json previo, o si el previo declara alguno que falta."""
    antes = {a["nombre"]: a for a in previo.get("base", {}).get("archivos", [])}
    errores = []
    for nombre in BASE_GENERADOS:
        ruta = os.path.join(carpeta, nombre)
        if nombre in antes and not os.path.isfile(ruta):
            errores.append(f"{nombre}: falta (estaba en el índice previo)")
        elif os.path.isfile(ruta) and (nombre not in antes or sha256_de([ruta]) != antes[nombre]["sha256"]
                                       or os.path.getsize(ruta) != antes[nombre]["bytes"]):
            errores.append(f"{nombre}: no coincide con el índice previo")
    return errores


def validar_relays(contenido: dict) -> list[str]:
    """Formato de relays.json: {"v": 1, "relays": ["wss://...", ...]} sin repetidos."""
    errores = []
    if contenido.get("v") != 1:
        errores.append("v distinto de 1")
    relays = contenido.get("relays")
    if not isinstance(relays, list) or not relays:
        return errores + ["relays vacío o no es una lista"]
    for r in relays:
        if not isinstance(r, str) or not re.fullmatch(r"wss://[A-Za-z0-9.-]+(:\d+)?(/\S*)?", r):
            errores.append(f"relay no válido: {r!r}")
    if len(set(relays)) != len(relays):
        errores.append("relays repetidos")
    return errores


def comparar_con_previo(archivos: list[dict], previo: dict, id_region: str) -> list[str]:
    """Errores si un archivo reutilizado no coincide con el sha256 declarado en el regiones.json previo."""
    entrada = next((r for r in previo.get("regiones", []) if r["id"] == id_region), None)
    if entrada is None:
        return [f"{id_region} no está en el índice previo"]
    antes = {a["nombre"]: a for a in entrada["archivos"]}
    errores = []
    for a in archivos:
        p = antes.get(a["nombre"])
        if p is None or p["sha256"] != a["sha256"] or p["bytes"] != a["bytes"]:
            errores.append(f"{a['nombre']}: no coincide con el índice previo")
    for nombre in antes:
        if nombre not in {a["nombre"] for a in archivos}:
            errores.append(f"{nombre}: falta (estaba en el índice previo)")
    return errores


def construir_indice(cat: dict, archivos_por_region: dict[str, list[dict]], base: list[dict] | None = None) -> dict:
    """regiones.json: TODAS las regiones del catálogo, en su orden. Las que no tienen archivos en esta release llevan
    `"disponible": false` y `"archivos": []` (la app las muestra como «Pronto»)."""
    regiones = []
    for r in cat["regiones"]:
        archivos = archivos_por_region.get(r["id"])
        regiones.append({"id": r["id"], "nombre": r["nombre"], "bbox": r["bbox"], "contorno": r["contorno"],
                         "disponible": archivos is not None, "archivos": archivos if archivos is not None else []})
    return {"v": ESQUEMA, "base": {"archivos": list(base or [])}, "regiones": regiones}


def validar_indice(indice: dict) -> list[str]:
    errores = []
    if indice.get("v") != ESQUEMA:
        errores.append("v distinto de 1")
    for a in indice.get("base", {}).get("archivos", []):
        if a["nombre"] not in {n for _, n, _ in BASE} or not re.fullmatch(r"[0-9a-f]{64}", a["sha256"]) or a["bytes"] <= 0:
            errores.append(f"base: {a['nombre']} no válido")
    vistos = set()
    for r in indice.get("regiones", []):
        if r["id"] in vistos:
            errores.append(f"región repetida {r['id']}")
        vistos.add(r["id"])
        if not ID_REGION.match(r["id"]) or len(r.get("bbox", [])) != 4 or not r.get("contorno"):
            errores.append(f"{r['id']}: id, bbox o contorno no válidos")
        ids = [a["id"] for a in r["archivos"]]
        if len(ids) != len(set(ids)):
            errores.append(f"{r['id']}: ids de archivo repetidos")
        if not isinstance(r.get("disponible", True), bool):
            errores.append(f"{r['id']}: disponible no es booleano")
        if not r.get("disponible", True):
            if r["archivos"]:
                errores.append(f"{r['id']}: no disponible pero con archivos")
            continue
        if not {"mapa", "vias"} <= set(ids):
            errores.append(f"{r['id']}: faltan mapa o vias")
        for a in r["archivos"]:
            if not re.fullmatch(r"[0-9a-f]{64}", a["sha256"]) or a["bytes"] <= 0:
                errores.append(f"{a['nombre']}: sha256 o bytes no válidos")
            if a["nombre"] != PLANTILLAS.get(a["id"], "").format(r=r["id"]):
                errores.append(f"{a['nombre']}: el nombre no es `<dato>-{r['id']}.<ext>` de {a['id']}")
            for parte in a.get("partes", []):
                if parte["bytes"] >= LIMITE_ASSET or not re.fullmatch(r"[0-9a-f]{64}", parte["sha256"]):
                    errores.append(f"{parte['nombre']}: parte no válida")
            if a["bytes"] >= LIMITE_ASSET and not a.get("partes"):
                errores.append(f"{a['nombre']}: supera 2 GiB sin partes")
    return errores


# --- CLI ------------------------------------------------------------------------------------------------------------


def _escribir_json(destino: str, contenido: dict) -> None:
    with open(destino, "w", encoding="utf-8", newline="\n") as f:
        json.dump(contenido, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def matriz_pbf(regiones: list[dict], url_base: str = "https://download.geofabrik.de/") -> dict:
    """Una entrada por región: el job `pbf` baja su PBF de Geofabrik UNA sola vez y lo comparte como artefacto con los
    jobs de mapa, valhalla, datos y relieve (antes cada uno lo bajaba por su cuenta y Geofabrik cortaba las conexiones)."""
    return {"include": [{"id": r["id"], "geofabrik": url_base + r["geofabrik"]}
                        for r in sorted(regiones, key=lambda r: -_peso(r))]}


def ids_con(cat: dict, texto: str | None, siempre: list[str] | None = None) -> list[str]:
    """Ids de las regiones elegidas más `siempre` (p. ej. es-ib: el job de Mallorca recorta su PBF del de Baleares), en el
    orden del catálogo y sin repetir."""
    elegidas = {r["id"] for r in seleccionar(cat, texto)}
    elegidas.update(region_de(cat, i)["id"] for i in (siempre or []))
    return [r["id"] for r in cat["regiones"] if r["id"] in elegidas]


def poligonos_de_contorno(region: dict) -> list:
    """Contorno de la región como `multipolygon` de osmium/GeoJSON: [polígono][anillo][[lon, lat]], anillos cerrados.
    Cada anillo del catálogo es el exterior de una isla o parte (los huecos se ignoran)."""
    poligonos = []
    for anillo in anillos_de_contorno(region.get("contorno", "")):
        pts = [[lon, lat] for lat, lon in anillo]
        if len(pts) < 3:
            continue
        if pts[0] != pts[-1]:
            pts.append(list(pts[0]))
        poligonos.append([pts])
    if not poligonos:
        raise ValueError(f"{region['id']}: sin contorno para recortar")
    return poligonos


def config_extractos(cat: dict, ids: list[str], directorio: str) -> dict:
    """Configuración de `osmium extract --config`: un archivo `<id>/region.osm.pbf` por región, recortado con su contorno.
    Un solo `osmium extract` lee spain-latest una vez y escribe todas las regiones a la vez."""
    return {
        "directory": directorio,
        "extracts": [
            {"output": f"{i}/region.osm.pbf", "output_format": "pbf", "description": region_de(cat, i)["nombre"],
             "multipolygon": poligonos_de_contorno(region_de(cat, i))}
            for i in ids
        ],
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="orden", required=True)
    m = sub.add_parser("matriz", help="JSON de la matriz del workflow")
    m.add_argument("--catalogo", default=CATALOGO_DEFECTO)
    m.add_argument("--regiones", default="", help="ids separados por coma, «todas» o vacío")
    m.add_argument("--tipo", choices=("generacion", "relieve-partes", "relieve-unir", "pbf"), default="generacion",
                   help="generacion (mapa, valhalla, datos), relieve-partes (una entrada por parte de trozos) o relieve-unir")
    m.add_argument("--publicacion", action="store_true",
                   help="en vez de la matriz de generación, la de publicación (nuevas + reutilizadas de --previo)")
    m.add_argument("--previo", help="regiones.json de la release anterior (solo con --publicacion)")
    d = sub.add_parser("ids", help="ids de las regiones elegidas (+ --siempre), separados por coma")
    d.add_argument("--catalogo", default=CATALOGO_DEFECTO)
    d.add_argument("--regiones", default="")
    d.add_argument("--siempre", default="", help="ids que se añaden siempre (es-ib para Mallorca)")
    e = sub.add_parser("extractos", help="config de `osmium extract` con el contorno de cada región (y sus carpetas de salida)")
    e.add_argument("--catalogo", default=CATALOGO_DEFECTO)
    e.add_argument("--regiones", default="")
    e.add_argument("--siempre", default="")
    e.add_argument("--canarias", choices=("con", "sin"), default="con",
                   help="«sin»: es-cn no va en el recorte (Canarias no está en el spain-latest de Geofabrik; se baja aparte)")
    e.add_argument("--directorio", required=True, help="carpeta de salida: <directorio>/<id>/region.osm.pbf")
    e.add_argument("--config", required=True, help="dónde escribir el JSON de configuración")
    a = sub.add_parser("archivos", help="fragmento JSON con los archivos de una región (bytes, sha256, partes)")
    a.add_argument("--carpeta", required=True)
    a.add_argument("--region", required=True)
    a.add_argument("--salida", required=True)
    a.add_argument("--partir", action="store_true", help="parte los archivos de ≥ 2 GiB")
    a.add_argument("--previo", help="regiones.json previo: los archivos deben coincidir (región reutilizada)")
    i = sub.add_parser("indice", help="regiones.json a partir de los fragmentos")
    i.add_argument("--catalogo", default=CATALOGO_DEFECTO)
    i.add_argument("--fragmentos", required=True)
    i.add_argument("--salida", required=True)
    i.add_argument("--base", help="carpeta con los archivos del pack base (relays.json)")
    b = sub.add_parser("verificar-base", help="comprueba el pack base copiado de la release anterior contra su regiones.json")
    b.add_argument("--carpeta", required=True)
    b.add_argument("--previo", required=True)
    c = sub.add_parser("catalogo", help="comprueba el catálogo y lo resume")
    c.add_argument("--catalogo", default=CATALOGO_DEFECTO)
    args = p.parse_args()

    if args.orden == "matriz":
        cat = cargar_catalogo(args.catalogo)
        elegidas = seleccionar(cat, args.regiones)
        if args.publicacion:
            previo = None
            if args.previo and os.path.isfile(args.previo):
                with open(args.previo, encoding="utf-8") as f:
                    previo = json.load(f)
            salida = matriz_publicacion(cat, elegidas, previo)
        elif args.tipo == "relieve-partes":
            salida = matriz_relieve(elegidas)
        elif args.tipo == "relieve-unir":
            salida = matriz_relieve_unir(elegidas)
        elif args.tipo == "pbf":
            salida = matriz_pbf(elegidas)
        else:
            salida = matriz(elegidas)
        print(json.dumps(salida, separators=(",", ":")))
        return 0
    if args.orden in ("ids", "extractos"):
        cat = cargar_catalogo(args.catalogo)
        siempre = [t for t in re.split(r"[,\s]+", args.siempre) if t]
        ids = ids_con(cat, args.regiones, siempre)
        if args.orden == "ids":
            print(",".join(ids))
            return 0
        if args.canarias == "sin":
            ids = [i for i in ids if i != "es-cn"]
        config = config_extractos(cat, ids, args.directorio)
        for i in ids:
            os.makedirs(os.path.join(args.directorio, i), exist_ok=True)
        _escribir_json(args.config, config)
        print(f"{len(ids)} extractos: {','.join(ids)}")
        return 0
    if args.orden == "archivos":
        archivos = archivos_de_region(args.carpeta, args.region, args.partir)
        if args.previo:
            with open(args.previo, encoding="utf-8") as f:
                errores = comparar_con_previo(archivos, json.load(f), args.region)
            if errores:
                for e in errores:
                    print(f"::error::{e}", file=sys.stderr)
                return 1
        _escribir_json(args.salida, {"region": args.region, "archivos": archivos})
        for x in archivos:
            print(f"{x['nombre']}: {x['bytes']} bytes · {x['sha256'][:12]}" + (f" · {len(x['partes'])} partes" if "partes" in x else ""))
        return 0
    if args.orden == "indice":
        cat = cargar_catalogo(args.catalogo)
        por_region = {}
        for nombre in sorted(os.listdir(args.fragmentos)):
            if re.fullmatch(r"fragmento-es-[a-z]{2}\.json", nombre):
                with open(os.path.join(args.fragmentos, nombre), encoding="utf-8") as f:
                    frag = json.load(f)
                por_region[frag["region"]] = frag["archivos"]
        indice = construir_indice(cat, por_region, archivos_base(args.base) if args.base else None)
        errores = validar_indice(indice)
        if errores:
            for e in errores[:10]:
                print(f"::error::regiones.json: {e}", file=sys.stderr)
            return 1
        _escribir_json(args.salida, indice)
        print(f"regiones.json: {len(indice['regiones'])} regiones, {os.path.getsize(args.salida)} bytes")
        return 0
    if args.orden == "verificar-base":
        with open(args.previo, encoding="utf-8") as f:
            errores = verificar_base(args.carpeta, json.load(f))
        for e in errores:
            print(f"::error::{e}", file=sys.stderr)
        return 1 if errores else 0
    cat = cargar_catalogo(args.catalogo)
    for r in cat["regiones"]:
        print(f"{r['id']}: {r['nombre']} · provincias {','.join(r.get('provincias', []))} · "
              f"contorno {len(r.get('contorno', ''))} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
