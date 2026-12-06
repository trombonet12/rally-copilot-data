"""Relieve Terrarium por trozos (regiones grandes): subcomandos `trozo` y `unir`. Los llama `relieve.sh` (modos `parte` y `unir`).

Usa el Python del sistema con GDAL y numpy (`/usr/bin/python3 -I`); el plan de trozos y su reparto en partes están en
`scripts/relieve_plan.py` (solo librería estándar). Los imports de GDAL van dentro de las funciones que los usan.

  trozo  --vrt trozo.vrt --tx 251 --ty 202 --bounds minx,miny,maxx,maxy --mbtiles parte.mbtiles --dem dem.tif --altura-max 3700
         Remuestrea el VRT del MDT05 del trozo a EPSG:3857 en la rejilla de z13 (8192 x 8192 px = la tesela de z9 del trozo), sanea
         las alturas (lo que no es una altura válida pasa a 0, igual que `relieve.sh` completo), escribe el DEM saneado en
         `--dem` (para las curvas; si el trozo no tiene tierra no se escribe) y añade a `parte.mbtiles` las teselas Terrarium de
         z9 a z13 con tierra (INSERT incremental) y la altura de la tesela de z9 en coma flotante (tabla `alturas_z9`, que
         `unir` usa para z7 y z8) y la altura máxima del trozo (metadato `altura_maxima`).
  unir   --salida relieve.mbtiles --bbox o,s,e,n --nombre "Relieve Andalucia" --atribucion "MDT05 …" --altura-esperada 3350,3600 \\
         parte1.mbtiles parte2.mbtiles …
         Une las teselas de las partes (los trozos son disjuntos), construye z8 y z7 promediando 2 x 2 las alturas de z9 (z7 desde
         z8) en coma flotante (nunca se promedian los bytes RGB de un Terrarium ya codificado), comprueba que la altura máxima
         de todas las partes cae en el rango esperado y escribe el MBTiles final con sus metadatos (listo para `pmtiles convert`).

Terrarium: (R*256 + G + B/256) - 32768 m; PNG sin pérdida de 512 px; alturas redondeadas a 0,25 m; sin teselas de mar abierto.
Atribución: MDT05 CC-BY 4.0 scne.es (IGN).
"""

import argparse
import math
import os
import sqlite3
import sys
import zlib

try:
    import numpy as np
except ImportError:  # las pruebas de lógica pura corren sin numpy
    np = None

ORIGEN = 20037508.342789244  # pi * 6378137
TAM = 512
ALTURA_MIN = -100.0  # por debajo (y por encima de la altura máxima válida de la región) = sin dato (el mar vale 0)
ZOOM_TROZO = 9
ZOOM_DEM = 13
ZOOM_MIN = 7


def lado(z):
    return 2 * ORIGEN / (2 ** z)


# --- MBTiles ----------------------------------------------------------------------------------------------------------


def abrir_mbtiles(ruta, con_alturas_z9=False):
    con = sqlite3.connect(ruta, isolation_level=None)  # autocommit: las transacciones, a mano
    con.execute("CREATE TABLE IF NOT EXISTS metadata (name TEXT, value TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS tile_index ON tiles (zoom_level, tile_column, tile_row)")
    if con_alturas_z9:
        con.execute("CREATE TABLE IF NOT EXISTS alturas_z9 (x INTEGER, y INTEGER, datos BLOB, PRIMARY KEY (x, y))")
    return con


def fila_tms(z, ty):
    """MBTiles numera las filas de sur a norte (TMS); las teselas de relieve, de norte a sur (XYZ)."""
    return (1 << z) - 1 - ty


def comprimir_alturas(a):
    return zlib.compress(a.astype("<f4").tobytes(), 1)


def descomprimir_alturas(datos):
    return np.frombuffer(zlib.decompress(datos), dtype="<f4").reshape(TAM, TAM)


# --- Alturas y teselas -------------------------------------------------------------------------------------------------


def sanear(a, altura_max):
    """Pone a 0, en el sitio, lo que no es una altura válida. Devuelve (nº de píxeles no válidos, altura máxima)."""
    valido = np.isfinite(a) & (a > ALTURA_MIN) & (a < altura_max)
    invalidos = int(a.size - np.count_nonzero(valido))
    a[~valido] = 0.0
    return invalidos, float(a.max())


def promediar2(a):
    """Media 2 x 2 (mitad de lado) sobre la altura en coma flotante."""
    h, w = a.shape
    return a.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3), dtype=np.float32)


def piramide(dem, zoom_trozo=ZOOM_TROZO, zoom_dem=ZOOM_DEM):
    """{z: altura} de zoom_dem (el DEM) hasta zoom_trozo, cada nivel la media 2 x 2 del anterior."""
    niveles = {zoom_dem: dem}
    for z in range(zoom_dem - 1, zoom_trozo - 1, -1):
        niveles[z] = promediar2(niveles[z + 1])
    return niveles


def teselas_con_tierra(niveles, tx, ty, zoom_trozo=ZOOM_TROZO):
    """(z, tx, ty, altura 512 x 512) de las teselas del trozo (tx, ty de zoom_trozo) con alguna altura > 0."""
    for z in sorted(niveles):
        a = niveles[z]
        n = a.shape[0] // TAM
        for i in range(n):
            for j in range(n):
                t = a[i * TAM:(i + 1) * TAM, j * TAM:(j + 1) * TAM]
                if t.max() > 0.0:
                    yield z, (tx << (z - zoom_trozo)) + j, (ty << (z - zoom_trozo)) + i, t


def padres(hijos):
    """{(x, y): altura} de teselas hijas -> las del zoom anterior (media 2 x 2; un hijo ausente cuenta como 0, el mar)."""
    agrupados = {}
    for (x, y), a in hijos.items():
        agrupados.setdefault((x >> 1, y >> 1), {})[(x & 1, y & 1)] = a
    res = {}
    for clave, cs in agrupados.items():
        g = np.zeros((2 * TAM, 2 * TAM), dtype=np.float32)
        for (dx, dy), a in cs.items():
            g[dy * TAM:(dy + 1) * TAM, dx * TAM:(dx + 1) * TAM] = a
        m = promediar2(g)
        if m.max() > 0.0:
            res[clave] = m
    return res


def terrarium_canales(alt):
    """Altura (m, 512 x 512) -> (R, G, B) uint8 de Terrarium: (R*256 + G + B/256) - 32768, alturas a 0,25 m."""
    v = np.round(alt.astype(np.float64) * 4.0) / 4.0 + 32768.0
    entero = np.floor(v)
    r = (entero // 256).astype(np.uint8)
    g = (entero % 256).astype(np.uint8)
    b = np.floor((v - entero) * 256.0).astype(np.uint8)
    return r, g, b


def png_terrarium(alt):
    """Altura -> bytes de un PNG RGB Terrarium (GDAL, ZLEVEL 9: igual que el relieve completo)."""
    from osgeo import gdal

    gdal.UseExceptions()
    m = gdal.GetDriverByName("MEM").Create("", TAM, TAM, 3, gdal.GDT_Byte)
    for i, canal in enumerate(terrarium_canales(alt), start=1):
        m.GetRasterBand(i).WriteArray(canal)
    ruta = "/vsimem/tesela-terrarium.png"
    gdal.GetDriverByName("PNG").CreateCopy(ruta, m, options=["ZLEVEL=9"]).FlushCache()
    m = None
    f = gdal.VSIFOpenL(ruta, "rb")
    gdal.VSIFSeekL(f, 0, 2)
    tam = gdal.VSIFTellL(f)
    gdal.VSIFSeekL(f, 0, 0)
    datos = bytes(gdal.VSIFReadL(1, tam, f))
    gdal.VSIFCloseL(f)
    gdal.Unlink(ruta)
    return datos


# --- trozo ------------------------------------------------------------------------------------------------------------


def guardar_trozo(con, niveles, tx, ty, codificar=png_terrarium, zoom_trozo=ZOOM_TROZO):
    """Añade las teselas del trozo y la altura de su z9 a la base `con` (en una transacción). Devuelve {z: nº de teselas}."""
    cuenta = {}
    con.execute("BEGIN")
    try:
        for z, x, y, alt in teselas_con_tierra(niveles, tx, ty, zoom_trozo):
            con.execute("INSERT INTO tiles VALUES (?, ?, ?, ?)", (z, x, fila_tms(z, y), codificar(alt)))
            if z == zoom_trozo:
                con.execute("INSERT OR REPLACE INTO alturas_z9 VALUES (?, ?, ?)", (x, y, comprimir_alturas(alt)))
            cuenta[z] = cuenta.get(z, 0) + 1
        maxima = max(float(a.max()) for a in niveles.values())
        previa = con.execute("SELECT value FROM metadata WHERE name = 'altura_maxima'").fetchone()
        if previa is None or maxima > float(previa[0]):
            con.execute("DELETE FROM metadata WHERE name = 'altura_maxima'")
            con.execute("INSERT INTO metadata VALUES ('altura_maxima', ?)", (repr(maxima),))
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    return cuenta


def cmd_trozo(a):
    from osgeo import gdal

    gdal.UseExceptions()
    minx, miny, maxx, maxy = (float(v) for v in a.bounds.split(","))
    px = lado(ZOOM_DEM) / TAM
    esperado = TAM << (ZOOM_DEM - ZOOM_TROZO)
    print(f"trozo {a.tx},{a.ty}: DEM z{ZOOM_DEM} de {esperado} x {esperado} px, {px:.3f} m/px (EPSG:3857)", flush=True)
    ds = gdal.Warp(
        "", a.vrt,
        options=gdal.WarpOptions(
            format="MEM", dstSRS="EPSG:3857", outputBounds=(minx, miny, maxx, maxy), xRes=px, yRes=px, resampleAlg="average",
            outputType=gdal.GDT_Float32, multithread=True, warpOptions=["NUM_THREADS=ALL_CPUS"], warpMemoryLimit=1024,
        ),
    )
    if (ds.RasterXSize, ds.RasterYSize) != (esperado, esperado):
        print(f"::error::El DEM del trozo mide {ds.RasterXSize} x {ds.RasterYSize} px y no {esperado} x {esperado}", file=sys.stderr)
        return 1
    dem = ds.GetRasterBand(1).ReadAsArray().astype(np.float32, copy=False)
    geotransformada, proyeccion = ds.GetGeoTransform(), ds.GetProjection()
    ds = None
    invalidos, maximo = sanear(dem, a.altura_max)
    print(f"  DEM saneado: altura máxima {maximo:.1f} m; píxeles sin dato (puestos a 0): {invalidos}", flush=True)
    if maximo <= 0.0:
        print("  trozo sin tierra: ni teselas ni curvas")
        return 0
    destino = gdal.GetDriverByName("GTiff").Create(
        a.dem, esperado, esperado, 1, gdal.GDT_Float32,
        options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"],
    )
    destino.SetGeoTransform(geotransformada)
    destino.SetProjection(proyeccion)
    destino.GetRasterBand(1).WriteArray(dem)
    destino.FlushCache()
    destino = None
    niveles = piramide(dem)
    con = abrir_mbtiles(a.mbtiles, con_alturas_z9=True)
    cuenta = guardar_trozo(con, niveles, a.tx, a.ty)
    con.close()
    print("  teselas: " + ", ".join(f"z{z} {n}" for z, n in sorted(cuenta.items())))
    return 0


# --- unir -------------------------------------------------------------------------------------------------------------


def unir(entradas, salida, metadatos, esperada, codificar=png_terrarium, zmin=ZOOM_MIN):
    """Une las partes en `salida`. `esperada` = (mín, máx) de la altura máxima de todas las partes. Devuelve (código, resumen)."""
    if os.path.exists(salida):
        os.remove(salida)
    con = abrir_mbtiles(salida)
    try:
        return _unir(con, entradas, metadatos, esperada, codificar, zmin)
    finally:
        con.close()


def _unir(con, entradas, metadatos, esperada, codificar, zmin):
    z9 = {}
    maxima = -1e9
    por_zoom = {}
    for ruta in entradas:
        con.execute("ATTACH DATABASE ? AS parte", (ruta,))
        con.execute("BEGIN")
        con.execute("INSERT INTO tiles SELECT zoom_level, tile_column, tile_row, tile_data FROM parte.tiles")
        for x, y, datos in con.execute("SELECT x, y, datos FROM parte.alturas_z9").fetchall():
            z9[(x, y)] = descomprimir_alturas(datos)
        fila = con.execute("SELECT value FROM parte.metadata WHERE name = 'altura_maxima'").fetchone()
        con.execute("COMMIT")
        con.execute("DETACH DATABASE parte")
        if fila is not None:
            maxima = max(maxima, float(fila[0]))
    for z, n in con.execute("SELECT zoom_level, COUNT(*) FROM tiles GROUP BY zoom_level"):
        por_zoom[z] = n
    if not z9:
        return 1, "::error::Ninguna parte trae teselas de relieve"
    lo, hi = esperada
    if not lo <= maxima <= hi:
        return 1, f"::error::Altura máxima {maxima:.1f} m fuera de lo esperable ({lo:g}-{hi:g} m)"
    nivel, hijos = 9, z9
    con.execute("BEGIN")
    while nivel > zmin:
        hijos = padres(hijos)
        nivel -= 1
        for (x, y), alt in hijos.items():
            con.execute("INSERT INTO tiles VALUES (?, ?, ?, ?)", (nivel, x, fila_tms(nivel, y), codificar(alt)))
        por_zoom[nivel] = len(hijos)
    maxzoom = max(por_zoom)
    for nombre, valor in (
        ("name", metadatos["nombre"]), ("format", "png"), ("type", "baselayer"), ("version", "1"),
        ("minzoom", str(zmin)), ("maxzoom", str(maxzoom)), ("bounds", metadatos["bbox"]),
        ("description", "raster-dem Terrarium: (R*256 + G + B/256) - 32768 m; teselas de 512 px; alturas a 0,25 m"),
        ("attribution", metadatos["atribucion"]),
    ):
        con.execute("INSERT INTO metadata VALUES (?, ?)", (nombre, valor))
    con.execute("COMMIT")
    resumen = "relieve: " + ", ".join(f"z{z} {n}" for z, n in sorted(por_zoom.items())) + f"; altura máxima {maxima:.1f} m"
    return 0, resumen


def cmd_unir(a):
    lo, hi = (float(v) for v in a.altura_esperada.split(","))
    codigo, resumen = unir(a.entradas, a.salida, {"nombre": a.nombre, "bbox": a.bbox, "atribucion": a.atribucion}, (lo, hi))
    print(resumen, file=sys.stderr if codigo else sys.stdout)
    return codigo


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="orden", required=True)
    t = sub.add_parser("trozo", help="DEM, teselas Terrarium z9-z13 y alturas de z9 de un trozo")
    t.add_argument("--vrt", required=True)
    t.add_argument("--tx", type=int, required=True)
    t.add_argument("--ty", type=int, required=True)
    t.add_argument("--bounds", required=True, help="minx,miny,maxx,maxy en EPSG:3857 (la tesela de z9 del trozo)")
    t.add_argument("--mbtiles", required=True)
    t.add_argument("--dem", required=True, help="DEM saneado de salida (para las curvas)")
    t.add_argument("--altura-max", type=float, required=True, help="alturas >= esto = sin dato")
    u = sub.add_parser("unir", help="une las partes y construye z7 y z8")
    u.add_argument("--salida", required=True)
    u.add_argument("--bbox", required=True)
    u.add_argument("--nombre", required=True)
    u.add_argument("--atribucion", required=True)
    u.add_argument("--altura-esperada", required=True, help="mín,máx de la altura máxima del DEM")
    u.add_argument("entradas", nargs="+")
    a = p.parse_args()
    if np is None:
        print("::error::Falta numpy (python3-numpy)", file=sys.stderr)
        return 1
    return cmd_trozo(a) if a.orden == "trozo" else cmd_unir(a)


if __name__ == "__main__":
    sys.exit(main())
