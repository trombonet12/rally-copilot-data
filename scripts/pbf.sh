#!/usr/bin/env bash
# PBF de Geofabrik de una region en <carpeta>/region.osm.pbf (+ .md5), verificado contra el .md5 de Geofabrik.
#   GEOFABRIK_REGION  URL del PBF (obligatoria).
#   uso: bash scripts/pbf.sh trabajo
# Si <carpeta> ya trae un region.osm.pbf cuyo MD5 coincide con el de Geofabrik (el artefacto `pbf-<id>` que sube el job `pbf`)
# no baja nada. Si falta o no coincide, lo baja: Geofabrik limita las conexiones simultaneas por IP y corta con
# "Couldn't connect to server" (curl 7), asi que se reintenta con esperas largas (curl no reintenta ese error sin
# --retry-all-errors) y, tras cada ronda fallida, se espera mas. Run 47646912002: es-ar/ga/cl/pv/cb y el pack base
# fallaron las 3 rondas (~15 min) con ese error, y los jobs que bajan el PBF por su cuenta cuando falta el artefacto
# (region, relieve_parte) se pegaron a Geofabrik todos a la vez: 5 rondas (esperas de 90 a 360 s) y un retardo aleatorio
# de 0-120 s antes de empezar a bajar (no si el PBF ya esta verificado) para que no coincidan decenas de runners.
set -euo pipefail

carpeta="${1:?uso: pbf.sh <carpeta>}"
url="${GEOFABRIK_REGION:?falta GEOFABRIK_REGION}"
pbf="$carpeta/region.osm.pbf"
md5="$carpeta/region.osm.pbf.md5"
mkdir -p "$carpeta"

md5_ok() {
  [ -s "$pbf" ] && [ -s "$md5" ] || return 1
  local esperado
  # El .md5 de Geofabrik nombra el archivo original (<id>-latest.osm.pbf): se compara solo el hash.
  esperado="$(cut -d' ' -f1 "$md5")"
  echo "${esperado}  ${pbf}" | md5sum -c - > /dev/null 2>&1
}

if md5_ok; then
  echo "PBF ya presente y verificado (artefacto compartido): $(ls -l "$pbf" | awk '{print $5}') bytes"
  exit 0
fi

sleep $((RANDOM % 120))

curl_geofabrik() {
  curl -fsSL --retry 6 --retry-delay 30 --retry-all-errors --connect-timeout 30 -o "$1" "$2"
}

for ronda in 1 2 3 4 5; do
  rm -f "$pbf" "$md5"
  if curl_geofabrik "$md5" "${url}.md5" && curl_geofabrik "$pbf" "$url" && md5_ok; then
    ls -l "$pbf"
    exit 0
  fi
  echo "::warning::Descarga de ${url} fallida (ronda ${ronda} de 5)"
  [ "$ronda" -lt 5 ] && sleep $((ronda * 90))
done
echo "::error::No se pudo descargar ni verificar ${url}"
exit 1
