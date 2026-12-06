"""Plan de trozos para generar el relieve de regiones grandes sin un DEM único en disco (lo usa `relieve.sh`, modo `parte`).

`relieve.sh` (modo completo, el de Mallorca) junta todo el MDT05 de la región en un solo GeoTIFF de z13 (EPSG:3857, float32): con
Mallorca son ~150 Mpx, pero con Andalucía serían ~3 Gpx (decenas de GB de trabajo en un runner de 14 GB). La alternativa es
procesar por **trozos**: cada trozo es una tesela de z9 (`ZOOM_TROZO`, unos 78 km de lado en el ecuador) con su DEM de z13 de
8192 x 8192 px (256 MB en float32), de modo que cada trozo contiene enteras las teselas de z9 a z13 que le cuelgan y se puede
generar, empaquetar y borrar uno a uno.

Plan por trozo (lo ejecuta `relieve.sh`, modos `parte` y `unir`; aquí solo está la parte que se puede probar sin GDAL):
  1. WCS: bloques de 20 km del cuadro WGS84 del trozo (+ margen de 1 px para el remuestreo) -> VRT del trozo.
  2. Warp a EPSG:3857 alineado con la rejilla de z13 del trozo (outputBounds = `bounds`), saneado igual que ahora.
  3. Teselas Terrarium de z9 a z13 del trozo (`teselas`), añadidas al MBTiles de relieve de la parte (INSERT incremental).
  4. Curvas de nivel del DEM del trozo (`gdal_contour -i 10`) -> tippecanoe -> MBTiles del trozo; al final de la parte, tile-join.
  5. Perfil de altura de las vías que pasan por el trozo (muestras dentro del núcleo del trozo) desde el VRT de 5 m.
  6. Se borran el DEM y los bloques del trozo.
  7. Al unir todas las partes: z7 y z8 se construyen desde las alturas de z9 guardadas (se promedia 2 x 2 en coma flotante; nunca
     se promedian los bytes RGB de un Terrarium ya codificado).
Los trozos de una región son solo los que cortan su contorno (el mar abierto y los vecinos que no la tocan se saltan).

Reparto en partes: los trozos de una región se reparten en partes de como mucho TROZOS_POR_PARTE (contiguas, de tamaño parecido).
Cada parte es un job de GitHub Actions (≈ 8 min por trozo; el límite es 6 h por job) y un job final las une.

Uso:
  python -I scripts/relieve_plan.py --bbox=oeste,sur,este,norte [--zoom 9]       -> JSON con el número de trozos y su lista.
  python -I scripts/relieve_plan.py --region es-an [--resumen]                   -> JSON con trozos, partes y trozos por parte.
  python -I scripts/relieve_plan.py --region es-an --parte 2 --de 5 --tsv        -> una línea por trozo de esa parte (para relieve.sh):
      tx ty minx miny maxx maxy oeste_wcs sur_wcs este_wcs norte_wcs oeste sur este norte
  (bounds en EPSG:3857; el recuadro WCS lleva 1 px de margen; los cuatro últimos son el núcleo exacto del trozo en WGS84.)
Solo librería estándar.
"""

import argparse
import json
import math
import os
import sys

ORIGEN = 20037508.342789244  # pi * 6378137
TAM = 512  # px de una tesela de relieve
ZOOM_TROZO = 9
ZOOM_DEM = 13  # zmax del relieve
ZOOM_MIN = 7  # zmin del relieve (z7 y z8 salen de las de z9)
TROZOS_POR_PARTE = 10  # ≈ 80 min de job por parte (WCS ≈ 4 min + warp, teselas, curvas y perfil ≈ 4 min por trozo)
MARGEN_CONTORNO = 0.002  # grados (~200 m): el contorno está simplificado a ~100 m


def lado(z: int) -> float:
    """Lado en metros de una tesela de zoom z (EPSG:3857)."""
    return 2 * ORIGEN / (1 << z)


def merc(lon: float, lat: float) -> tuple[float, float]:
    x = lon * ORIGEN / 180.0
    y = math.log(math.tan((90.0 + lat) * math.pi / 360.0)) * ORIGEN / math.pi
    return x, y


def desmerc(x: float, y: float) -> tuple[float, float]:
    lon = x * 180.0 / ORIGEN
    lat = math.degrees(2 * math.atan(math.exp(y / ORIGEN * math.pi)) - math.pi / 2)
    return lon, lat


def rango(bbox, z: int) -> tuple[int, int, int, int]:
    """Teselas (tx0, ty0, tx1, ty1), ambas esquinas incluidas, de zoom z que cubren el bbox (oeste, sur, este, norte)."""
    oeste, sur, este, norte = bbox
    t = lado(z)
    x0, y0 = merc(oeste, norte)
    x1, y1 = merc(este, sur)
    return int((x0 + ORIGEN) // t), int((ORIGEN - y0) // t), int((x1 + ORIGEN) // t), int((ORIGEN - y1) // t)


def trozos(bbox, zoom_trozo: int = ZOOM_TROZO, zoom_dem: int = ZOOM_DEM, margen_px: int = 1) -> list[dict]:
    """Trozos (una tesela de `zoom_trozo` cada uno) que cubren el bbox, de oeste a este y de norte a sur.

    Cada trozo: `z`, `tx`, `ty`, `bounds` (minx, miny, maxx, maxy en EPSG:3857, la rejilla de z13 del trozo), `bbox` (WGS84, con
    `margen_px` px de DEM de margen para pedir al WCS), `nucleo` (WGS84 exacto del trozo: oeste, sur, este, norte), `px` (lado del
    DEM en píxeles) y `teselas` ({z: (tx0, ty0, tx1, ty1)} de zoom_trozo a zoom_dem)."""
    a0, b0, a1, b1 = rango(bbox, zoom_trozo)
    t = lado(zoom_trozo)
    px_m = lado(zoom_dem) / TAM
    res = []
    for ty in range(b0, b1 + 1):
        for tx in range(a0, a1 + 1):
            minx, maxy = tx * t - ORIGEN, ORIGEN - ty * t
            maxx, miny = minx + t, maxy - t
            m = margen_px * px_m
            oeste, sur = desmerc(minx - m, miny - m)
            este, norte = desmerc(maxx + m, maxy + m)
            n_oeste, n_sur = desmerc(minx, miny)
            n_este, n_norte = desmerc(maxx, maxy)
            f = 1 << (zoom_dem - zoom_trozo)
            res.append({
                "z": zoom_trozo, "tx": tx, "ty": ty, "bounds": [minx, miny, maxx, maxy],
                "bbox": [round(oeste, 6), round(sur, 6), round(este, 6), round(norte, 6)],
                "nucleo": [round(n_oeste, 9), round(n_sur, 9), round(n_este, 9), round(n_norte, 9)],
                "px": f * TAM,
                "teselas": {z: (tx << (z - zoom_trozo), ty << (z - zoom_trozo),
                                ((tx + 1) << (z - zoom_trozo)) - 1, ((ty + 1) << (z - zoom_trozo)) - 1)
                            for z in range(zoom_trozo, zoom_dem + 1)},
            })
    return res


# --- Trozos de una región (los que cortan su contorno) y reparto en partes -------------------------------------------------


def _orientacion(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segmentos_se_cruzan(a, b, c, d) -> bool:
    """¿Se cortan los segmentos ab y cd (puntos (x, y))? Los casos de borde (colineales) cuentan como corte."""
    o1, o2, o3, o4 = _orientacion(a, b, c), _orientacion(a, b, d), _orientacion(c, d, a), _orientacion(c, d, b)
    if ((o1 > 0 > o2) or (o1 < 0 < o2)) and ((o3 > 0 > o4) or (o3 < 0 < o4)):
        return True

    def dentro(p, q, r):  # r (colineal con pq) cae dentro del segmento pq
        return min(p[0], q[0]) <= r[0] <= max(p[0], q[0]) and min(p[1], q[1]) <= r[1] <= max(p[1], q[1])

    return ((o1 == 0 and dentro(a, b, c)) or (o2 == 0 and dentro(a, b, d))
            or (o3 == 0 and dentro(c, d, a)) or (o4 == 0 and dentro(c, d, b)))


def rect_cruza_contorno(rect, anillos, margen: float = MARGEN_CONTORNO) -> bool:
    """¿El recuadro (oeste, sur, este, norte; grados) toca algún anillo exterior del contorno de una región?

    `anillos`: lista de `regiones.Anillo`. Toca si un vértice del anillo cae dentro, si una esquina del recuadro cae dentro del
    anillo (recuadro dentro de la región) o si una arista del anillo corta un lado del recuadro."""
    oeste, sur, este, norte = rect[0] - margen, rect[1] - margen, rect[2] + margen, rect[3] + margen
    esquinas = [(oeste, sur), (este, sur), (este, norte), (oeste, norte)]
    lados = list(zip(esquinas, esquinas[1:] + esquinas[:1]))
    for anillo in anillos:
        if anillo.max_lon < oeste or anillo.min_lon > este or anillo.max_lat < sur or anillo.min_lat > norte:
            continue
        pts = anillo.puntos  # (lat, lon)
        if any(oeste <= lon <= este and sur <= lat <= norte for lat, lon in pts):
            return True
        if any(anillo.contiene(lat, lon) for lon, lat in esquinas):
            return True
        n = len(pts)
        for i in range(n):
            a = (pts[i][1], pts[i][0])
            b = (pts[(i + 1) % n][1], pts[(i + 1) % n][0])
            if max(a[0], b[0]) < oeste or min(a[0], b[0]) > este or max(a[1], b[1]) < sur or min(a[1], b[1]) > norte:
                continue
            if any(_segmentos_se_cruzan(a, b, c, d) for c, d in lados):
                return True
    return False


def trozos_de_region(region: dict, zoom_trozo: int = ZOOM_TROZO, zoom_dem: int = ZOOM_DEM) -> list[dict]:
    """Trozos que cortan el contorno de la región (`bbox` y `contorno` del catálogo), de norte a sur y de oeste a este."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # `python -I` no añade la carpeta del script
    import regiones

    anillos = [regiones.Anillo(a) for a in regiones.anillos_de_contorno(region["contorno"])]
    return [t for t in trozos(tuple(region["bbox"]), zoom_trozo, zoom_dem) if rect_cruza_contorno(t["nucleo"], anillos)]


def numero_de_partes(n_trozos: int, maximo: int = TROZOS_POR_PARTE) -> int:
    return math.ceil(n_trozos / maximo) if n_trozos > 0 else 0


def parte_de(lista: list, parte: int, de: int) -> list:
    """Parte `parte` (1..de) de `lista`: elementos contiguos, de tamaño parecido (difieren como mucho en 1)."""
    if not 1 <= parte <= de:
        raise ValueError(f"parte {parte} fuera de 1..{de}")
    base, resto = divmod(len(lista), de)
    inicio = (parte - 1) * base + min(parte - 1, resto)
    return lista[inicio:inicio + base + (1 if parte <= resto else 0)]


def linea_tsv(t: dict) -> str:
    minx, miny, maxx, maxy = t["bounds"]
    cols = [t["tx"], t["ty"], f"{minx:.6f}", f"{miny:.6f}", f"{maxx:.6f}", f"{maxy:.6f}", *t["bbox"], *t["nucleo"]]
    return " ".join(str(c) for c in cols)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--bbox", help="oeste,sur,este,norte")
    p.add_argument("--region", help="id de la región del catálogo (solo los trozos que cortan su contorno)")
    p.add_argument("--catalogo", help="catálogo de regiones (por defecto datos/regiones-es.json)")
    p.add_argument("--zoom", type=int, default=ZOOM_TROZO)
    p.add_argument("--parte", type=int, help="con --region: solo esta parte (1..--de)")
    p.add_argument("--de", type=int, help="con --parte: número de partes")
    p.add_argument("--tsv", action="store_true", help="una línea por trozo (ver cabecera) en vez de JSON")
    p.add_argument("--resumen", action="store_true", help="con --region: solo cuántos trozos y partes")
    a = p.parse_args()
    if bool(a.bbox) == bool(a.region):
        p.error("indica --bbox o --region")
    if a.region:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import regiones

        cat = regiones.cargar_catalogo(a.catalogo) if a.catalogo else regiones.cargar_catalogo()
        lista = trozos_de_region(regiones.region_de(cat, a.region), a.zoom)
        partes = numero_de_partes(len(lista))
        if a.resumen:
            print(json.dumps({"region": a.region, "trozos": len(lista), "partes": partes}, separators=(",", ":")))
            return 0
        if a.parte is not None:
            lista = parte_de(lista, a.parte, a.de or partes)
    else:
        lista = trozos(tuple(float(v) for v in a.bbox.split(",")), a.zoom)
    if a.tsv:
        for t in lista:
            print(linea_tsv(t))
        return 0
    print(json.dumps({"trozos": len(lista), "px": lista[0]["px"] if lista else 0, "lista": lista}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
