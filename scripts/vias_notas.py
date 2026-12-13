"""Datos de carretera para el motor de notas de rally: etiquetas de OSM y perfil de altura de cada vía.

Subcomandos (los imports de osmium y GDAL van dentro de cada uno: las pruebas se ejecutan sin ellos):

  python -I scripts/vias_notas.py etiquetas mallorca.osm.pbf etiquetas.tsv                       (pyosmium)
  /usr/bin/python3 -I scripts/vias_notas.py perfil vias-mallorca.tsv.gz mdt05.vrt etiquetas.tsv \
      vias-notas-mallorca.tsv.gz                                                                 (python3-gdal)

Regiones grandes (relieve por trozos, ver scripts/relieve_plan.py): no hay un VRT único del MDT05 (no cabe en disco), así que
cada trozo muestrea sus vías y un paso final une los parciales:

  /usr/bin/python3 -I scripts/vias_notas.py perfil-parcial vias-es-an.tsv.gz mdt05-trozo.vrt \
      oeste,sur,este,norte parcial-trozo.tsv.gz                                                  (python3-gdal)
  python -I scripts/vias_notas.py perfil-unir vias-es-an.tsv.gz etiquetas.tsv vias-notas-es-an.tsv.gz parcial-*.tsv.gz   (sin GDAL)

`perfil-parcial` solo mide las muestras cuya posición cae en el núcleo del trozo (oeste <= lon < este, sur <= lat < norte: un
punto del borde pertenece a un solo trozo) y escribe `id_via  indice_de_muestra  cm,cm,…` (alturas en centímetros, tramos
contiguos). `perfil-unir` rellena cada vía con los parciales (lo que no mide ningún trozo = fuera del MDT = 0), aplana puentes y
túneles y escribe el mismo formato de `perfil`.

Formato de `vias-notas-mallorca.tsv.gz` (v1), UTF-8, campos separados por tabulador, una línea por registro:
  #vias-notas v1
  V  id_via  bridge  tunnel  junction  lanes  width  hazard  surface      (valores de OSM; vacíos si no hay)
  N  lat_e6,lon_e6  tipo                                                    (nodo con algo que avisar)
  P  id_via  5  z0_dm,d1,d2,...                                             (perfil de altura de la vía)
`V` solo existe para vías con alguna de esas etiquetas. `tipo` de `N`: valor de `traffic_calming` (bump, hump, table…),
`ford` (solo vértices de una vía circulable), `level_crossing`, `stop`, `give_way`, `traffic_signals`, `crossing` o
`crossing:<valor>` (paso de peatones,
valor de `crossing=*`: `zebra`, `marked`, `unmarked`, `uncontrolled`…; `crossing=no` se descarta) o `hazard:<valor>`.
Un nodo con varios avisos (p. ej. resalto y stop) lleva una línea `N` por tipo, con las mismas coordenadas. `traffic_calming`
se emite tal cual (`bump`, `hump`, `table`, `cushion`, `chicane`, `choker`, `yes`…) salvo `rumble_strip`(s), que va como
`rumble_strip` (bandas sonoras).
`P` va para CADA vía de vias-mallorca (mismo `id`; la geometría es la de ese archivo). Las alturas son del MDT05 en
decímetros enteros: la primera absoluta y las demás, diferencia con la anterior. Muestras a lo largo de la polilínea:
a 0, 5, 10… m desde el primer nodo y una última en el último nodo (distancia total L; nº de muestras = ceil(L/5) + 1).
La distancia entre nodos es equirrectangular: R = 6371000 m, cos(latitud media del tramo). En puentes y túneles
(`bridge`/`tunnel` distinto de vacío o `no`) la altura interior se interpola linealmente (por distancia) entre los
extremos, porque el MDT es terreno desnudo. Mar, sin dato o fuera del MDT: 0.
Datos © OpenStreetMap contributors (ODbL); MDT05 CC-BY 4.0 scne.es.
"""

import argparse
import gzip
import math
import os
import sys

CABECERA = "#vias-notas v1"
PASO = 5.0
RADIO = 6371000.0
# Etiquetas de la vía que se guardan, en el orden de las columnas de `V`.
ETIQUETAS_VIA = ("bridge", "tunnel", "junction", "lanes", "width", "hazard", "surface")
# highway=* de nodo que se avisa.
HIGHWAY_NODO = ("stop", "give_way", "traffic_signals")
# Altura valida del MDT en Mallorca (fuera: sin dato = 0), igual que relieve.sh.
ALTURA_MIN, ALTURA_MAX = -100.0, 2500.0
CABECERA_PARCIAL = "#perfil-parcial v1"


# --- Funciones puras ------------------------------------------------------------------------------------------------


def limpio(valor):
    return "" if valor is None else " ".join(str(valor).replace("\t", " ").split())


def campos_via(tags):
    """Valores de ETIQUETAS_VIA de una vía, o None si no tiene ninguna."""
    campos = [limpio(tags.get(k)) for k in ETIQUETAS_VIA]
    return campos if any(campos) else None


def tipos_nodo(tags):
    """Todos los tipos de aviso de un nodo (ver cabecera), sin repetir y en este orden: traffic_calming (puede llevar
    varios valores separados por `;`), ford, paso a nivel, highway (stop, give_way, traffic_signals, crossing), hazard.
    Lista vacía si no hay nada que avisar. `rumble_strips` se normaliza a `rumble_strip`."""
    tipos = []

    def anadir(tipo):
        if tipo not in tipos:
            tipos.append(tipo)

    for valor in limpio(tags.get("traffic_calming")).split(";"):
        valor = valor.strip()
        if valor and valor != "no":
            anadir("rumble_strip" if valor == "rumble_strips" else valor)
    if tags.get("ford") == "yes":
        anadir("ford")
    if tags.get("railway") == "level_crossing":
        anadir("level_crossing")
    if tags.get("highway") in HIGHWAY_NODO:
        anadir(tags.get("highway"))
    elif tags.get("highway") == "crossing":
        paso = limpio(tags.get("crossing"))
        if paso != "no":
            anadir("crossing:" + paso if paso else "crossing")
    peligro = limpio(tags.get("hazard"))
    if peligro and peligro != "no":
        anadir("hazard:" + peligro)
    return tipos


def tipo_nodo(tags):
    """Primer tipo de aviso de un nodo (el de más prioridad) o None; ver `tipos_nodo`."""
    tipos = tipos_nodo(tags)
    return tipos[0] if tipos else None


def lineas_nodo(lat_e6, lon_e6, tipos):
    """Líneas `N` de un nodo: una por tipo (el formato v1 solo admite un tipo por línea; el motor lee cada una)."""
    return [f"N\t{lat_e6},{lon_e6}\t{tipo}\n" for tipo in tipos]


def es_estructura(bridge, tunnel):
    return any(v not in ("", "no") for v in (bridge, tunnel))


def ids_estructuras(lineas):
    """Ids de las vías con bridge o tunnel según las líneas `V` del TSV de etiquetas."""
    ids = set()
    for linea in lineas:
        if not linea.startswith("V\t"):
            continue
        c = linea.rstrip("\n").split("\t")
        if len(c) >= 4 and es_estructura(c[2], c[3]):
            ids.add(c[1])
    return ids


def leer_via(linea):
    """Línea de vias-mallorca.tsv.gz -> (id, [(lat_e6, lon_e6), ...])."""
    c = linea.rstrip("\n").split("\t")
    puntos = []
    # Las coordenadas van siempre en el último campo (9 campos en el formato antiguo, 13 con junction/bridge/tunnel/layer).
    for p in c[-1].split(";"):
        lat, lon = p.split(",")
        puntos.append((int(lat), int(lon)))
    return c[0], puntos


def distancia_m(a, b):
    """Distancia en metros entre dos puntos (lat_e6, lon_e6), equirrectangular."""
    dlat = (b[0] - a[0]) / 1e6
    dlon = (b[1] - a[1]) / 1e6
    coslat = math.cos(math.radians((a[0] + b[0]) / 2e6))
    return math.radians(math.hypot(dlat, dlon * coslat)) * RADIO


def posiciones(puntos, paso=PASO):
    """Muestras (distancia_m, lat, lon) cada `paso` m desde el primer nodo, más el último punto (grados)."""
    if not puntos:
        return []
    if len(puntos) == 1:
        return [(0.0, puntos[0][0] / 1e6, puntos[0][1] / 1e6)]
    acumulado = [0.0]
    for a, b in zip(puntos, puntos[1:]):
        acumulado.append(acumulado[-1] + distancia_m(a, b))
    total = acumulado[-1]
    n = math.ceil(total / paso - 1e-9) if total > 0 else 0
    objetivos = [k * paso for k in range(n)] + [total]
    res = []
    i = 0
    for d in objetivos:
        while i < len(puntos) - 2 and acumulado[i + 1] < d:
            i += 1
        largo = acumulado[i + 1] - acumulado[i]
        t = 0.0 if largo <= 0 else min(1.0, max(0.0, (d - acumulado[i]) / largo))
        a, b = puntos[i], puntos[i + 1]
        res.append((d, (a[0] + (b[0] - a[0]) * t) / 1e6, (a[1] + (b[1] - a[1]) * t) / 1e6))
    return res


def n_muestras(puntos, paso=PASO):
    """Nº de muestras de `posiciones(puntos, paso)` sin calcularlas."""
    if not puntos:
        return 0
    if len(puntos) == 1:
        return 1
    total = sum(distancia_m(a, b) for a, b in zip(puntos, puntos[1:]))
    return (math.ceil(total / paso - 1e-9) if total > 0 else 0) + 1


def muestrear(puntos, altura, paso=PASO):
    """(distancias, alturas) de la polilínea; `altura(lat, lon)` da la altura en metros."""
    pos = posiciones(puntos, paso)
    return [p[0] for p in pos], [altura(p[1], p[2]) for p in pos]


def aplanar_puente(distancias, alturas):
    """Interpola linealmente (por distancia) entre la primera y la última altura."""
    if len(alturas) < 3:
        return list(alturas)
    h0, h1 = alturas[0], alturas[-1]
    total = distancias[-1] - distancias[0]
    if total <= 0:
        return [h0] * len(alturas)
    return [h0 + (h1 - h0) * (d - distancias[0]) / total for d in distancias]


def decimetros(h):
    return int(math.floor(h * 10 + 0.5))


def codificar_delta(alturas):
    """Alturas (m) -> «z0_dm,d1,d2…»: la primera en decímetros enteros y después diferencias entre decímetros enteros."""
    dm = [decimetros(h) for h in alturas]
    return ",".join([str(dm[0])] + [str(b - a) for a, b in zip(dm, dm[1:])])


def decodificar_delta(texto):
    """Inverso de codificar_delta: decímetros absolutos."""
    valores = [int(v) for v in texto.split(",")]
    for i in range(1, len(valores)):
        valores[i] += valores[i - 1]
    return valores


def bilineal(pixel, col, fila):
    """Interpolación bilineal en coordenadas de píxel continuas (borde izquierdo/superior = 0); `pixel(c, f)` da el valor."""
    x = col - 0.5
    y = fila - 0.5
    c0 = math.floor(x)
    f0 = math.floor(y)
    tx = x - c0
    ty = y - f0
    arriba = pixel(c0, f0) * (1 - tx) + pixel(c0 + 1, f0) * tx
    abajo = pixel(c0, f0 + 1) * (1 - tx) + pixel(c0 + 1, f0 + 1) * tx
    return arriba * (1 - ty) + abajo * ty


def en_nucleo(lat, lon, recorte):
    """¿Cae (lat, lon) en el núcleo (oeste, sur, este, norte) del trozo? Semiabierto: un punto del borde es de un solo trozo."""
    oeste, sur, este, norte = recorte
    return oeste <= lon < este and sur <= lat < norte


def via_toca_recorte(puntos, recorte):
    """Descarte barato por el recuadro de los nodos (las muestras caen en la polilínea, dentro de ese recuadro)."""
    oeste, sur, este, norte = recorte
    lats = [p[0] for p in puntos]
    lons = [p[1] for p in puntos]
    return not (max(lats) / 1e6 < sur or min(lats) / 1e6 >= norte or max(lons) / 1e6 < oeste or min(lons) / 1e6 >= este)


def tramos_en_nucleo(muestras, recorte):
    """[(indice_inicial, [indices...])] de los tramos contiguos de `muestras` ((d, lat, lon)) dentro del núcleo."""
    tramos = []
    for i, (_, lat, lon) in enumerate(muestras):
        if en_nucleo(lat, lon, recorte):
            if tramos and tramos[-1][0] + len(tramos[-1][1]) == i:
                tramos[-1][1].append(i)
            else:
                tramos.append((i, [i]))
    return tramos


def lineas_parcial(linea, altura, recorte):
    """Líneas `id  indice  cm,cm,…` de una vía de vias-<región>.tsv.gz dentro del núcleo del trozo (ninguna si no lo toca)."""
    id_via, puntos = leer_via(linea)
    if not puntos or not via_toca_recorte(puntos, recorte):
        return []
    pos = posiciones(puntos)
    res = []
    for inicio, indices in tramos_en_nucleo(pos, recorte):
        cm = [centimetros(altura(pos[i][1], pos[i][2])) for i in indices]
        res.append(f"{id_via}\t{inicio}\t{','.join(str(v) for v in cm)}\n")
    return res


def centimetros(h):
    return int(math.floor(h * 100 + 0.5))


def rellenar(n, parciales):
    """Lista de n alturas en cm con los tramos [(indice, 'cm,cm,…')] de los parciales; None donde ningún trozo midió."""
    cm = [None] * n
    for indice, texto in parciales:
        valores = texto.split(",")
        if indice < 0 or indice + len(valores) > n:
            raise ValueError(f"parcial fuera de rango: indice {indice}, {len(valores)} muestras, la vía tiene {n}")
        for k, v in enumerate(valores):
            cm[indice + k] = int(v)
    return cm


# --- Subcomandos ----------------------------------------------------------------------------------------------------


def cmd_etiquetas(pbf, destino):
    import osmium

    # `python -I` no pone la carpeta del script en sys.path.
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from vias import CLASES

    class Etiquetas(osmium.SimpleHandler):
        def __init__(self, salida):
            super().__init__()
            self.salida = salida
            self.vias = 0
            self.nodos = 0
            self.vados = {}
            self.vados_en_via = set()
            self.vados_descartados = 0

        def node(self, n):
            tipos = tipos_nodo(n.tags)
            if not tipos or not n.location.valid():
                return
            lat, lon = round(n.location.lat * 1e6), round(n.location.lon * 1e6)
            if "ford" in tipos:
                # Un vado solo avisa si es vértice de una vía circulable (CLASES): se decide en `way`, que va después.
                self.vados[n.id] = (lat, lon)
                tipos = [t for t in tipos if t != "ford"]
            for linea in lineas_nodo(lat, lon, tipos):
                self.salida.write(linea)
                self.nodos += 1

        def way(self, w):
            tags = w.tags
            if tags.get("highway") not in CLASES or tags.get("area") == "yes":
                return
            if self.vados:
                for ref in w.nodes:
                    if ref.ref in self.vados:
                        self.vados_en_via.add(ref.ref)
            campos = campos_via(tags)
            if campos is None:
                return
            self.salida.write("\t".join(["V", str(w.id)] + campos) + "\n")
            self.vias += 1

        def cerrar(self):
            """Escribe los vados que son vértice de una vía circulable (los de cauces y pistas se descartan)."""
            for id_nodo in sorted(self.vados_en_via):
                lat, lon = self.vados[id_nodo]
                for linea in lineas_nodo(lat, lon, ["ford"]):
                    self.salida.write(linea)
                    self.nodos += 1
            self.vados_descartados = len(self.vados) - len(self.vados_en_via)

    with open(destino, "w", encoding="utf-8", newline="\n") as salida:
        manejador = Etiquetas(salida)
        manejador.apply_file(pbf)
        manejador.cerrar()
    print(f"etiquetas: {manejador.vias} vías, {manejador.nodos} nodos ({manejador.vados_descartados} vados fuera de vías)")
    return 0


def cmd_perfil(vias_gz, vrt, etiquetas, destino, altura_min=300.0, altura_max=1600.0):
    from collections import OrderedDict

    import numpy as np
    from osgeo import gdal, osr

    gdal.UseExceptions()
    gdal.SetCacheMax(256 * 1024 * 1024)
    ds = gdal.Open(vrt)
    banda = ds.GetRasterBand(1)
    gt = ds.GetGeoTransform()
    if gt[2] != 0 or gt[4] != 0 or gt[1] <= 0 or gt[5] >= 0:
        print(f"::error::Geotransformada inesperada del MDT: {gt}", file=sys.stderr)
        return 1
    ancho, alto = ds.RasterXSize, ds.RasterYSize
    nodata = banda.GetNoDataValue()
    wgs84 = osr.SpatialReference()
    wgs84.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    if ds.GetProjection():  # el CRS del propio VRT: EPSG:25830 (península y Baleares) o EPSG:4083 (Canarias)
        utm.ImportFromWkt(ds.GetProjection())
    else:
        utm.ImportFromEPSG(25830)
    for s in (wgs84, utm):
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)  # lon/lat y este/norte
    transformacion = osr.CoordinateTransformation(wgs84, utm)

    lado = 256
    cache = OrderedDict()

    def bloque(bx, by):
        clave = (bx, by)
        b = cache.get(clave)
        if b is not None:
            cache.move_to_end(clave)
            return b
        x0, y0 = bx * lado, by * lado
        a = banda.ReadAsArray(x0, y0, min(lado, ancho - x0), min(lado, alto - y0)).astype(np.float32)
        valido = np.isfinite(a) & (a > ALTURA_MIN) & (a < ALTURA_MAX)
        if nodata is not None:
            valido &= a != nodata
        b = np.where(valido, a, np.float32(0.0))
        cache[clave] = b
        if len(cache) > 512:
            cache.popitem(last=False)
        return b

    def pixel(c, f):
        if c < 0 or f < 0 or c >= ancho or f >= alto:
            return 0.0
        return bloque(c // lado, f // lado).item(f % lado, c % lado)

    estado = {"fuera": 0, "maxima": -1e9}

    def altura(lat, lon):
        x, y, _ = transformacion.TransformPoint(lon, lat)
        col = (x - gt[0]) / gt[1]
        fila = (y - gt[3]) / gt[5]
        if not (0 <= col < ancho and 0 <= fila < alto):
            estado["fuera"] += 1
            return 0.0
        h = bilineal(pixel, col, fila)
        if h > estado["maxima"]:
            estado["maxima"] = h
        return h

    with open(etiquetas, encoding="utf-8") as f:
        lineas_etiquetas = f.readlines()
    estructuras = ids_estructuras(lineas_etiquetas)

    vias = muestras = 0
    with gzip.open(destino, "wt", encoding="utf-8", newline="\n", compresslevel=9) as salida:
        salida.write(CABECERA + "\n")
        for linea in lineas_etiquetas:
            salida.write(linea if linea.endswith("\n") else linea + "\n")
        with gzip.open(vias_gz, "rt", encoding="utf-8") as entrada:
            for linea in entrada:
                if linea.startswith("#") or not linea.strip():
                    continue
                id_via, puntos = leer_via(linea)
                distancias, alturas = muestrear(puntos, altura)
                if id_via in estructuras:
                    alturas = aplanar_puente(distancias, alturas)
                salida.write(f"P\t{id_via}\t{int(PASO)}\t{codificar_delta(alturas)}\n")
                vias += 1
                muestras += len(alturas)
    megas = os.path.getsize(destino) / 1e6
    print(
        f"perfil: {vias} vías, {muestras} muestras, {megas:.1f} MB; altura máxima {estado['maxima']:.1f} m; "
        f"muestras fuera del MDT (a 0): {estado['fuera']}")
    if vias == 0 or muestras == 0:
        print("::error::No se ha generado ningún perfil", file=sys.stderr)
        return 1
    # Sanidad: Mallorca tiene carreteras a más de 800 m y ninguna por encima de 1600 m. Un CRS mal puesto da 0 o basura.
    # Otras regiones pasan su propio rango (--altura-min/--altura-max): la altura máxima de sus carreteras debe caer en él.
    if estado["fuera"] > 0.05 * muestras or not altura_min <= estado["maxima"] <= altura_max:
        print(f"::error::El perfil no es creíble (muestras fuera del MDT o altura máxima fuera de {altura_min:g}-{altura_max:g} m)",
              file=sys.stderr)
        return 1
    return 0


def _muestreador(vrt, altura_max_valida):
    """(altura(lat, lon), estado) sobre un VRT del MDT05: misma lectura que `cmd_perfil` (bilineal, mar y sin dato = 0)."""
    from collections import OrderedDict

    import numpy as np
    from osgeo import gdal, osr

    gdal.UseExceptions()
    gdal.SetCacheMax(256 * 1024 * 1024)
    ds = gdal.Open(vrt)
    banda = ds.GetRasterBand(1)
    gt = ds.GetGeoTransform()
    if gt[2] != 0 or gt[4] != 0 or gt[1] <= 0 or gt[5] >= 0:
        raise ValueError(f"Geotransformada inesperada del MDT: {gt}")
    ancho, alto = ds.RasterXSize, ds.RasterYSize
    nodata = banda.GetNoDataValue()
    wgs84 = osr.SpatialReference()
    wgs84.ImportFromEPSG(4326)
    utm = osr.SpatialReference()
    if ds.GetProjection():  # el CRS del propio VRT: EPSG:25830 (península y Baleares) o EPSG:4083 (Canarias)
        utm.ImportFromWkt(ds.GetProjection())
    else:
        utm.ImportFromEPSG(25830)
    for sr in (wgs84, utm):
        sr.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)  # lon/lat y este/norte
    transformacion = osr.CoordinateTransformation(wgs84, utm)

    lado = 256
    cache = OrderedDict()

    def bloque(bx, by):
        clave = (bx, by)
        b = cache.get(clave)
        if b is not None:
            cache.move_to_end(clave)
            return b
        x0, y0 = bx * lado, by * lado
        a = banda.ReadAsArray(x0, y0, min(lado, ancho - x0), min(lado, alto - y0)).astype(np.float32)
        valido = np.isfinite(a) & (a > ALTURA_MIN) & (a < altura_max_valida)
        if nodata is not None:
            valido &= a != nodata
        b = np.where(valido, a, np.float32(0.0))
        cache[clave] = b
        if len(cache) > 512:
            cache.popitem(last=False)
        return b

    def pixel(c, f):
        if c < 0 or f < 0 or c >= ancho or f >= alto:
            return 0.0
        return bloque(c // lado, f // lado).item(f % lado, c % lado)

    estado = {"fuera": 0, "maxima": -1e9}

    def altura(lat, lon):
        x, y, _ = transformacion.TransformPoint(lon, lat)
        col = (x - gt[0]) / gt[1]
        fila = (y - gt[3]) / gt[5]
        if not (0 <= col < ancho and 0 <= fila < alto):
            estado["fuera"] += 1
            return 0.0
        h = bilineal(pixel, col, fila)
        if h > estado["maxima"]:
            estado["maxima"] = h
        return h

    estado["ds"] = ds  # la banda no mantiene vivo el dataset: sin esta referencia GDAL lo cierra al salir
    return altura, estado


def cmd_perfil_parcial(vias_gz, vrt, recorte, destino, altura_max_valida=ALTURA_MAX):
    altura, estado = _muestreador(vrt, altura_max_valida)
    vias = muestras = 0
    with gzip.open(destino, "wt", encoding="utf-8", newline="\n", compresslevel=6) as salida:
        salida.write(CABECERA_PARCIAL + "\n")
        with gzip.open(vias_gz, "rt", encoding="utf-8") as entrada:
            for linea in entrada:
                if linea.startswith("#") or not linea.strip():
                    continue
                lineas = lineas_parcial(linea, altura, recorte)
                for texto in lineas:
                    salida.write(texto)
                    muestras += texto.count(",") + 1
                vias += 1 if lineas else 0
    print(f"perfil parcial: {vias} vías, {muestras} muestras; altura máxima {estado['maxima']:.1f} m; "
          f"muestras fuera del MDT (a 0): {estado['fuera']}")
    return 0


def cmd_perfil_unir(vias_gz, etiquetas, destino, parciales, altura_min=300.0, altura_max=1600.0):
    por_via = {}
    for ruta in parciales:
        with gzip.open(ruta, "rt", encoding="utf-8") as f:
            for linea in f:
                if linea.startswith("#") or not linea.strip():
                    continue
                id_via, indice, texto = linea.rstrip("\n").split("\t")
                por_via.setdefault(id_via, []).append((int(indice), texto))
    with open(etiquetas, encoding="utf-8") as f:
        lineas_etiquetas = f.readlines()
    estructuras = ids_estructuras(lineas_etiquetas)

    vias = muestras = sin_medir = 0
    maxima = -1e9
    with gzip.open(destino, "wt", encoding="utf-8", newline="\n", compresslevel=9) as salida:
        salida.write(CABECERA + "\n")
        for linea in lineas_etiquetas:
            salida.write(linea if linea.endswith("\n") else linea + "\n")
        with gzip.open(vias_gz, "rt", encoding="utf-8") as entrada:
            for linea in entrada:
                if linea.startswith("#") or not linea.strip():
                    continue
                id_via, puntos = leer_via(linea)
                n = n_muestras(puntos)
                cm = rellenar(n, por_via.get(id_via, ()))
                sin_medir += sum(1 for v in cm if v is None)
                medidas = [v for v in cm if v is not None]
                if medidas:
                    maxima = max(maxima, max(medidas) / 100.0)
                alturas = [0.0 if v is None else v / 100.0 for v in cm]
                if id_via in estructuras:
                    alturas = aplanar_puente([d for d, _, _ in posiciones(puntos)], alturas)
                salida.write(f"P\t{id_via}\t{int(PASO)}\t{codificar_delta(alturas)}\n")
                vias += 1
                muestras += n
    megas = os.path.getsize(destino) / 1e6
    print(f"perfil: {vias} vías, {muestras} muestras, {megas:.1f} MB; altura máxima {maxima:.1f} m; "
          f"muestras sin medir (a 0): {sin_medir}")
    if vias == 0 or muestras == 0:
        print("::error::No se ha generado ningún perfil", file=sys.stderr)
        return 1
    # Las vías que asoman fuera de los trozos (el PBF de Geofabrik es algo mayor que el contorno) quedan a 0: hasta un 5 %.
    if sin_medir > 0.05 * muestras or not altura_min <= maxima <= altura_max:
        print(f"::error::El perfil no es creíble (muestras sin medir o altura máxima fuera de {altura_min:g}-{altura_max:g} m)",
              file=sys.stderr)
        return 1
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="orden", required=True)
    e = sub.add_parser("etiquetas", help="etiquetas de vías y nodos de OSM -> TSV temporal (pyosmium)")
    e.add_argument("pbf")
    e.add_argument("destino")
    f = sub.add_parser("perfil", help="perfil de altura de cada vía + etiquetas -> vias-notas-mallorca.tsv.gz (GDAL)")
    f.add_argument("vias")
    f.add_argument("vrt")
    f.add_argument("etiquetas")
    f.add_argument("destino")
    f.add_argument("--altura-min", type=float, default=300.0, help="mínimo creíble de la altura máxima de las vías (m)")
    f.add_argument("--altura-max", type=float, default=1600.0, help="máximo creíble de la altura máxima de las vías (m)")
    q = sub.add_parser("perfil-parcial", help="muestras de las vías dentro del núcleo de un trozo -> parcial (GDAL)")
    q.add_argument("vias")
    q.add_argument("vrt")
    q.add_argument("recorte", help="oeste,sur,este,norte del núcleo del trozo (grados)")
    q.add_argument("destino")
    q.add_argument("--altura-max-valida", type=float, default=ALTURA_MAX, help="alturas del MDT por encima de esto = sin dato")
    u = sub.add_parser("perfil-unir", help="une los parciales de los trozos -> vias-notas-<región>.tsv.gz (sin GDAL)")
    u.add_argument("vias")
    u.add_argument("etiquetas")
    u.add_argument("destino")
    u.add_argument("parciales", nargs="+")
    u.add_argument("--altura-min", type=float, default=300.0)
    u.add_argument("--altura-max", type=float, default=1600.0)
    a = p.parse_args()
    if a.orden == "etiquetas":
        return cmd_etiquetas(a.pbf, a.destino)
    if a.orden == "perfil-parcial":
        recorte = tuple(float(v) for v in a.recorte.split(","))
        if len(recorte) != 4:
            p.error("recorte: oeste,sur,este,norte")
        return cmd_perfil_parcial(a.vias, a.vrt, recorte, a.destino, a.altura_max_valida)
    if a.orden == "perfil-unir":
        return cmd_perfil_unir(a.vias, a.etiquetas, a.destino, a.parciales, a.altura_min, a.altura_max)
    return cmd_perfil(a.vias, a.vrt, a.etiquetas, a.destino, a.altura_min, a.altura_max)


if __name__ == "__main__":
    sys.exit(main())
