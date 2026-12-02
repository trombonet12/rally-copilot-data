"""Rellena `bbox` y `contorno` de datos/regiones-es.json con los límites de OSM (boundary admin_level=4) de cada comunidad.

Herramienta de una sola vez (no se ejecuta en CI): hay que repetirla solo si cambia el catálogo o el criterio de
simplificación. Los límites salen de Nominatim (`/lookup` de la relación `osm_rel`, `polygon_geojson`), que sirve datos de
OpenStreetMap (© OpenStreetMap contributors, ODbL 1.0); se piden de uno en uno con 1,5 s entre peticiones, como pide su
política de uso. Los anillos se simplifican a ~100 m (Douglas-Peucker) y se descartan los islotes de < ~3,5 km².

Uso:
  python -I scripts/contornos.py [--catalogo datos/regiones-es.json] [--desde carpeta]
`--desde carpeta` lee `<osm_rel>.json` (la respuesta GeoJSON de una relación) en vez de llamar a Nominatim.
"""

import argparse
import json
import os
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I no añade la carpeta del script

import regiones  # noqa: E402

NOMINATIM = "https://nominatim.openstreetmap.org/lookup"
USER_AGENT = "rally-copilot-data-contornos/1.0 (generacion puntual de contornos de comunidades)"


def descargar(rel: int) -> dict:
    url = NOMINATIM + "?" + urllib.parse.urlencode(
        {"osm_ids": f"R{rel}", "format": "json", "polygon_geojson": 1, "polygon_threshold": 0.0003})
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=120) as r:
        datos = json.load(r)
    if not datos or "geojson" not in datos[0]:
        raise RuntimeError(f"Nominatim no devolvió el polígono de la relación {rel}")
    return datos[0]["geojson"]


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--catalogo", default=regiones.CATALOGO_DEFECTO)
    p.add_argument("--desde", help="carpeta con <osm_rel>.json en vez de llamar a Nominatim")
    args = p.parse_args()
    with open(args.catalogo, encoding="utf-8") as f:
        cat = json.load(f)
    for r in cat["regiones"]:
        if args.desde:
            with open(os.path.join(args.desde, f"{r['osm_rel']}.json"), encoding="utf-8") as f:
                geom = json.load(f)
        else:
            geom = descargar(r["osm_rel"])
            time.sleep(1.5)
        r["bbox"], r["contorno"] = regiones.contorno_de_geojson(geom)
        print(f"{r['id']}: {len(r['contorno'])} B, {r['contorno'].count(regiones.SEPARADOR_ANILLOS) + 1} anillos, bbox {r['bbox']}")
    with open(args.catalogo, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)
        f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
