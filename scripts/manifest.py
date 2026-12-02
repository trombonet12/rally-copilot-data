"""Escribe manifest.json con versión, tamaño y SHA-256 de cada archivo de la release.

Uso: python -I scripts/manifest.py --carpeta salida --version 2026.10.28-1 --tag datos-2026.10.28-1 \
         --repo trombonet12/rally-copilot-data [--version-satelite 2026.10.28-1] [--version-z17 2026.11.01-1]
         [--version-vectorial 2026.10.28-1]

La app lee https://github.com/<repo>/releases/latest/download/manifest.json y baja solo los archivos cuyo SHA-256
no coincide con el que ya tiene. Los archivos opcionales (OPCIONALES) que no existan en la carpeta no se incluyen. `version` de cada archivo = release en la que se generó (el satélite se reutiliza
entre releases y conserva la suya; el vectorial, si se reutiliza de la ultima release, tambien).

Los archivos de SEPARADOS (satélite z17) NO van en manifest.json sino en manifest-extra.json (mismo esquema, mismo
formato de entrada): las apps ya instaladas descargan TODO lo que lista manifest.json (no ignoran ids desconocidos) y un
z17 de ~1 GB les rompería la actualización por el límite de espacio. Solo una app que lo pida lee manifest-extra.json.

La rejilla de tramos compartidos (`rejilla`, ~130 KB) va en manifest.json: una app que no la conozca la baja de más (el
filtro de la app solo deja fuera lo bajo demanda con id conocido), un coste de decenas de KB; ver scripts/rejilla.py.

La voz Sharvard (`voz-sharvard` y `voz-sharvard-tokens`, ~21 MB) sí va en manifest.json: la app nueva no la empaqueta y
la baja al elegirla (ids bajo demanda); una app vieja que la descargue de más solo gasta 21 MB una vez.
"""

import argparse
import datetime
import hashlib
import json
import os
import sys

ESQUEMA = 1
ARCHIVOS = [
    {"id": "vectorial", "nombre": "mallorca.pmtiles", "atribucion": "© OpenStreetMap contributors", "licencia": "ODbL-1.0"},
    {"id": "estilo", "nombre": "estilo-mapa.zip",
     "atribucion": "Protomaps basemaps; fuentes Noto Sans", "licencia": "BSD-3-Clause, CC0-1.0, OFL-1.1"},
    {"id": "vias", "nombre": "vias-mallorca.tsv.gz", "atribucion": "© OpenStreetMap contributors", "licencia": "ODbL-1.0"},
    {"id": "satelite", "nombre": "pnoa-mallorca-z16.pmtiles", "atribucion": "PNOA CC-BY 4.0 scne.es", "licencia": "CC-BY-4.0"},
    {"id": "valhalla", "nombre": "valhalla-mallorca.tar", "atribucion": "© OpenStreetMap contributors", "licencia": "ODbL-1.0"},
    {"id": "busqueda", "nombre": "busqueda-mallorca.sqlite", "atribucion": "© OpenStreetMap contributors",
     "licencia": "ODbL-1.0"},
    {"id": "relieve", "nombre": "relieve-mallorca.pmtiles", "atribucion": "MDT05 CC-BY 4.0 scne.es", "licencia": "CC-BY-4.0"},
    {"id": "curvas", "nombre": "curvas-mallorca.pmtiles", "atribucion": "MDT05 CC-BY 4.0 scne.es", "licencia": "CC-BY-4.0"},
    {"id": "vias-notas", "nombre": "vias-notas-mallorca.tsv.gz",
     "atribucion": "© OpenStreetMap contributors; MDT05 CC-BY 4.0 scne.es", "licencia": "ODbL-1.0, CC-BY-4.0"},
    {"id": "radares", "nombre": "radares-mallorca.tsv", "atribucion": "DGT (CC BY); © OpenStreetMap contributors",
     "licencia": "CC-BY, ODbL-1.0"},
    {"id": "pk", "nombre": "pk-mallorca.tsv", "atribucion": "© OpenStreetMap contributors", "licencia": "ODbL-1.0"},
    {"id": "rejilla", "nombre": "rejilla-mallorca.tsv.gz", "atribucion": "© OpenStreetMap contributors",
     "licencia": "ODbL-1.0"},
    {"id": "satelite-z17", "nombre": "pnoa-mallorca-z17.pmtiles", "atribucion": "PNOA CC-BY 4.0 scne.es",
     "licencia": "CC-BY-4.0"},
    # Relays de Nostr de los grupos (datos/relays.json, copiado tal cual al publicar): la app lo lee de filesDir/mapa/relays.json.
    {"id": "relays", "nombre": "relays.json", "atribucion": "Rally Copilot", "licencia": "GPL-3.0"},
    # Voz Sharvard (Piper es_ES int8): no va en el APK, la app la baja al elegirla (scripts/voz.py).
    {"id": "voz-sharvard", "nombre": "voz-sharvard.onnx",
     "atribucion": "Voz Sharvard: Harvard sentences, Univ. de Edimburgo (CC BY 3.0); Piper/sherpa-onnx",
     "licencia": "CC-BY-3.0"},
    {"id": "voz-sharvard-tokens", "nombre": "voz-sharvard-tokens.txt",
     "atribucion": "Voz Sharvard: Harvard sentences, Univ. de Edimburgo (CC BY 3.0); Piper/sherpa-onnx",
     "licencia": "CC-BY-3.0"},
]
# Archivos que se omiten del manifest si no estan en la carpeta (la app actual solo exige los demas).
OPCIONALES = {"valhalla", "busqueda", "relieve", "curvas", "vias-notas", "radares", "pk", "rejilla",
              "satelite-z17", "voz-sharvard", "voz-sharvard-tokens", "relays"}
# Opcionales que van en manifest-extra.json y nunca en manifest.json (ver la docstring del modulo).
SEPARADOS = {"satelite-z17"}
NOMBRE_EXTRA = "manifest-extra.json"


def sha256(ruta: str) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def _entradas(carpeta: str, version: str, tag: str, repo: str, versiones: dict[str, str | None], separados: bool):
    archivos = []
    for a in ARCHIVOS:
        if (a["id"] in SEPARADOS) != separados:
            continue
        ruta = os.path.join(carpeta, a["nombre"])
        if a["id"] in OPCIONALES and not os.path.isfile(ruta):
            continue
        archivos.append({
            **a,
            "url": f"https://github.com/{repo}/releases/download/{tag}/{a['nombre']}",
            "bytes": os.path.getsize(ruta),
            "sha256": sha256(ruta),
            "version": versiones.get(a["id"]) or version,
        })
    return archivos


def construir(carpeta: str, version: str, tag: str, repo: str, version_satelite: str | None, ahora: str,
              version_z17: str | None = None, separados: bool = False, version_vectorial: str | None = None) -> dict:
    """manifest.json (separados=False) o manifest-extra.json (separados=True)."""
    versiones = {"satelite": version_satelite, "satelite-z17": version_z17, "vectorial": version_vectorial}
    archivos = _entradas(carpeta, version, tag, repo, versiones, separados)
    return {"esquema": ESQUEMA, "version": version, "generado": ahora, "archivos": archivos}


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--carpeta", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--tag", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--version-satelite")
    p.add_argument("--version-z17")
    p.add_argument("--version-vectorial")
    args = p.parse_args()
    ahora = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = construir(args.carpeta, args.version, args.tag, args.repo, args.version_satelite, ahora, args.version_z17,
                         version_vectorial=args.version_vectorial)
    extra = construir(args.carpeta, args.version, args.tag, args.repo, args.version_satelite, ahora, args.version_z17,
                      separados=True, version_vectorial=args.version_vectorial)
    for nombre, contenido in (("manifest.json", manifest), (NOMBRE_EXTRA, extra)):
        if nombre == NOMBRE_EXTRA and not contenido["archivos"]:
            continue
        with open(os.path.join(args.carpeta, nombre), "w", encoding="utf-8") as f:
            json.dump(contenido, f, ensure_ascii=False, indent=2)
        for a in contenido["archivos"]:
            print(f"{nombre}: {a['nombre']}: {a['bytes'] / 1e6:.1f} MB · {a['sha256'][:12]} · {a['version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
