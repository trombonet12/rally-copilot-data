"""Rejilla de tramos compartidos de Mallorca: cada carretera con referencia cortada en celdas fijas, iguales para todos.

Uso:
  python -I scripts/rejilla.py --vias vias-mallorca.tsv.gz --pk pk-mallorca.tsv --pbf mallorca.osm.pbf \
      --salida rejilla-mallorca.tsv.gz [--previa rejilla-previa.tsv.gz] [--estado estado-previo.json] \
      [--estado-salida rejilla-estado.json] [--bbox oeste,sur,este,norte] [--solo ma-10,ma-15]

Entradas: las vías (vias.py), los hitos kilométricos (pk.py) y los lugares `place=*` del PBF (pyosmium; el import va
dentro de `leer_lugares`: las pruebas se ejecutan sin él). `--solo` genera solo esas carreteras (muestras y depuración).

Formato `rejilla-mallorca.tsv.gz` (v1), UTF-8, línea 1 `#rejilla-mallorca v1`, después una celda por línea, campos
separados por tabulador:
  id  ref  sentido  nombre  pkDesde  pkHasta  longitudM  huella  traza
- id: `es.07.<ref normalizada>.<c|d>.<nnn>`; ref normalizada = minúsculas, sin espacios, `Ma-10` -> `ma-10`, `Ma 1C` ->
  `ma-1c`, `PMV-820.2` -> `pmv-820-2` (las que no son letras-número no entran). nnn = índice de 3 dígitos, en sentido de marcha.
- ref: la carretera tal como la escribe OSM («Ma-10»). sentido: `C` (punto kilométrico creciente) o `D` (decreciente).
- nombre: «Ma-10 · Deià → Sóller» (núcleo o cruce más cercano a cada extremo, en sentido de marcha).
- pkDesde / pkHasta: km con 1 decimal (punto decimal) en el inicio y el fin de la celda **en sentido de marcha** (en D,
  pkDesde > pkHasta); vacío si la carretera no tiene hitos suficientes. longitudM: entero.
- huella: 12 hex del SHA-256 de la traza simplificada (Douglas-Peucker 5 m) redondeada a 5 decimales, como el texto
  `lat,lon;lat,lon;…` (5 decimales, punto decimal). Cambia solo si la geometría cambia de verdad.
- traza: esa misma traza simplificada como polyline de Google con precisión 1e6 (la de `Polyline6` de la app), en sentido
  de marcha.

Reglas de corte (por carretera y cadena continua de vías): corte en cada cruce con otra carretera con referencia (no
cuentan los tramos que van juntos con ella ni los pasos a distinto nivel sin nodo común; una rotonda cuenta si otra
carretera con ref entra en ella) y donde pasa a menos de 250 m (400 m si es `town`/`city`) de un `place=village|town|city`;
se funden las celdas de < 1 km con la vecina más corta; después, las de > 8 km se parten en partes iguales. Una cadena
suelta de < 300 m se descarta. C y D comparten corte en las vías de doble sentido; una calzada separada (`oneway`) solo
tiene el sentido en que se circula.

Herencia: con `--previa` (la rejilla de la release anterior), una celda nueva cuya geometría coincide con una anterior de
la misma carretera y sentido (≥ 90 % de la longitud de cada una a ≤ 20 m de la otra) conserva su id; el resto recibe un
índice nuevo, mayor que todos los que se han usado nunca. El archivo de estado (`--estado` / `--estado-salida`, JSON)
guarda por `<ref>.<c|d>` el índice máximo emitido y los retirados; así un índice retirado no se reutiliza jamás.
Datos © OpenStreetMap contributors (ODbL).
"""

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import sys
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field

CABECERA = "#rejilla-mallorca v1"
REGION = "es.07"
BBOX = (2.30, 39.26, 3.50, 39.97)  # oeste, sur, este, norte
RADIO = 6371000.0
KY = math.radians(1.0) * RADIO / 1e6  # metros por unidad de lat_e6
KX = KY * math.cos(math.radians(39.6))  # metros por unidad de lon_e6 (una sola latitud para toda la isla)

CELDA_MIN_M = 1000.0
CELDA_MAX_M = 8000.0
CADENA_MIN_M = 300.0
RADIO_NUCLEO_M = {"village": 250.0, "town": 400.0, "city": 400.0}
LUGARES_NOMBRE = ("city", "town", "village", "hamlet")
NOMBRE_MAX_M = 5000.0
NOMBRE_VENTAJA_LUGAR_M = 500.0  # un núcleo gana al cruce si no está más lejos que el cruce + esto
SIMPLIFICAR_M = 5.0
HERENCIA_RADIO_M = 20.0
HERENCIA_MIN = 0.9
CRUCE_DEDUP_M = 60.0
HITO_MAX_M = 40.0
PK_EXTRAPOLAR_M = 40000.0
MIN_CELDAS = 200  # una rejilla de Mallorca con menos celdas es un fallo del origen
ESTADO_VERSION = 1

ROTONDA = ("roundabout", "circular")
_REF = re.compile(r"^([a-z]+)-?(\d+[a-z]{0,2})(?:[-.](\d+))?$")


# --- Referencias ----------------------------------------------------------------------------------------------------


def normalizar_refs(texto: str | None) -> list[tuple[str, str]]:
    """«Ma-11;Ma-10» -> [('ma-11', 'Ma-11'), ('ma-10', 'Ma-10')]: (ref normalizada, ref como la escribe OSM).

    Separadores `;` y `,`. Lo que no es «letras + número» (`R.Mh1`, `RM`, `Camí de Cavalls`) se descarta.
    """
    if not texto:
        return []
    res: list[tuple[str, str]] = []
    for parte in re.split(r"[;,]", texto):
        crudo = " ".join(parte.split())
        m = _REF.match(crudo.lower().replace(" ", "").replace("_", "-"))
        if not m:
            continue
        norm = f"{m.group(1)}-{m.group(2)}" + (f"-{m.group(3)}" if m.group(3) else "")
        if norm not in [r[0] for r in res]:
            res.append((norm, crudo))
    return res


def clave_ref(ref: str):
    """Orden natural: ma-2 antes que ma-10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", ref)]


# --- Geometría (puntos = (lat_e6, lon_e6) enteros) ------------------------------------------------------------------


def dist_m(a, b) -> float:
    return math.hypot((b[0] - a[0]) * KY, (b[1] - a[1]) * KX)


def acumuladas(pts) -> list[float]:
    ac = [0.0]
    for a, b in zip(pts, pts[1:]):
        ac.append(ac[-1] + dist_m(a, b))
    return ac


def largo_m(pts) -> float:
    return acumuladas(pts)[-1] if len(pts) > 1 else 0.0


def punto_en(pts, ac, s):
    """Punto (enteros) a la distancia `s` m del inicio de la polilínea."""
    i = min(max(bisect_right(ac, s) - 1, 0), len(pts) - 2)
    largo = ac[i + 1] - ac[i]
    t = 0.0 if largo <= 0 else min(1.0, max(0.0, (s - ac[i]) / largo))
    a, b = pts[i], pts[i + 1]
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t))


def recortar(pts, ac, s0, s1):
    """Trozo de la polilínea entre las distancias s0 y s1 (extremos interpolados)."""
    res = [punto_en(pts, ac, s0)]
    for i in range(bisect_right(ac, s0), len(pts)):
        if ac[i] >= s1:
            break
        if ac[i] > s0:
            res.append(pts[i])
    res.append(punto_en(pts, ac, s1))
    limpio = [res[0]]
    for p in res[1:]:
        if p != limpio[-1]:
            limpio.append(p)
    return limpio


def proyectar(pts, ac, p):
    """(distancia_m, s) del punto de la polilínea más cercano a `p`."""
    mejor = (float("inf"), 0.0)
    px, py = p[1] * KX, p[0] * KY
    for i in range(len(pts) - 1):
        ax, ay = pts[i][1] * KX, pts[i][0] * KY
        bx, by = pts[i + 1][1] * KX, pts[i + 1][0] * KY
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 <= 0 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        d = math.hypot(px - (ax + dx * t), py - (ay + dy * t))
        if d < mejor[0]:
            mejor = (d, ac[i] + t * (ac[i + 1] - ac[i]))
    return mejor


def _dist_segmento(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 <= 0 else min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + dx * t), py - (ay + dy * t))


def simplificar(pts, tolerancia_m: float = SIMPLIFICAR_M):
    """Douglas-Peucker (iterativo) sobre la polilínea; conserva siempre el primer y el último punto."""
    n = len(pts)
    if n <= 2:
        return list(pts)
    xy = [(p[1] * KX, p[0] * KY) for p in pts]
    keep = [False] * n
    keep[0] = keep[-1] = True
    pila = [(0, n - 1)]
    while pila:
        i, j = pila.pop()
        mejor, k = -1.0, -1
        ax, ay = xy[i]
        bx, by = xy[j]
        for m in range(i + 1, j):
            d = _dist_segmento(xy[m][0], xy[m][1], ax, ay, bx, by)
            if d > mejor:
                mejor, k = d, m
        if mejor > tolerancia_m:
            keep[k] = True
            pila.append((i, k))
            pila.append((k, j))
    return [p for p, mantener in zip(pts, keep) if mantener]


def _redondear_5(v: int) -> str:
    """Entero en millonésimas -> texto con 5 decimales (mitad hacia arriba, sin pasar por float)."""
    r = (abs(v) + 5) // 10
    return ("-" if v < 0 and r else "") + f"{r // 100000}.{r % 100000:05d}"


def huella(pts) -> str:
    """12 hex del SHA-256 de la traza (ya simplificada) con las coordenadas a 5 decimales."""
    texto = ";".join(f"{_redondear_5(p[0])},{_redondear_5(p[1])}" for p in pts)
    return hashlib.sha256(texto.encode("ascii")).hexdigest()[:12]


def codificar_polyline(pts) -> str:
    """Polyline de Google con precisión 1e6; los puntos ya son enteros en millonésimas de grado."""
    sb = []
    plat = plon = 0
    for lat, lon in pts:
        for delta in (lat - plat, lon - plon):
            v = ~(delta << 1) if delta < 0 else delta << 1
            while v >= 0x20:
                sb.append(chr(((v & 0x1F) | 0x20) + 63))
                v >>= 5
            sb.append(chr(v + 63))
        plat, plon = lat, lon
    return "".join(sb)


def decodificar_polyline(texto: str):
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
        pts.append((lat, lon))
    return pts


# --- Entradas -------------------------------------------------------------------------------------------------------


@dataclass
class Via:
    id: str
    highway: str
    oneway: str
    junction: str
    refs: list[str]  # normalizadas
    puntos: list[tuple[int, int]]


@dataclass
class Lugar:
    nombre: str
    tipo: str
    lat: int
    lon: int


def en_bbox(p, bbox) -> bool:
    return bbox[1] <= p[0] / 1e6 <= bbox[3] and bbox[0] <= p[1] / 1e6 <= bbox[2]


def leer_vias(ruta: str, bbox=None) -> tuple[list[Via], dict[str, str]]:
    """Vías de vias-mallorca.tsv.gz y, por ref normalizada, cómo la escribe OSM (la más frecuente)."""
    vias: list[Via] = []
    escrituras: dict[str, Counter] = defaultdict(Counter)
    with gzip.open(ruta, "rt", encoding="utf-8") as f:
        for linea in f:
            if linea.startswith("#") or not linea.strip():
                continue
            c = linea.rstrip("\n").split("\t")
            if len(c) < 9:
                continue
            puntos = []
            for t in c[-1].split(";"):
                lat, lon = t.split(",")
                puntos.append((int(lat), int(lon)))
            if len(puntos) < 2 or (bbox is not None and not en_bbox(puntos[0], bbox)):
                continue
            refs = []
            for norm, crudo in normalizar_refs(c[6]):
                refs.append(norm)
                escrituras[norm][crudo] += 1
            junction = c[8] if len(c) >= 13 else ""
            vias.append(Via(c[0], c[1], c[5], junction, refs, puntos))
    display = {r: sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] for r, cnt in escrituras.items()}
    return vias, display


def leer_pk(ruta: str, bbox=None) -> dict[str, list[tuple[float, tuple[int, int]]]]:
    """pk-mallorca.tsv -> {ref normalizada: [(km, (lat_e6, lon_e6))]}."""
    hitos: dict[str, list] = defaultdict(list)
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            if linea.startswith("#") or not linea.strip():
                continue
            c = linea.rstrip("\n").split("\t")
            if len(c) < 4:
                continue
            p = (round(float(c[2]) * 1e6), round(float(c[3]) * 1e6))
            if bbox is not None and not en_bbox(p, bbox):
                continue
            for norm, _ in normalizar_refs(c[0]):
                hitos[norm].append((float(c[1]), p))
    return hitos


def leer_lugares(pbf: str) -> list[Lugar]:
    """Nodos `place` = city/town/village/hamlet con nombre."""
    import osmium  # noqa: PLC0415  (import diferido: las pruebas no lo necesitan)

    lugares: list[Lugar] = []

    class Lugares(osmium.SimpleHandler):
        def node(self, n):
            tipo = n.tags.get("place")
            nombre = n.tags.get("name")
            if tipo in LUGARES_NOMBRE and nombre and n.location.valid():
                nombre = " ".join(nombre.replace("\t", " ").split())
                lugares.append(Lugar(nombre, tipo, round(n.location.lat * 1e6), round(n.location.lon * 1e6)))

    Lugares().apply_file(pbf)
    return lugares


# --- Red: cruces, rotondas y cadenas ---------------------------------------------------------------------------------


class Red:
    """Índices globales de todas las vías con referencia (para los cruces) y de las rotondas."""

    def __init__(self, vias: list[Via]):
        self.por_ref: dict[str, list[Via]] = defaultdict(list)  # circulables de la carretera (sin link ni rotonda)
        self.adj: dict[str, dict] = defaultdict(lambda: defaultdict(set))  # ref -> coord -> vecinos
        self.refs_en: dict = defaultdict(set)  # coord -> refs
        padre: dict = {}
        rotondas = [v for v in vias if v.junction in ROTONDA]

        def raiz(x):
            while padre[x] != x:
                padre[x] = padre[padre[x]]
                x = padre[x]
            return x

        for v in rotondas:
            for p in v.puntos:
                padre.setdefault(p, p)
            for p in v.puntos[1:]:
                a, b = raiz(v.puntos[0]), raiz(p)
                if a != b:
                    padre[a] = b
        self.cluster: dict = {}
        ids: dict = {}
        for p in sorted(padre):
            self.cluster[p] = ids.setdefault(raiz(p), len(ids))
        self.sig: dict = defaultdict(list)  # coord de rotonda -> siguientes coords en el sentido de circulación
        for v in rotondas:
            pts = v.puntos if v.oneway != "-1" else v.puntos[::-1]
            for a, b in zip(pts, pts[1:]):
                self.sig[a].append(b)
        self.entradas: dict = defaultdict(lambda: defaultdict(set))  # cluster -> ref -> coords de entrada
        for v in vias:
            if not v.refs:
                continue
            for ref in v.refs:
                if v.junction not in ROTONDA and not v.highway.endswith("_link"):
                    self.por_ref[ref].append(v)
                adj = self.adj[ref]
                for p in v.puntos:
                    self.refs_en[p].add(ref)
                    adj[p]  # noqa: B018  (crea la entrada)
                    if p in self.cluster and v.junction not in ROTONDA:
                        self.entradas[self.cluster[p]][ref].add(p)
                for a, b in zip(v.puntos, v.puntos[1:]):
                    adj[a].add(b)
                    adj[b].add(a)

    def nodo(self, p):
        """Identificador de nodo para unir cadenas: toda una rotonda es un solo nodo."""
        return ("R", self.cluster[p]) if p in self.cluster else p

    def arco(self, a, b):
        """Camino de a a b por la rotonda en el sentido de circulación (o la recta si no hay camino)."""
        previo = {a: None}
        cola = deque([a])
        while cola:
            x = cola.popleft()
            if x == b:
                break
            for y in self.sig.get(x, ()):
                if y not in previo:
                    previo[y] = x
                    cola.append(y)
        if b not in previo:
            return [a, b]
        ruta = []
        x = b
        while x is not None:
            ruta.append(x)
            x = previo[x]
        return ruta[::-1]

    def cruces(self, ref: str, p, vecinos: set) -> list[str]:
        """Otras carreteras que cruzan a `ref` en el vértice p (vecinos = vértices contiguos de la cadena de ref)."""
        otras = []
        if p in self.cluster:
            ents = self.entradas[self.cluster[p]]
            propias = ents.get(ref, set())
            if p not in propias:
                return otras
            for otra in sorted(ents):
                if otra != ref and not ents[otra] <= propias:
                    otras.append(otra)
            return otras
        for otra in sorted(self.refs_en.get(p, ())):
            if otra != ref and not self.adj[otra][p] <= vecinos:
                otras.append(otra)
        return otras


def sentidos(v: Via) -> tuple[bool, bool]:
    """(permite el sentido de dibujo de la vía, permite el contrario)."""
    o = v.oneway.lower()
    if o in ("yes", "true", "1"):
        return True, False
    if o == "-1":
        return False, True
    if o in ("no", "false", "0"):
        return True, True
    if v.highway == "motorway":
        return True, False
    return True, True


@dataclass
class Cadena:
    pts: list
    unica: bool  # calzada de un solo sentido (se circula de pts[0] a pts[-1])
    r: int = 0  # +1 si el punto kilométrico crece en el sentido de pts; -1 si decrece
    comp: int = -1
    ini: object = None
    fin: object = None


def cadenas_de_ref(red: Red, ref: str) -> list[Cadena]:
    """Cadenas continuas de vías de `ref`: se cortan en bifurcaciones, finales y cambios de sentido único."""
    aristas: dict = {}  # (a, b) con a < b -> [permite a->b, permite b->a]
    for v in red.por_ref[ref]:
        fw, bw = sentidos(v)
        for a, b in zip(v.puntos, v.puntos[1:]):
            if a == b:
                continue
            clave, par = ((a, b), [fw, bw]) if a < b else ((b, a), [bw, fw])
            e = aristas.setdefault(clave, [False, False])
            e[0] |= par[0]
            e[1] |= par[1]
    geo: dict = {}  # (a, b) -> puntos de a a b
    for (a, b) in aristas:
        geo[(a, b)] = [a, b]
        geo[(b, a)] = [b, a]
    entradas: dict = defaultdict(set)
    for a, b in aristas:
        for p in (a, b):
            if p in red.cluster:
                entradas[red.cluster[p]].add(p)
    for cid in sorted(entradas):
        if len(entradas[cid]) != 2:
            continue
        e1, e2 = sorted(entradas[cid])
        if (e1, e2) in aristas:
            continue
        aristas[(e1, e2)] = [True, True]
        geo[(e1, e2)] = red.arco(e1, e2)
        geo[(e2, e1)] = red.arco(e2, e1)
    vecinos: dict = defaultdict(list)
    for a, b in sorted(aristas):
        vecinos[a].append(b)
        vecinos[b].append(a)

    def permite(a, b) -> bool:
        return aristas[(a, b)][0] if a < b else aristas[(b, a)][1]

    def interior(n) -> bool:
        if len(vecinos[n]) != 2:
            return False
        p, q = vecinos[n]
        if not (permite(p, n) == permite(n, q) and permite(q, n) == permite(n, p)):
            return False
        if not (permite(p, n) and permite(n, p)):  # calzada de un solo sentido: un giro de vuelta atrás separa cadenas
            ax, ay = (p[1] - n[1]) * KX, (p[0] - n[0]) * KY
            bx, by = (q[1] - n[1]) * KX, (q[0] - n[0]) * KY
            norma = math.hypot(ax, ay) * math.hypot(bx, by)
            if norma > 0 and (ax * bx + ay * by) / norma > 0.5:
                return False
        return True

    usadas: set = set()
    cadenas: list[Cadena] = []

    def recorrer(inicio, segundo) -> None:
        nodos = [inicio, segundo]
        usadas.add(frozenset((inicio, segundo)))
        while interior(nodos[-1]) and nodos[-1] != nodos[0]:
            a, b = nodos[-2], nodos[-1]
            nxt = next(x for x in vecinos[b] if x != a) if len(set(vecinos[b])) == 2 else None
            if nxt is None or frozenset((b, nxt)) in usadas:
                break
            usadas.add(frozenset((b, nxt)))
            nodos.append(nxt)
        pts = list(geo[(nodos[0], nodos[1])])
        for a, b in zip(nodos[1:], nodos[2:]):
            pts.extend(geo[(a, b)][1:])
        ida = all(permite(a, b) for a, b in zip(nodos, nodos[1:]))
        vuelta = all(permite(b, a) for a, b in zip(nodos, nodos[1:]))
        if vuelta and not ida:
            pts.reverse()
        cadenas.append(Cadena(pts, unica=(ida != vuelta) and (ida or vuelta)))

    for n in sorted(vecinos):
        if interior(n):
            continue
        for m in vecinos[n]:
            if frozenset((n, m)) not in usadas:
                recorrer(n, m)
    for n in sorted(vecinos):  # lo que queda son ciclos cerrados
        for m in vecinos[n]:
            if frozenset((n, m)) not in usadas:
                recorrer(n, m)
    for c in cadenas:
        c.ini, c.fin = red.nodo(c.pts[0]), red.nodo(c.pts[-1])
    return cadenas


def _hacia_dentro(c: Cadena, x) -> tuple[float, float]:
    """Vector (m) desde el extremo de la cadena en el nodo x hacia el interior de la cadena (a ~60 m)."""
    ac = acumuladas(c.pts)
    if c.ini == x:
        a, b = c.pts[0], punto_en(c.pts, ac, min(60.0, ac[-1]))
    else:
        a, b = c.pts[-1], punto_en(c.pts, ac, max(0.0, ac[-1] - 60.0))
    return (b[0] - a[0]) * KY, (b[1] - a[1]) * KX


def coseno_hacia_dentro(ci: Cadena, cj: Cadena, x) -> float:
    """Coseno del ángulo entre las dos cadenas vistas desde el nodo x (-1: una recta; 1: van por el mismo lado)."""
    (ay, ax), (by, bx) = _hacia_dentro(ci, x), _hacia_dentro(cj, x)
    n = math.hypot(ax, ay) * math.hypot(bx, by)
    return 0.0 if n == 0 else (ax * bx + ay * by) / n


def orientar(red: Red, cadenas: list[Cadena]) -> None:
    """Asigna componente (`comp`), sentido de la carretera (`r`) y posición `u` por nodo a las cadenas de una ref.

    La orientación sale de la conectividad (hacia el este en la cadena de arranque) y se propaga por los nodos
    compartidos; después `aplicar_pk` la invierte por componente si el punto kilométrico decrece.
    """
    por_nodo: dict = defaultdict(list)
    for i, c in enumerate(cadenas):
        por_nodo[c.ini].append(i)
        por_nodo[c.fin].append(i)
    pendiente = set(range(len(cadenas)))
    comp = 0
    while pendiente:
        arranque = max(sorted(pendiente), key=lambda i: largo_m(cadenas[i].pts))
        a = cadenas[arranque]
        este = (a.pts[-1][1], a.pts[-1][0]) > (a.pts[0][1], a.pts[0][0])
        a.r = 1 if este else -1
        a.comp = comp
        cola = deque([arranque])
        pendiente.discard(arranque)
        while cola:
            i = cola.popleft()
            ci = cadenas[i]
            for x in {ci.ini, ci.fin}:
                aqui = set(por_nodo[x])
                llega = (x == ci.fin and ci.r == 1) or (x == ci.ini and ci.r == -1)
                for j in sorted(aqui):
                    cj = cadenas[j]
                    if cj.comp >= 0:
                        continue
                    if ci.unica and cj.unica:
                        # Dos calzadas separadas: ¿una sigue a la otra o van en sentidos contrarios? Lo dice la geometría.
                        coseno = coseno_hacia_dentro(ci, cj, x)
                        sigue = (ci.fin == x and cj.ini == x) or (ci.ini == x and cj.fin == x)
                        if sigue and coseno <= 0.5:  # la calzada continúa (si no, es el cambio de sentido al final)
                            cj.r = ci.r
                        elif sigue or coseno <= -0.5:  # vuelta atrás (final de autovía) o dos mitades de una recta
                            cj.r = -ci.r
                        else:
                            continue
                    elif llega:  # la carretera sale de x por j
                        cj.r = 1 if x == cj.ini else -1
                    else:  # la carretera llega a x por j
                        cj.r = 1 if x == cj.fin else -1
                    cj.comp = comp
                    pendiente.discard(j)
                    cola.append(j)
        comp += 1


def potenciales(cadenas: list[Cadena]) -> dict:
    """Posición u (m) de cada nodo a lo largo de la carretera, por componente (crece con el sentido de la carretera)."""
    u: dict = {}
    por_nodo: dict = defaultdict(list)
    for i, c in enumerate(cadenas):
        por_nodo[c.ini].append(i)
        por_nodo[c.fin].append(i)
    largos = [largo_m(c.pts) for c in cadenas]
    hecho = set()
    for arranque in range(len(cadenas)):
        if arranque in hecho:
            continue
        c = cadenas[arranque]
        u[c.ini if c.r == 1 else c.fin] = 0.0
        cola = deque([arranque])
        hecho.add(arranque)
        while cola:
            i = cola.popleft()
            ci = cadenas[i]
            antes, despues = (ci.ini, ci.fin) if ci.r == 1 else (ci.fin, ci.ini)
            if antes in u and despues not in u:
                u[despues] = u[antes] + largos[i]
            elif despues in u and antes not in u:
                u[antes] = u[despues] - largos[i]
            for x in (ci.ini, ci.fin):
                for j in por_nodo[x]:
                    if j not in hecho:
                        hecho.add(j)
                        cj = cadenas[j]
                        # un extremo de j ya tiene u (x); la rama propia la propaga al sacarla de la cola
                        cola.append(j)
    return u


def pos_en(c: Cadena, u: dict, s: float) -> float:
    """Posición a lo largo de la carretera del punto a `s` m del inicio de la cadena (`pts[0]`)."""
    return u.get(c.ini, 0.0) + c.r * s


class FuncionPK:
    """Punto kilométrico (km) en función de la posición u (m): interpolación lineal por tramos entre los hitos.

    Fuera del primer y último hito se extrapola con la pendiente del extremo, acotada a 0,9–1,1 km por km (el km de una
    carretera casi coincide con su longitud); más allá de PK_EXTRAPOLAR_M no se da valor.
    """

    def __init__(self, pares: list[tuple[float, float]]):
        self.pares = pares  # (u_m, km) con u y km estrictamente crecientes

    def __call__(self, u: float) -> float | None:
        p = self.pares
        if u < p[0][0] - PK_EXTRAPOLAR_M or u > p[-1][0] + PK_EXTRAPOLAR_M:
            return None
        if u < p[0][0] or u > p[-1][0]:
            (u0, k0), (u1, k1) = (p[0], p[1]) if u < p[0][0] else (p[-2], p[-1])
            pendiente = min(1.1e-3, max(0.9e-3, (k1 - k0) / (u1 - u0)))
            ref_u, ref_k = (p[0] if u < p[0][0] else p[-1])
            return max(0.0, ref_k + pendiente * (u - ref_u))
        i = bisect_right([x[0] for x in p], u)
        i = min(max(i, 1), len(p) - 1)
        (u0, k0), (u1, k1) = p[i - 1], p[i]
        return k0 + (k1 - k0) * (u - u0) / (u1 - u0)


def aplicar_pk(cadenas: list[Cadena], u: dict, hitos: list) -> dict[int, FuncionPK | None]:
    """Invierte las componentes cuyo km decrece y devuelve la función PK de cada componente (None sin hitos suficientes)."""
    ncomp = max((c.comp for c in cadenas), default=-1) + 1
    indices = [(c, acumuladas(c.pts), _caja(c.pts)) for c in cadenas] if hitos else []
    margen_lat, margen_lon = HITO_MAX_M / KY, HITO_MAX_M / KX
    pares: dict[int, list] = defaultdict(list)
    for km, p in hitos:
        mejor = None
        for c, ac, caja in indices:
            if not (caja[0] - margen_lat <= p[0] <= caja[2] + margen_lat
                    and caja[1] - margen_lon <= p[1] <= caja[3] + margen_lon):
                continue
            d, s = proyectar(c.pts, ac, p)
            if d <= HITO_MAX_M and (mejor is None or d < mejor[0]):
                mejor = (d, c, s)
        if mejor is not None:
            _, c, s = mejor
            pares[c.comp].append((pos_en(c, u, s), km))
    funciones: dict[int, FuncionPK | None] = {}
    for comp in range(ncomp):
        lista = sorted(pares.get(comp, []))
        if len(lista) >= 2:
            n = len(lista)
            mu = sum(x for x, _ in lista) / n
            mk = sum(k for _, k in lista) / n
            cov = sum((x - mu) * (k - mk) for x, k in lista)
            if cov < 0:  # el km decrece con la posición: se invierte la componente
                for c in cadenas:
                    if c.comp == comp:
                        c.r = -c.r
                for nodo in {c.ini for c in cadenas if c.comp == comp} | {c.fin for c in cadenas if c.comp == comp}:
                    u[nodo] = -u[nodo]
                lista = sorted((-x, k) for x, k in lista)
            monotona: list[tuple[float, float]] = []
            for x, k in lista:
                if not monotona or (x > monotona[-1][0] and k > monotona[-1][1]):
                    monotona.append((x, k))
            funciones[comp] = FuncionPK(monotona) if len(monotona) >= 2 else None
        else:
            funciones[comp] = None
    return funciones


# --- Celdas ---------------------------------------------------------------------------------------------------------


@dataclass
class Celda:
    ref: str
    ref_osm: str
    sentido: str  # 'c' o 'd'
    nombre: str
    pk_desde: float | None
    pk_hasta: float | None
    longitud_m: int
    puntos: list = field(repr=False)  # traza simplificada, en sentido de marcha
    huella: str
    orden: tuple
    id: str = ""


def cortes_de_cadena(
    red: Red, ref: str, pts: list, ac: list[float], lugares: list[Lugar]
) -> tuple[list[float], list[tuple[tuple, str]]]:
    """(cortes s, cruces [(punto, ref)]) de una cadena: cruces con otras carreteras y núcleos por los que pasa."""
    cortes: list[float] = []
    cruces: list[tuple[tuple, str]] = []
    n = len(pts)
    ultimo = None
    for i, p in enumerate(pts):
        vec = set()
        if i > 0:
            vec.add(pts[i - 1])
        if i < n - 1:
            vec.add(pts[i + 1])
        otras = red.cruces(ref, p, vec)
        if not otras:
            continue
        if ultimo is not None and dist_m(ultimo, p) < CRUCE_DEDUP_M:
            continue
        ultimo = p
        cortes.append(ac[i])
        cruces.append((p, otras[0]))
    lat0, lat1 = min(q[0] for q in pts), max(q[0] for q in pts)
    lon0, lon1 = min(q[1] for q in pts), max(q[1] for q in pts)
    for lg in lugares:
        radio = RADIO_NUCLEO_M.get(lg.tipo)
        if radio is None:
            continue
        m_lat, m_lon = radio / KY, radio / KX
        if not (lat0 - m_lat <= lg.lat <= lat1 + m_lat and lon0 - m_lon <= lg.lon <= lon1 + m_lon):
            continue
        d, s = proyectar(pts, ac, (lg.lat, lg.lon))
        if d <= radio:
            cortes.append(s)
    return cortes, cruces


def cortar_en_celdas(largo: float, cortes: list[float]) -> list[tuple[float, float]]:
    """Intervalos (s0, s1) tras fundir los de < 1 km con la vecina más corta y partir en iguales los de > 8 km."""
    bordes = sorted({0.0, largo, *[round(s, 1) for s in cortes if 0.0 < s < largo]})
    celdas = [(a, b) for a, b in zip(bordes, bordes[1:]) if b - a > 0]
    while len(celdas) > 1:
        i = min(range(len(celdas)), key=lambda k: (celdas[k][1] - celdas[k][0], k))
        if celdas[i][1] - celdas[i][0] >= CELDA_MIN_M:
            break
        if i == 0:
            j = 1
        elif i == len(celdas) - 1:
            j = i - 1
        else:
            largo_prev = celdas[i - 1][1] - celdas[i - 1][0]
            largo_sig = celdas[i + 1][1] - celdas[i + 1][0]
            j = i - 1 if largo_prev <= largo_sig else i + 1
        a, b = sorted((i, j))
        celdas[a:b + 1] = [(celdas[a][0], celdas[b][1])]
    res: list[tuple[float, float]] = []
    for a, b in celdas:
        partes = max(1, math.ceil((b - a) / CELDA_MAX_M - 1e-9))
        paso = (b - a) / partes
        res.extend((a + k * paso, a + (k + 1) * paso if k < partes - 1 else b) for k in range(partes))
    return res


def _nombre_lugar(lg_lista: list[Lugar], p) -> tuple[float, str] | None:
    mejor = None
    for lg in lg_lista:
        if abs(lg.lat - p[0]) * KY > NOMBRE_MAX_M or abs(lg.lon - p[1]) * KX > NOMBRE_MAX_M:
            continue
        d = dist_m(p, (lg.lat, lg.lon))
        if d <= NOMBRE_MAX_M and (mejor is None or d < mejor[0]):
            mejor = (d, lg.nombre)
    return mejor


def nombre_extremo(p, lugares: list[Lugar], cruces: list[tuple[tuple, str]], display: dict[str, str]) -> str | None:
    """Núcleo o cruce más cercano a un extremo (el núcleo gana si no está más lejos que el cruce + 500 m)."""
    lugar = _nombre_lugar(lugares, p)
    cruce = None
    for q, otra in cruces:
        d = dist_m(p, q)
        if cruce is None or d < cruce[0]:
            cruce = (d, display.get(otra, otra))
    if lugar and (cruce is None or lugar[0] <= cruce[0] + NOMBRE_VENTAJA_LUGAR_M):
        return lugar[1]
    if cruce and cruce[0] <= NOMBRE_MAX_M:
        return cruce[1]
    return None


def _km(v: float | None) -> str:
    return "" if v is None else f"{v:.1f}"


def _nombre_celda(ref_osm: str, a: str | None, b: str | None, pk_a: float | None, pk_b: float | None) -> str:
    a = a or (f"km {pk_a:.1f}".replace(".", ",") if pk_a is not None else "inicio")
    b = b or (f"km {pk_b:.1f}".replace(".", ",") if pk_b is not None else "final")
    if a == b and pk_a is not None and pk_b is not None:
        a, b = f"km {pk_a:.1f}".replace(".", ","), f"km {pk_b:.1f}".replace(".", ",")
    return f"{ref_osm} · {a} → {b}"


@dataclass
class Instancia:
    """Una cadena recorrida en un sentido: de `desde` a `hasta`, con la posición de la carretera (u0 + dir·s)."""

    sentido: str
    pts: list
    desde: object
    hasta: object
    u0: float
    dir: int
    comp: int


def instancias_de(cadenas: list[Cadena], u: dict) -> list[Instancia]:
    """Las cadenas como recorridos dirigidos: una de doble sentido da C (km creciente) y D; una calzada, solo el suyo."""
    res = []
    for c in cadenas:
        if c.unica:
            res.append(Instancia("c" if c.r == 1 else "d", c.pts, c.ini, c.fin, u.get(c.ini, 0.0), c.r, c.comp))
            continue
        pts, ini, fin = (c.pts, c.ini, c.fin) if c.r == 1 else (c.pts[::-1], c.fin, c.ini)
        largo = largo_m(pts)
        res.append(Instancia("c", pts, ini, fin, u.get(ini, 0.0), 1, c.comp))
        res.append(Instancia("d", pts[::-1], fin, ini, u.get(ini, 0.0) + largo, -1, c.comp))
    return res


@dataclass
class Camino:
    """Instancias encadenadas de un sentido (sin bifurcaciones entre ellas): se corta en celdas como una sola vía."""

    sentido: str
    comp: int
    pts: list
    inicios: list[tuple[float, Instancia]]  # (s en el camino donde empieza la instancia, instancia)

    def pos(self, s: float) -> float:
        i = max(k for k, (s0, _) in enumerate(self.inicios) if s0 <= s + 1e-6)
        s0, ins = self.inicios[i]
        return ins.u0 + ins.dir * (s - s0)


def caminos_de(insts: list[Instancia]) -> list[Camino]:
    """Encadena, por sentido, las instancias que se suceden sin ramas (un solo tramo entra y uno solo sale del nodo)."""
    res: list[Camino] = []
    for sentido in ("c", "d"):
        lista = [x for x in insts if x.sentido == sentido]
        sale: dict = defaultdict(list)
        entra: dict = defaultdict(list)
        for i, x in enumerate(lista):
            sale[x.desde].append(i)
            entra[x.hasta].append(i)
        siguiente: dict[int, int] = {}
        for n, ent in entra.items():
            if (len(ent) == 1 and len(sale.get(n, ())) == 1 and ent[0] != sale[n][0]
                    and lista[ent[0]].comp == lista[sale[n][0]].comp):
                siguiente[ent[0]] = sale[n][0]
        con_anterior = set(siguiente.values())
        visto: set[int] = set()
        arranques = [i for i in range(len(lista)) if i not in con_anterior] + list(range(len(lista)))
        for i in arranques:
            if i in visto:
                continue
            cadena = [i]
            visto.add(i)
            while cadena[-1] in siguiente and siguiente[cadena[-1]] not in visto:
                cadena.append(siguiente[cadena[-1]])
                visto.add(cadena[-1])
            pts: list = []
            inicios: list[tuple[float, Instancia]] = []
            acumulado = 0.0
            for k in cadena:
                x = lista[k]
                if pts:
                    acumulado += dist_m(pts[-1], x.pts[0])
                    nuevos = x.pts if pts[-1] != x.pts[0] else x.pts[1:]
                else:
                    nuevos = x.pts
                inicios.append((acumulado, x))
                pts.extend(nuevos)
                acumulado += largo_m(x.pts)
            res.append(Camino(sentido, lista[cadena[0]].comp, pts, inicios))
    return res


def celdas_de_ref(red: Red, ref: str, display: dict[str, str], hitos: list, lugares: list[Lugar]) -> list[Celda]:
    cadenas = cadenas_de_ref(red, ref)
    if not cadenas:
        return []
    orientar(red, cadenas)
    u = potenciales(cadenas)
    pkfun = aplicar_pk(cadenas, u, hitos)
    ref_osm = display.get(ref, ref)
    rango = {}
    for comp in {c.comp for c in cadenas}:
        de_comp = [c for c in cadenas if c.comp == comp]
        f = pkfun.get(comp)
        inicio = None
        if f:
            posiciones = [pos_en(c, u, s) for c in de_comp for s in (0.0, largo_m(c.pts))]
            inicio = f(min(posiciones))
        if inicio is not None:
            rango[comp] = (0, inicio, 0.0)
        else:
            lon, lat = min(min((q[1], q[0]) for q in (c.pts[0], c.pts[-1])) for c in de_comp)
            rango[comp] = (1, lon, lat)
    celdas: list[Celda] = []
    for cam in caminos_de(instancias_de(cadenas, u)):
        ac = acumuladas(cam.pts)
        if ac[-1] < CADENA_MIN_M:
            continue
        cortes, cruces = cortes_de_cadena(red, ref, cam.pts, ac, lugares)
        f = pkfun.get(cam.comp)
        for s0, s1 in cortar_en_celdas(ac[-1], cortes):
            pts = recortar(cam.pts, ac, s0, s1)
            if len(pts) < 2:
                continue
            pa, pb = cam.pos(s0), cam.pos(s1)
            pk_a = f(pa) if f else None
            pk_b = f(pb) if f else None
            nombre = _nombre_celda(
                ref_osm, nombre_extremo(pts[0], lugares, cruces, display),
                nombre_extremo(pts[-1], lugares, cruces, display), pk_a, pk_b)
            simple = simplificar(pts)
            celdas.append(Celda(
                ref=ref, ref_osm=ref_osm, sentido=cam.sentido, nombre=nombre,
                pk_desde=None if pk_a is None else round(pk_a, 1), pk_hasta=None if pk_b is None else round(pk_b, 1),
                longitud_m=round(largo_m(pts)), puntos=simple, huella=huella(simple),
                orden=(rango[cam.comp], pa if cam.sentido == "c" else -pa)))
    return celdas


def generar(vias: list[Via], display: dict[str, str], hitos: dict, lugares: list[Lugar],
            solo: set[str] | None = None) -> list[Celda]:
    red = Red(vias)
    celdas: list[Celda] = []
    for ref in sorted(red.por_ref, key=clave_ref):
        if solo is not None and ref not in solo:
            continue
        celdas.extend(celdas_de_ref(red, ref, display, hitos.get(ref, []), lugares))
    return celdas


# --- Ids, herencia y estado -----------------------------------------------------------------------------------------


class _Indice:
    """Cuadrícula de segmentos para preguntar «¿hay algo de esta polilínea a ≤ r m de este punto?»."""

    def __init__(self, pts, lado: float = 2 * HERENCIA_RADIO_M):
        self.lado = lado
        self.seg = []
        self.celdas: dict = defaultdict(list)
        xy = [(p[1] * KX, p[0] * KY) for p in pts]
        for i in range(len(xy) - 1):
            (ax, ay), (bx, by) = xy[i], xy[i + 1]
            self.seg.append((ax, ay, bx, by))
            for ix in range(int(min(ax, bx) // lado), int(max(ax, bx) // lado) + 1):
                for iy in range(int(min(ay, by) // lado), int(max(ay, by) // lado) + 1):
                    self.celdas[(ix, iy)].append(len(self.seg) - 1)

    def cerca(self, x: float, y: float, r: float) -> bool:
        ix, iy = int(x // self.lado), int(y // self.lado)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in self.celdas.get((ix + dx, iy + dy), ()):
                    ax, ay, bx, by = self.seg[k]
                    if _dist_segmento(x, y, ax, ay, bx, by) <= r:
                        return True
        return False


def _muestras(pts, paso: float = 15.0):
    ac = acumuladas(pts)
    total = ac[-1]
    n = max(1, math.ceil(total / paso))
    return [punto_en(pts, ac, total * k / n) for k in range(n + 1)] if total > 0 else [pts[0]]


def _cobertura(pts, indice: _Indice) -> float:
    ms = _muestras(pts)
    dentro = sum(1 for p in ms if indice.cerca(p[1] * KX, p[0] * KY, HERENCIA_RADIO_M))
    return dentro / len(ms)


def _caja(pts):
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def _cajas_cercanas(a, b) -> bool:
    m_lat, m_lon = HERENCIA_RADIO_M / KY, HERENCIA_RADIO_M / KX
    return not (a[2] + m_lat < b[0] or b[2] + m_lat < a[0] or a[3] + m_lon < b[1] or b[3] + m_lon < a[1])


@dataclass
class CeldaPrevia:
    id: str
    ref: str
    sentido: str
    indice: int
    puntos: list


def leer_rejilla(ruta: str) -> list[CeldaPrevia]:
    """Lee una rejilla publicada (para heredar ids)."""
    previas = []
    with gzip.open(ruta, "rt", encoding="utf-8") as f:
        for linea in f:
            if linea.startswith("#") or not linea.strip():
                continue
            c = linea.rstrip("\n").split("\t")
            if len(c) < 9:
                continue
            partes = c[0].split(".")
            previas.append(CeldaPrevia(c[0], ".".join(partes[2:-2]), partes[-2], int(partes[-1]),
                                       decodificar_polyline(c[8])))
    return previas


def estado_vacio() -> dict:
    return {"version": ESTADO_VERSION, "claves": {}}


def leer_estado(ruta: str | None) -> dict:
    if not ruta or not os.path.isfile(ruta):
        return estado_vacio()
    with open(ruta, encoding="utf-8") as f:
        e = json.load(f)
    if e.get("version") != ESTADO_VERSION or not isinstance(e.get("claves"), dict):
        raise ValueError(f"Estado de la rejilla no válido: {ruta}")
    return e


def escribir_estado(estado: dict, ruta: str) -> None:
    with open(ruta, "w", encoding="utf-8", newline="\n") as f:
        json.dump(estado, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def asignar_ids(celdas: list[Celda], previas: list[CeldaPrevia] | None, estado: dict) -> dict:
    """Pone `id` a cada celda (heredado de la previa por geometría o índice nuevo) y devuelve el estado actualizado."""
    estado = json.loads(json.dumps(estado))  # copia
    claves = estado["claves"]
    por_clave: dict[tuple[str, str], list[Celda]] = defaultdict(list)
    for c in celdas:
        por_clave[(c.ref, c.sentido)].append(c)
    previas_por: dict[tuple[str, str], list[CeldaPrevia]] = defaultdict(list)
    for p in previas or []:
        previas_por[(p.ref, p.sentido)].append(p)
    for clave in sorted(set(por_clave) | set(previas_por), key=lambda k: (clave_ref(k[0]), k[1])):
        nuevas = sorted(por_clave.get(clave, []), key=lambda c: c.orden)
        viejas = previas_por.get(clave, [])
        k = f"{clave[0]}.{clave[1]}"
        info = claves.setdefault(k, {"max": -1, "retirados": []})
        info["max"] = max([info["max"]] + [p.indice for p in viejas])
        retirados = set(info["retirados"])
        cajas_n = [_caja(c.puntos) for c in nuevas]
        cajas_v = [_caja(p.puntos) for p in viejas]
        idx_n = [_Indice(c.puntos) if len(c.puntos) > 1 else None for c in nuevas]
        idx_v = [_Indice(p.puntos) if len(p.puntos) > 1 else None for p in viejas]
        candidatos = []
        for i, n in enumerate(nuevas):
            for j, v in enumerate(viejas):
                if idx_n[i] is None or idx_v[j] is None or not _cajas_cercanas(cajas_n[i], cajas_v[j]):
                    continue
                a = _cobertura(n.puntos, idx_v[j])
                b = _cobertura(v.puntos, idx_n[i])
                if min(a, b) >= HERENCIA_MIN:
                    candidatos.append((-min(a, b), -(a + b), i, j))
        candidatos.sort()
        heredada: dict[int, int] = {}
        usadas_v: set[int] = set()
        for _, _, i, j in candidatos:
            if i in heredada or j in usadas_v:
                continue
            heredada[i] = viejas[j].indice
            usadas_v.add(j)
        for j, v in enumerate(viejas):
            if j not in usadas_v:
                retirados.add(v.indice)
        for i, n in enumerate(nuevas):
            if i in heredada:
                indice = heredada[i]
            else:
                info["max"] += 1
                indice = info["max"]
            n.id = f"{REGION}.{clave[0]}.{clave[1]}.{indice:03d}"
        info["retirados"] = sorted(retirados)
        if not nuevas and not viejas and not retirados:
            del claves[k]
    return estado


# --- Salida ---------------------------------------------------------------------------------------------------------


def linea(c: Celda) -> str:
    campos = [c.id, c.ref_osm, c.sentido.upper(), c.nombre, _km(c.pk_desde), _km(c.pk_hasta), str(c.longitud_m),
              c.huella, codificar_polyline(c.puntos)]
    return "\t".join(campo.replace("\t", " ").replace("\n", " ") for campo in campos)


def escribir(celdas: list[Celda], destino: str) -> None:
    ordenadas = sorted(celdas, key=lambda c: (clave_ref(c.ref), c.sentido, c.id))
    # mtime=0 y sin nombre: mismo contenido, mismos bytes (el manifest solo cambia si cambian los datos).
    with open(destino, "wb") as bruto, gzip.GzipFile(filename="", mode="wb", fileobj=bruto, mtime=0, compresslevel=9) as gz:
        gz.write((CABECERA + "\n").encode("utf-8"))
        for c in ordenadas:
            gz.write((linea(c) + "\n").encode("utf-8"))


def validar(celdas: list[Celda], minimo: int = MIN_CELDAS) -> list[str]:
    errores = []
    if len(celdas) < minimo:
        errores.append(f"solo {len(celdas)} celdas (mínimo {minimo})")
    vistos: set[str] = set()
    for c in celdas:
        if c.id in vistos:
            errores.append(f"id repetido: {c.id}")
        vistos.add(c.id)
        if len(c.puntos) < 2 or c.longitud_m <= 0:
            errores.append(f"{c.id}: celda vacía")
    return errores


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--vias", required=True)
    p.add_argument("--pk", required=True)
    p.add_argument("--pbf", required=True)
    p.add_argument("--salida", required=True)
    p.add_argument("--previa", help="rejilla de la release anterior (heredar ids)")
    p.add_argument("--estado", help="estado previo (JSON) con los índices ya usados")
    p.add_argument("--estado-salida", help="dónde escribir el estado nuevo")
    p.add_argument("--bbox", help="oeste,sur,este,norte: descarta lo de fuera (para un PBF sin recortar)")
    p.add_argument("--solo", help="refs normalizadas separadas por coma (muestras)")
    a = p.parse_args()
    bbox = tuple(float(x) for x in a.bbox.split(",")) if a.bbox else None
    solo = {x.strip() for x in a.solo.split(",") if x.strip()} if a.solo else None

    vias, display = leer_vias(a.vias, bbox)
    hitos = leer_pk(a.pk, bbox)
    lugares = leer_lugares(a.pbf)
    if bbox:
        lugares = [lg for lg in lugares if en_bbox((lg.lat, lg.lon), bbox)]
    celdas = generar(vias, display, hitos, lugares, solo)
    previas = None
    if a.previa and os.path.isfile(a.previa):
        previas = leer_rejilla(a.previa)
        if solo is not None:
            previas = [x for x in previas if x.ref in solo]
        print(f"rejilla previa: {len(previas)} celdas")
    estado = asignar_ids(celdas, previas, leer_estado(a.estado))
    errores = validar(celdas, minimo=1 if solo else MIN_CELDAS)
    refs = {c.ref for c in celdas}
    print(f"rejilla: {len(celdas)} celdas en {len(refs)} carreteras ({len(lugares)} lugares)")
    if errores:
        for e in errores[:10]:
            print(f"::error::rejilla: {e}", file=sys.stderr)
        return 1
    escribir(celdas, a.salida)
    if a.estado_salida:
        escribir_estado(estado, a.estado_salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
