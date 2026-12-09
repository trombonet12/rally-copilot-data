"""Descarga de PBF con espejo (pbf.sh), recorte por region (regiones.py extractos) y forma del workflow datos.yml (sin red)."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import regiones as G  # noqa: E402

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.join(AQUI, "..")
CAT = G.cargar_catalogo()
BASH = shutil.which("bash")
WORKFLOW = os.path.join(RAIZ, ".github", "workflows", "datos.yml")


def _workflow() -> str:
    with open(WORKFLOW, encoding="utf-8") as f:
        return f.read()


def _job(texto: str, nombre: str) -> str:
    """Texto del job `nombre` (hasta el siguiente job de primer nivel)."""
    m = re.search(rf"^  {re.escape(nombre)}:\n(.*?)(?=^  [a-z_0-9]+:\n|\Z)", texto, re.S | re.M)
    assert m, nombre
    return m.group(1)


class ExtractosTest(unittest.TestCase):
    def test_ids_con_siempre_es_ib_en_orden_del_catalogo_y_sin_repetir(self):
        self.assertEqual(G.ids_con(CAT, "es-ct", ["es-ib"]), ["es-ib", "es-ct"])
        self.assertEqual(G.ids_con(CAT, "ninguna", ["es-ib"]), ["es-ib"])
        self.assertEqual(G.ids_con(CAT, "es-ib", ["es-ib"]), ["es-ib"])
        self.assertEqual(len(G.ids_con(CAT, "todas", ["es-ib"])), 19)

    def test_config_de_osmium_con_un_multipoligono_cerrado_por_region(self):
        ids = [r["id"] for r in CAT["regiones"]]
        cfg = G.config_extractos(CAT, ids, "trabajo/pbf")
        self.assertEqual(cfg["directory"], "trabajo/pbf")
        self.assertEqual([e["output"] for e in cfg["extracts"]], [f"{i}/region.osm.pbf" for i in ids])
        for e in cfg["extracts"]:
            self.assertEqual(e["output_format"], "pbf")
            self.assertTrue(e["multipolygon"], e["output"])
            for poligono in e["multipolygon"]:
                for anillo in poligono:
                    self.assertGreaterEqual(len(anillo), 4, e["output"])
                    self.assertEqual(anillo[0], anillo[-1], e["output"])
                    for lon, lat in anillo:  # [lon, lat], no [lat, lon]
                        self.assertTrue(-19 < lon < 5 and 27 < lat < 44.5, (e["output"], lon, lat))
        json.dumps(cfg)  # serializable

    def test_el_contorno_recortado_contiene_lugares_conocidos_de_su_region(self):
        puntos = {"es-ib": (39.57, 2.65), "es-ct": (41.39, 2.17), "es-cn": (28.12, -15.43), "es-ce": (35.89, -5.32),
                  "es-md": (40.42, -3.70), "es-pv": (43.26, -2.93)}
        for i, (lat, lon) in puntos.items():
            self.assertTrue(G.contiene(G.region_de(CAT, i), lat, lon), i)

    def test_cli_extractos_escribe_config_y_carpetas_y_excluye_canarias_si_se_pide(self):
        with tempfile.TemporaryDirectory() as t:
            cfg, salida = os.path.join(t, "e.json"), os.path.join(t, "pbf")
            r = subprocess.run([sys.executable, "-I", os.path.join(AQUI, "regiones.py"), "extractos", "--regiones", "es-ct,es-cn",
                                "--siempre", "es-ib", "--canarias", "sin", "--directorio", salida, "--config", cfg],
                               capture_output=True, text=True, check=True)
            self.assertIn("2 extractos: es-ib,es-ct", r.stdout)
            with open(cfg, encoding="utf-8") as f:
                self.assertEqual([e["output"] for e in json.load(f)["extracts"]], ["es-ib/region.osm.pbf", "es-ct/region.osm.pbf"])
            self.assertEqual(sorted(os.listdir(salida)), ["es-ct", "es-ib"])


CURL_FALSO = """#!/usr/bin/env bash
salida=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in -o) salida="$2"; shift 2 ;; -*) shift ;; *) url="$1"; shift ;; esac
done
echo "$url" >> "$(dirname "$0")/peticiones.txt"
case "$url" in *geofabrik*) [ "$FALLA_GEOFABRIK" = "1" ] && exit 7 ;; esac
case "$url" in
  *.md5) echo "$MD5_PRUEBA  spain.osm.pbf" > "$salida" ;;
  *) printf '%s' "$CONTENIDO_PRUEBA" > "$salida" ;;
esac
"""


@unittest.skipUnless(BASH, "bash no disponible")
class PbfShTest(unittest.TestCase):
    """pbf.sh con un `curl` falso: Geofabrik corta (curl 7) y el espejo responde."""

    def _ejecutar(self, carpeta, destino, contenido=b"pbf-de-prueba", falla_geofabrik=True, **entorno):
        script = os.path.join(carpeta, "curl")
        if not os.path.exists(script):
            with open(script, "w", encoding="utf-8", newline="\n") as f:
                f.write(CURL_FALSO)
            os.chmod(script, os.stat(script).st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": carpeta + os.pathsep + os.environ["PATH"], "PBF_RETARDO_MAX": "0", "PBF_RONDAS": "1",
               "PBF_REINTENTOS": "0", "FALLA_GEOFABRIK": "1" if falla_geofabrik else "0",
               "MD5_PRUEBA": hashlib.md5(contenido).hexdigest(), "CONTENIDO_PRUEBA": contenido.decode(), **entorno}
        return subprocess.run([BASH, os.path.join(AQUI, "pbf.sh"), destino], env=env, capture_output=True, text=True)

    def test_si_geofabrik_corta_baja_del_espejo_y_lo_apunta_en_fuente(self):
        with tempfile.TemporaryDirectory() as t:
            destino = os.path.join(t, "dl")
            r = self._ejecutar(t, destino, GEOFABRIK_REGION="https://download.geofabrik.de/europe/spain-latest.osm.pbf "
                                                          "https://download.openstreetmap.fr/extracts/europe/spain.osm.pbf")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(os.path.join(destino, "region.osm.pbf"), "rb") as f:
                self.assertEqual(f.read(), b"pbf-de-prueba")
            with open(os.path.join(destino, "fuente.txt"), encoding="utf-8") as f:
                self.assertIn("openstreetmap.fr", f.read())
            self.assertIn("Descarga de https://download.geofabrik.de", r.stdout)

    def test_sin_ninguna_fuente_falla(self):
        with tempfile.TemporaryDirectory() as t:
            r = self._ejecutar(t, os.path.join(t, "dl"), GEOFABRIK_REGION="https://download.geofabrik.de/a.osm.pbf")
            self.assertEqual(r.returncode, 1)

    def test_solo_verificar_no_baja_nada_y_acepta_un_pbf_con_su_md5(self):
        with tempfile.TemporaryDirectory() as t:
            destino = os.path.join(t, "dl")
            r = self._ejecutar(t, destino, falla_geofabrik=False, PBF_SOLO_VERIFICAR="1")
            self.assertEqual(r.returncode, 1)  # sin artefacto: no va a ninguna URL
            self.assertFalse(os.path.exists(os.path.join(t, "peticiones.txt")))
            contenido = b"recorte"
            with open(os.path.join(destino, "region.osm.pbf"), "wb") as f:
                f.write(contenido)
            with open(os.path.join(destino, "region.osm.pbf.md5"), "w", encoding="utf-8") as f:
                f.write(hashlib.md5(contenido).hexdigest() + "  region.osm.pbf\n")
            self.assertEqual(self._ejecutar(t, destino, falla_geofabrik=False, PBF_SOLO_VERIFICAR="1").returncode, 0)
            with open(os.path.join(destino, "region.osm.pbf"), "wb") as f:
                f.write(b"corrupto")
            self.assertEqual(self._ejecutar(t, destino, falla_geofabrik=False, PBF_SOLO_VERIFICAR="1").returncode, 1)

    def test_sintaxis_de_los_scripts_de_pbf(self):
        for nombre in ("pbf.sh", "pbf-regiones.sh", "mvn-package.sh"):
            r = subprocess.run([BASH, "-n", os.path.join(AQUI, nombre)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


OSMIUM_FALSO = """#!/usr/bin/env bash
# Falso `osmium extract --config <json> ...`: escribe <directory>/<output> de cada extracto; falla segun el entorno.
config=""
while [ $# -gt 0 ]; do
  case "$1" in --config) config="$2"; shift 2 ;; *) shift ;; esac
done
salidas="$(grep -o '"output":"[^"]*"' "$config" | cut -d'"' -f4)"
directorio="$(grep -o '"directory":"[^"]*"' "$config" | cut -d'"' -f4)"
n="$(printf '%s\n' "$salidas" | wc -l)"
echo "$n $(printf '%s ' $salidas)" >> "$(dirname "$0")/llamadas.txt"
if [ "$FALLA_TANDA" = "1" ] && [ "$n" -gt 1 ]; then exit 3; fi
for s in $salidas; do
  id="${s%%/*}"
  case ",$FALLA_IDS," in *,"$id",*) exit 3 ;; esac
  mkdir -p "$directorio/$id"
  printf 'recorte-%s' "$id" > "$directorio/$s"
done
"""


@unittest.skipUnless(BASH, "bash no disponible")
class PbfRegionesTest(unittest.TestCase):
    """pbf-regiones.sh con `curl` y `osmium` falsos: tandas, repeticion region a region y fallo de una sola region."""

    IDS = "es-ct,es-ga,es-md,es-pv"  # + es-ib (siempre)

    def _ejecutar(self, t, ids=None, **entorno):
        python = sys.executable.replace("\\", "/")  # el `python3` del PATH puede no existir (Windows): se usa este
        for nombre, contenido in (("curl", CURL_FALSO), ("osmium", OSMIUM_FALSO),
                                  ("python3", f'#!/usr/bin/env bash\nexec "{python}" "$@"\n')):
            ruta = os.path.join(t, nombre)
            with open(ruta, "w", encoding="utf-8", newline="\n") as f:
                f.write(contenido)
            os.chmod(ruta, os.stat(ruta).st_mode | stat.S_IEXEC)
        contenido = b"spain-de-prueba"
        env = {**os.environ, "PATH": t + os.pathsep + os.environ["PATH"], "MD5_PRUEBA": hashlib.md5(contenido).hexdigest(),
               "CONTENIDO_PRUEBA": contenido.decode(), "FALLA_GEOFABRIK": "0", "ES_URLS": "https://download.geofabrik.de/e/spain.osm.pbf",
               "CANARIAS_URL": "https://download.geofabrik.de/c.osm.pbf", "PBF_MEM_KB": "100000000", "PBF_TANDA": "2",
               "FALLA_TANDA": "0", "FALLA_IDS": "", "PBF_MIN_BYTES": "1", **entorno}
        salida = os.path.join(t, "pbf")
        return subprocess.run([BASH, os.path.join(AQUI, "pbf-regiones.sh"), ids or self.IDS, salida, os.path.join(t, "descargas")],
                              env=env, capture_output=True, text=True), salida

    def _llamadas(self, t):
        with open(os.path.join(t, "llamadas.txt"), encoding="utf-8") as f:
            return [int(linea.split()[0]) for linea in f if linea.strip()]

    def test_recorta_por_tandas_y_escribe_el_md5_de_cada_region(self):
        with tempfile.TemporaryDirectory() as t:
            r, salida = self._ejecutar(t)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(self._llamadas(t), [2, 2, 1])  # 5 regiones en tandas de 2
            self.assertEqual(sorted(os.listdir(salida)), ["es-ct", "es-ga", "es-ib", "es-md", "es-pv"])
            for i in os.listdir(salida):
                with open(os.path.join(salida, i, "region.osm.pbf"), "rb") as f:
                    esperado = hashlib.md5(f.read()).hexdigest()
                with open(os.path.join(salida, i, "region.osm.pbf.md5"), encoding="utf-8") as f:
                    self.assertTrue(f.read().startswith(esperado), i)

    def test_si_falla_una_tanda_se_repite_region_a_region(self):
        with tempfile.TemporaryDirectory() as t:
            r, salida = self._ejecutar(t, FALLA_TANDA="1")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(sorted(os.listdir(salida)), ["es-ct", "es-ga", "es-ib", "es-md", "es-pv"])
            self.assertIn("se repite region a region", r.stdout)
            self.assertEqual(self._llamadas(t), [2, 1, 1, 2, 1, 1, 1])

    def test_si_una_region_falla_solo_ella_se_queda_sin_pbf(self):
        with tempfile.TemporaryDirectory() as t:
            r, salida = self._ejecutar(t, FALLA_IDS="es-ga")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("Regiones sin PBF: es-ga", r.stdout)
            self.assertEqual(sorted(os.listdir(salida)), ["es-ct", "es-ib", "es-md", "es-pv"])
            for i in os.listdir(salida):
                self.assertTrue(os.path.getsize(os.path.join(salida, i, "region.osm.pbf.md5")) > 0, i)

    def test_canarias_se_baja_siempre_aparte_aunque_spain_venga_del_espejo(self):
        """Run 47693829091: el espejo de openstreetmap.fr no trae Canarias y es-cn salio vacio (3 KB); ahora va siempre aparte."""
        with tempfile.TemporaryDirectory() as t:
            r, salida = self._ejecutar(
                t, ids="es-cn,es-ct", FALLA_GEOFABRIK="1",
                ES_URLS="https://download.geofabrik.de/e/spain.osm.pbf https://download.openstreetmap.fr/extracts/europe/spain.osm.pbf",
                CANARIAS_URL="https://download.geofabrik.de/c.osm.pbf "
                             "https://download.openstreetmap.fr/extracts/africa/spain/canarias.osm.pbf")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(sorted(os.listdir(salida)), ["es-cn", "es-ct", "es-ib"])
            with open(os.path.join(salida, "es-cn", "region.osm.pbf"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "spain-de-prueba")  # el de la descarga de Canarias, no un recorte de spain
            self.assertGreater(os.path.getsize(os.path.join(salida, "es-cn", "region.osm.pbf.md5")), 0)
            with open(os.path.join(t, "peticiones.txt"), encoding="utf-8") as f:
                self.assertIn("africa/spain/canarias.osm.pbf", f.read())
            with open(os.path.join(t, "llamadas.txt"), encoding="utf-8") as f:
                self.assertNotIn("es-cn", f.read())  # no entra en el recorte por contorno

    def test_un_recorte_vacio_deja_la_region_sin_pbf(self):
        with tempfile.TemporaryDirectory() as t:
            r, salida = self._ejecutar(t, ids="es-cn", PBF_MIN_BYTES="1000000")
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("Regiones sin PBF:", r.stdout)
            self.assertIn("es-cn", r.stdout.split("Regiones sin PBF:")[1])
            self.assertFalse(os.path.exists(os.path.join(salida, "es-cn")))


MVN_FALSO = """#!/usr/bin/env bash
echo "$*" >> "$(dirname "$0")/mvn.txt"
n="$(wc -l < "$(dirname "$0")/mvn.txt")"
[ "$n" -gt "$MVN_FALLOS" ]
"""


@unittest.skipUnless(BASH, "bash no disponible")
class MvnPackageTest(unittest.TestCase):
    def _ejecutar(self, fallos, intentos="6"):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        ruta = os.path.join(t, "mvn")
        with open(ruta, "w", encoding="utf-8", newline="\n") as f:
            f.write(MVN_FALSO)
        os.chmod(ruta, os.stat(ruta).st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": t + os.pathsep + os.environ["PATH"], "MVN_FALLOS": str(fallos), "MVN_ESPERA": "0",
               "MVN_INTENTOS": intentos}
        r = subprocess.run([BASH, os.path.join(AQUI, "mvn-package.sh")], env=env, capture_output=True, text=True)
        with open(os.path.join(t, "mvn.txt"), encoding="utf-8") as f:
            return r, f.read().splitlines()

    def test_alterna_central_y_espejo_hasta_que_funciona(self):
        r, llamadas = self._ejecutar(fallos=3)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(llamadas), 4)
        self.assertNotIn("-s ", llamadas[0])  # intento 1: Central
        self.assertIn("-s ", llamadas[1])  # intento 2: espejo
        self.assertNotIn("-s ", llamadas[2])
        self.assertIn("-s ", llamadas[3])
        self.assertTrue(all("-U package -DskipTests" in x for x in llamadas))

    def test_falla_si_agota_los_intentos(self):
        r, llamadas = self._ejecutar(fallos=99, intentos="3")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(llamadas), 3)


class WorkflowPbfTest(unittest.TestCase):
    def test_un_job_pbf_unico_con_un_artefacto_por_region_del_catalogo(self):
        pbf = _job(_workflow(), "pbf")
        self.assertNotIn("matrix", pbf)  # una descarga, no 19
        self.assertIn("scripts/pbf-regiones.sh", pbf)
        subidos = set(re.findall(r"^          name: pbf-(es-[a-z]{2})$", pbf, re.M))
        self.assertEqual(subidos, {r["id"] for r in CAT["regiones"]})
        for i in subidos:  # cada subida es condicional: solo existen las regiones pedidas
            self.assertIn(f"hashFiles('trabajo/pbf/{i}/region.osm.pbf') != ''", pbf)
        self.assertIn("download.openstreetmap.fr", pbf)  # espejo

    def test_un_fallo_del_recorte_no_impide_subir_las_regiones_que_si_salieron(self):
        pbf = _job(_workflow(), "pbf")
        self.assertIn("name: Liberar disco del runner", pbf)
        self.assertLess(pbf.index("Liberar disco del runner"), pbf.index("scripts/pbf-regiones.sh"))
        for i in re.findall(r"^          name: pbf-(es-[a-z]{2})$", pbf, re.M):
            self.assertIn(f"if: ${{{{ !cancelled() && hashFiles('trabajo/pbf/{i}/region.osm.pbf') != '' }}}}", pbf)

    def test_canarias_tiene_espejo_y_la_publicacion_reintenta_las_descargas_de_gh(self):
        texto = _workflow()
        pbf = _job(texto, "pbf")
        self.assertIn("africa/spain/canarias.osm.pbf", pbf)  # el spain del espejo no trae Canarias
        publicar = _job(texto, "publicar")
        self.assertIn("reintentar() {", publicar)  # run 47693829091: «connection reset by peer» tumbo la release entera
        self.assertNotRegex(publicar, r"(?<!reintentar )gh release (download|list)")

    def test_maven_se_reintenta_con_el_espejo_en_los_tres_jobs_de_planetiler(self):
        texto = _workflow()
        self.assertNotIn("for intento in 1 2 3 4", texto)
        self.assertEqual(texto.count('bash "$GITHUB_WORKSPACE/scripts/mvn-package.sh"'), 3)

    def test_los_jobs_de_region_y_relieve_solo_verifican_el_artefacto(self):
        texto = _workflow()
        for nombre in ("region", "relieve_parte", "relieve_unir"):
            job = _job(texto, nombre)
            self.assertIn("name: pbf-${{ matrix.id }}", job, nombre)
            self.assertIn("PBF_SOLO_VERIFICAR=1 bash scripts/pbf.sh trabajo", job, nombre)
            self.assertNotIn("GEOFABRIK_REGION", job, nombre)
            paso = job.split("PBF de la region (artefacto del job pbf)")[1].split("- name:")[0]
            self.assertNotIn("continue-on-error", paso, nombre)  # sin PBF el job debe fallar, no ir a Geofabrik

    def test_mallorca_espera_al_pbf_pero_baja_baleares_si_el_job_pbf_falla(self):
        build = _job(_workflow(), "build")
        self.assertIn("needs: [decidir, pbf]", build)
        self.assertIn("!cancelled()", build)
        self.assertIn("name: pbf-es-ib", build)
        self.assertIn("GEOFABRIK_ESPEJO", build)
        self.assertIn("trabajo/geofabrik/region.osm.pbf", build)
        self.assertNotIn("islas-baleares-latest.osm.pbf", build)


if __name__ == "__main__":
    unittest.main()
