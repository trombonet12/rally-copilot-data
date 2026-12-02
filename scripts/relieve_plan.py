"""Plan de trozos para generar el relieve de regiones grandes sin un DEM único en disco (preparado, aún sin cablear).

`relieve.sh` junta todo el MDT05 de la región en un solo GeoTIFF de z13 (EPSG:3857, float32): con Mallorca son ~150 Mpx, pero con
Andalucía serían ~3 Gpx (decenas de GB de trabajo en un runner de 14 GB). La alternativa es procesar por **trozos**: cada trozo
es una tesela de z9 (`ZOOM_TROZO`, unos 78 km de lado en el ecuador) con su DEM de z13 de 8192 x 8192 px (256 MB en float32), de
modo que cada trozo contiene enteras las teselas de z9 a z13 que le cuelgan y se puede generar, empaquetar y borrar uno a uno.

Plan por trozo (lo que hará `relieve.sh` cuando se cablee; aquí solo está la parte que se puede probar sin GDAL):
  1. WCS: bloques de 20 km del cuadro WGS84 del trozo (+ margen de 1 px para el remuestreo) -> VRT del trozo.
  2. Warp a EPSG:3857 alineado con la rejilla de z13 del trozo (outputBounds = `bounds`), saneado igual que ahora.
  3. Teselas Terrarium de z9 a z13 del trozo (`teselas`), añadidas al MBTiles de relieve (INSERT incremental).
  4. Curvas de nivel del DEM del trozo (`gdal_contour -i 10`) añadidas a un GeoJSONL; al final, tippecanoe.
  5. Se borran el DEM y los bloques del trozo.
  6. Al terminar todos: z7 y z8 se construyen desde las teselas de z9 ya guardadas (se decodifica Terrarium a altura, se promedia
     2 x 2 y se vuelve a codificar; nunca se promedian los bytes RGB).
Trozos sin tierra (mar abierto) se saltan por su recuadro y los de la región solo se calculan si cortan el contorno.

Uso: python -I scripts/relieve_plan.py --bbox=oeste,sur,este,norte [--zoom 9] -> JSON con el número de trozos y su lista.
Solo librería estándar.
"""

import argparse
import json
import math
import sys

ORIGEN = 20037508.342789244  # pi * 6378137
TAM = 512  # px de una tesela de relieve
ZOOM_TROZO = 9
ZOOM_DEM = 13  # zmax del relieve
ZOOM_MIN = 7  # zmin del relieve (z7 y z8 salen de las de z9)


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
    `margen_px` px de DEM de margen para pedir al WCS), `px` (lado del DEM en píxeles) y `teselas` ({z: (tx0, ty0, tx1, ty1)}
    de zoom_trozo a zoom_dem)."""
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
            f = 1 << (zoom_dem - zoom_trozo)
            res.append({
                "z": zoom_trozo, "tx": tx, "ty": ty, "bounds": [minx, miny, maxx, maxy],
                "bbox": [round(oeste, 6), round(sur, 6), round(este, 6), round(norte, 6)],
                "px": f * TAM,
                "teselas": {z: (tx << (z - zoom_trozo), ty << (z - zoom_trozo),
                                ((tx + 1) << (z - zoom_trozo)) - 1, ((ty + 1) << (z - zoom_trozo)) - 1)
                            for z in range(zoom_trozo, zoom_dem + 1)},
            })
    return res


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--bbox", required=True, help="oeste,sur,este,norte")
    p.add_argument("--zoom", type=int, default=ZOOM_TROZO)
    a = p.parse_args()
    bbox = tuple(float(v) for v in a.bbox.split(","))
    lista = trozos(bbox, a.zoom)
    print(json.dumps({"trozos": len(lista), "px": lista[0]["px"] if lista else 0, "lista": lista}, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
