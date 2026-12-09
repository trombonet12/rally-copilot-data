#!/usr/bin/env bash
# PBF de cada region a partir de UNA sola descarga de spain-latest (job `pbf` del workflow).
#   uso: bash scripts/pbf-regiones.sh <regiones> <salida> [<trabajo>]
#     <regiones>  ids del input `regiones` (es-ib,es-ct), `todas` o `ninguna`; es-ib va siempre (Mallorca sale de el).
#     <salida>    carpeta de salida: <salida>/<id>/region.osm.pbf + region.osm.pbf.md5 (md5 propio: lo verifican los jobs que
#                 reciben el artefacto `pbf-<id>` con `PBF_SOLO_VERIFICAR=1 bash scripts/pbf.sh`).
#     <trabajo>   carpeta temporal para las descargas (por defecto <salida>/../descargas; se borra al terminar).
#   ES_URLS       URLs de spain-latest en orden de preferencia (Geofabrik y el espejo de download.openstreetmap.fr). Cada una
#                 con su `.md5`. Ninguna trae Canarias: el spain.osm.pbf del espejo tampoco (run 47693829091: el recorte de
#                 es-cn salio vacio, 3 KB, y todos sus jobs fallaron con «vias: 0»).
#   CANARIAS_URL  PBF de Canarias, siempre aparte (~60 MB); puede ser una lista de URLs separadas por espacios (Geofabrik y el
#                 espejo africa/spain/canarias.osm.pbf de openstreetmap.fr). Si la descarga falla, el job sigue sin es-cn
#                 (el resto de regiones y Mallorca no dependen de el).
#   PBF_MIN_BYTES (100000)  un recorte menor se considera vacio y esa region queda sin PBF (el menor real, Ceuta, pesa ~700 KB).
# `osmium extract --config` lee spain-latest una vez por tanda y escribe las regiones de la tanda (ver «Recorte por tandas»):
# `--strategy=smart` mantiene completas las relaciones multipoligono que cruzan el borde y `-S complete-partial-relations=50`
# completa las que ya tienen mas de la mitad de sus miembros dentro (la ciudad autonoma de Ceuta se recorta por el mar y su
# relacion quedaba sin lados).
#   PBF_TANDA (4), PBF_MINUTOS_TANDA (30), PBF_MINUTOS_REGION (20), PBF_MEM_KB (90 % de la RAM)  ajustes del recorte.
# Sale con 1 si alguna region se queda sin PBF, pero las demas ya estan escritas (el workflow las sube igualmente).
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

# Canarias nunca esta en spain-latest (ni en Geofabrik ni en el espejo): va siempre aparte y fuera del recorte por contorno.
canarias=sin
canarias_aparte=false
case ",$ids," in
  *,es-cn,*) canarias_aparte=true ;;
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

# Recorte por tandas: un solo `osmium extract` con las 18 regiones a la vez dejo sin respuesta al runner (run 47675139770: «The
# runner has received a shutdown signal» a los 27 s de empezar, sin una linea de error de osmium; con 2 regiones, run
# 47671158461, tardo 35 s). Cada tanda (PBF_TANDA, 4 por defecto) lee spain-latest una vez; si una tanda falla (osmium, tiempo o
# memoria) se repite region a region y solo las que fallen tambien quedan sin PBF (las demas siguen). El tope de memoria virtual
# (PBF_MEM_KB, el 90 % de la RAM) hace que a osmium le falle un malloc (fallo limpio) en vez de agotar la maquina.
tanda="${PBF_TANDA:-4}"
minutos_tanda="${PBF_MINUTOS_TANDA:-30}"
minutos_region="${PBF_MINUTOS_REGION:-20}"
mem_kb="${PBF_MEM_KB:-$(awk '/^MemTotal:/ { printf "%d", $2 * 0.9 }' /proc/meminfo 2> /dev/null || true)}"

lista=()
for id in ${ids//,/ }; do
  if [ "$id" = es-cn ]; then continue; fi  # Canarias va aparte (o no va)
  lista+=("$id")
done

extraer() { # <ids separados por coma> <minutos>: un `osmium extract` con esas regiones; 0 si ha ido bien
  python3 -I "$aqui/regiones.py" extractos --regiones "$1" --siempre "" --canarias "$canarias" \
    --directorio "$salida" --config "$trabajo/extractos.json" > /dev/null
  (
    if [ -n "$mem_kb" ]; then ulimit -v "$mem_kb" 2> /dev/null || true; fi
    exec timeout "${2}m" osmium extract --config "$trabajo/extractos.json" --overwrite --strategy=smart \
      -S complete-partial-relations=50 "$trabajo/espana/region.osm.pbf"
  )
}

fallidas=()
inicio=0
while [ "$inicio" -lt "${#lista[@]}" ]; do
  grupo=("${lista[@]:inicio:tanda}")
  inicio=$((inicio + tanda))
  csv="$(IFS=,; echo "${grupo[*]}")"
  echo "Tanda: $csv"
  if extraer "$csv" "$minutos_tanda"; then
    continue
  fi
  echo "::warning::La tanda ${csv} fallo: se repite region a region"
  for id in "${grupo[@]}"; do
    rm -rf "${salida:?}/$id"
    if [ "${#grupo[@]}" -gt 1 ] && extraer "$id" "$minutos_region"; then
      continue
    fi
    [ "${#grupo[@]}" -gt 1 ] || echo "::warning::${id}: osmium extract fallo"
    echo "::warning::${id}: sin PBF (osmium extract fallo); el resto de regiones sigue"
    rm -rf "${salida:?}/$id"
  done
done
rm -rf "$trabajo"

# md5 propio de cada recorte y comprobacion de que no esta vacio; se escribe como `<md5>  region.osm.pbf` (lo que lee pbf.sh).
min_bytes="${PBF_MIN_BYTES:-100000}"
for id in "${lista[@]}"; do
  pbf="$salida/$id/region.osm.pbf"
  if [ ! -s "$pbf" ] || [ "$(stat -c %s "$pbf")" -lt "$min_bytes" ]; then
    echo "::warning::${id}: recorte vacio o menor de ${min_bytes} bytes"
    fallidas+=("$id")
    rm -rf "${salida:?}/$id"
    continue
  fi
  (cd "$salida/$id" && md5sum region.osm.pbf > region.osm.pbf.md5)
  echo "${id}: $(stat -c %s "$pbf") bytes"
done
if [ -s "$salida/es-cn/region.osm.pbf" ] && [ "$(stat -c %s "$salida/es-cn/region.osm.pbf")" -lt "$min_bytes" ]; then
  echo "::error::es-cn: el PBF de Canarias pesa menos de ${min_bytes} bytes: se descarta (es-cn queda sin PBF)"
  rm -rf "${salida:?}/es-cn"
  fallidas+=("es-cn")
fi
if [ -s "$salida/es-cn/region.osm.pbf" ] && [ ! -s "$salida/es-cn/region.osm.pbf.md5" ]; then
  (cd "$salida/es-cn" && md5sum region.osm.pbf > region.osm.pbf.md5)
  echo "es-cn: $(stat -c %s "$salida/es-cn/region.osm.pbf") bytes"
fi

if [ "${#fallidas[@]}" -gt 0 ]; then
  echo "::error::Regiones sin PBF: ${fallidas[*]} (sus jobs de mapa, datos y relieve fallaran; las demas siguen y la release reutiliza la anterior)"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    echo "Regiones sin PBF en esta ejecucion: **${fallidas[*]}**" >> "$GITHUB_STEP_SUMMARY"
  fi
  exit 1
fi
