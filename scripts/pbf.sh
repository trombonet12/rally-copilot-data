#!/usr/bin/env bash
# PBF de OSM en <carpeta>/region.osm.pbf (+ .md5), verificado contra el .md5 del servidor.
#   GEOFABRIK_REGION  URL del PBF; puede ser una lista separada por espacios (la primera es la principal y el resto, espejos
#                     que se prueban en cada ronda si la anterior falla). Cada URL debe tener su `<url>.md5`. Obligatoria
#                     salvo con PBF_SOLO_VERIFICAR=1.
#   PBF_RONDAS        rondas completas (todas las URLs) antes de rendirse (5 por defecto).
#   PBF_REINTENTOS    reintentos de curl por archivo (6 por defecto).
#   PBF_RETARDO_MAX   segundos maximos de retardo aleatorio antes de bajar (120 por defecto; 0 = ninguno).
#   PBF_SOLO_VERIFICAR=1  no baja nada: comprueba que <carpeta> ya trae un PBF cuyo MD5 coincide y falla si no (los jobs que
#                     reciben el artefacto `pbf-<id>` del job `pbf` no deben ir a Geofabrik por su cuenta).
#   uso: bash scripts/pbf.sh trabajo
# Si <carpeta> ya trae un region.osm.pbf cuyo MD5 coincide con el .md5 que lo acompana no baja nada. Si falta o no coincide,
# lo baja: Geofabrik limita las conexiones simultaneas por IP y corta con "Couldn't connect to server" (curl 7), asi que se
# reintenta con esperas largas (curl no reintenta ese error sin --retry-all-errors) y, tras cada ronda fallida, se espera mas.
# Run 47646912002 y el 47662986663: es-ar/cl/vc, el job de Mallorca y el pack base fallaron con ese error pese a los
# reintentos; por eso el job `pbf` baja UNA vez spain-latest (con espejo de download.openstreetmap.fr) y recorta las regiones.
# La URL que ha funcionado queda en <carpeta>/fuente.txt.
set -euo pipefail

carpeta="${1:?uso: pbf.sh <carpeta>}"
pbf="$carpeta/region.osm.pbf"
md5="$carpeta/region.osm.pbf.md5"
rondas="${PBF_RONDAS:-5}"
reintentos="${PBF_REINTENTOS:-6}"
retardo_max="${PBF_RETARDO_MAX:-120}"
mkdir -p "$carpeta"

md5_ok() {
  [ -s "$pbf" ] && [ -s "$md5" ] || return 1
  local esperado
  # El .md5 del servidor nombra el archivo original (<id>-latest.osm.pbf): se compara solo el hash.
  esperado="$(cut -d' ' -f1 "$md5")"
  echo "${esperado}  ${pbf}" | md5sum -c - > /dev/null 2>&1
}

if md5_ok; then
  echo "PBF ya presente y verificado (artefacto compartido): $(ls -l "$pbf" | awk '{print $5}') bytes"
  exit 0
fi

if [ "${PBF_SOLO_VERIFICAR:-0}" = "1" ]; then
  echo "::error::Falta ${pbf} (o su MD5 no coincide): el artefacto del job pbf no esta o esta corrupto"
  exit 1
fi

urls="${GEOFABRIK_REGION:?falta GEOFABRIK_REGION}"

if [ "$retardo_max" -gt 0 ]; then
  sleep $((RANDOM % retardo_max))
fi

curl_pbf() {
  curl -fsSL --retry "$reintentos" --retry-delay 30 --retry-all-errors --connect-timeout 30 -o "$1" "$2"
}

for ronda in $(seq 1 "$rondas"); do
  for url in $urls; do
    rm -f "$pbf" "$md5"
    if curl_pbf "$md5" "${url}.md5" && curl_pbf "$pbf" "$url" && md5_ok; then
      echo "$url" > "$carpeta/fuente.txt"
      ls -l "$pbf"
      exit 0
    fi
    echo "::warning::Descarga de ${url} fallida (ronda ${ronda} de ${rondas})"
  done
  [ "$ronda" -lt "$rondas" ] && sleep $((ronda * 90))
done
echo "::error::No se pudo descargar ni verificar ${urls}"
exit 1
