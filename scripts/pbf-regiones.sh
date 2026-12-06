#!/usr/bin/env bash
# PBF de cada region a partir de UNA sola descarga de spain-latest (job `pbf` del workflow).
#   uso: bash scripts/pbf-regiones.sh <regiones> <salida> [<trabajo>]
#     <regiones>  ids del input `regiones` (es-ib,es-ct), `todas` o `ninguna`; es-ib va siempre (Mallorca sale de el).
#     <salida>    carpeta de salida: <salida>/<id>/region.osm.pbf + region.osm.pbf.md5 (md5 propio: lo verifican los jobs que
#                 reciben el artefacto `pbf-<id>` con `PBF_SOLO_VERIFICAR=1 bash scripts/pbf.sh`).
#     <trabajo>   carpeta temporal para las descargas (por defecto <salida>/../descargas; se borra al terminar).
#   ES_URLS       URLs de spain-latest en orden de preferencia (Geofabrik y el espejo de download.openstreetmap.fr, que si
#                 incluye Canarias). Cada una con su `.md5`.
#   CANARIAS_URL  PBF de Canarias de Geofabrik (no esta en el spain-latest de Geofabrik; ~60 MB). Si la descarga falla, el
#                 job sigue sin es-cn (el resto de regiones y Mallorca no dependen de el).
# Un solo `osmium extract` con `--config` lee spain-latest una vez y escribe todas las regiones: `--strategy=smart` mantiene
# completas las relaciones multipoligono que cruzan el borde y `-S complete-partial-relations=50` completa las que ya tienen
# mas de la mitad de sus miembros dentro (la ciudad autonoma de Ceuta se recorta por el mar y su relacion quedaba sin lados).
# Recorta con el contorno del catalogo (datos/regiones-es.json, ~100 m de tolerancia); una via que cruza el borde queda entera.
set -euo pipefail

regiones="${1:?uso: pbf-regiones.sh <regiones> <salida> [<trabajo>]}"
salida="${2:?uso: pbf-regiones.sh <regiones> <salida> [<trabajo>]}"
trabajo="${3:-$salida/../descargas}"
es_urls="${ES_URLS:?falta ES_URLS}"
aqui="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

ids="$(python3 -I "$aqui/regiones.py" ids --regiones "$regiones" --siempre es-ib)"
echo "Regiones del PBF: $ids"
mkdir -p "$salida" "$trabajo"

GEOFABRIK_REGION="$es_urls" PBF_RETARDO_MAX=0 PBF_RONDAS="${PBF_RONDAS:-4}" PBF_REINTENTOS="${PBF_REINTENTOS:-3}" \
  bash "$aqui/pbf.sh" "$trabajo/espana"
fuente="$(cat "$trabajo/espana/fuente.txt")"
echo "spain-latest de: $fuente"

canarias=sin
canarias_aparte=false
case ",$ids," in
  *,es-cn,*)
    case "$fuente" in
      *openstreetmap.fr*) canarias=con ;;  # el espejo trae Canarias dentro de su Spain
      *) canarias_aparte=true ;;
    esac
    ;;
esac

if [ "$canarias_aparte" = true ]; then
  if GEOFABRIK_REGION="${CANARIAS_URL:?falta CANARIAS_URL}" PBF_RETARDO_MAX=0 PBF_RONDAS=3 PBF_REINTENTOS=3 \
      bash "$aqui/pbf.sh" "$trabajo/canarias"; then
    mkdir -p "$salida/es-cn"
    mv "$trabajo/canarias/region.osm.pbf" "$salida/es-cn/region.osm.pbf"
  else
    echo "::warning::Sin PBF de Canarias: es-cn se queda sin artefacto (las demas regiones siguen)"
  fi
fi

python3 -I "$aqui/regiones.py" extractos --regiones "$regiones" --siempre es-ib --canarias "$canarias" \
  --directorio "$salida" --config "$trabajo/extractos.json"
osmium extract --config "$trabajo/extractos.json" --overwrite --strategy=smart -S complete-partial-relations=50 \
  "$trabajo/espana/region.osm.pbf"
rm -rf "$trabajo"

# md5 propio de cada recorte y comprobacion de que no esta vacio; se escribe como `<md5>  region.osm.pbf` (lo que lee pbf.sh).
fallos=0
for carpeta in "$salida"/es-*/; do
  id="$(basename "$carpeta")"
  pbf="$carpeta/region.osm.pbf"
  if [ ! -s "$pbf" ]; then
    echo "::warning::${id}: sin PBF"
    rm -rf "$carpeta"
    continue
  fi
  (cd "$carpeta" && md5sum region.osm.pbf > region.osm.pbf.md5)
  echo "${id}: $(stat -c %s "$pbf") bytes"
done
test -s "$salida/es-ib/region.osm.pbf" || { echo "::error::Sin PBF de Baleares (Mallorca)"; fallos=1; }
exit "$fallos"
