"""Pruebas de `cruza_agua` (puentes que cruzan agua en `vias-notas`, columna final de las líneas `V`).

Sin osmium ni GDAL salvo la prueba del PBF sintético (se salta si pyosmium no está instalado).

Casos REALES de Mallorca (geometría de OpenStreetMap, consultada en la API Overpass el 2026-12-18; coordenadas en e6):
  - way 23291558 «Pont de ferro de Can Blau» (Ma-3433, Sa Pobla) sobre way 23258586 «torrent de Sant Miquel» (waterway=stream).
  - way 298876407 «Pont de Can Capellí» (Sa Pobla) sobre way 96620770 «torrent de Sant Miquel» (waterway=stream, intermitente).
  - way 310395751 (Ma-3500, bridge=yes) sobre way 128512266 «torrent de Muro» con tunnel=culvert: entubado, no cuenta.
  - way 26158575 (rotonda elevada junction=roundabout, bridge=yes, Sa Pobla) y way 223719063 (Ma-15, bridge=yes sobre la carretera
    way 4346991, Llucmajor): pasos superiores sin agua a menos de 150 m.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import test_scripts as T  # noqa: E402
import vias_notas as vn  # noqa: E402

# Puentes reales (polilínea completa).
CAN_BLAU = [(39796033, 3072824), (39795732, 3073015)]  # way 23291558
CAN_CAPELLI = [(39783840, 3000275), (39783728, 3000107)]  # way 298876407
MA3500_SOBRE_ALCANTARILLA = [(39733821, 3033536), (39733945, 3034119)]  # way 310395751
ROTONDA_ELEVADA = [(39793939, 3020716), (39793878, 3020739), (39793817, 3020774), (39793762, 3020823), (39793716, 3020878),
                   (39793672, 3020947), (39793643, 3021018)]  # way 26158575
PASO_SUPERIOR_MA15 = [(39560776, 2994044), (39560768, 2993789)]  # way 223719063
# Tramos reales de arroyos que cortan a esos puentes.
TORRENT_SANT_MIQUEL_1 = [(39795851, 3072905), (39795725, 3073808)]  # way 23258586
TORRENT_SANT_MIQUEL_2 = [(39783818, 3000113), (39783465, 3000878)]  # way 96620770
TORRENT_DE_MURO_ENTUBADO = [(39733762, 3033594), (39733918, 3033749)]  # way 128512266 (tunnel=culvert)
# Tramo real de la carretera (primary) que cruza por debajo del paso superior de la Ma-15 (way 4346991): no es agua.
CARRETERA_BAJO_MA15 = [(39561320, 2993494), (39560417, 2994203)]


def segmentos(puntos):
    return list(zip(puntos, puntos[1:]))


class CruzaAguaRealTest(unittest.TestCase):
    def test_puente_sobre_torrente_real_cruza(self):
        self.assertTrue(vn.cruza_agua(CAN_BLAU, segmentos(TORRENT_SANT_MIQUEL_1)))
        self.assertTrue(vn.cruza_agua(CAN_CAPELLI, segmentos(TORRENT_SANT_MIQUEL_2)))

    def test_el_arroyo_de_otro_puente_no_cuenta(self):
        self.assertFalse(vn.cruza_agua(CAN_BLAU, segmentos(TORRENT_SANT_MIQUEL_2)))
        self.assertFalse(vn.cruza_agua(CAN_CAPELLI, segmentos(TORRENT_SANT_MIQUEL_1)))

    def test_paso_superior_sin_agua_no_cruza(self):
        self.assertFalse(vn.cruza_agua(PASO_SUPERIOR_MA15, []))
        self.assertFalse(vn.cruza_agua(ROTONDA_ELEVADA, []))
        # Cruzar otra carretera no es cruzar agua: solo se pasan segmentos de agua.
        self.assertTrue(vn.segmentos_se_cortan(*PASO_SUPERIOR_MA15, *CARRETERA_BAJO_MA15))
        self.assertFalse(vn.cruza_agua(PASO_SUPERIOR_MA15, segmentos(TORRENT_SANT_MIQUEL_1)))

    def test_torrente_entubado_real_se_excluye(self):
        # La geometría corta (hay arroyo bajo el puente), pero el arroyo lleva tunnel=culvert.
        self.assertTrue(vn.cruza_agua(MA3500_SOBRE_ALCANTARILLA, segmentos(TORRENT_DE_MURO_ENTUBADO)))
        self.assertIsNone(vn.clase_agua({"waterway": "stream", "tunnel": "culvert", "name": "torrent de Muro"}))
        self.assertEqual(vn.clase_agua({"waterway": "stream", "intermittent": "yes"}), "linea")


class CruzaAguaSinteticoTest(unittest.TestCase):
    BASE = (39_700_000, 3_000_000)

    def p(self, dlat, dlon):
        return (self.BASE[0] + dlat, self.BASE[1] + dlon)

    def test_corta_en_aspa(self):
        puente = [self.p(0, 0), self.p(0, 400)]
        rio = [(self.p(-200, 200), self.p(200, 200))]
        self.assertTrue(vn.cruza_agua(puente, rio))

    def test_tocar_cuenta_en_extremo_y_en_el_medio(self):
        puente = [self.p(0, 0), self.p(0, 400)]
        self.assertTrue(vn.cruza_agua(puente, [(self.p(0, 400), self.p(300, 500))]))  # toca el extremo del puente
        self.assertTrue(vn.cruza_agua(puente, [(self.p(0, 200), self.p(300, 200))]))  # el arroyo acaba sobre el puente
        self.assertTrue(vn.cruza_agua(puente, [(self.p(0, 100), self.p(0, 300))]))  # colineal y solapado

    def test_paralelo_cercano_no_cuenta(self):
        puente = [self.p(0, 0), self.p(0, 400)]
        self.assertFalse(vn.cruza_agua(puente, [(self.p(10, 0), self.p(10, 400))]))
        self.assertFalse(vn.cruza_agua(puente, [(self.p(0, 401), self.p(300, 401))]))  # a 1 e-6 grados del extremo
        self.assertFalse(vn.cruza_agua(puente, [(self.p(0, 500), self.p(0, 900))]))  # colineal pero separado

    def test_puente_con_curva_y_arroyo_en_el_segundo_tramo(self):
        puente = [self.p(0, 0), self.p(0, 200), self.p(300, 200)]
        self.assertTrue(vn.cruza_agua(puente, [(self.p(150, 100), self.p(150, 300))]))
        self.assertFalse(vn.cruza_agua(puente, [(self.p(150, 300), self.p(150, 500))]))

    def test_extremo_dentro_de_un_lago_cerrado(self):
        lago = [self.p(-500, -500), self.p(-500, 500), self.p(500, 500), self.p(500, -500), self.p(-500, -500)]
        pasarela_corta = [self.p(0, 0), self.p(0, 100)]  # entera dentro: no corta el contorno
        self.assertFalse(vn.cruza_agua(pasarela_corta, segmentos(lago)))
        self.assertTrue(vn.cruza_agua(pasarela_corta, segmentos(lago), [lago]))
        fuera = [self.p(0, 1000), self.p(0, 1100)]
        self.assertFalse(vn.cruza_agua(fuera, segmentos(lago), [lago]))

    def test_punto_en_anillo(self):
        cuadro = [self.p(0, 0), self.p(0, 100), self.p(100, 100), self.p(100, 0), self.p(0, 0)]
        self.assertTrue(vn.punto_en_anillo(self.p(50, 50), cuadro))
        self.assertTrue(vn.punto_en_anillo(self.p(0, 50), cuadro))  # borde
        self.assertTrue(vn.punto_en_anillo(self.p(100, 100), cuadro))  # vértice
        self.assertFalse(vn.punto_en_anillo(self.p(150, 50), cuadro))
        self.assertFalse(vn.punto_en_anillo(self.p(50, 150), cuadro))
        concavo = [self.p(0, 0), self.p(0, 300), self.p(100, 300), self.p(100, 100), self.p(300, 100), self.p(300, 0),
                   self.p(0, 0)]  # en L
        self.assertTrue(vn.punto_en_anillo(self.p(200, 50), concavo))
        self.assertFalse(vn.punto_en_anillo(self.p(200, 200), concavo))

    def test_puente_degenerado(self):
        self.assertFalse(vn.cruza_agua([], [(self.p(0, 0), self.p(1, 1))]))
        self.assertTrue(vn.cruza_agua([self.p(5, 5)], [(self.p(0, 0), self.p(10, 10))]))

    def test_clase_agua(self):
        self.assertEqual(vn.clase_agua({"waterway": "river"}), "linea")
        for w in ("stream", "canal", "ditch", "drain"):
            self.assertEqual(vn.clase_agua({"waterway": w, "intermittent": "yes"}), "linea")
        self.assertIsNone(vn.clase_agua({"waterway": "drain", "tunnel": "culvert"}))
        self.assertIsNone(vn.clase_agua({"waterway": "stream", "tunnel": "yes"}))
        self.assertIsNone(vn.clase_agua({"waterway": "canal", "covered": "yes"}))
        self.assertEqual(vn.clase_agua({"waterway": "canal", "tunnel": "no"}), "linea")
        self.assertIsNone(vn.clase_agua({"waterway": "weir"}))
        self.assertIsNone(vn.clase_agua({"waterway": "dam"}))
        self.assertEqual(vn.clase_agua({"natural": "water", "water": "reservoir"}), "contorno")
        self.assertEqual(vn.clase_agua({"waterway": "riverbank"}), "contorno")
        self.assertEqual(vn.clase_agua({}, miembro_de_agua=True), "contorno")
        self.assertIsNone(vn.clase_agua({"highway": "primary"}))


class IndiceAguaTest(unittest.TestCase):
    BASE = (39_700_000, 3_000_000)

    def p(self, dlat, dlon):
        return (self.BASE[0] + dlat, self.BASE[1] + dlon)

    def test_solo_guarda_el_agua_cerca_de_puentes(self):
        puente = [self.p(0, 0), self.p(0, 400)]
        indice = vn.IndiceAgua(set(vn.celdas_caja(puente)))
        indice.anadir([self.p(-200, 200), self.p(200, 200)])  # cruza
        indice.anadir([self.p(-200, 50_000), self.p(200, 50_000)])  # a 5 km: no se guarda
        indice.anadir([self.p(10, 0), self.p(10, 400)])  # paralelo, cerca: se guarda pero no cuenta
        self.assertEqual(indice.guardados, 2)
        self.assertTrue(indice.cruza(puente))
        solo_paralelo = vn.IndiceAgua(set(vn.celdas_caja(puente)))
        solo_paralelo.anadir([self.p(10, 0), self.p(10, 400)])
        self.assertFalse(solo_paralelo.cruza(puente))

    def test_segmento_largo_que_cruza_muchas_celdas(self):
        puente = [self.p(0, 0), self.p(0, 400)]
        indice = vn.IndiceAgua(set(vn.celdas_caja(puente)))
        indice.anadir([self.p(-2_000_000, 200), self.p(2_000_000, 200)])  # un solo segmento de ~440 km
        self.assertTrue(indice.cruza(puente))
        self.assertEqual(indice.guardados, 1)

    def test_puente_a_caballo_de_dos_celdas(self):
        # La celda cambia cada 5000 e6: este puente cruza el límite entre celdas y el arroyo está en la otra.
        puente = [(39_699_900, 3_000_000), (39_700_100, 3_000_000)]
        self.assertNotEqual(vn.celda(*puente[0]), vn.celda(*puente[1]))
        indice = vn.IndiceAgua(set(vn.celdas_caja(puente)))
        indice.anadir([(39_700_050, 2_999_900), (39_700_050, 3_000_100)])
        self.assertTrue(indice.cruza(puente))

    def test_extremo_en_lago_registrado_por_celda(self):
        lago = [self.p(-500, -500), self.p(-500, 500), self.p(500, 500), self.p(500, -500), self.p(-500, -500)]
        puente = [self.p(0, 0), self.p(0, 100)]
        indice = vn.IndiceAgua(set(vn.celdas_caja(puente)))
        indice.anadir(lago, contorno=True)
        self.assertTrue(indice.cruza(puente))


class LineaViaTest(unittest.TestCase):
    def test_columna_final_cruza_agua(self):
        campos = vn.campos_via({"bridge": "yes", "surface": "asphalt"})
        self.assertEqual(vn.linea_via(7, campos), "V\t7\tyes\t\t\t\t\t\tasphalt\t0\n")
        self.assertEqual(vn.linea_via(7, campos, True), "V\t7\tyes\t\t\t\t\t\tasphalt\t1\n")
        self.assertTrue(vn.es_puente(campos))
        self.assertFalse(vn.es_puente(vn.campos_via({"bridge": "no", "lanes": "2"})))
        self.assertFalse(vn.es_puente(vn.campos_via({"tunnel": "yes"})))

    def test_la_columna_derivada_no_crea_lineas_v(self):
        self.assertIsNone(vn.campos_via({"highway": "primary", "name": "Ma-10"}))
        self.assertEqual(len(vn.ETIQUETAS_VIA), 7)

    def test_perfil_sigue_leyendo_lineas_con_la_columna_extra(self):
        lineas = ["V\t1\tyes\t\t\t\t\t\t\t1\n", "V\t2\t\tbuilding_passage\t\t\t\t\t\t0\n", "V\t3\tno\tno\t\t2\t\t\t\t0\n"]
        self.assertEqual(vn.ids_estructuras(lineas), {"1", "2"})


@unittest.skipUnless(T.HAY_OSMIUM, "pyosmium no esta instalado")
class EtiquetasPbfTest(unittest.TestCase):
    """`etiquetas` de extremo a extremo con un PBF sintético (dos pasadas de pyosmium)."""

    def escribir_pbf(self, ruta):
        import osmium
        from osmium.osm import mutable

        lat, lon = 39.70, 3.00

        def nodo(i, dlat, dlon):
            return mutable.Node(id=i, location=(lon + dlon, lat + dlat))

        nodos = [
            # arroyo vertical a lon+0.002 (ids 1-2) y arroyo entubado vertical a lon+0.010 (ids 3-4)
            nodo(1, -0.002, 0.002), nodo(2, 0.002, 0.002), nodo(3, -0.002, 0.010), nodo(4, 0.002, 0.010),
            # puente A (5-6) cruza el arroyo; B (7-8) cruza el entubado; C (9-10) paralelo al arroyo; D (11-12) toca el arroyo
            nodo(5, 0.0, 0.0), nodo(6, 0.0, 0.004), nodo(7, 0.0, 0.008), nodo(8, 0.0, 0.012),
            nodo(9, 0.0005, 0.0021), nodo(10, 0.0015, 0.0021), nodo(11, -0.001, 0.0), nodo(12, -0.001, 0.002),
            # lago cerrado (13-16) con un puente E (17-18) entero dentro (no corta el contorno)
            nodo(13, 0.010, 0.020), nodo(14, 0.010, 0.030), nodo(15, 0.020, 0.030), nodo(16, 0.020, 0.020),
            nodo(17, 0.014, 0.024), nodo(18, 0.014, 0.026),
            # contorno de multipolygon (19-22) sin etiquetas en el way y puente F (23-24) que lo cruza; flyover G (25-26) lejos
            nodo(19, -0.020, 0.020), nodo(20, -0.020, 0.030), nodo(21, -0.010, 0.030), nodo(22, -0.010, 0.020),
            nodo(23, -0.015, 0.019), nodo(24, -0.015, 0.021), nodo(25, 0.030, -0.030), nodo(26, 0.030, -0.029),
            # túnel H (27-28) que cruza el arroyo: tunnel no es puente
            nodo(27, 0.001, 0.0), nodo(28, 0.001, 0.004),
        ]
        puente = {"highway": "secondary", "bridge": "yes"}
        vias = [
            mutable.Way(id=100, nodes=[1, 2], tags={"waterway": "stream"}),
            mutable.Way(id=101, nodes=[3, 4], tags={"waterway": "stream", "tunnel": "culvert"}),
            mutable.Way(id=102, nodes=[5, 6], tags=puente),
            mutable.Way(id=103, nodes=[7, 8], tags=puente),
            mutable.Way(id=104, nodes=[9, 10], tags=puente),
            mutable.Way(id=105, nodes=[11, 12], tags=puente),
            mutable.Way(id=106, nodes=[13, 14, 15, 16, 13], tags={"natural": "water"}),
            mutable.Way(id=107, nodes=[17, 18], tags=puente),
            mutable.Way(id=108, nodes=[19, 20, 21, 22, 19]),
            mutable.Way(id=109, nodes=[23, 24], tags=puente),
            mutable.Way(id=110, nodes=[25, 26], tags=puente),
            mutable.Way(id=111, nodes=[27, 28], tags={"highway": "secondary", "tunnel": "yes"}),
            mutable.Way(id=112, nodes=[5, 6], tags={"highway": "secondary", "lanes": "2"}),
        ]
        relaciones = [mutable.Relation(id=200, members=[("w", 108, "outer")],
                                       tags={"type": "multipolygon", "natural": "water"})]
        with osmium.SimpleWriter(ruta, overwrite=True) as w:
            for n in sorted(nodos, key=lambda x: x.id):
                w.add_node(n)
            for v in vias:
                w.add_way(v)
            for r in relaciones:
                w.add_relation(r)

    def test_columna_cruza_agua_en_el_tsv(self):
        with tempfile.TemporaryDirectory() as carpeta:
            pbf = os.path.join(carpeta, "sintetico.osm.pbf")
            destino = os.path.join(carpeta, "etiquetas.tsv")
            self.escribir_pbf(pbf)
            self.assertEqual(vn.cmd_etiquetas(pbf, destino), 0)
            with open(destino, encoding="utf-8") as f:
                v = {c[1]: c for c in (linea.rstrip("\n").split("\t") for linea in f) if c[0] == "V"}
        cruza = {i: c[-1] for i, c in v.items()}
        self.assertEqual(
            cruza,
            {"102": "1",  # sobre el arroyo
             "103": "0",  # sobre un arroyo entubado
             "104": "0",  # paralelo cerca
             "105": "1",  # toca el arroyo con un extremo
             "107": "1",  # dentro de un lago cerrado, sin cortar el contorno
             "109": "1",  # cruza el contorno de un multipolygon (way sin etiquetas, miembro outer)
             "110": "0",  # paso superior sin agua
             "111": "0",  # túnel: no es puente
             "112": "0"})  # vía con lanes, sin puente
        self.assertTrue(all(len(c) == 10 for c in v.values()), "V + id + 7 etiquetas + cruza_agua")
        self.assertEqual(v["111"][2:4], ["", "yes"])


if __name__ == "__main__":
    unittest.main()
