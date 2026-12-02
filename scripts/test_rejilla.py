"""Pruebas de scripts/rejilla.py (sin red ni PBF): python -I -m unittest discover -s scripts -p 'test_*.py'

Los mapas de prueba son rectas sintéticas en metros (x al este, y al norte) alrededor de un punto de Mallorca.
"""

import gzip
import json
import math
import os
import random
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import manifest  # noqa: E402
import rejilla as R  # noqa: E402

LAT0, LON0 = 39_600_000, 2_700_000


def pt(x: float, y: float) -> tuple[int, int]:
    return (LAT0 + round(y / R.KY), LON0 + round(x / R.KX))


def recta(x0, y0, x1, y1, paso=100.0, extra=()):
    """Puntos cada `paso` m de (x0, y0) a (x1, y1), más los `extra` (x, y) que se quieran como vértices."""
    n = max(1, round(math.hypot(x1 - x0, y1 - y0) / paso))
    pts = [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(n + 1)]
    for e in extra:
        if e not in pts:
            pts.append(e)
    pts.sort(key=lambda p: math.hypot(p[0] - x0, p[1] - y0))
    return [pt(x, y) for x, y in pts]


def mover(pts, i, dy_m):
    """Copia de la polilínea con el vértice i desplazado dy_m metros al norte."""
    res = list(pts)
    res[i] = (res[i][0] + round(dy_m / R.KY), res[i][1])
    return res


def via(id_, refs, puntos, highway="secondary", oneway="", junction=""):
    if isinstance(refs, str):
        refs = [refs]
    return R.Via(str(id_), highway, oneway, junction, refs, puntos)


def lugar(nombre, tipo, x, y):
    lat, lon = pt(x, y)
    return R.Lugar(nombre, tipo, lat, lon)


def generar(vias, hitos=None, lugares=None, display=None):
    celdas = R.generar(vias, display or {}, hitos or {}, lugares or [])
    R.asignar_ids(celdas, None, R.estado_vacio())
    return celdas


def de(celdas, ref, sentido):
    return sorted((c for c in celdas if c.ref == ref and c.sentido == sentido), key=lambda c: c.orden)


def largos(celdas):
    return [c.longitud_m for c in celdas]


class RefsYCodecTest(unittest.TestCase):
    def test_normaliza_las_referencias(self):
        self.assertEqual(R.normalizar_refs("Ma-10"), [("ma-10", "Ma-10")])
        self.assertEqual(R.normalizar_refs("Ma 1C"), [("ma-1c", "Ma 1C")])
        self.assertEqual(R.normalizar_refs("MA-15D"), [("ma-15d", "MA-15D")])
        self.assertEqual([r[0] for r in R.normalizar_refs("Ma-11;Ma-10")], ["ma-11", "ma-10"])
        self.assertEqual([r[0] for r in R.normalizar_refs("Ma-3501, Ma-3450")], ["ma-3501", "ma-3450"])
        self.assertEqual(R.normalizar_refs("PMV-820.2")[0][0], "pmv-820-2")
        self.assertEqual(R.normalizar_refs("EI-600a")[0][0], "ei-600a")

    def test_descarta_lo_que_no_es_carretera_numerada(self):
        for texto in ("R.Mh1", "RM", "Camí de Cavalls", "A", "", None, "Ma-3431-SAPOBLA"):
            self.assertEqual(R.normalizar_refs(texto), [], texto)

    def test_orden_natural(self):
        self.assertEqual(sorted(["ma-10", "ma-2", "ma-1c"], key=R.clave_ref), ["ma-1c", "ma-2", "ma-10"])

    def test_polyline_vector_conocido_de_google(self):
        # Ejemplo oficial (precisión 1e5): (38.5, -120.2), (40.7, -120.95), (43.252, -126.453)
        pts = [(3850000, -12020000), (4070000, -12095000), (4325200, -12645300)]
        self.assertEqual(R.codificar_polyline(pts), "_p~iF~ps|U_ulLnnqC_mqNvxq`@")
        self.assertEqual(R.decodificar_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@"), pts)

    def test_polyline_ida_y_vuelta_a_1e6(self):
        pts = [pt(0, 0), pt(123.4, -56.7), pt(-900, 4000)]
        self.assertEqual(R.decodificar_polyline(R.codificar_polyline(pts)), pts)


class GeometriaTest(unittest.TestCase):
    def test_douglas_peucker_quita_ruido_de_3_m_y_conserva_un_desvio_de_200_m(self):
        recto = recta(0, 0, 3000, 0)
        ruido = [p if i in (0, len(recto) - 1) else (p[0] + round(3 / R.KY * (1 if i % 2 else -1)), p[1])
                 for i, p in enumerate(recto)]
        self.assertEqual(R.simplificar(ruido), [recto[0], recto[-1]])
        desvio = mover(recto, 15, 200)
        self.assertGreater(len(R.simplificar(desvio)), 2)

    def test_huella_estable_ante_ruido_y_distinta_ante_un_cambio_real(self):
        recto = recta(0, 0, 3000, 0)
        ruido = [p if i in (0, len(recto) - 1) else (p[0] + round(3 / R.KY * (1 if i % 2 else -1)), p[1])
                 for i, p in enumerate(recto)]
        h = R.huella(R.simplificar(recto))
        self.assertEqual(len(h), 12)
        self.assertEqual(h, R.huella(R.simplificar(ruido)))
        self.assertNotEqual(h, R.huella(R.simplificar(mover(recto, 15, 200))))

    def test_redondeo_a_5_decimales_sin_float(self):
        self.assertEqual(R._redondear_5(39_600_000), "39.60000")
        self.assertEqual(R._redondear_5(2_700_004), "2.70000")
        self.assertEqual(R._redondear_5(2_700_005), "2.70001")
        self.assertEqual(R._redondear_5(-5), "-0.00001")

    def test_longitud(self):
        self.assertAlmostEqual(R.largo_m(recta(0, 0, 1000, 0)), 1000, delta=1)


class CortesTest(unittest.TestCase):
    def test_corte_por_cruce_con_otra_carretera_con_ref(self):
        vias = [
            via(1, "ma-1", recta(0, 0, 10000, 0, extra=[(4000, 0)])),
            via(2, "ma-2", recta(4000, -2000, 4000, 2000)),
        ]
        celdas = generar(vias, display={"ma-1": "Ma-1", "ma-2": "Ma-2"})
        for sentido in "cd":
            self.assertEqual(len(de(celdas, "ma-1", sentido)), 2)
        c = de(celdas, "ma-1", "c")
        self.assertAlmostEqual(c[0].longitud_m, 4000, delta=2)
        self.assertAlmostEqual(c[1].longitud_m, 6000, delta=2)
        self.assertEqual(len(de(celdas, "ma-2", "c")), 2)  # la transversal también se corta en el cruce
        self.assertIn("Ma-2", c[0].nombre)

    def test_vias_concurrentes_no_se_cortan_entre_si(self):
        vias = [via(1, ["ma-1", "ma-2"], recta(0, 0, 6000, 0))]
        celdas = generar(vias)
        for ref in ("ma-1", "ma-2"):
            self.assertEqual(len(de(celdas, ref, "c")), 1, ref)
            self.assertEqual(len(de(celdas, ref, "d")), 1, ref)

    def test_un_paso_a_distinto_nivel_sin_nodo_comun_no_corta(self):
        vias = [
            via(1, "ma-1", recta(0, 0, 6000, 0)),
            via(2, "ma-2", recta(3000, -1000, 3000, 1000, paso=100, extra=[])),
        ]
        # los vértices (3000, 0) existen en las dos rectas, así que quitamos el compartido de la segunda
        vias[1].puntos = [p for p in vias[1].puntos if p != pt(3000, 0)]
        celdas = generar(vias)
        self.assertEqual(len(de(celdas, "ma-1", "c")), 1)

    def test_corte_en_un_pueblo_pero_no_si_pasa_lejos(self):
        vias = [via(1, "ma-1", recta(0, 0, 10000, 0))]
        cerca = generar(vias, lugares=[lugar("Deià", "village", 6000, 100)])
        self.assertEqual(largos(de(cerca, "ma-1", "c")), [6000, 4000])
        self.assertEqual(de(cerca, "ma-1", "c")[0].nombre, "ma-1 · inicio → Deià")
        lejos = generar([via(1, "ma-1", recta(0, 0, 7500, 0))], lugares=[lugar("Deià", "village", 3500, 600)])
        self.assertEqual(len(de(lejos, "ma-1", "c")), 1)

    def test_radio_de_pueblo_250_m_y_de_ciudad_400_m(self):
        vias = [via(1, "ma-1", recta(0, 0, 7500, 0))]
        self.assertEqual(len(de(generar(vias, lugares=[lugar("A", "village", 3500, 300)]), "ma-1", "c")), 1)
        self.assertEqual(len(de(generar(vias, lugares=[lugar("A", "town", 3500, 300)]), "ma-1", "c")), 2)
        self.assertEqual(len(de(generar(vias, lugares=[lugar("A", "hamlet", 3500, 10)]), "ma-1", "c")), 1)

    def test_subdivide_en_partes_iguales_lo_que_pasa_de_8_km(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 20000, 0))])
        c = de(celdas, "ma-1", "c")
        self.assertEqual(len(c), 3)
        self.assertTrue(all(abs(x.longitud_m - 20000 / 3) <= 2 for x in c), largos(c))
        self.assertEqual(len(generar([via(1, "ma-1", recta(0, 0, 7900, 0))])), 2)  # 7,9 km: una celda por sentido

    def test_funde_con_la_vecina_las_celdas_de_menos_de_1_km(self):
        # cruce a 500 m del inicio: no queda una celda de 500 m
        vias = [via(1, "ma-1", recta(0, 0, 6000, 0, extra=[(500, 0)])), via(2, "ma-2", recta(500, -500, 500, 500))]
        self.assertEqual(len(de(generar(vias), "ma-1", "c")), 1)
        # dos cruces a 400 m: la celda de 400 m se une a la vecina más corta (la de 2600)
        vias = [
            via(1, "ma-1", recta(0, 0, 6000, 0, extra=[(3000, 0), (3400, 0)])),
            via(2, "ma-2", recta(3000, -500, 3000, 500)),
            via(3, "ma-3", recta(3400, -500, 3400, 500)),
        ]
        c = de(generar(vias), "ma-1", "c")
        self.assertEqual([round(x.longitud_m, -1) for x in c], [3000, 3000])

    def test_una_cadena_suelta_de_menos_de_300_m_se_descarta(self):
        self.assertEqual(generar([via(1, "ma-1", recta(0, 0, 250, 0))]), [])
        self.assertEqual(len(generar([via(1, "ma-1", recta(0, 0, 400, 0))])), 2)

    def test_las_celdas_de_cada_sentido_cubren_la_via_sin_huecos(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 30000, 0)), via(2, "ma-2", recta(12000, -500, 12000, 500))])
        for sentido in "cd":
            c = de(celdas, "ma-1", sentido)
            self.assertAlmostEqual(sum(largos(c)), 30000, delta=5)
            self.assertTrue(all(x.longitud_m <= 8000 for x in c))

    def test_rotonda_de_paso_no_corta_y_con_otra_carretera_si(self):
        anillo = [pt(round(30 * math.cos(math.radians(a)), 6), round(30 * math.sin(math.radians(a)), 6))
                  for a in range(0, 360, 45)]
        rotonda = via(9, "ma-1", anillo + [anillo[0]], junction="roundabout")
        entra = via(1, "ma-1", recta(-3000, 0, -30, 0))
        sale = via(2, "ma-1", recta(30, 0, 3000, 0))
        sola = generar([entra, rotonda, sale])
        self.assertEqual(len(de(sola, "ma-1", "c")), 1)
        self.assertGreater(de(sola, "ma-1", "c")[0].longitud_m, 6000)
        cruce = via(3, "ma-2", recta(0, -3000, 0, -30))  # entra por el punto (0, -30) del anillo
        con = generar([entra, rotonda, sale, cruce])
        self.assertEqual(len(de(con, "ma-1", "c")), 2)


class SentidoYPkTest(unittest.TestCase):
    def test_c_es_el_pk_creciente_aunque_vaya_hacia_el_oeste(self):
        vias = [via(1, "ma-1", recta(0, 0, 6000, 0))]
        hitos = {"ma-1": [(9.0, pt(1000, 0)), (5.0, pt(5000, 0))]}  # el km baja hacia el este
        celdas = generar(vias, hitos)
        c, d = de(celdas, "ma-1", "c")[0], de(celdas, "ma-1", "d")[0]
        self.assertEqual((c.pk_desde, c.pk_hasta), (4.0, 10.0))
        self.assertEqual((d.pk_desde, d.pk_hasta), (10.0, 4.0))
        self.assertGreater(c.puntos[0][1], c.puntos[-1][1])  # C empieza en el este
        self.assertLess(d.puntos[0][1], d.puntos[-1][1])

    def test_sin_hitos_no_hay_pk_y_c_va_al_este(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 6000, 0))])
        c = de(celdas, "ma-1", "c")[0]
        self.assertIsNone(c.pk_desde)
        self.assertIsNone(c.pk_hasta)
        self.assertLess(c.puntos[0][1], c.puntos[-1][1])

    def test_el_indice_va_en_sentido_de_marcha(self):
        vias = [via(1, "ma-1", recta(0, 0, 12000, 0)), via(2, "ma-2", recta(6000, -500, 6000, 500))]
        celdas = generar(vias)
        c = de(celdas, "ma-1", "c")
        d = de(celdas, "ma-1", "d")
        self.assertEqual([x.id for x in c], ["es.07.ma-1.c.000", "es.07.ma-1.c.001"])
        self.assertEqual([x.id for x in d], ["es.07.ma-1.d.000", "es.07.ma-1.d.001"])
        self.assertLess(c[0].puntos[0][1], c[1].puntos[0][1])
        self.assertGreater(d[0].puntos[0][1], d[1].puntos[0][1])  # la primera del D es la del extremo este

    def test_calzadas_separadas_solo_dan_su_sentido(self):
        ida = via(1, "ma-13", recta(0, 0, 6000, 0), highway="motorway", oneway="yes")
        vuelta = via(2, "ma-13", recta(6000, 40, 0, 40), highway="motorway", oneway="yes")
        celdas = generar([ida, vuelta])
        c, d = de(celdas, "ma-13", "c"), de(celdas, "ma-13", "d")
        self.assertEqual((len(c), len(d)), (1, 1))
        self.assertLess(c[0].puntos[0][1], c[0].puntos[-1][1])
        self.assertGreater(d[0].puntos[0][1], d[0].puntos[-1][1])

    def test_autovia_que_da_la_vuelta_al_final_no_se_confunde_con_una_continuacion(self):
        # Ida y vuelta unidas en el extremo este: el km crece en la ida y baja en la vuelta.
        ida = via(1, "ma-13", recta(0, 0, 6000, 0) + [pt(6050, 20)], highway="motorway", oneway="yes")
        vuelta = via(2, "ma-13", [pt(6050, 20)] + recta(6000, 40, 0, 40), highway="motorway", oneway="yes")
        celdas = generar([ida, vuelta])
        self.assertEqual(len(de(celdas, "ma-13", "c")), 1)
        self.assertEqual(len(de(celdas, "ma-13", "d")), 1)


class IdsYHerenciaTest(unittest.TestCase):
    def _red(self, cruces=(4000,), y_medio=0, largo=10000):
        vias = [via(1, "ma-1", recta(0, 0, largo, 0, extra=[(x, 0) for x in cruces]
                                     + ([(5000, y_medio)] if y_medio else [])))]
        for i, x in enumerate(cruces):
            vias.append(via(10 + i, f"ma-{20 + i}", recta(x, -500, x, 500)))
        return vias

    def _con_previa(self, celdas_previas, vias, estado):
        nuevas = R.generar(vias, {}, {}, [])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "previa.tsv.gz")
            R.escribir(celdas_previas, ruta)
            previas = R.leer_rejilla(ruta)
        return nuevas, previas, R.asignar_ids(nuevas, previas, estado)

    def test_una_celda_que_coincide_con_la_anterior_conserva_el_id_y_el_ruido_no_cambia_la_huella(self):
        v1 = generar(self._red())
        estado = R.asignar_ids(v1, None, R.estado_vacio())
        v2, previas, estado2 = self._con_previa(v1, self._red(y_medio=3), estado)
        self.assertEqual({c.id for c in v2 if c.ref == "ma-1"}, {c.id for c in v1 if c.ref == "ma-1"})
        antes = {c.id: c.huella for c in v1}
        for c in v2:
            self.assertEqual(c.huella, antes[c.id], c.id)  # +3 m de ruido: misma huella

    def test_si_la_geometria_cambia_de_verdad_se_conserva_el_id_pero_cambia_la_huella(self):
        v1 = generar(self._red(largo=6000, cruces=()))
        estado = R.asignar_ids(v1, None, R.estado_vacio())
        movida = [via(1, "ma-1", mover(recta(0, 0, 6000, 0), 30, 40))]
        v2, _, _ = self._con_previa(v1, movida, estado)
        # 40 m de desvío en un solo vértice: casi todo sigue a ≤ 20 m (solape ≥ 90 %) -> hereda; la huella sí cambia
        self.assertEqual({c.id for c in v2}, {c.id for c in v1})
        self.assertNotEqual({c.huella for c in v2}, {c.huella for c in v1})

    def test_una_celda_partida_en_dos_recibe_ids_nuevos_y_el_indice_retirado_no_se_reutiliza(self):
        v1 = generar(self._red(cruces=(4000,)))
        estado = R.asignar_ids(v1, None, R.estado_vacio())
        self.assertEqual(estado["claves"]["07.ma-1.c"]["max"], 1)
        # el cruce nuevo a 7000 parte la celda B (4000-10000)
        v2, previas, estado2 = self._con_previa(v1, self._red(cruces=(4000, 7000)), estado)
        c = de(v2, "ma-1", "c")
        self.assertEqual([x.id for x in c], ["es.07.ma-1.c.000", "es.07.ma-1.c.002", "es.07.ma-1.c.003"])
        self.assertEqual(estado2["claves"]["07.ma-1.c"], {"max": 3, "retirados": [1]})
        # tercera generación: la heredada sigue y el índice nuevo es 4, no el 1 retirado
        v3, _, estado3 = self._con_previa(v2, self._red(cruces=(4000, 7000, 8500)), estado2)
        ids = [x.id for x in de(v3, "ma-1", "c")]
        self.assertNotIn("es.07.ma-1.c.001", ids)
        self.assertIn("es.07.ma-1.c.000", ids)
        self.assertEqual(estado3["claves"]["07.ma-1.c"]["max"], max(int(i[-3:]) for i in ids))
        self.assertIn(1, estado3["claves"]["07.ma-1.c"]["retirados"])

    def test_el_estado_impide_reutilizar_un_indice_aunque_falte_la_rejilla_previa(self):
        celdas = R.generar(self._red(), {}, {}, [])
        estado = {"version": R.ESTADO_VERSION, "claves": {"07.ma-1.c": {"max": 7, "retirados": [3]}}}
        R.asignar_ids(celdas, None, estado)
        self.assertEqual([c.id for c in de(celdas, "ma-1", "c")], ["es.07.ma-1.c.008", "es.07.ma-1.c.009"])

    def test_no_se_hereda_entre_carreteras_ni_sentidos(self):
        v1 = generar([via(1, "ma-1", recta(0, 0, 6000, 0))])
        mismo_trazado_otra_ref = R.generar([via(1, "ma-2", recta(0, 0, 6000, 0))], {}, {}, [])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "p.tsv.gz")
            R.escribir(v1, ruta)
            previas = R.leer_rejilla(ruta)
        R.asignar_ids(mismo_trazado_otra_ref, previas, R.estado_vacio())
        self.assertEqual(sorted(c.id for c in mismo_trazado_otra_ref), ["es.07.ma-2.c.000", "es.07.ma-2.d.000"])

    def test_los_ids_no_dependen_del_orden_de_las_vias_de_entrada(self):
        vias = self._red(cruces=(3000, 6000))
        a = generar(vias)
        random.Random(7).shuffle(vias)
        b = generar(vias)
        self.assertEqual([(c.id, c.huella) for c in sorted(a, key=lambda c: c.id)],
                         [(c.id, c.huella) for c in sorted(b, key=lambda c: c.id)])


class _Region:
    """Dos provincias sintéticas: «07» al oeste de x = 5000 m y «08» al este; fuera de ±50 km no hay región."""

    @staticmethod
    def ubicar(p):
        x = (p[1] - LON0) * R.KX
        y = (p[0] - LAT0) * R.KY
        if abs(y) > 50_000 or x < -50_000 or x > 50_000:
            return None
        return "07" if x < 5000 else "08"


class ProvinciasTest(unittest.TestCase):
    def _celdas(self, vias):
        celdas = R.generar(vias, {}, {}, [], ubicar=_Region.ubicar)
        R.asignar_ids(celdas, None, R.estado_vacio())
        return celdas

    def test_una_carretera_que_cruza_la_provincia_se_corta_en_el_limite_y_cada_trozo_lleva_la_suya(self):
        celdas = self._celdas([via(1, "a-92", recta(0, 0, 10000, 0))])
        c = de(celdas, "a-92", "c")
        self.assertEqual([x.id for x in c], ["es.07.a-92.c.000", "es.08.a-92.c.000"])
        self.assertAlmostEqual(c[0].longitud_m, 5000, delta=6)  # el límite se afina por bisección a ~5 m
        self.assertAlmostEqual(c[1].longitud_m, 5000, delta=6)
        self.assertEqual(sorted(x.id for x in de(celdas, "a-92", "d")), ["es.07.a-92.d.000", "es.08.a-92.d.000"])

    def test_el_corte_de_provincia_es_duro_aunque_deje_una_celda_de_menos_de_1_km(self):
        celdas = self._celdas([via(1, "a-92", recta(0, 0, 5600, 0))])
        c = sorted(de(celdas, "a-92", "c"), key=lambda x: x.id)
        self.assertEqual([x.id for x in c], ["es.07.a-92.c.000", "es.08.a-92.c.000"])
        self.assertAlmostEqual(c[1].longitud_m, 600, delta=6)

    def test_la_misma_ref_en_dos_provincias_tiene_indices_independientes(self):
        celdas = self._celdas([via(1, "a-92", recta(0, 0, 4000, 0)), via(2, "a-92", recta(6000, 0, 10000, 0))])
        self.assertEqual(sorted(x.id for x in de(celdas, "a-92", "c")), ["es.07.a-92.c.000", "es.08.a-92.c.000"])

    def test_una_carretera_pegada_al_limite_no_se_rompe_en_trocitos(self):
        # Recta de 0 a 9 km que serpentea ±80 m alrededor de x = 5000 durante 800 m: sin suavizar cambiaría de provincia
        # cada 100 m; el tramo que se mete en la otra provincia (< 300 m seguidos) se funde con la vecina.
        xs = list(range(0, 4800, 100)) + [5000 + (80 if k % 2 else -80) for k in range(8)] + list(range(5900, 9000, 100))
        celdas = self._celdas([via(1, "a-92", [pt(x, 0) for x in xs])])
        self.assertLessEqual(len(de(celdas, "a-92", "c")), 3)

    def test_lo_que_cae_fuera_de_las_provincias_de_la_region_no_da_celdas(self):
        # De x = -80 km a 4 km: lo que queda a más de 50 km al oeste no tiene provincia y se descarta.
        celdas = self._celdas([via(1, "a-92", recta(-80_000, 0, 4000, 0, paso=500))])
        self.assertTrue(all(c.provincia == "07" for c in celdas))
        total = sum(c.longitud_m for c in de(celdas, "a-92", "c"))
        self.assertAlmostEqual(total, 54_000, delta=1500)

    def test_tramos_provincia_afina_el_limite_a_5_m(self):
        pts = recta(0, 0, 10000, 0)
        tramos = R.tramos_provincia(pts, R.acumuladas(pts), _Region.ubicar)
        self.assertEqual([t[2] for t in tramos], ["07", "08"])
        self.assertAlmostEqual(tramos[0][1], 5000, delta=6)
        self.assertEqual(tramos[0][1], tramos[1][0])

    def test_sin_ubicar_todo_es_de_la_provincia_por_defecto_y_no_hay_cortes(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 10000, 0))])
        self.assertTrue(all(c.provincia == "07" and c.id.startswith("es.07.") for c in celdas))

    def test_cortar_en_celdas_no_funde_a_traves_de_un_corte_duro(self):
        self.assertEqual(R.cortar_en_celdas(3000, [], [2500]), [(0.0, 2500.0), (2500.0, 3000.0)])
        self.assertEqual(R.cortar_en_celdas(3000, [2500]), [(0.0, 3000.0)])

    def test_la_herencia_lee_la_provincia_del_id(self):
        v1 = self._celdas([via(1, "a-92", recta(0, 0, 10000, 0))])
        estado = R.asignar_ids(v1, None, R.estado_vacio())
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "previa.tsv.gz")
            R.escribir(v1, ruta)
            previas = R.leer_rejilla(ruta)
        self.assertEqual(sorted((p.provincia, p.ref, p.sentido) for p in previas),
                         [("07", "a-92", "c"), ("07", "a-92", "d"), ("08", "a-92", "c"), ("08", "a-92", "d")])
        v2 = R.generar([via(1, "a-92", recta(0, 0, 10000, 0))], {}, {}, [], ubicar=_Region.ubicar)
        estado2 = R.asignar_ids(v2, previas, estado)
        self.assertEqual(sorted(c.id for c in v2), sorted(c.id for c in v1))
        self.assertEqual(sorted(estado2["claves"]), ["07.a-92.c", "07.a-92.d", "08.a-92.c", "08.a-92.d"])

    def test_el_estado_de_la_version_1_se_migra_a_la_provincia_por_defecto(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "estado.json")
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "claves": {"ma-10.c": {"max": 12, "retirados": [3]}}}, f)
            self.assertEqual(R.leer_estado(ruta), {"version": 2, "claves": {"07.ma-10.c": {"max": 12, "retirados": [3]}}})
            self.assertEqual(R.leer_estado(ruta, "08")["claves"], {"08.ma-10.c": {"max": 12, "retirados": [3]}})

    def test_los_ids_de_mallorca_no_cambian_con_un_estado_v1_migrado(self):
        def red(cruces):
            vias = [via(1, "ma-1", recta(0, 0, 10000, 0, extra=[(x, 0) for x in cruces]))]
            return vias + [via(10 + i, f"ma-{20 + i}", recta(x, -500, x, 500)) for i, x in enumerate(cruces)]

        v1 = generar(red((4000,)))
        with tempfile.TemporaryDirectory() as d:
            previa, ruta = os.path.join(d, "previa.tsv.gz"), os.path.join(d, "e.json")
            R.escribir(v1, previa)
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "claves": {"ma-1.c": {"max": 1, "retirados": []},
                                                    "ma-1.d": {"max": 1, "retirados": []}}}, f)
            previas = R.leer_rejilla(previa)
            nuevas = R.generar(red((4000, 7000)), {}, {}, [])
            R.asignar_ids(nuevas, previas, R.leer_estado(ruta))
        self.assertEqual([x.id for x in de(nuevas, "ma-1", "c")],
                         ["es.07.ma-1.c.000", "es.07.ma-1.c.002", "es.07.ma-1.c.003"])


class IndiceLugaresTest(unittest.TestCase):
    def test_el_indice_devuelve_los_mismos_candidatos_que_recorrer_la_lista_y_en_su_orden(self):
        rnd = random.Random(3)
        lugares = [R.Lugar(f"L{i}", "village", LAT0 + rnd.randint(-400_000, 400_000), LON0 + rnd.randint(-400_000, 400_000))
                   for i in range(500)]
        indice = R.IndiceLugares(lugares)
        for _ in range(30):
            lat0, lon0 = LAT0 + rnd.randint(-400_000, 400_000), LON0 + rnd.randint(-400_000, 400_000)
            lat1, lon1 = lat0 + rnd.randint(0, 150_000), lon0 + rnd.randint(0, 150_000)
            esperado = [lg for lg in lugares if lat0 <= lg.lat <= lat1 and lon0 <= lg.lon <= lon1]
            candidatos = indice.en_caja(lat0, lon0, lat1, lon1)
            self.assertTrue(all(lg in candidatos for lg in esperado))
            self.assertEqual(candidatos, sorted(candidatos, key=lambda lg: lugares.index(lg)))

    def test_generar_con_indice_o_con_lista_da_lo_mismo(self):
        rnd = random.Random(5)
        lugares = [R.Lugar(f"L{i}", rnd.choice(["village", "town", "city", "hamlet"]),
                           LAT0 + rnd.randint(-200_000, 200_000), LON0 + rnd.randint(-200_000, 200_000)) for i in range(300)]
        vias = [via(1, "ma-1", recta(-20000, 0, 20000, 0)), via(2, "ma-2", recta(0, -15000, 0, 15000))]
        con_indice = R.generar(vias, {}, {}, R.IndiceLugares(lugares))
        con_lista = R.generar(vias, {}, {}, lugares)
        self.assertEqual([(c.nombre, c.longitud_m, c.huella) for c in con_indice],
                         [(c.nombre, c.longitud_m, c.huella) for c in con_lista])
        self.assertGreater(len(con_lista), 4)


class DeterminismoTest(unittest.TestCase):
    """La rejilla debe salir byte a byte igual con cualquier semilla de hash y cualquier orden de entrada.

    El fixture son las vías con ref de Menorca alrededor de la Me-14, que tiene rotondas: sus nodos `("R", n)` llevan un str y
    un `set` de ellos se recorría en un orden que cambiaba con PYTHONHASHSEED (1.343 o 1.344 celdas según la ejecución)."""

    FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "vias-menorca-me14.tsv.gz")
    CODIGO = "\n".join([
        "import hashlib, os, random, sys, tempfile",
        "sys.path.insert(0, sys.argv[1])",
        "import rejilla as R",
        "vias, display = R.leer_vias(sys.argv[2])",
        "if sys.argv[3] != '0':",
        "    random.Random(int(sys.argv[3])).shuffle(vias)",
        "celdas = R.generar(vias, display, {}, [])",
        "R.asignar_ids(celdas, None, R.estado_vacio())",
        "ruta = os.path.join(tempfile.mkdtemp(), 'r.tsv.gz')",
        "R.escribir(celdas, ruta)",
        "print(len(celdas), hashlib.sha256(open(ruta, 'rb').read()).hexdigest())",
    ])

    def _huella(self, semilla_hash, semilla_orden):
        env = {**os.environ, "PYTHONHASHSEED": str(semilla_hash)}
        res = subprocess.run(
            [sys.executable, "-c", self.CODIGO, os.path.dirname(__file__), self.FIXTURE, str(semilla_orden)],
            env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout.strip()

    def test_mismos_bytes_con_cualquier_semilla_de_hash(self):
        resultados = {self._huella(s, 0) for s in range(10)}
        self.assertEqual(len(resultados), 1, resultados)

    def test_mismos_bytes_con_la_entrada_barajada(self):
        base = self._huella(0, 0)
        for orden in (1, 2, 3):
            self.assertEqual(self._huella(5, orden), base, f"orden {orden}")


class ArchivoTest(unittest.TestCase):
    def test_formato_del_archivo(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 6000, 0))], display={"ma-1": "Ma-1"},
                         lugares=[lugar("Sóller", "village", 100, 20)])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "rejilla.tsv.gz")
            R.escribir(celdas, ruta)
            with gzip.open(ruta, "rt", encoding="utf-8") as f:
                lineas = f.read().splitlines()
        self.assertEqual(lineas[0], "#rejilla-mallorca v1")
        self.assertEqual(len(lineas), 3)
        campos = lineas[1].split("\t")
        self.assertEqual(len(campos), 9)
        id_, ref, sentido, nombre, pk_d, pk_h, longitud, huella, traza = campos
        self.assertEqual((id_, ref, sentido), ("es.07.ma-1.c.000", "Ma-1", "C"))
        self.assertTrue(nombre.startswith("Ma-1 · Sóller → "), nombre)
        self.assertEqual((pk_d, pk_h), ("", ""))
        self.assertTrue(longitud.isdigit() and abs(int(longitud) - 6000) <= 2)
        self.assertRegex(huella, r"^[0-9a-f]{12}$")
        self.assertEqual(R.huella(R.decodificar_polyline(traza)), huella)
        self.assertEqual(lineas[2].split("\t")[2], "D")

    def test_pk_con_un_decimal_y_punto(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 6000, 0))],
                         {"ma-1": [(5.0, pt(500, 0)), (9.0, pt(4500, 0))]})
        self.assertEqual(R.linea(de(celdas, "ma-1", "c")[0]).split("\t")[4:6], ["4.5", "10.5"])

    def test_misma_entrada_mismos_bytes(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 6000, 0))])
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.gz"), os.path.join(d, "b.gz")
            R.escribir(celdas, a)
            R.escribir(list(reversed(celdas)), b)
            with open(a, "rb") as fa, open(b, "rb") as fb:
                self.assertEqual(fa.read(), fb.read())

    def test_lee_las_vias_y_los_hitos_de_los_otros_scripts(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "vias.tsv.gz")
            coords = ";".join(f"{lat},{lon}" for lat, lon in recta(0, 0, 1000, 0))
            fuera = ";".join(f"{lat},{lon}" for lat, lon in recta(0, 500000, 1000, 500000))
            with gzip.open(ruta, "wt", encoding="utf-8") as f:
                f.write("#vias-mallorca v1\n")
                f.write("\t".join(["1", "secondary", "", "", "", "", "Ma-10", "Carretera", "", "", "", "", coords]) + "\n")
                f.write("\t".join(["2", "tertiary", "", "", "", "yes", "", "", "", "", "", "", coords]) + "\n")
                f.write("\t".join(["3", "secondary", "", "", "", "", "Ma-11", "x", "", "", "", "", fuera]) + "\n")
                f.write("\t".join(["4", "primary", "", "", "", "", "Ma-12", "Ant", coords]) + "\n")  # formato de 9 campos
            vias, display = R.leer_vias(ruta, bbox=(2.30, 39.26, 3.50, 39.97))
            self.assertEqual([v.id for v in vias], ["1", "2", "4"])
            self.assertEqual(vias[0].refs, ["ma-10"])
            self.assertEqual(display["ma-10"], "Ma-10")
            self.assertEqual(vias[1].refs, [])
            self.assertEqual(len(R.leer_vias(ruta)[0]), 4)
            rpk = os.path.join(d, "pk.tsv")
            with open(rpk, "w", encoding="utf-8") as f:
                f.write("#pk v1\n#ref\tkm\tlat\tlon\nMa-10\t23\t39.600000\t2.700000\nMa-11;Ma-13\t4.5\t39.6\t2.7\n")
            hitos = R.leer_pk(rpk)
            self.assertEqual(hitos["ma-10"], [(23.0, (39600000, 2700000))])
            self.assertEqual(sorted(hitos), ["ma-10", "ma-11", "ma-13"])

    def test_estado_ida_y_vuelta_y_version_incorrecta(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "estado.json")
            estado = {"version": R.ESTADO_VERSION, "claves": {"07.ma-1.c": {"max": 4, "retirados": [1, 2]}}}
            R.escribir_estado(estado, ruta)
            self.assertEqual(R.leer_estado(ruta), estado)
            self.assertEqual(R.leer_estado(os.path.join(d, "no-existe.json")), R.estado_vacio())
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump({"version": 99, "claves": {}}, f)
            with self.assertRaises(ValueError):
                R.leer_estado(ruta)

    def test_validar_detecta_pocas_celdas_e_ids_repetidos(self):
        celdas = generar([via(1, "ma-1", recta(0, 0, 6000, 0))])
        self.assertEqual(R.validar(celdas, minimo=1), [])
        self.assertTrue(any("solo 2 celdas" in e for e in R.validar(celdas, minimo=200)))
        celdas[1].id = celdas[0].id
        self.assertTrue(any("id repetido" in e for e in R.validar(celdas, minimo=1)))


class ManifestRejillaTest(unittest.TestCase):
    def test_la_rejilla_va_en_manifest_json_como_opcional_con_su_atribucion(self):
        with tempfile.TemporaryDirectory() as carpeta:
            for a in manifest.ARCHIVOS:
                if a["id"] in manifest.OPCIONALES:
                    continue
                with open(os.path.join(carpeta, a["nombre"]), "wb") as f:
                    f.write(b"abc")
            sin = manifest.construir(carpeta, "v", "t", "o/r", None, "T")
            with open(os.path.join(carpeta, "rejilla-mallorca.tsv.gz"), "wb") as f:
                f.write(b"abc")
            con = manifest.construir(carpeta, "v", "t", "o/r", None, "T")
            extra = manifest.construir(carpeta, "v", "t", "o/r", None, "T", None, separados=True)
        self.assertNotIn("rejilla", {a["id"] for a in sin["archivos"]})
        self.assertNotIn("rejilla", manifest.SEPARADOS)
        self.assertEqual(extra["archivos"], [])
        r = next(a for a in con["archivos"] if a["id"] == "rejilla")
        self.assertEqual(r["nombre"], "rejilla-mallorca.tsv.gz")
        self.assertEqual(r["licencia"], "ODbL-1.0")
        self.assertIn("OpenStreetMap", r["atribucion"])
        self.assertIn("rejilla", manifest.OPCIONALES)


if __name__ == "__main__":
    unittest.main()
