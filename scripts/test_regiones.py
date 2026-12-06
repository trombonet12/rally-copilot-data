"""Pruebas de scripts/regiones.py, del catálogo datos/regiones-es.json y de relays.json (sin red ni PBF)."""

import hashlib
import json
import math
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

import manifest  # noqa: E402
import regiones as G  # noqa: E402

RAIZ = os.path.join(os.path.dirname(__file__), "..")
CAT = G.cargar_catalogo()
IB = G.region_de(CAT, "es-ib")


def escribir(carpeta, nombre, datos=b"x"):
    with open(os.path.join(carpeta, nombre), "wb") as f:
        f.write(datos)


class CatalogoTest(unittest.TestCase):
    def test_son_las_19_comunidades_y_ciudades_autonomas_con_ids_es_xx(self):
        ids = [r["id"] for r in CAT["regiones"]]
        self.assertEqual(len(ids), 19)
        for esperado in ("es-ib", "es-an", "es-ct", "es-pv", "es-cn", "es-ce", "es-ml", "es-md"):
            self.assertIn(esperado, ids)

    def test_las_provincias_ine_cubren_las_52_sin_repetir(self):
        todas = [p for r in CAT["regiones"] for p in r["provincias"]]
        self.assertEqual(len(todas), 52)
        self.assertEqual(sorted(todas), [f"{i:02d}" for i in range(1, 53)])
        self.assertEqual(IB["provincias"], ["07"])

    def test_cada_region_tiene_bbox_y_contorno_coherentes(self):
        for r in CAT["regiones"]:
            oeste, sur, este, norte = r["bbox"]
            self.assertTrue(oeste < este and sur < norte, r["id"])
            anillos = G.anillos_de_contorno(r["contorno"])
            self.assertGreaterEqual(len(anillos), 1, r["id"])
            for a in anillos:
                self.assertGreaterEqual(len(a), 3)
                self.assertTrue(all(sur - 1e-4 <= lat <= norte + 1e-4 and oeste - 1e-4 <= lon <= este + 1e-4 for lat, lon in a), r["id"])
            self.assertTrue(r["geofabrik"].endswith("-latest.osm.pbf"), r["id"])

    def test_el_contorno_de_baleares_distingue_islas_y_mar(self):
        self.assertTrue(G.contiene(IB, 39.5696, 2.6502))  # Palma
        self.assertTrue(G.contiene(IB, 39.8840, 4.2640))  # Mahón
        self.assertTrue(G.contiene(IB, 38.9067, 1.4206))  # Ibiza
        self.assertTrue(G.contiene(IB, 38.7050, 1.4500))  # Formentera
        self.assertFalse(G.contiene(IB, 39.0, 0.5))  # mar al oeste
        self.assertFalse(G.contiene(IB, 41.3851, 2.1734))  # Barcelona
        self.assertFalse(G.contiene(IB, 39.0, 3.0))  # mar entre Mallorca e Ibiza... al sur de Mallorca

    def test_las_capitales_caen_en_su_comunidad_y_no_en_las_vecinas(self):
        casos = {"es-md": (40.4168, -3.7038), "es-ct": (41.3851, 2.1734), "es-an": (37.3891, -5.9845),
                 "es-pv": (43.2630, -2.9350), "es-cn": (28.1235, -15.4363), "es-ga": (42.8782, -8.5448),
                 "es-vc": (39.4699, -0.3763), "es-ar": (41.6488, -0.8891)}
        for id_, (lat, lon) in casos.items():
            for r in CAT["regiones"]:
                self.assertEqual(G.contiene(r, lat, lon), r["id"] == id_, f"{id_} en {r['id']}")

    def test_el_margen_acepta_un_punto_cerca_del_borde(self):
        oeste, sur, este, norte = IB["bbox"]
        lat, lon = 39.3, oeste - 0.002  # fuera del recuadro, pero a ~150 m
        self.assertFalse(G.contiene(IB, lat, lon))
        anillo = max(G.anillos_de_contorno(IB["contorno"]), key=len)
        lat0, lon0 = min(anillo, key=lambda p: p[1])  # el punto más al oeste de Mallorca
        self.assertFalse(G.contiene(IB, lat0, lon0 - 0.003))
        self.assertTrue(G.contiene(IB, lat0, lon0 - 0.003, margen_m=500))
        self.assertFalse(G.contiene(IB, lat0, lon0 - 0.02, margen_m=500))

    def test_seleccion_de_regiones(self):
        self.assertEqual(G.seleccionar(CAT, ""), [])
        self.assertEqual(G.seleccionar(CAT, "ninguna"), [])
        self.assertEqual([r["id"] for r in G.seleccionar(CAT, "es-ct, es-ib")], ["es-ib", "es-ct"])  # orden del catálogo
        self.assertEqual(len(G.seleccionar(CAT, "TODAS")), 19)
        with self.assertRaises(KeyError):
            G.seleccionar(CAT, "es-zz")

    def test_matriz_una_entrada_por_region_y_componente(self):
        m = G.matriz(G.seleccionar(CAT, "es-ib"))
        self.assertEqual([(e["id"], e["componente"]) for e in m["include"]],
                         [("es-ib", "mapa"), ("es-ib", "valhalla"), ("es-ib", "datos")])
        e = m["include"][0]
        self.assertTrue(e["geofabrik"].startswith("https://download.geofabrik.de/europe/spain/islas-baleares/"))
        self.assertEqual(e["xmx"], "6g")
        self.assertEqual(len(e["bbox"].split(",")), 4)
        self.assertEqual(G.matriz([]), {"include": []})

    def test_la_matriz_de_generacion_lleva_las_19_regiones_sin_relieve_y_las_grandes_primero(self):
        todas = G.matriz(CAT["regiones"])["include"]
        self.assertEqual(len(todas), 19 * 3)
        self.assertEqual({x["componente"] for x in todas}, {"mapa", "valhalla", "datos"})  # el relieve va en sus propios jobs
        ids = list(dict.fromkeys(x["id"] for x in todas))
        self.assertEqual(sorted(ids), sorted(r["id"] for r in CAT["regiones"]))
        pesos = [G._peso(G.region_de(CAT, i)) for i in ids]
        self.assertEqual(pesos, sorted(pesos, reverse=True))
        self.assertIn(ids[0], ("es-cl", "es-an", "es-cm"))
        otras = {x["id"]: x for x in todas}
        self.assertTrue(otras["es-cn"]["geofabrik"].startswith("https://download.geofabrik.de/africa/canary-islands/"))
        self.assertEqual(otras["es-an"]["xmx"], "10g")

    def test_las_19_regiones_generan_relieve_con_rango_de_altura(self):
        for r in CAT["regiones"]:
            self.assertTrue(G._con_relieve(r), r["id"])
            alt = r["altura"]
            self.assertLess(alt["dem"][0], alt["dem"][1], r["id"])
            self.assertLess(alt["vias"][0], alt["vias"][1], r["id"])
            self.assertGreater(alt["max_valida"], alt["dem"][1], r["id"])  # no corta la cumbre
            self.assertLessEqual(alt["vias"][1], alt["dem"][1], r["id"])  # ninguna vía por encima de la cumbre
        sin = dict(G.region_de(CAT, "es-ib"), relieve=False)
        self.assertFalse(G._con_relieve(sin))
        self.assertFalse(G._con_relieve({k: v for k, v in sin.items() if k != "altura"}))

    def test_matriz_pbf_una_entrada_por_region_sin_repetir(self):
        m = G.matriz_pbf(CAT["regiones"])["include"]
        ids = [x["id"] for x in m]
        self.assertEqual(sorted(ids), sorted(r["id"] for r in CAT["regiones"]))
        self.assertEqual(len(ids), len(set(ids)))
        for x in m:
            self.assertEqual(x["geofabrik"], "https://download.geofabrik.de/" + G.region_de(CAT, x["id"])["geofabrik"])
            self.assertEqual(set(x), {"id", "geofabrik"})

    def test_matriz_de_relieve_por_partes_de_como_mucho_10_trozos(self):
        import relieve_plan as P

        partes = G.matriz_relieve(CAT["regiones"])["include"]
        unir = {x["id"]: x for x in G.matriz_relieve_unir(CAT["regiones"])["include"]}
        self.assertEqual(sorted(unir), sorted(r["id"] for r in CAT["regiones"]))
        por_region = {}
        for p in partes:
            por_region.setdefault(p["id"], []).append(p)
        for id_, ps in por_region.items():
            self.assertEqual(sorted(p["parte"] for p in ps), list(range(1, len(ps) + 1)))
            self.assertTrue(all(p["partes"] == len(ps) for p in ps))
            self.assertEqual(unir[id_]["partes"], len(ps))
            n = len(P.trozos_de_region(G.region_de(CAT, id_)))
            self.assertEqual(len(ps), P.numero_de_partes(n))
            self.assertTrue(all(len(P.parte_de(list(range(n)), k, len(ps))) <= P.TROZOS_POR_PARTE for k in range(1, len(ps) + 1)))
        self.assertEqual(len(por_region["es-an"]), 4)
        self.assertEqual(len(por_region["es-cl"]), 5)
        self.assertEqual(len(partes), sum(len(v) for v in por_region.values()))
        self.assertLess(max(len(partes), len(unir), 19 * 3), 256)  # límite de entradas de una matriz de GitHub
        solo = G.matriz_relieve(G.seleccionar(CAT, "es-ib"))["include"]  # una sola región: solo sus partes
        self.assertEqual({x["id"] for x in solo}, {"es-ib"})
        self.assertEqual(solo[0]["dem_esperada"], "1300,1600")
        self.assertEqual(G.matriz_relieve([]), {"include": []})

    def test_canarias_usa_la_cobertura_y_el_crs_del_mdt_de_regcan95(self):
        por_id = {x["id"]: x for x in G.matriz_relieve(CAT["regiones"])["include"]}
        self.assertEqual((por_id["es-cn"]["wcs_cobertura"], por_id["es-cn"]["epsg_mdt"]), ("Elevacion4083_5", "4083"))
        self.assertEqual(por_id["es-cn"]["dem_esperada"], "3600,3800")  # Teide (3713 m en el MDT05)
        self.assertEqual((por_id["es-ib"]["wcs_cobertura"], por_id["es-ib"]["epsg_mdt"]), ("Elevacion25830_5", "25830"))

    def test_matriz_de_publicacion_nuevas_y_reutilizadas(self):
        previo = {"regiones": [{"id": "es-ib"}, {"id": "es-ct"}, {"id": "es-zz"}]}
        m = G.matriz_publicacion(CAT, G.seleccionar(CAT, "es-ib,es-an"), previo)
        self.assertEqual(m["include"], [{"id": "es-an", "modo": "nuevo"}, {"id": "es-ib", "modo": "nuevo"},
                                        {"id": "es-ct", "modo": "reutilizar"}])  # es-zz ya no está en el catálogo
        self.assertEqual(G.matriz_publicacion(CAT, [], None), {"include": []})
        self.assertEqual(G.matriz_publicacion(CAT, [], previo)["include"],
                         [{"id": "es-ib", "modo": "reutilizar"}, {"id": "es-ct", "modo": "reutilizar"}])

    def test_minimos_por_defecto_y_por_region(self):
        self.assertEqual(G.minimos_de(IB), {"celdas": 200, "hitos": 20, "fijos": 5})
        self.assertEqual(G.minimos_de(G.region_de(CAT, "es-ce"))["celdas"], 1)


class PolylineTest(unittest.TestCase):
    def test_vector_conocido_de_google_a_1e5(self):
        self.assertEqual(G.codificar_polyline([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]), "_p~iF~ps|U_ulLnnqC_mqNvxq`@")

    def test_ida_y_vuelta(self):
        pts = [(39.5696, 2.6502), (39.57001, 2.65123), (-33.8688, 151.2093)]
        for a, b in zip(G.decodificar_polyline(G.codificar_polyline(pts)), pts):
            self.assertAlmostEqual(a[0], b[0], places=5)
            self.assertAlmostEqual(a[1], b[1], places=5)

    def test_simplificar_quita_ruido_y_conserva_las_esquinas(self):
        pts = [(0.0, x / 1000) for x in range(0, 11)]
        pts[5] = (0.0002, 0.005)
        self.assertEqual(G.simplificar(pts, 0.001), [pts[0], pts[-1]])
        esquina = [(0.0, 0.0), (0.0, 0.01), (0.01, 0.01)]
        self.assertEqual(G.simplificar(esquina, 0.001), esquina)

    def test_contorno_de_geojson_descarta_islotes_separa_anillos_y_ordena_por_area(self):
        isla = [[0.0, 0.0], [0.1, 0.0], [0.1, 0.1], [0.0, 0.1], [0.0, 0.0]]
        grande = [[1.0, 1.0], [1.5, 1.0], [1.5, 1.5], [1.0, 1.5], [1.0, 1.0]]
        islote = [[3.0, 3.0], [3.01, 3.0], [3.01, 3.01], [3.0, 3.01], [3.0, 3.0]]
        bbox, contorno = G.contorno_de_geojson({"type": "MultiPolygon", "coordinates": [[isla], [grande], [islote]]})
        self.assertEqual(bbox, [0.0, 0.0, 1.5, 1.5])
        anillos = G.anillos_de_contorno(contorno)
        self.assertEqual(len(anillos), 2)
        self.assertEqual(len(anillos[0]), 4)
        self.assertAlmostEqual(anillos[0][0][0], 1.0, places=4)  # primero el mayor
        self.assertNotIn(";;", contorno)
        self.assertIn(G.SEPARADOR_ANILLOS, contorno)

    def test_punto_en_poligono_con_huecos(self):
        ext = [(0.0, 0.0), (0.0, 1.0), (1.0, 1.0), (1.0, 0.0)]
        hueco = [(0.4, 0.4), (0.4, 0.6), (0.6, 0.6), (0.6, 0.4)]
        p = G.Poligono([(ext, [hueco])])
        self.assertTrue(p.contiene(0.2, 0.2))
        self.assertFalse(p.contiene(0.5, 0.5))
        self.assertFalse(p.contiene(1.5, 0.5))

    def test_anillo_con_bandas_da_lo_mismo_que_el_recorrido_completo(self):
        rnd = random.Random(1)
        pts = [(0.5 + 0.4 * math.sin(a / 200 * 6.2832) * (1 + 0.2 * rnd.random()),
                0.5 + 0.4 * math.cos(a / 200 * 6.2832) * (1 + 0.2 * rnd.random())) for a in range(200)]
        anillo = G.Anillo(pts)
        for _ in range(300):
            lat, lon = rnd.random(), rnd.random()
            dentro = False
            for i in range(len(pts)):
                y1, x1 = pts[i]
                y2, x2 = pts[(i + 1) % len(pts)]
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
                    dentro = not dentro
            self.assertEqual(anillo.contiene(lat, lon), dentro)


class ArchivosTest(unittest.TestCase):
    def _carpeta_completa(self, d, region="es-ib", opcionales=("valhalla", "busqueda")):
        for id_dato, plantilla, opcional in G.DATOS:
            if not opcional or id_dato in opcionales:
                escribir(d, plantilla.format(r=region), (id_dato + region).encode())

    def test_nombres_con_la_region_y_sha256(self):
        with tempfile.TemporaryDirectory() as d:
            self._carpeta_completa(d)
            escribir(d, "rejilla-estado-es-ib.json", b"{}")
            arch = G.archivos_de_region(d, "es-ib")
        self.assertEqual([a["id"] for a in arch], ["mapa", "vias", "valhalla", "busqueda"])
        self.assertEqual([a["nombre"] for a in arch],
                         ["mapa-es-ib.pmtiles", "vias-es-ib.tsv.gz", "valhalla-es-ib.tar", "busqueda-es-ib.sqlite"])
        self.assertEqual([a["opcional"] for a in arch], [False, False, True, True])
        self.assertEqual(arch[0]["bytes"], len(b"mapaes-ib"))
        self.assertRegex(arch[0]["sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(all("partes" not in a for a in arch))

    def test_falta_un_obligatorio(self):
        with tempfile.TemporaryDirectory() as d:
            escribir(d, "mapa-es-ib.pmtiles")
            with self.assertRaises(FileNotFoundError):
                G.archivos_de_region(d, "es-ib")

    def test_un_archivo_de_mas_de_2_gib_se_parte_con_sha256_por_parte(self):
        with tempfile.TemporaryDirectory() as d:
            self._carpeta_completa(d, opcionales=())
            datos = bytes(range(256)) * 40  # 10 240 bytes
            escribir(d, "mapa-es-ib.pmtiles", datos)
            # Con un tope pequeño (sustituye a 2 GiB) y LIMITE_ASSET bajado, se parte en 3 partes.
            antes = G.LIMITE_ASSET
            try:
                G.LIMITE_ASSET = 5000
                arch = G.archivos_de_region(d, "es-ib", partir_si_hace_falta=True, parte_bytes=4096)
            finally:
                G.LIMITE_ASSET = antes
            mapa = arch[0]
            self.assertEqual([p["nombre"] for p in mapa["partes"]],
                             ["mapa-es-ib.pmtiles.part1", "mapa-es-ib.pmtiles.part2", "mapa-es-ib.pmtiles.part3"])
            self.assertEqual([p["bytes"] for p in mapa["partes"]], [4096, 4096, 2048])
            self.assertEqual(mapa["bytes"], len(datos))
            self.assertFalse(os.path.exists(os.path.join(d, "mapa-es-ib.pmtiles")))
            unido = b""
            for p in mapa["partes"]:
                with open(os.path.join(d, p["nombre"]), "rb") as f:
                    unido += f.read()
            self.assertEqual(unido, datos)
            self.assertEqual(mapa["sha256"], hashlib.sha256(datos).hexdigest())
            # Una segunda lectura (región reutilizada, ya partida) da lo mismo.
            de_nuevo = G.archivos_de_region(d, "es-ib")
            self.assertEqual(de_nuevo[0], mapa)

    def test_partes_incompletas_fallan(self):
        with tempfile.TemporaryDirectory() as d:
            self._carpeta_completa(d)
            os.remove(os.path.join(d, "mapa-es-ib.pmtiles"))
            escribir(d, "mapa-es-ib.pmtiles.part1")
            escribir(d, "mapa-es-ib.pmtiles.part3")
            with self.assertRaises(ValueError):
                G.archivos_de_region(d, "es-ib")

    def test_un_archivo_de_2_gib_sin_partir_es_un_error(self):
        with tempfile.TemporaryDirectory() as d:
            self._carpeta_completa(d)
            antes = G.LIMITE_ASSET
            try:
                G.LIMITE_ASSET = 3
                with self.assertRaises(ValueError):
                    G.archivos_de_region(d, "es-ib")
            finally:
                G.LIMITE_ASSET = antes

    def test_region_reutilizada_debe_coincidir_con_el_indice_previo(self):
        with tempfile.TemporaryDirectory() as d:
            self._carpeta_completa(d)
            arch = G.archivos_de_region(d, "es-ib")
            previo = G.construir_indice(CAT, {"es-ib": arch})
            self.assertEqual(G.comparar_con_previo(arch, previo, "es-ib"), [])
            escribir(d, "vias-es-ib.tsv.gz", b"otra cosa")
            cambiado = G.archivos_de_region(d, "es-ib")
            self.assertTrue(any("vias-es-ib" in e for e in G.comparar_con_previo(cambiado, previo, "es-ib")))
            self.assertTrue(G.comparar_con_previo(arch, previo, "es-ct"))


class IndiceTest(unittest.TestCase):
    def test_formato_exacto_del_contrato(self):
        with tempfile.TemporaryDirectory() as d:
            for id_dato, plantilla, opcional in G.DATOS:
                if not opcional:
                    escribir(d, plantilla.format(r="es-ib"))
            idx = G.construir_indice(CAT, {"es-ib": G.archivos_de_region(d, "es-ib")})
        self.assertEqual(sorted(idx), ["base", "regiones", "v"])
        self.assertEqual(idx["v"], 1)
        self.assertEqual(idx["base"], {"archivos": []})
        self.assertEqual(len(idx["regiones"]), 19)  # el índice lista TODAS las regiones del catálogo
        r = next(x for x in idx["regiones"] if x["id"] == "es-ib")
        self.assertEqual(sorted(r), ["archivos", "bbox", "contorno", "disponible", "id", "nombre"])
        self.assertTrue(r["disponible"])
        self.assertEqual(r["nombre"], "Illes Balears")
        self.assertEqual(len(r["bbox"]), 4)
        self.assertEqual(sorted(r["archivos"][0]), ["bytes", "id", "nombre", "opcional", "sha256"])
        self.assertEqual(G.validar_indice(idx), [])
        json.dumps(idx)

    def test_salen_todas_las_regiones_las_no_generadas_como_no_disponibles_y_en_orden_del_catalogo(self):
        with tempfile.TemporaryDirectory() as d:
            for r in ("es-ct", "es-ib"):
                for id_dato, plantilla, opcional in G.DATOS:
                    if not opcional:
                        escribir(d, plantilla.format(r=r))
            idx = G.construir_indice(CAT, {r: G.archivos_de_region(d, r) for r in ("es-ct", "es-ib")})
        self.assertEqual([r["id"] for r in idx["regiones"]], [r["id"] for r in CAT["regiones"]])
        self.assertEqual({r["id"] for r in idx["regiones"] if r["disponible"]}, {"es-ib", "es-ct"})
        for r in idx["regiones"]:
            if not r["disponible"]:
                self.assertEqual(r["archivos"], [])  # sin archivos, pero con nombre, bbox y contorno para pintarla «Pronto»
                self.assertTrue(r["nombre"] and len(r["bbox"]) == 4 and r["contorno"])
        self.assertEqual(G.validar_indice(idx), [])

    def test_un_indice_sin_ninguna_region_generada_es_valido_y_lista_las_19(self):
        idx = G.construir_indice(CAT, {})
        self.assertEqual(len(idx["regiones"]), 19)
        self.assertFalse(any(r["disponible"] for r in idx["regiones"]))
        self.assertEqual(G.validar_indice(idx), [])

    def test_validar_rechaza_no_disponible_con_archivos(self):
        idx = G.construir_indice(CAT, {})
        idx["regiones"][0]["archivos"] = [
            {"id": "mapa", "nombre": "mapa-es-an.pmtiles", "bytes": 1, "sha256": "0" * 64, "opcional": False}]
        self.assertTrue(any("no disponible pero con archivos" in e for e in G.validar_indice(idx)))
        idx = G.construir_indice(CAT, {})
        idx["regiones"][0]["disponible"] = "no"
        self.assertTrue(any("booleano" in e for e in G.validar_indice(idx)))

    def test_una_region_no_disponible_del_indice_previo_no_se_reutiliza(self):
        previo = {"regiones": [{"id": "es-ib", "disponible": True}, {"id": "es-ct", "disponible": False}, {"id": "es-an"}]}
        m = G.matriz_publicacion(CAT, G.seleccionar(CAT, "es-ib"), previo)
        self.assertEqual(m["include"], [{"id": "es-an", "modo": "reutilizar"}, {"id": "es-ib", "modo": "nuevo"}])  # es-an: sin campo = true

    def test_validar_detecta_nombres_sin_region_y_faltas(self):
        malo = {"v": 1, "base": {"archivos": []}, "regiones": [{
            "id": "es-ib", "nombre": "x", "bbox": [0, 0, 1, 1], "contorno": "abc",
            "archivos": [{"id": "mapa", "nombre": "mapa-mallorca.pmtiles", "bytes": 1, "sha256": "0" * 64, "opcional": False}]}]}
        errores = G.validar_indice(malo)
        self.assertTrue(any("mapa-mallorca" in e for e in errores))
        self.assertTrue(any("faltan mapa o vias" in e for e in errores))

    def test_cli_archivos_e_indice_de_extremo_a_extremo(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as frag:
            for id_dato, plantilla, opcional in G.DATOS:
                if not opcional:
                    escribir(d, plantilla.format(r="es-ib"), b"datos")
            escribir(d, "relays.json", b"{}")
            antes = sys.argv
            try:
                sys.argv = ["regiones.py", "archivos", "--carpeta", d, "--region", "es-ib",
                            "--salida", os.path.join(frag, "fragmento-es-ib.json")]
                self.assertEqual(G.main(), 0)
                sys.argv = ["regiones.py", "indice", "--fragmentos", frag, "--salida", os.path.join(frag, "regiones.json"),
                            "--base", d]
                self.assertEqual(G.main(), 0)
            finally:
                sys.argv = antes
            with open(os.path.join(frag, "regiones.json"), encoding="utf-8") as f:
                idx = json.load(f)
        self.assertEqual([r["id"] for r in idx["regiones"]], [r["id"] for r in CAT["regiones"]])
        self.assertEqual([r["id"] for r in idx["regiones"] if r["disponible"]], ["es-ib"])
        self.assertEqual([a["nombre"] for a in idx["base"]["archivos"]], ["relays.json"])


class RelaysTest(unittest.TestCase):
    def _datos(self):
        with open(os.path.join(RAIZ, "datos", "relays.json"), encoding="utf-8") as f:
            return json.load(f)

    def test_el_relays_json_versionado_tiene_el_formato_que_lee_la_app(self):
        datos = self._datos()
        self.assertEqual(sorted(datos), ["relays", "v"])
        self.assertEqual(datos["v"], 1)
        self.assertEqual(datos["relays"], ["wss://relay.primal.net", "wss://relay.nostr.net", "wss://nos.lol"])
        self.assertEqual(G.validar_relays(datos), [])

    def test_validar_relays_rechaza_formatos_malos(self):
        self.assertTrue(G.validar_relays({"v": 2, "relays": ["wss://a.b"]}))
        self.assertTrue(G.validar_relays({"v": 1, "relays": []}))
        self.assertTrue(G.validar_relays({"v": 1, "relays": ["ws://a.b"]}))
        self.assertTrue(G.validar_relays({"v": 1, "relays": ["https://a.b"]}))
        self.assertTrue(G.validar_relays({"v": 1, "relays": ["wss://a.b", "wss://a.b"]}))
        self.assertTrue(G.validar_relays({"v": 1, "relays": "wss://a.b"}))
        self.assertEqual(G.validar_relays({"v": 1, "relays": ["wss://a.b:443/ruta"]}), [])

    def test_va_en_manifest_json_como_opcional_con_el_nombre_exacto(self):
        entrada = next(a for a in manifest.ARCHIVOS if a["id"] == "relays")
        self.assertEqual(entrada["nombre"], "relays.json")
        self.assertIn("relays", manifest.OPCIONALES)
        self.assertNotIn("relays", manifest.SEPARADOS)
        with tempfile.TemporaryDirectory() as carpeta:
            for a in manifest.ARCHIVOS:
                if a["id"] not in manifest.OPCIONALES:
                    escribir(carpeta, a["nombre"])
            sin = manifest.construir(carpeta, "v", "t", "o/r", None, "T")
            with open(os.path.join(RAIZ, "datos", "relays.json"), "rb") as f:
                escribir(carpeta, "relays.json", f.read())
            con = manifest.construir(carpeta, "v", "t", "o/r", None, "T")
        self.assertNotIn("relays", {a["id"] for a in sin["archivos"]})
        r = next(a for a in con["archivos"] if a["id"] == "relays")
        self.assertEqual(r["url"], "https://github.com/o/r/releases/download/t/relays.json")
        self.assertEqual(r["bytes"], os.path.getsize(os.path.join(RAIZ, "datos", "relays.json")))

    def test_va_en_la_base_de_regiones_json(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(RAIZ, "datos", "relays.json"), "rb") as f:
                escribir(d, "relays.json", f.read())
            base = G.archivos_base(d)
            self.assertEqual(G.archivos_base(tempfile.gettempdir() + os.sep + "no-existe-" + str(os.getpid())), [])
        self.assertEqual([(a["id"], a["nombre"], a["opcional"]) for a in base], [("relays", "relays.json", True)])
        self.assertEqual(G.validar_indice(G.construir_indice(CAT, {}, base)), [])
        idx = G.construir_indice(CAT, {}, base)
        self.assertEqual(idx["base"]["archivos"], base)
        self.assertEqual(G.validar_indice(idx), [])


class BaseTest(unittest.TestCase):
    def test_el_pack_base_lleva_mapa_valhalla_y_relays_con_nombres_es_base(self):
        with tempfile.TemporaryDirectory() as d:
            escribir(d, "mapa-es-base.pmtiles", b"mapa")
            escribir(d, "valhalla-es-base.tar", b"valhalla")
            escribir(d, "relays.json", b"{}")
            escribir(d, "otro.bin", b"no")
            base = G.archivos_base(d)
        self.assertEqual([(a["id"], a["nombre"]) for a in base],
                         [("mapa", "mapa-es-base.pmtiles"), ("valhalla", "valhalla-es-base.tar"), ("relays", "relays.json")])
        self.assertEqual(G.validar_indice(G.construir_indice(CAT, {}, base)), [])

    def test_la_base_copiada_de_la_release_anterior_debe_coincidir_con_su_indice(self):
        with tempfile.TemporaryDirectory() as d:
            escribir(d, "mapa-es-base.pmtiles", b"mapa")
            escribir(d, "relays.json", b"{}")
            previo = G.construir_indice(CAT, {}, G.archivos_base(d))
            self.assertEqual(G.verificar_base(d, previo), [])
            escribir(d, "mapa-es-base.pmtiles", b"cambiado")
            self.assertTrue(any("mapa-es-base" in e for e in G.verificar_base(d, previo)))
            os.remove(os.path.join(d, "mapa-es-base.pmtiles"))
            self.assertTrue(any("falta" in e for e in G.verificar_base(d, previo)))
            escribir(d, "valhalla-es-base.tar", b"nuevo no declarado")
            self.assertTrue(any("valhalla-es-base" in e for e in G.verificar_base(d, previo)))


if __name__ == "__main__":
    unittest.main()
