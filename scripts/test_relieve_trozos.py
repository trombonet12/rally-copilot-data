"""Pruebas de scripts/relieve_trozos.py (pirámide, z7 y z8 y unión de partes; sin GDAL: el PNG se sustituye por bytes simples).

Necesitan numpy: se saltan si no está (el Python del CI no lo trae; sí el de `relieve.sh`).
"""

import os
import sqlite3
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(__file__))

import relieve_trozos as R  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None

ZT, ZD = 9, 10  # trozo de z9 con DEM de z10: 1024 x 1024 px (en producción z13: 8192 x 8192)


def fake_png(alt):
    """Sustituye al PNG de GDAL: guarda la altura en float32 comprimida para poder compararla."""
    return zlib.compress(np.asarray(alt, dtype="<f4").tobytes())


def leer_fake(datos):
    return np.frombuffer(zlib.decompress(datos), dtype="<f4").reshape(R.TAM, R.TAM)


@unittest.skipIf(np is None, "numpy no instalado")
class AlturasTest(unittest.TestCase):
    def test_sanear_pone_a_cero_lo_que_no_es_una_altura(self):
        a = np.array([[5.0, -200.0, 1e9, np.nan], [0.0, 100.0, 3000.0, -99.0]], dtype=np.float32)
        invalidos, maximo = R.sanear(a, 2500.0)
        self.assertEqual(invalidos, 4)  # -200, 1e9, NaN y 3000 (>= max valida); el 0 y el -99 valen
        self.assertEqual(a.tolist()[0], [5.0, 0.0, 0.0, 0.0])
        self.assertEqual(a.tolist()[1], [0.0, 100.0, 0.0, -99.0])
        self.assertEqual(maximo, 100.0)

    def test_promediar2_es_la_media_de_cada_bloque_2x2(self):
        a = np.arange(16, dtype=np.float32).reshape(4, 4)
        self.assertEqual(R.promediar2(a).tolist(), [[2.5, 4.5], [10.5, 12.5]])

    def test_piramide_baja_un_nivel_en_cada_paso(self):
        dem = np.ones((1024, 1024), dtype=np.float32) * 7
        niveles = R.piramide(dem, ZT, ZD)
        self.assertEqual(sorted(niveles), [9, 10])
        self.assertEqual(niveles[9].shape, (512, 512))
        self.assertEqual(float(niveles[9].max()), 7.0)
        grande = R.piramide(np.zeros((8192, 8192), dtype=np.float32), 9, 13)
        self.assertEqual({z: a.shape[0] for z, a in grande.items()}, {13: 8192, 12: 4096, 11: 2048, 10: 1024, 9: 512})

    def test_las_teselas_con_tierra_llevan_las_coordenadas_del_trozo(self):
        dem = np.zeros((1024, 1024), dtype=np.float32)
        dem[0:10, 600:610] = 50.0  # arriba a la derecha: fila 0, columna 1 de las teselas de z10
        niveles = R.piramide(dem, ZT, ZD)
        teselas = [(z, x, y) for z, x, y, _ in R.teselas_con_tierra(niveles, 5, 7, ZT)]
        self.assertEqual(teselas, [(9, 5, 7), (10, 11, 14)])  # z10: tx = 5*2 + 1, ty = 7*2 + 0
        self.assertEqual(list(R.teselas_con_tierra({9: np.zeros((512, 512), dtype=np.float32)}, 0, 0, ZT)), [])  # mar abierto

    def test_terrarium_ida_y_vuelta_a_cuarto_de_metro(self):
        alt = np.full((512, 512), 1234.57, dtype=np.float64)
        alt[0, 0] = -3.0
        alt[0, 1] = 0.0
        alt[0, 2] = 3713.0
        r, g, b = R.terrarium_canales(alt)
        decodificada = r.astype(np.float64) * 256 + g + b / 256.0 - 32768.0
        self.assertLessEqual(float(np.abs(decodificada - alt).max()), 0.25)
        self.assertEqual(float(decodificada[0, 2]), 3713.0)

    def test_padres_promedia_con_el_hijo_ausente_a_cero(self):
        hijo = np.full((512, 512), 40.0, dtype=np.float32)
        res = R.padres({(10, 6): hijo, (11, 7): hijo})  # hijos (0,0) y (1,1) del padre (5, 3)
        self.assertEqual(sorted(res), [(5, 3)])
        # el padre tiene la mitad de resolución: cada cuadrante de 256 x 256 px es un hijo (2 x 2 px -> 1 px)
        self.assertEqual((float(res[(5, 3)][0, 0]), float(res[(5, 3)][255, 255])), (40.0, 40.0))  # hijo (0, 0)
        self.assertEqual(float(res[(5, 3)][0, 511]), 0.0)  # hijo (1, 0) ausente = mar
        self.assertEqual(float(res[(5, 3)][511, 511]), 40.0)  # hijo (1, 1)
        self.assertEqual(R.padres({(10, 6): np.zeros((512, 512), dtype=np.float32)}), {})

    def test_un_hijo_se_coloca_segun_su_paridad(self):
        # (x par, y par) = arriba a la izquierda; (x impar, y par) = arriba a la derecha
        a = np.full((512, 512), 8.0, dtype=np.float32)
        der = R.padres({(1, 0): a})[(0, 0)]
        self.assertEqual((float(der[0, 0]), float(der[0, 511])), (0.0, 8.0))
        abajo = R.padres({(0, 1): a})[(0, 0)]
        self.assertEqual((float(abajo[0, 0]), float(abajo[511, 0])), (0.0, 8.0))


@unittest.skipIf(np is None, "numpy no instalado")
class UnirPartesTest(unittest.TestCase):
    def _parte(self, ruta, trozos):
        con = R.abrir_mbtiles(ruta, con_alturas_z9=True)
        for tx, ty, dem in trozos:
            R.guardar_trozo(con, R.piramide(dem, ZT, ZD), tx, ty, codificar=fake_png, zoom_trozo=ZT)
        con.close()

    def _dem(self, valor):
        dem = np.zeros((1024, 1024), dtype=np.float32)
        dem[100:900, 100:900] = valor
        return dem

    def test_guardar_trozo_escribe_teselas_filas_tms_y_altura_maxima(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "p.mbtiles")
            self._parte(ruta, [(5, 7, self._dem(300.0)), (6, 7, self._dem(900.0))])
            con = sqlite3.connect(ruta)
            filas = con.execute("SELECT zoom_level, tile_column, tile_row FROM tiles ORDER BY 1, 2, 3").fetchall()
            self.assertIn((9, 5, (1 << 9) - 1 - 7), filas)  # fila TMS = 2^z - 1 - y
            self.assertIn((9, 6, (1 << 9) - 1 - 7), filas)
            self.assertEqual(len([f for f in filas if f[0] == 10]), 8)  # 4 teselas de z10 por trozo
            self.assertEqual(float(con.execute("SELECT value FROM metadata WHERE name = 'altura_maxima'").fetchone()[0]), 900.0)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM alturas_z9").fetchone()[0], 2)
            con.close()

    def test_unir_construye_z8_y_z7_con_la_media_en_coma_flotante(self):
        with tempfile.TemporaryDirectory() as d:
            p1, p2, salida = (os.path.join(d, n) for n in ("p1.mbtiles", "p2.mbtiles", "out.mbtiles"))
            self._parte(p1, [(4, 6, self._dem(400.0))])  # z9 (4, 6): hijo (0, 0) del padre z8 (2, 3)
            self._parte(p2, [(5, 7, self._dem(800.0))])  # z9 (5, 7): hijo (1, 1) del mismo padre
            codigo, resumen = R.unir([p1, p2], salida, {"nombre": "Relieve test", "bbox": "0,0,1,1", "atribucion": "MDT05"},
                                     (700.0, 900.0), codificar=fake_png)
            self.assertEqual(codigo, 0, resumen)
            con = sqlite3.connect(salida)
            z8 = con.execute("SELECT tile_data FROM tiles WHERE zoom_level = 8 AND tile_column = 2 AND tile_row = ?",
                             ((1 << 8) - 1 - 3,)).fetchone()
            alt8 = leer_fake(z8[0])
            # cada cuadrante del padre de z8 es un hijo de z9 a media resolución (el hijo ausente = mar)
            self.assertAlmostEqual(float(alt8[100, 100]), 400.0, places=3)  # arriba-izq: hijo (0, 0)
            self.assertAlmostEqual(float(alt8[400, 400]), 800.0, places=3)  # abajo-der: hijo (1, 1)
            self.assertAlmostEqual(float(alt8[100, 400]), 0.0, places=3)  # arriba-der: hijo (1, 0) ausente
            z7 = con.execute("SELECT tile_data FROM tiles WHERE zoom_level = 7 AND tile_column = 1 AND tile_row = ?",
                             ((1 << 7) - 1 - 1,)).fetchone()
            self.assertIsNotNone(z7)  # padre de (2, 3) en z8
            meta = dict(con.execute("SELECT name, value FROM metadata").fetchall())
            self.assertEqual((meta["minzoom"], meta["maxzoom"], meta["format"], meta["bounds"]), ("7", "10", "png", "0,0,1,1"))
            self.assertEqual(meta["attribution"], "MDT05")
            self.assertTrue(resumen.startswith("relieve: z7 1, z8 1, z9 2, z10 "))
            con.close()

    def test_unir_falla_si_la_altura_maxima_no_es_la_esperada(self):
        with tempfile.TemporaryDirectory() as d:
            p1, salida = os.path.join(d, "p1.mbtiles"), os.path.join(d, "out.mbtiles")
            self._parte(p1, [(4, 6, self._dem(400.0))])
            codigo, resumen = R.unir([p1], salida, {"nombre": "x", "bbox": "0,0,1,1", "atribucion": "a"}, (3000.0, 3500.0),
                                     codificar=fake_png)
        self.assertEqual(codigo, 1)
        self.assertIn("fuera de lo esperable", resumen)

    def test_unir_rechaza_trozos_repetidos_entre_partes(self):
        with tempfile.TemporaryDirectory() as d:
            p1, p2, salida = (os.path.join(d, n) for n in ("p1.mbtiles", "p2.mbtiles", "out.mbtiles"))
            self._parte(p1, [(4, 6, self._dem(400.0))])
            self._parte(p2, [(4, 6, self._dem(400.0))])
            with self.assertRaises(sqlite3.IntegrityError):
                R.unir([p1, p2], salida, {"nombre": "x", "bbox": "0,0,1,1", "atribucion": "a"}, (0.0, 1000.0), codificar=fake_png)

    def test_unir_sin_teselas_falla(self):
        with tempfile.TemporaryDirectory() as d:
            p1, salida = os.path.join(d, "p1.mbtiles"), os.path.join(d, "out.mbtiles")
            R.abrir_mbtiles(p1, con_alturas_z9=True).close()
            codigo, resumen = R.unir([p1], salida, {"nombre": "x", "bbox": "0,0,1,1", "atribucion": "a"}, (0.0, 1.0),
                                     codificar=fake_png)
        self.assertEqual(codigo, 1)
        self.assertIn("Ninguna parte", resumen)


class SinNumpyTest(unittest.TestCase):
    def test_el_modulo_se_importa_sin_gdal_ni_numpy(self):
        self.assertAlmostEqual(R.lado(9), 2 * R.ORIGEN / 512)
        self.assertEqual(R.fila_tms(9, 0), 511)


if __name__ == "__main__":
    unittest.main()
