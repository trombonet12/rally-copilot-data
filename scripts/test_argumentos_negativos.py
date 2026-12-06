"""Regresion del run 47646912002: las teselas al oeste de Greenwich (tx < 256: toda España salvo Baleares y Cataluña) tienen
`minx` y `oeste` negativos, y argparse toma por una opcion un argumento que empieza por «-» y no es un numero solo
(«-19451,3901198,...»): «argument --bounds: expected one argument» en TODAS las partes de relieve. relieve.sh pasa
`--bounds=...`, `--bbox=...` y el recorte de `perfil-parcial` tras `--`."""

import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))

import relieve_trozos as RT  # noqa: E402
import vias_notas as VN  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))
BOUNDS = "-19451.5,3901198.2,1140351.0,4865681.9"
RECORTE = "-4.57901,39.8846,-3.05299,41.1657"


class ArgumentosNegativosTest(unittest.TestCase):
    def _main(self, modulo, argv):
        with mock.patch.object(sys, "argv", ["x", *argv]):
            return modulo.main()

    def test_trozo_acepta_bounds_negativos_con_igual(self):
        with mock.patch.object(RT, "np", object()), mock.patch.object(RT, "cmd_trozo", return_value=0) as cmd:
            argv = ["trozo", "--vrt", "a.vrt", "--tx", "250", "--ty", "191", f"--bounds={BOUNDS}",
                    "--mbtiles", "p.mbtiles", "--dem", "d.tif", "--altura-max", "3000"]
            self.assertEqual(self._main(RT, argv), 0)
        self.assertEqual(cmd.call_args[0][0].bounds, BOUNDS)

    def test_unir_acepta_bbox_negativo_con_igual(self):
        with mock.patch.object(RT, "np", object()), mock.patch.object(RT, "cmd_unir", return_value=0) as cmd:
            argv = ["unir", "--salida", "s.mbtiles", f"--bbox={RECORTE}", "--nombre", "n", "--atribucion", "a",
                    "--altura-esperada", "2300,2600", "p1.mbtiles"]
            self.assertEqual(self._main(RT, argv), 0)
        self.assertEqual(cmd.call_args[0][0].bbox, RECORTE)

    def test_perfil_parcial_acepta_recorte_negativo_tras_doble_guion(self):
        with mock.patch.object(VN, "cmd_perfil_parcial", return_value=0) as cmd:
            argv = ["perfil-parcial", "--altura-max-valida", "3000", "--", "vias.tsv.gz", "m.vrt", RECORTE, "dest.tsv.gz"]
            self.assertEqual(self._main(VN, argv), 0)
        self.assertEqual(cmd.call_args[0][2], (-4.57901, 39.8846, -3.05299, 41.1657))

    def test_relieve_sh_usa_las_formas_seguras(self):
        with open(os.path.join(AQUI, "relieve.sh"), encoding="utf-8") as f:
            sh = f.read()
        codigo = chr(10).join(l for l in sh.splitlines() if not l.lstrip().startswith("#"))
        self.assertIn('--bounds="$minx,$miny,$maxx,$maxy"', sh)
        self.assertIn('--bbox="$BBOX"', sh)
        self.assertIsNone(re.search(r'--(bounds|bbox) "', codigo), "--bounds/--bbox con valor aparte: falla si empieza por «-»")
        self.assertRegex(sh, r'perfil-parcial --altura-max-valida "\$altura_max" -- ')


if __name__ == "__main__":
    unittest.main()
