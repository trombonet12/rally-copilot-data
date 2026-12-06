"""Pruebas del perfil de altura por trozos de scripts/vias_notas.py (perfil-parcial y perfil-unir; sin GDAL ni red)."""

import contextlib
import gzip
import io
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import vias_notas as V  # noqa: E402


def altura(lat, lon):
    """Terreno inventado, en metros con dos decimales (los parciales van en cm)."""
    return round(100.0 + (lat - 39.0) * 1000.0 + (lon - 3.0) * 500.0, 2)


def escribir_vias(ruta, lineas):
    with gzip.open(ruta, "wt", encoding="utf-8", newline="\n") as f:
        f.write("#vias-mallorca v1\n")
        for linea in lineas:
            f.write(linea + "\n")


def via(id_, *puntos, bridge="", tunnel=""):
    coords = ";".join(f"{lat},{lon}" for lat, lon in puntos)
    return f"{id_}\tprimary\t\t\t\t\tMa-10\tCarretera\t\t{bridge}\t{tunnel}\t\t{coords}"


class FuncionesPurasTest(unittest.TestCase):
    def test_n_muestras_coincide_con_posiciones(self):
        azar = random.Random(7)
        casos = [[], [(39_000_000, 3_000_000)], [(39_000_000, 3_000_000)] * 2]
        for _ in range(300):
            n = azar.randint(2, 8)
            casos.append([(39_000_000 + azar.randint(-20_000, 20_000), 3_000_000 + azar.randint(-20_000, 20_000)) for _ in range(n)])
        for puntos in casos:
            self.assertEqual(V.n_muestras(puntos), len(V.posiciones(puntos)), puntos)
        # un tramo de exactamente 10 m (y 5 m de paso) deja las muestras 0, 5 y 10
        self.assertEqual(V.n_muestras([(39_000_000, 3_000_000), (39_000_090, 3_000_000)]), len(V.posiciones(
            [(39_000_000, 3_000_000), (39_000_090, 3_000_000)])))

    def test_el_nucleo_es_semiabierto(self):
        r = (3.0, 39.0, 3.1, 39.1)
        self.assertTrue(V.en_nucleo(39.0, 3.0, r))  # esquina suroeste: dentro
        self.assertFalse(V.en_nucleo(39.1, 3.05, r))  # borde norte: del trozo vecino
        self.assertFalse(V.en_nucleo(39.05, 3.1, r))  # borde este: del trozo vecino
        self.assertTrue(V.en_nucleo(39.0999, 3.0999, r))

    def test_descarte_barato_por_recuadro(self):
        r = (3.0, 39.0, 3.1, 39.1)
        self.assertTrue(V.via_toca_recorte([(39_050_000, 3_050_000)], r))
        self.assertFalse(V.via_toca_recorte([(39_200_000, 3_050_000), (39_300_000, 3_060_000)], r))  # al norte
        self.assertFalse(V.via_toca_recorte([(39_050_000, 3_100_000), (39_060_000, 3_200_000)], r))  # empieza en el borde este
        self.assertTrue(V.via_toca_recorte([(39_050_000, 2_900_000), (39_050_000, 3_050_000)], r))  # cruza la frontera oeste

    def test_tramos_contiguos_dentro_del_nucleo(self):
        r = (3.0, 39.0, 3.1, 39.1)
        # entra, sale, vuelve a entrar: tres tramos de índices
        m = [(0, 39.05, 2.9), (5, 39.05, 3.01), (10, 39.05, 3.02), (15, 39.05, 3.2), (20, 39.05, 3.05), (25, 39.05, 3.06)]
        self.assertEqual(V.tramos_en_nucleo(m, r), [(1, [1, 2]), (4, [4, 5])])
        self.assertEqual(V.tramos_en_nucleo([], r), [])

    def test_rellenar_y_rangos(self):
        self.assertEqual(V.rellenar(5, [(1, "10,20"), (4, "7")]), [None, 10, 20, None, 7])
        with self.assertRaises(ValueError):
            V.rellenar(3, [(2, "1,2")])
        with self.assertRaises(ValueError):
            V.rellenar(3, [(-1, "1")])
        self.assertEqual(V.rellenar(2, []), [None, None])

    def test_centimetros(self):
        self.assertEqual(V.centimetros(12.345), 1235)  # redondea al cm más cercano (los .5 hacia arriba)
        self.assertEqual(V.centimetros(-0.004), 0)
        self.assertEqual(V.centimetros(-0.006), -1)


class PerfilPorTrozosTest(unittest.TestCase):
    OESTE = (2.9, 38.9, 3.005, 39.1)  # dos trozos que se reparten la zona (frontera en lon 3.005)
    ESTE = (3.005, 38.9, 3.2, 39.1)

    def _generar(self, carpeta, lineas, recortes, etiquetas=("V\t2\tviaduct\t\t\t\t\t\t\n",)):
        vias = os.path.join(carpeta, "vias.tsv.gz")
        escribir_vias(vias, lineas)
        parciales = []
        for i, recorte in enumerate(recortes):
            ruta = os.path.join(carpeta, f"parcial-{i}.tsv.gz")
            with gzip.open(ruta, "wt", encoding="utf-8", newline="\n") as f:
                f.write(V.CABECERA_PARCIAL + "\n")
                for linea in lineas:
                    for texto in V.lineas_parcial(linea, altura, recorte):
                        f.write(texto)
            parciales.append(ruta)
        etiq = os.path.join(carpeta, "etiquetas.tsv")
        with open(etiq, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(etiquetas)
        destino = os.path.join(carpeta, "vias-notas.tsv.gz")
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(salida):
            codigo = V.cmd_perfil_unir(vias, etiq, destino, parciales, altura_min=100.0, altura_max=1000.0)
        with gzip.open(destino, "rt", encoding="utf-8") as f:
            contenido = f.read().splitlines()
        return codigo, contenido, salida.getvalue()

    def test_unir_los_parciales_da_lo_mismo_que_medir_la_via_entera(self):
        lineas = [
            via("1", (39_000_000, 2_950_000), (39_010_000, 3_060_000), (39_020_000, 3_150_000)),  # cruza la frontera de los trozos
            via("3", (38_950_000, 3_100_000), (38_960_000, 3_110_000)),  # entera en el trozo este
            via("4", (39_050_000, 3_004_000), (39_050_000, 3_006_000)),  # vuelve a cruzar la frontera a 5 m de ella
        ]
        with tempfile.TemporaryDirectory() as d:
            codigo, contenido, _ = self._generar(d, lineas, [self.OESTE, self.ESTE], etiquetas=())
        self.assertEqual(codigo, 0)
        self.assertEqual(contenido[0], V.CABECERA)
        perfiles = {c.split("\t")[1]: c.split("\t") for c in contenido if c.startswith("P\t")}
        self.assertEqual(sorted(perfiles), ["1", "3", "4"])
        for linea in lineas:
            id_, puntos = V.leer_via(linea)
            _, esperadas = V.muestrear(puntos, altura)
            obtenidas = V.decodificar_delta(perfiles[id_][3])
            self.assertEqual(len(obtenidas), len(esperadas), id_)
            for dm, h in zip(obtenidas, esperadas):
                self.assertLessEqual(abs(dm - V.decimetros(h)), 1, id_)  # el parcial va a 1 cm: ±1 dm como mucho
            self.assertEqual(perfiles[id_][2], "5")

    def test_una_muestra_la_mide_un_solo_trozo(self):
        lineas = [via("1", (39_000_000, 2_990_000), (39_000_000, 3_020_000))]
        with tempfile.TemporaryDirectory() as d:
            vias = os.path.join(d, "v.tsv.gz")
            escribir_vias(vias, lineas)
            total = 0
            for recorte in (self.OESTE, self.ESTE):
                total += sum(t.count(",") + 1 for t in V.lineas_parcial(lineas[0], altura, recorte))
        self.assertEqual(total, V.n_muestras(V.leer_via(lineas[0])[1]))

    def test_puentes_y_tuneles_se_aplanan_al_unir(self):
        lineas = [via("2", (39_000_000, 2_990_000), (39_000_000, 3_020_000), bridge="viaduct")]
        etiquetas = ("V\t2\tviaduct\t\t\t\t\t\t\n",)
        with tempfile.TemporaryDirectory() as d:
            _, contenido, _ = self._generar(d, lineas, [self.OESTE, self.ESTE], etiquetas=etiquetas)
        (p,) = [c for c in contenido if c.startswith("P\t")]
        dm = V.decodificar_delta(p.split("\t")[3])
        paso = (dm[-1] - dm[0]) / (len(dm) - 1)
        for i, v in enumerate(dm):
            self.assertAlmostEqual(v, dm[0] + paso * i, delta=1.01)  # una recta entre los extremos

    def test_si_falta_un_trozo_el_perfil_no_es_creible(self):
        lineas = [via("1", (39_000_000, 2_990_000), (39_000_000, 3_020_000))]
        with tempfile.TemporaryDirectory() as d:
            codigo, _, salida = self._generar(d, lineas, [self.OESTE], etiquetas=())  # sin el trozo este
        self.assertEqual(codigo, 1)
        self.assertIn("no es creíble", salida)

    def test_altura_maxima_fuera_de_rango_falla(self):
        lineas = [via("1", (39_000_000, 3_100_000), (39_001_000, 3_101_000))]
        with tempfile.TemporaryDirectory() as d:
            vias = os.path.join(d, "v.tsv.gz")
            escribir_vias(vias, lineas)
            parcial = os.path.join(d, "p.tsv.gz")
            with gzip.open(parcial, "wt", encoding="utf-8", newline="\n") as f:
                for texto in V.lineas_parcial(lineas[0], altura, (3.0, 38.9, 3.2, 39.1)):
                    f.write(texto)
            etiq = os.path.join(d, "e.tsv")
            open(etiq, "w").close()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                codigo = V.cmd_perfil_unir(vias, etiq, os.path.join(d, "o.tsv.gz"), [parcial], altura_min=2000.0, altura_max=3000.0)
        self.assertEqual(codigo, 1)


if __name__ == "__main__":
    unittest.main()
