"""Pruebas de scripts/relieve_plan.py (plan de trozos del relieve; sin GDAL ni red)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import regiones  # noqa: E402
import relieve_plan as P  # noqa: E402

MALLORCA = (2.30, 39.26, 3.50, 39.97)


class RelievePlanTest(unittest.TestCase):
    def test_teselas_conocidas(self):
        # Catedral de Palma (39.5675, 2.6483): z16 33250/24913, luego su ancestro en cada zoom.
        for z in (9, 13):
            t = P.rango((2.6483, 39.5675, 2.6483, 39.5675), z)
            self.assertEqual(t[:2], (33250 >> (16 - z), 24913 >> (16 - z)))
            self.assertEqual(t[:2], t[2:])

    def test_ida_y_vuelta_de_mercator(self):
        x, y = P.merc(2.6483, 39.5675)
        lon, lat = P.desmerc(x, y)
        self.assertAlmostEqual(lon, 2.6483, places=9)
        self.assertAlmostEqual(lat, 39.5675, places=9)

    def test_los_trozos_cubren_el_bbox_sin_solaparse_ni_dejar_huecos_a_z13(self):
        lista = P.trozos(MALLORCA)
        a0, b0, a1, b1 = P.rango(MALLORCA, 13)
        cubiertas = set()
        for tr in lista:
            tx0, ty0, tx1, ty1 = tr["teselas"][13]
            self.assertEqual((tx1 - tx0 + 1, ty1 - ty0 + 1), (16, 16))
            for tx in range(tx0, tx1 + 1):
                for ty in range(ty0, ty1 + 1):
                    self.assertNotIn((tx, ty), cubiertas)
                    cubiertas.add((tx, ty))
        esperadas = {(x, y) for x in range(a0, a1 + 1) for y in range(b0, b1 + 1)}
        self.assertTrue(esperadas <= cubiertas)
        self.assertLess(len(cubiertas), len(esperadas) * 3)  # sobra poco: son trozos enteros de z9

    def test_cada_trozo_trae_enteras_sus_teselas_de_z9_a_z13(self):
        tr = P.trozos(MALLORCA)[0]
        self.assertEqual(sorted(tr["teselas"]), [9, 10, 11, 12, 13])
        self.assertEqual(tr["teselas"][9], (tr["tx"], tr["ty"], tr["tx"], tr["ty"]))
        self.assertEqual(tr["px"], 8192)
        minx, miny, maxx, maxy = tr["bounds"]
        self.assertAlmostEqual(maxx - minx, P.lado(9))
        self.assertAlmostEqual((maxx - minx) / tr["px"], P.lado(13) / P.TAM)  # 1 px del DEM = 1 px de tesela de z13

    def test_el_bbox_del_trozo_lleva_un_margen_de_un_pixel(self):
        tr = P.trozos(MALLORCA)[0]
        lon0, lat0 = P.desmerc(tr["bounds"][0], tr["bounds"][1])
        self.assertLess(tr["bbox"][0], lon0)
        self.assertLess(tr["bbox"][1], lat0)

    def test_el_dem_de_un_trozo_cabe_en_memoria_aunque_la_region_no(self):
        andalucia = regiones.region_de(regiones.cargar_catalogo(), "es-an")["bbox"]
        lista = P.trozos(andalucia)
        px_total = len(lista) * 8192 * 8192
        self.assertGreater(px_total, 1.5e9)  # un DEM único de Andalucía: miles de millones de píxeles
        self.assertEqual(lista[0]["px"] ** 2 * 4, 256 * 1024 * 1024)  # pero cada trozo, 256 MB en float32
        self.assertTrue(30 < len(lista) < 120, len(lista))

    def test_canarias_se_parte_en_trozos_independientes(self):
        cn = regiones.region_de(regiones.cargar_catalogo(), "es-cn")["bbox"]
        lista = P.trozos(cn)
        self.assertGreater(len(lista), 4)
        self.assertEqual(len({(t["tx"], t["ty"]) for t in lista}), len(lista))


if __name__ == "__main__":
    unittest.main()
