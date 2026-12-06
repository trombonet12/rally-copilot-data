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

    def test_el_nucleo_es_el_trozo_exacto_en_wgs84_y_el_recuadro_wcs_lo_rodea(self):
        for t in P.trozos(MALLORCA):
            oeste, sur, este, norte = t["nucleo"]
            self.assertLess(oeste, este)
            self.assertLess(sur, norte)
            self.assertLess(t["bbox"][0], oeste)
            self.assertGreater(t["bbox"][2], este)
            self.assertLess(t["bbox"][1], sur)
            self.assertGreater(t["bbox"][3], norte)
            # el núcleo de un trozo empieza donde acaba el del vecino (sin huecos ni solapes: pertenencia semiabierta)
        a, b = P.trozos(MALLORCA)[:2]
        if a["ty"] == b["ty"]:
            self.assertAlmostEqual(a["nucleo"][2], b["nucleo"][0], places=7)


class TrozosDeRegionTest(unittest.TestCase):
    CAT = regiones.cargar_catalogo()

    def region(self, id_):
        return regiones.region_de(self.CAT, id_)

    def test_solo_salen_los_trozos_que_cortan_el_contorno(self):
        # Baleares: recuadro enorme de mar, pero las islas caen en pocos trozos de z9
        ib = self.region("es-ib")
        todos = P.trozos(tuple(ib["bbox"]))
        con_tierra = P.trozos_de_region(ib)
        self.assertLess(len(con_tierra), len(todos))
        self.assertEqual(len(con_tierra), 13)
        # el trozo de la catedral de Palma está; el de la mitad del mar entre Ibiza y Argelia, no
        palma = P.rango((2.6483, 39.5675, 2.6483, 39.5675), 9)[:2]
        self.assertIn(palma, {(t["tx"], t["ty"]) for t in con_tierra})
        mar = P.rango((3.5, 38.0, 3.5, 38.0), 9)[:2]
        self.assertNotIn(mar, {(t["tx"], t["ty"]) for t in con_tierra})

    def test_ceuta_y_melilla_son_un_solo_trozo_cada_una(self):
        for id_ in ("es-ce", "es-ml"):
            self.assertEqual(len(P.trozos_de_region(self.region(id_))), 1, id_)

    def test_los_trozos_de_cada_region_cubren_todo_su_contorno(self):
        # cada vértice del contorno cae dentro del núcleo de algún trozo seleccionado
        for r in self.CAT["regiones"]:
            sel = P.trozos_de_region(r)
            self.assertTrue(sel, r["id"])
            for anillo in regiones.anillos_de_contorno(r["contorno"]):
                for lat, lon in anillo:
                    self.assertTrue(any(t["nucleo"][0] <= lon <= t["nucleo"][2] and t["nucleo"][1] <= lat <= t["nucleo"][3]
                                        for t in sel), (r["id"], lat, lon))

    def test_cruce_de_contorno_en_los_cuatro_casos(self):
        cuadrado = regiones.Anillo([(0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0)])  # (lat, lon)
        self.assertTrue(P.rect_cruza_contorno((4, 4, 6, 6), [cuadrado]))  # recuadro dentro del anillo (esquinas dentro)
        self.assertTrue(P.rect_cruza_contorno((-5, -5, 15, 15), [cuadrado]))  # anillo dentro del recuadro (vértices dentro)
        self.assertTrue(P.rect_cruza_contorno((8, 4, 12, 6), [cuadrado]))  # una arista corta el recuadro
        self.assertTrue(P.rect_cruza_contorno((-2, 4, 12, 6), [cuadrado]))  # cruza de lado a lado sin vértices dentro
        self.assertFalse(P.rect_cruza_contorno((20, 20, 25, 25), [cuadrado]))
        self.assertFalse(P.rect_cruza_contorno((11, 4, 14, 6), [cuadrado]))  # al lado, sin tocar (fuera del margen)
        self.assertTrue(P.rect_cruza_contorno((10.001, 4, 14, 6), [cuadrado]))  # a 100 m: dentro del margen de 200 m

    def test_segmentos(self):
        self.assertTrue(P._segmentos_se_cruzan((0, 0), (2, 2), (0, 2), (2, 0)))
        self.assertFalse(P._segmentos_se_cruzan((0, 0), (1, 1), (2, 2), (3, 3)))  # colineales sin tocarse
        self.assertTrue(P._segmentos_se_cruzan((0, 0), (2, 2), (2, 2), (3, 0)))  # se tocan en un extremo
        self.assertFalse(P._segmentos_se_cruzan((0, 0), (1, 0), (0, 1), (1, 1)))  # paralelos


class PartesTest(unittest.TestCase):
    def test_numero_de_partes(self):
        self.assertEqual([P.numero_de_partes(n) for n in (0, 1, 10, 11, 20, 21, 46)], [0, 1, 1, 2, 2, 3, 5])

    def test_las_partes_son_contiguas_disjuntas_y_de_tamano_parecido(self):
        for n in (1, 9, 10, 11, 36, 37, 46):
            lista = list(range(n))
            de = P.numero_de_partes(n)
            partes = [P.parte_de(lista, k, de) for k in range(1, de + 1)]
            self.assertEqual([x for p in partes for x in p], lista)
            self.assertLessEqual(max(map(len, partes)), P.TROZOS_POR_PARTE)
            self.assertLessEqual(max(map(len, partes)) - min(map(len, partes)), 1)

    def test_parte_fuera_de_rango(self):
        with self.assertRaises(ValueError):
            P.parte_de([1, 2, 3], 0, 2)
        with self.assertRaises(ValueError):
            P.parte_de([1, 2, 3], 3, 2)

    def test_linea_tsv_tiene_14_campos_para_relieve_sh(self):
        t = P.trozos_de_region(regiones.region_de(regiones.cargar_catalogo(), "es-ml"))[0]
        campos = P.linea_tsv(t).split(" ")
        self.assertEqual(len(campos), 14)
        self.assertEqual((int(campos[0]), int(campos[1])), (t["tx"], t["ty"]))
        self.assertEqual([float(c) for c in campos[2:6]], [round(v, 6) for v in t["bounds"]])
        self.assertEqual([float(c) for c in campos[10:]], t["nucleo"])

    def test_la_cli_da_el_resumen_y_las_lineas_de_una_parte(self):
        import contextlib
        import io

        def ejecutar(*args):
            salida = io.StringIO()
            antes = sys.argv
            try:
                sys.argv = ["relieve_plan.py", *args]
                with contextlib.redirect_stdout(salida):
                    self.assertEqual(P.main(), 0)
            finally:
                sys.argv = antes
            return salida.getvalue()

        self.assertEqual(ejecutar("--region", "es-an", "--resumen").strip(), '{"region":"es-an","trozos":36,"partes":4}')
        lineas = [ejecutar("--region", "es-an", "--parte", k, "--de", "4", "--tsv") for k in ("1", "2", "3", "4")]
        self.assertEqual([len(x.splitlines()) for x in lineas], [9, 9, 9, 9])
        todas = [l for x in lineas for l in x.splitlines()]
        self.assertEqual(len(set(todas)), 36)


if __name__ == "__main__":
    unittest.main()
