"""Camino de Mallorca (sin `--region`) de los scripts que usa el job «Generar datos», el que necesitan las apps antiguas.

El run 47662986663 lo tumbo Geofabrik (curl 7 al bajar Baleares), no un script; estas pruebas fijan que, con las mismas
opciones que usa el workflow para Mallorca, los scripts tocados por el camino de las regiones (`--region`, `--limites`,
catalogo, minimos) siguen funcionando sin region: se ejecuta su `main()` con un PBF sintetico y los argumentos del job.
Con datos sinteticos radares y pk no llegan a sus minimos (5 fijos, 20 hitos): deben fallar por el minimo, no por un error.
"""

import contextlib
import io
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import test_scripts as T  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(T.HAY_OSMIUM, "pyosmium no esta instalado (el workflow lo instala antes de la segunda tanda de pruebas)")
class CaminoMallorcaTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.pbf = os.path.join(self.dir, "mallorca.osm.pbf")
        T._escribir_pbf_sintetico(self.pbf)

    def _main(self, modulo, *argv):
        salida, errores = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "argv", ["x", *argv]), contextlib.redirect_stdout(salida), \
                contextlib.redirect_stderr(errores):
            return modulo.main(), errores.getvalue()

    def test_busqueda_con_limites_y_sin_region(self):
        import busqueda

        destino = os.path.join(self.dir, "busqueda-mallorca.sqlite")
        codigo, _ = self._main(busqueda, self.pbf, destino, "--limites", self.pbf)
        self.assertEqual(codigo, 0)
        con = sqlite3.connect(destino)
        try:
            self.assertGreater(con.execute("SELECT COUNT(*) FROM lugares").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT municipio FROM lugares WHERE nombre='Castell de Bellver'").fetchone()[0], "Palma")
        finally:
            con.close()

    def test_vias_y_etiquetas_de_notas_sin_region(self):
        import vias
        import vias_notas

        destino = os.path.join(self.dir, "vias-mallorca.tsv.gz")
        self.assertEqual(self._main(vias, self.pbf, destino)[0], 0)
        self.assertGreater(os.path.getsize(destino), 0)
        etiquetas = os.path.join(self.dir, "etiquetas.tsv")
        self.assertEqual(self._main(vias_notas, "etiquetas", self.pbf, etiquetas)[0], 0)
        self.assertTrue(os.path.isfile(etiquetas))

    def test_radares_y_pk_llegan_a_su_validacion_sin_region(self):
        import pk
        import radares

        dgt = os.path.join(AQUI, "fixtures", "dgt-radares-recorte.xml")
        codigo, errores = self._main(radares, "--pbf", self.pbf, "--dgt", dgt, "--salida", os.path.join(self.dir, "r.tsv"))
        self.assertEqual(codigo, 1)
        self.assertRegex(errores, r"radares: solo \d+ radares fijos \(m.nimo 5\)")
        codigo, errores = self._main(pk, "--pbf", self.pbf, "--salida", os.path.join(self.dir, "pk.tsv"))
        self.assertEqual(codigo, 1)
        self.assertRegex(errores, r"pk: solo \d+ hitos \(m.nimo 20\)")

    def test_el_job_de_mallorca_no_pasa_region_a_los_scripts(self):
        with open(os.path.join(AQUI, "..", ".github", "workflows", "datos.yml"), encoding="utf-8") as f:
            texto = f.read()
        build = re.search(r"^  build:\n(.*?)^  satelite_z17:", texto, re.S | re.M).group(1)
        self.assertNotIn("--region", build)
        for script in ("radares.py", "pk.py", "vias.py", "rejilla.py", "vias_notas.py", "busqueda.py"):
            self.assertIn(f"scripts/{script}", build)


@unittest.skipUnless(os.path.isfile("/bin/bash") or os.path.isfile("/usr/bin/bash"), "bash no disponible")
class ScriptsShMallorcaTest(unittest.TestCase):
    def test_relieve_y_valhalla_sh_tienen_sintaxis_valida(self):
        for nombre in ("relieve.sh", "valhalla.sh"):
            r = subprocess.run(["bash", "-n", os.path.join(AQUI, nombre)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{nombre}: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
