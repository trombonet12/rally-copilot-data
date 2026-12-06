#!/usr/bin/env bash
# Genera relieve-$sufijo.pmtiles (Terrarium) y curvas-$sufijo.pmtiles (curvas de nivel) a partir del MDT05 del IGN.
#
# Uso: BBOX=2.30,39.26,3.50,39.97 bash scripts/relieve.sh <carpeta-salida>
#   Variables opcionales: SUFIJO (por defecto `mallorca`; con una region, `es-ib`: relieve-es-ib.pmtiles y curvas-es-ib.pmtiles)
#   ALTURA_MAX_M (por defecto 2500; la peninsula necesita 3500 por Sierra Nevada y los Pirineos) y ALTURA_ESPERADA_M
#   (`min,max` en m de la altura maxima del DEM; por defecto 1300,1600 = Mallorca, Puig Major 1445 m).
#   Canarias va en otro sistema de referencia: WCS_COBERTURA=Elevacion4083_5 EPSG_MDT=4083 (REGCAN95 / UTM 28N). Basta eso: GDAL
#   lee el CRS del VRT y reproyecta a EPSG:3857 en el Warp. Cobertura y extension comprobadas con el WCS del IGN.
#
# Regiones grandes (Andalucia, Castilla y Leon...): MODO=parte y MODO=unir trabajan por trozos de z9 en vez de un DEM unico
# (ver el bloque «Modos por trozos» mas abajo y scripts/relieve_plan.py). Sin MODO se hace lo de arriba (Mallorca).
#
# Requiere (apt en ubuntu-24.04): gdal-bin, python3-gdal, python3-numpy, tippecanoe; y `pmtiles` en el PATH.
#
# Pasos:
#   1. Descarga el MDT05 (cobertura WCS 2.0.1 `Elevacion25830_5`, 5 m, EPSG:25830) en bloques cuadrados de
#      BLOQUE_M metros y los junta en un VRT. Si el WCS no responde, falla (no hay otra fuente).
#   2. Python con GDAL: remuestrea el VRT a EPSG:3857 en la rejilla de teselas de 512 px de z13 (media), sanea los
#      valores invalidos (mar = 0 m) y escribe teselas Terrarium PNG de ZMIN a ZMAX (alturas redondeadas a 0,25 m;
#      las teselas sin tierra no se escriben) en un MBTiles -> `pmtiles convert` -> relieve-$sufijo.pmtiles.
#      El remuestreo de cada zoom se hace sobre la altura en coma flotante ANTES de codificar (promediar los bytes
#      RGB de un Terrarium ya codificado daria alturas falsas).
#   3. `gdal_contour -i 10` sobre ese mismo DEM (atributos `ele` entero e `indice` = 1 si es multiplo de 50), sin la
#      curva 0 (duplicaria la costa). Dos teselados con tippecanoe (capa `curvas`): las de 50 m desde z11 y las
#      demas desde z12; `tile-join` los une -> `pmtiles convert` -> curvas-$sufijo.pmtiles.
#
# El zoom del relieve (7-13) y las curvas (11-14) deben coincidir con las fuentes de scripts/estilo.mjs.
# Atribucion: MDT05 CC-BY 4.0 scne.es (IGN).
set -euo pipefail

salida="${1:?Uso: relieve.sh <carpeta-salida>}"
: "${BBOX:?Falta BBOX (oeste,sur,este,norte)}"

trabajo="${RELIEVE_TRABAJO:-trabajo/relieve}"
sufijo="${SUFIJO:-mallorca}"
altura_max="${ALTURA_MAX_M:-2500}"
altura_esperada="${ALTURA_ESPERADA_M:-1300,1600}"
epsg_mdt="${EPSG_MDT:-25830}"
wcs="${WCS_URL:-https://servicios.idee.es/wcs-inspire/mdt}"
cobertura="${WCS_COBERTURA:-Elevacion25830_5}"
bloque_m="${BLOQUE_M:-20000}"
solape_m=25
zmin_relieve=7
zmax_relieve=13
zmin_curvas=11
zmax_curvas=14
zmin_curvas_finas=12
atribucion="MDT05 CC-BY 4.0 scne.es"
# El Python de setup-python no ve python3-gdal: se usa el del sistema.
python_gdal="${PYTHON_GDAL:-/usr/bin/python3}"

fallo() {
  echo "::error::$*"
  exit 1
}

for herramienta in curl awk gdalinfo gdalbuildvrt gdaltransform gdal_contour ogr2ogr tippecanoe tile-join pmtiles; do
  command -v "$herramienta" > /dev/null || fallo "Falta la herramienta $herramienta"
done
"$python_gdal" -I -c 'from osgeo import gdal; import numpy' 2> /dev/null \
  || fallo "$python_gdal no tiene python3-gdal y python3-numpy"

IFS=, read -r oeste sur este norte <<< "$BBOX"
rm -rf "$trabajo"
mkdir -p "$trabajo/bloques" "$salida"
salida_abs="$(cd "$salida" && pwd)"

# === Modos por trozos (regiones grandes) ===============================================================================
# El modo completo (abajo, el de Mallorca) junta todo el MDT05 en un DEM unico: inviable para Andalucia (miles de millones de
# pixeles). Estos modos trabajan por trozos (una tesela de z9 con su DEM de z13 de 8192 x 8192 px; plan en relieve_plan.py):
#   MODO=parte  SUFIJO=es-an PARTE=2 PARTES=4 [VIAS_GZ=vias.tsv.gz]   una parte (como mucho 10 trozos) de la region SUFIJO.
#               Por trozo: MDT05 por WCS -> relieve_trozos.py (teselas z9-z13 al MBTiles de la parte) -> perfil parcial de las vias
#               -> curvas (gdal_contour + tippecanoe) -> se borra todo. Salida: relieve-parte-N.mbtiles, curvas-parte-N.mbtiles y
#               perfil-parcial-N-<tx>-<ty>.tsv.gz. CATALOGO opcional (por defecto datos/regiones-es.json).
#   MODO=unir   SUFIJO=es-an PARTES=4 PARTES_DIR=carpeta              une las partes: z7 y z8 desde las alturas de z9, comprueba la
#               altura maxima (ALTURA_ESPERADA_M) -> relieve-$sufijo.pmtiles y curvas-$sufijo.pmtiles. El perfil de altura de las
#               vias lo une `vias_notas.py perfil-unir` con los perfil-parcial-*.
# VERIFICAR en la primera ejecucion: tiempo por trozo (estimado 8 min) y el disco (blocks ~0,7 GB + DEM 0,25 GB por trozo).
aqui="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
modo="${MODO:-completo}"

wcs_describir() {
  local describe="$trabajo/describe.xml" etiquetas envolvente
  echo "WCS: $wcs ($cobertura)"
  curl -fsS --retry 3 --retry-delay 5 --connect-timeout 30 --max-time 120 -G "$wcs" \
    --data-urlencode "service=WCS" --data-urlencode "version=2.0.1" --data-urlencode "request=DescribeCoverage" \
    --data-urlencode "coverageId=$cobertura" -o "$describe" \
    || fallo "El WCS del IGN no responde ($wcs). Reintenta mas tarde: no hay otra fuente de elevacion configurada"
  grep -q "$cobertura" "$describe" || fallo "El WCS del IGN no describe la cobertura $cobertura: $(head -c 300 "$describe")"
  etiquetas="$(grep -o 'axisLabels="[^"]*"' "$describe" | head -n 1 | sed 's/^axisLabels="//; s/"$//' || true)"
  read -r eje_x eje_y _ <<< "${etiquetas:-x y}"
  # Envolvente de la cobertura en su CRS (minx miny maxx maxy, enteros dentro de ella): el WCS responde 400 a los bloques que
  # no la cortan, asi que se recortan a ella y se saltan los que quedan fuera.
  envolvente="$(grep -o '<gml:\(lower\|upper\)Corner>[^<]*' "$describe" | sed 's/.*>//' | head -n 2 | tr '\n' ' ' || true)"
  env_x0=""; env_y0=""; env_x1=""; env_y1=""
  if [ -n "$envolvente" ]; then
    read -r env_x0 env_y0 env_x1 env_y1 <<< "$(awk '{ printf "%d %d %d %d\n", $1 + 1, $2 + 1, $3 - 1, $4 - 1 }' <<< "$envolvente")"
  fi
  echo "Ejes del subconjunto: $eje_x $eje_y; envolvente: ${env_x0:-?} ${env_y0:-?} ${env_x1:-?} ${env_y1:-?}"
}

# <destino> <x0> <x1> <y0> <y1>: un bloque del MDT05 por WCS. El WCS del IGN corta o responde 5xx/XML de error (con 200)
# cuando le llegan muchas peticiones a la vez (varias partes de relieve en paralelo): 4 rondas, cada una con los reintentos de
# curl y, si la respuesta no es un GeoTIFF valido o curl falla, una espera creciente (30, 60, 120 s) antes de la siguiente.
bajar_bloque() {
  local destino=$1 x0=$2 x1=$3 y0=$4 y1=$5 ronda
  for ronda in 1 2 3 4; do
    rm -f "$destino"
    if curl -fsS --retry 3 --retry-delay 10 --retry-all-errors --connect-timeout 30 --max-time 1800 -G "$wcs" \
        --data-urlencode "service=WCS" --data-urlencode "version=2.0.1" --data-urlencode "request=GetCoverage" \
        --data-urlencode "coverageId=$cobertura" --data-urlencode "format=image/tiff" \
        --data-urlencode "subset=${eje_x}(${x0},${x1})" \
        --data-urlencode "subset=${eje_y}(${y0},${y1})" -o "$destino" \
      && gdalinfo "$destino" > /dev/null 2>&1; then
      return 0
    fi
    echo "::warning::WCS del IGN: bloque ${eje_x}(${x0},${x1}) ${eje_y}(${y0},${y1}) fallido (ronda $ronda de 4)"
    [ "$ronda" -lt 4 ] && sleep $((30 * (1 << (ronda - 1))))
  done
  return 1
}

# <oeste> <sur> <este> <norte> (WGS84) <carpeta>: descarga los bloques del MDT05 que cubren el recuadro y deja <carpeta>/mdt05.vrt.
# Devuelve 3 (sin VRT) si ningun bloque cae dentro de la cobertura.
descargar_mdt() {
  local w=$1 s=$2 e=$3 n_=$4 dir=$5 recuadro x0 y0 x1 y1 x y x2 y2 n=0 destino sx0 sy0 sx1 sy1
  rm -rf "$dir"
  mkdir -p "$dir/bloques"
  recuadro="$(printf '%s %s\n' "$w" "$s" "$e" "$s" "$w" "$n_" "$e" "$n_" \
    | gdaltransform -s_srs '+proj=longlat +datum=WGS84 +no_defs' -t_srs "EPSG:$epsg_mdt" -output_xy \
    | awk 'NR == 1 { x0 = x1 = $1; y0 = y1 = $2 }
           { if ($1 < x0) x0 = $1; if ($1 > x1) x1 = $1; if ($2 < y0) y0 = $2; if ($2 > y1) y1 = $2 }
           END { printf "%d %d %d %d\n", x0 - 500, y0 - 500, x1 + 500, y1 + 500 }')"
  read -r x0 y0 x1 y1 <<< "$recuadro"
  [ "$x1" -gt "$x0" ] && [ "$y1" -gt "$y0" ] || fallo "Recuadro invalido: $recuadro"
  for ((y = y0; y < y1; y += bloque_m)); do
    for ((x = x0; x < x1; x += bloque_m)); do
      x2=$((x + bloque_m < x1 ? x + bloque_m : x1))
      y2=$((y + bloque_m < y1 ? y + bloque_m : y1))
      sx0=$((x - solape_m)); sy0=$((y - solape_m)); sx1=$((x2 + solape_m)); sy1=$((y2 + solape_m))
      if [ -n "$env_x0" ]; then
        [ "$sx0" -ge "$env_x0" ] || sx0=$env_x0
        [ "$sy0" -ge "$env_y0" ] || sy0=$env_y0
        [ "$sx1" -le "$env_x1" ] || sx1=$env_x1
        [ "$sy1" -le "$env_y1" ] || sy1=$env_y1
        if [ "$sx1" -le "$sx0" ] || [ "$sy1" -le "$sy0" ]; then continue; fi  # fuera de la cobertura
      fi
      n=$((n + 1))
      destino="$dir/bloques/mdt05_$n.tif"
      bajar_bloque "$destino" "$sx0" "$sx1" "$sy0" "$sy1" \
        || fallo "El WCS del IGN fallo en el bloque $n x $x..$x2 y $y..$y2 tras reintentar con esperas (reintenta mas tarde): $(head -c 400 "$destino" 2>/dev/null | tr '\n' ' ')"
    done
  done
  [ "$n" -gt 0 ] || return 3
  echo "  bloques: $n ($(du -sh "$dir/bloques" | cut -f1))"
  gdalbuildvrt -q "$dir/mdt05.vrt" "$dir"/bloques/*.tif
}

# <dem> <id>: curvas de nivel de un DEM -> $curvas_dir/curvas-<id>.mbtiles (ninguno si no hay curvas). Igual que el modo completo.
curvas_de_trozo() {
  local dem=$1 id=$2 tipo condicion marca lineas d="$trabajo/curvas-trozo" mb=()
  rm -rf "$d"
  mkdir -p "$d"
  gdal_contour -q -i 10 -a ele -f GPKG -nln contour "$dem" "$d/curvas.gpkg"
  for tipo in indice fina; do
    if [ "$tipo" = indice ]; then
      condicion="CAST(ROUND(ele) AS INTEGER) % 50 = 0"
      marca=1
    else
      condicion="CAST(ROUND(ele) AS INTEGER) % 50 <> 0"
      marca=0
    fi
    ogr2ogr -f GeoJSONSeq -t_srs EPSG:4326 -lco COORDINATE_PRECISION=6 \
      -sql "SELECT CAST(ROUND(ele) AS INTEGER) AS ele, $marca AS indice, geom FROM contour WHERE ele > 0 AND $condicion" \
      "$d/curvas-$tipo.geojsonl" "$d/curvas.gpkg"
    lineas="$(wc -l < "$d/curvas-$tipo.geojsonl")"
    echo "  curvas $tipo: $lineas lineas"
    if [ "$lineas" -gt 0 ]; then
      if [ "$tipo" = indice ]; then zmin_t=$zmin_curvas; else zmin_t=$zmin_curvas_finas; fi
      tippecanoe -q -f -P -l curvas -Z"$zmin_t" -z"$zmax_curvas" --drop-densest-as-needed -A "$atribucion" \
        -o "$d/curvas-$tipo.mbtiles" "$d/curvas-$tipo.geojsonl"
      mb+=("$d/curvas-$tipo.mbtiles")
    fi
  done
  if [ "${#mb[@]}" -gt 0 ]; then
    tile-join -q -f -o "$curvas_dir/curvas-$id.mbtiles" "${mb[@]}"
  fi
  rm -rf "$d"
}

modo_parte() {
  : "${PARTE:?Falta PARTE}" "${PARTES:?Falta PARTES}"
  local lista="$trabajo/trozos.tsv" total k=0 parte_mb="$trabajo/relieve-parte.mbtiles" dir="$trabajo/trozo" r
  local tx ty minx miny maxx maxy w_wcs s_wcs e_wcs n_wcs w s e n
  curvas_dir="$trabajo/curvas"
  parciales_dir="$trabajo/perfil"
  mkdir -p "$curvas_dir" "$parciales_dir"
  "$python_gdal" -I "$aqui/relieve_plan.py" --region "$SUFIJO" --parte "$PARTE" --de "$PARTES" --tsv \
    ${CATALOGO:+--catalogo "$CATALOGO"} > "$lista" || fallo "No se pudo calcular el plan de trozos de $SUFIJO"
  total="$(wc -l < "$lista")"
  [ "$total" -gt 0 ] || fallo "La parte $PARTE/$PARTES de $SUFIJO no tiene trozos"
  echo "Parte $PARTE/$PARTES de $SUFIJO: $total trozos"
  wcs_describir
  while read -r tx ty minx miny maxx maxy w_wcs s_wcs e_wcs n_wcs w s e n <&3; do
    k=$((k + 1))
    echo "== Trozo $k/$total: z9 $tx,$ty ($(date -u +%H:%M:%S))"
    r=0
    descargar_mdt "$w_wcs" "$s_wcs" "$e_wcs" "$n_wcs" "$dir" || r=$?
    if [ "$r" -eq 3 ]; then
      echo "::warning::El trozo $tx,$ty queda fuera de la cobertura del MDT05: se salta"
      continue
    fi
    # (en `|| r=$?` el `set -e` no actua dentro de la funcion: se comprueba aqui lo que no sea un `fallo` explicito)
    { [ "$r" -eq 0 ] && [ -s "$dir/mdt05.vrt" ]; } || fallo "No se pudo preparar el MDT05 del trozo $tx,$ty (codigo $r)"
    "$python_gdal" -I "$aqui/relieve_trozos.py" trozo --vrt "$dir/mdt05.vrt" --tx "$tx" --ty "$ty" \
      --bounds="$minx,$miny,$maxx,$maxy" --mbtiles "$parte_mb" --dem "$dir/dem.tif" --altura-max "$altura_max" \
      || fallo "relieve_trozos.py fallo en el trozo $tx,$ty"
    if [ -n "${VIAS_GZ:-}" ]; then
      # `--bounds=` y `--` (y no `--bounds "-19451,..."` ni un recorte posicional «-4.5,...»): argparse toma por una opcion
      # cualquier argumento que empiece por «-» y no sea un numero solo, y las teselas al oeste de Greenwich (tx < 256)
      # tienen minx y oeste negativos (run 47646912002: «argument --bounds: expected one argument» en todas las partes).
      "$python_gdal" -I "$aqui/vias_notas.py" perfil-parcial --altura-max-valida "$altura_max" -- \
        "$VIAS_GZ" "$dir/mdt05.vrt" "$w,$s,$e,$n" "$parciales_dir/perfil-parcial-$PARTE-$tx-$ty.tsv.gz" \
        || fallo "El perfil parcial fallo en el trozo $tx,$ty"
    fi
    if [ -s "$dir/dem.tif" ]; then
      curvas_de_trozo "$dir/dem.tif" "$tx-$ty"
    fi
    rm -rf "$dir"
  done 3< "$lista"
  [ -s "$parte_mb" ] || fallo "La parte $PARTE/$PARTES de $SUFIJO no genero ninguna tesela de relieve"
  cp "$parte_mb" "$salida_abs/relieve-parte-$PARTE.mbtiles"
  local curvas=("$curvas_dir"/curvas-*.mbtiles)
  if [ -e "${curvas[0]}" ]; then
    tile-join -q -f -o "$salida_abs/curvas-parte-$PARTE.mbtiles" "${curvas[@]}"
  else
    echo "::warning::La parte $PARTE/$PARTES de $SUFIJO no tiene curvas de nivel"
  fi
  local parciales=("$parciales_dir"/perfil-parcial-*.tsv.gz)
  if [ -e "${parciales[0]}" ]; then cp "${parciales[@]}" "$salida_abs/"; fi
  ls -l "$salida_abs"
}

modo_unir() {
  : "${PARTES:?Falta PARTES}" "${PARTES_DIR:?Falta PARTES_DIR}"
  local relieves=("$PARTES_DIR"/relieve-parte-*.mbtiles) curvas=("$PARTES_DIR"/curvas-parte-*.mbtiles)
  [ -e "${relieves[0]}" ] || fallo "No hay relieve-parte-*.mbtiles en $PARTES_DIR"
  [ "${#relieves[@]}" -eq "$PARTES" ] || fallo "Faltan partes de relieve de $SUFIJO: hay ${#relieves[@]} de $PARTES"
  [ -e "${curvas[0]}" ] || fallo "No hay curvas-parte-*.mbtiles en $PARTES_DIR"
  "$python_gdal" -I "$aqui/relieve_trozos.py" unir --salida "$trabajo/relieve.mbtiles" --bbox="$BBOX" \
    --nombre "Relieve $SUFIJO (Terrarium)" --atribucion "$atribucion" --altura-esperada "$altura_esperada" "${relieves[@]}" \
    || fallo "No se pudieron unir las partes de relieve de $SUFIJO"
  rm -f "$trabajo/relieve-$sufijo.pmtiles" "$trabajo/curvas-$sufijo.pmtiles"
  pmtiles convert "$trabajo/relieve.mbtiles" "$trabajo/relieve-$sufijo.pmtiles"
  pmtiles show "$trabajo/relieve-$sufijo.pmtiles"
  tile-join -q -f -o "$trabajo/curvas.mbtiles" "${curvas[@]}"
  pmtiles convert "$trabajo/curvas.mbtiles" "$trabajo/curvas-$sufijo.pmtiles"
  pmtiles show "$trabajo/curvas-$sufijo.pmtiles"
  [ -s "$trabajo/relieve-$sufijo.pmtiles" ] || fallo "relieve-$sufijo.pmtiles esta vacio"
  [ -s "$trabajo/curvas-$sufijo.pmtiles" ] || fallo "curvas-$sufijo.pmtiles esta vacio"
  cp "$trabajo/relieve-$sufijo.pmtiles" "$trabajo/curvas-$sufijo.pmtiles" "$salida_abs/"
  echo "relieve-$sufijo.pmtiles: $(stat -c %s "$salida_abs/relieve-$sufijo.pmtiles") bytes"
  echo "curvas-$sufijo.pmtiles: $(stat -c %s "$salida_abs/curvas-$sufijo.pmtiles") bytes"
}

case "$modo" in
  parte) modo_parte; exit 0 ;;
  unir) modo_unir; exit 0 ;;
  completo) ;;
  *) fallo "MODO desconocido: $modo (completo, parte o unir)" ;;
esac
# === Fin de los modos por trozos; sigue el modo completo ===============================================================

# --- 1. MDT05 por WCS ---------------------------------------------------------------------------------------------
echo "WCS: $wcs ($cobertura)"
describe="$trabajo/describe.xml"
curl -fsS --retry 3 --retry-delay 5 --connect-timeout 30 --max-time 120 -G "$wcs" \
  --data-urlencode "service=WCS" --data-urlencode "version=2.0.1" --data-urlencode "request=DescribeCoverage" \
  --data-urlencode "coverageId=$cobertura" -o "$describe" \
  || fallo "El WCS del IGN no responde ($wcs). Reintenta mas tarde: no hay otra fuente de elevacion configurada"
grep -q "$cobertura" "$describe" || fallo "El WCS del IGN no describe la cobertura $cobertura: $(head -c 300 "$describe")"

# Etiquetas de los ejes del subconjunto (x/y o E/N segun el servidor). VERIFICAR: si no aparecen, se prueba x y.
etiquetas="$(grep -o 'axisLabels="[^"]*"' "$describe" | head -n 1 | sed 's/^axisLabels="//; s/"$//' || true)"
read -r eje_x eje_y _ <<< "${etiquetas:-x y}"
echo "Ejes del subconjunto: $eje_x $eje_y"

# BBOX (lon/lat) -> recuadro en el CRS del MDT (EPSG:25830 = UTM 30 extendido; 4083 en Canarias), con 500 m de margen.
bbox_utm="$(printf '%s %s\n' "$oeste" "$sur" "$este" "$sur" "$oeste" "$norte" "$este" "$norte" \
  | gdaltransform -s_srs '+proj=longlat +datum=WGS84 +no_defs' -t_srs "EPSG:$epsg_mdt" -output_xy \
  | awk 'NR == 1 { x0 = x1 = $1; y0 = y1 = $2 }
         { if ($1 < x0) x0 = $1; if ($1 > x1) x1 = $1; if ($2 < y0) y0 = $2; if ($2 > y1) y1 = $2 }
         END { printf "%d %d %d %d\n", x0 - 500, y0 - 500, x1 + 500, y1 + 500 }')"
read -r xmin ymin xmax ymax <<< "$bbox_utm"
echo "Recuadro EPSG:$epsg_mdt: $xmin $ymin $xmax $ymax"
[ "$xmax" -gt "$xmin" ] && [ "$ymax" -gt "$ymin" ] || fallo "Recuadro invalido: $bbox_utm"

n=0
for ((y = ymin; y < ymax; y += bloque_m)); do
  for ((x = xmin; x < xmax; x += bloque_m)); do
    x2=$((x + bloque_m < xmax ? x + bloque_m : xmax))
    y2=$((y + bloque_m < ymax ? y + bloque_m : ymax))
    n=$((n + 1))
    destino="$trabajo/bloques/mdt05_$n.tif"
    echo "Bloque $n: x $x..$x2 y $y..$y2"
    # El formato `image/tiff` es el nativo (no GEOTIFFINT16: redondearia a metros). VERIFICAR: limite de tamano del WCS.
    curl -fsS --retry 3 --retry-delay 10 --retry-all-errors --connect-timeout 30 --max-time 1800 -G "$wcs" \
      --data-urlencode "service=WCS" --data-urlencode "version=2.0.1" --data-urlencode "request=GetCoverage" \
      --data-urlencode "coverageId=$cobertura" --data-urlencode "format=image/tiff" \
      --data-urlencode "subset=${eje_x}($((x - solape_m)),$((x2 + solape_m)))" \
      --data-urlencode "subset=${eje_y}($((y - solape_m)),$((y2 + solape_m)))" -o "$destino" \
      || fallo "El WCS del IGN fallo en el bloque $n (reduce BLOQUE_M si el servidor limita el tamano)"
    gdalinfo "$destino" > /dev/null 2>&1 \
      || fallo "El bloque $n no es un GeoTIFF valido; respuesta del WCS: $(head -c 400 "$destino" | tr '\n' ' ')"
  done
done
echo "Bloques descargados: $n ($(du -sh "$trabajo/bloques" | cut -f1))"
gdalbuildvrt -q "$trabajo/mdt05.vrt" "$trabajo"/bloques/*.tif

# --- 2. Relieve Terrarium -------------------------------------------------------------------------------------------
"$python_gdal" -I - "$trabajo/mdt05.vrt" "$trabajo/dem-z${zmax_relieve}.tif" "$trabajo/relieve.mbtiles" "$BBOX" \
  "$zmin_relieve" "$zmax_relieve" "$atribucion" "$altura_max" "$altura_esperada" << 'PY'
import math
import sqlite3
import sys

import numpy as np
from osgeo import gdal

gdal.UseExceptions()
vrt, dem_ruta, mbtiles, bbox, zmin, zmax, atribucion, altura_max, altura_esperada = sys.argv[1:10]
esperada_min, esperada_max = (float(v) for v in altura_esperada.split(","))
zmin, zmax = int(zmin), int(zmax)
oeste, sur, este, norte = (float(v) for v in bbox.split(","))

ORIGEN = 20037508.342789244  # pi * 6378137
TAM = 512
ALTURA_MIN, ALTURA_MAX = -100.0, float(altura_max)  # fuera de este rango = sin dato (el mar vale 0)


def merc(lon, lat):
    return lon * ORIGEN / 180.0, math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * 6378137.0


def lado(z):
    return 2 * ORIGEN / (2 ** z)


def rango(z):
    """Teselas (tx0, ty0, tx1, ty1), ambas esquinas incluidas, que cubren el BBOX."""
    t = lado(z)
    x0, y0 = merc(oeste, norte)
    x1, y1 = merc(este, sur)
    return int((x0 + ORIGEN) // t), int((ORIGEN - y0) // t), int((x1 + ORIGEN) // t), int((ORIGEN - y1) // t)


# DEM en coma flotante, EPSG:3857, alineado con la rejilla de teselas de zmax (1 px del DEM = 1 px de tesela).
t = lado(zmax)
px = t / TAM
tx0, ty0, tx1, ty1 = rango(zmax)
limites = (tx0 * t - ORIGEN, ORIGEN - (ty1 + 1) * t, (tx1 + 1) * t - ORIGEN, ORIGEN - ty0 * t)
bruto = dem_ruta + ".bruto.tif"
print(f"DEM z{zmax}: {(tx1 - tx0 + 1) * TAM} x {(ty1 - ty0 + 1) * TAM} px, {px:.3f} m/px (EPSG:3857)", flush=True)
gdal.Warp(
    bruto, vrt,
    options=gdal.WarpOptions(
        format="GTiff", dstSRS="EPSG:3857", outputBounds=limites, xRes=px, yRes=px, resampleAlg="average",
        outputType=gdal.GDT_Float32, multithread=True, warpOptions=["NUM_THREADS=ALL_CPUS"], warpMemoryLimit=1024,
        creationOptions=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"],
    ),
)

# Copia saneada: lo que no es una altura valida pasa a 0 y se elimina la declaracion de nodata.
origen = gdal.Open(bruto)
ancho, alto = origen.RasterXSize, origen.RasterYSize
destino = gdal.GetDriverByName("GTiff").Create(
    dem_ruta, ancho, alto, 1, gdal.GDT_Float32,
    options=["TILED=YES", "COMPRESS=DEFLATE", "PREDICTOR=3", "BIGTIFF=IF_SAFER"],
)
destino.SetGeoTransform(origen.GetGeoTransform())
destino.SetProjection(origen.GetProjection())
banda_o, banda_d = origen.GetRasterBand(1), destino.GetRasterBand(1)
maximo = -1e9
invalidos = 0
for fila in range(0, alto, TAM):
    n = min(TAM, alto - fila)
    a = banda_o.ReadAsArray(0, fila, ancho, n).astype(np.float32)
    valido = np.isfinite(a) & (a > ALTURA_MIN) & (a < ALTURA_MAX)
    invalidos += int(a.size - valido.sum())
    a = np.where(valido, a, np.float32(0.0))
    maximo = max(maximo, float(a.max()))
    banda_d.WriteArray(a, 0, fila)
banda_d.FlushCache()
destino = None
origen = None
print(f"DEM saneado: altura maxima {maximo:.1f} m; pixeles sin dato (puestos a 0): {invalidos}", flush=True)
# Sanidad: el Puig Major (1445 m) es el punto mas alto de Mallorca (y de Baleares). Cada region pasa su rango.
if not esperada_min <= maximo <= esperada_max:
    print(f"::error::Altura maxima {maximo:.1f} m fuera de lo esperable ({esperada_min:g}-{esperada_max:g} m)", file=sys.stderr)
    sys.exit(1)

ds = gdal.Open(dem_ruta)
png = gdal.GetDriverByName("PNG")
mem = gdal.GetDriverByName("MEM")

con = sqlite3.connect(mbtiles)
con.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
con.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
con.execute("CREATE UNIQUE INDEX tile_index ON tiles (zoom_level, tile_column, tile_row)")


def leer_vsimem(ruta):
    f = gdal.VSIFOpenL(ruta, "rb")
    gdal.VSIFSeekL(f, 0, 2)
    tam = gdal.VSIFTellL(f)
    gdal.VSIFSeekL(f, 0, 0)
    datos = gdal.VSIFReadL(1, tam, f)
    gdal.VSIFCloseL(f)
    return bytes(datos)


def terrarium_png(alt):
    """Altura (m, float64, 512x512) -> PNG RGB Terrarium: (R*256 + G + B/256) - 32768, alturas a 0,25 m."""
    v = np.round(alt * 4.0) / 4.0 + 32768.0
    entero = np.floor(v)
    r = (entero // 256).astype(np.uint8)
    g = (entero % 256).astype(np.uint8)
    b = np.floor((v - entero) * 256.0).astype(np.uint8)
    m = mem.Create("", TAM, TAM, 3, gdal.GDT_Byte)
    for i, canal in enumerate((r, g, b), start=1):
        m.GetRasterBand(i).WriteArray(canal)
    ruta = "/vsimem/tesela.png"
    png.CreateCopy(ruta, m, options=["ZLEVEL=9"]).FlushCache()
    m = None
    datos = leer_vsimem(ruta)
    gdal.Unlink(ruta)
    return datos


total = 0
for z in range(zmin, zmax + 1):
    t = lado(z)
    a0, b0, a1, b1 = rango(z)
    en_zoom = 0
    for ty in range(b0, b1 + 1):
        for tx in range(a0, a1 + 1):
            minx = tx * t - ORIGEN
            maxy = ORIGEN - ty * t
            tesela = gdal.Warp(
                "", ds,
                options=gdal.WarpOptions(
                    format="MEM", outputBounds=(minx, maxy - t, minx + t, maxy), width=TAM, height=TAM,
                    resampleAlg="average", outputType=gdal.GDT_Float32,
                ),
            )
            alt = tesela.GetRasterBand(1).ReadAsArray().astype(np.float64)
            tesela = None
            alt = np.where(np.isfinite(alt) & (alt > ALTURA_MIN) & (alt < ALTURA_MAX), alt, 0.0)
            if alt.max() <= 0.0:
                continue  # mar abierto: sin tesela
            con.execute(
                "INSERT INTO tiles VALUES (?, ?, ?, ?)", (z, tx, (1 << z) - 1 - ty, terrarium_png(alt)))
            en_zoom += 1
    total += en_zoom
    print(f"z{z}: {en_zoom} teselas", flush=True)

if total == 0:
    print("::error::No se ha generado ninguna tesela de relieve", file=sys.stderr)
    sys.exit(1)
for nombre, valor in (
    ("name", "Relieve Mallorca (Terrarium)"), ("format", "png"), ("type", "baselayer"), ("version", "1"),
    ("minzoom", str(zmin)), ("maxzoom", str(zmax)), ("bounds", f"{oeste},{sur},{este},{norte}"),
    ("description", "raster-dem Terrarium: (R*256 + G + B/256) - 32768 m; teselas de 512 px; alturas a 0,25 m"),
    ("attribution", atribucion),
):
    con.execute("INSERT INTO metadata VALUES (?, ?)", (nombre, valor))
con.commit()
con.close()
print(f"relieve: {total} teselas z{zmin}-z{zmax}")
PY

rm -f "$trabajo/dem-z${zmax_relieve}.tif.bruto.tif" "$trabajo/relieve-$sufijo.pmtiles"
pmtiles convert "$trabajo/relieve.mbtiles" "$trabajo/relieve-$sufijo.pmtiles"
pmtiles show "$trabajo/relieve-$sufijo.pmtiles"

# --- 3. Curvas de nivel -----------------------------------------------------------------------------------------------
dem="$trabajo/dem-z${zmax_relieve}.tif"
gdal_contour -q -i 10 -a ele -f GPKG -nln contour "$dem" "$trabajo/curvas.gpkg"

# `ele` entero e `indice` (1 = multiplo de 50). SQL nativo de GeoPackage; la geometria de gdal_contour se llama `geom`.
# VERIFICAR en la primera ejecucion que ogr2ogr conserva la geometria con este SQL.
for tipo in indice fina; do
  if [ "$tipo" = indice ]; then
    condicion="CAST(ROUND(ele) AS INTEGER) % 50 = 0"
    marca=1
  else
    condicion="CAST(ROUND(ele) AS INTEGER) % 50 <> 0"
    marca=0
  fi
  ogr2ogr -f GeoJSONSeq -t_srs EPSG:4326 -lco COORDINATE_PRECISION=6 \
    -sql "SELECT CAST(ROUND(ele) AS INTEGER) AS ele, $marca AS indice, geom FROM contour WHERE ele > 0 AND $condicion" \
    "$trabajo/curvas-$tipo.geojsonl" "$trabajo/curvas.gpkg"
  lineas="$(wc -l < "$trabajo/curvas-$tipo.geojsonl")"
  echo "curvas $tipo: $lineas lineas"
  [ "$lineas" -gt 0 ] || fallo "gdal_contour/ogr2ogr no genero curvas '$tipo'"
done

# Capa `curvas` en las dos: tile-join junta las teselas (a z12-14 las de 10 m se suman a las de 50 m).
# VERIFICAR: que tile-join fusione ambas en una sola capa `curvas` (si no, revisar `source-layer` en estilo.mjs).
tippecanoe -q -f -P -l curvas -Z"$zmin_curvas" -z"$zmax_curvas" --drop-densest-as-needed -A "$atribucion" \
  -o "$trabajo/curvas-indice.mbtiles" "$trabajo/curvas-indice.geojsonl"
tippecanoe -q -f -P -l curvas -Z"$zmin_curvas_finas" -z"$zmax_curvas" --drop-densest-as-needed -A "$atribucion" \
  -o "$trabajo/curvas-fina.mbtiles" "$trabajo/curvas-fina.geojsonl"
tile-join -q -f -o "$trabajo/curvas.mbtiles" "$trabajo/curvas-indice.mbtiles" "$trabajo/curvas-fina.mbtiles"

rm -f "$trabajo/curvas-$sufijo.pmtiles"
pmtiles convert "$trabajo/curvas.mbtiles" "$trabajo/curvas-$sufijo.pmtiles"
pmtiles show "$trabajo/curvas-$sufijo.pmtiles"

# --- Resultado (solo se copia a la carpeta de salida si todo ha ido bien) -------------------------------------------------
[ -s "$trabajo/relieve-$sufijo.pmtiles" ] || fallo "relieve-$sufijo.pmtiles esta vacio"
[ -s "$trabajo/curvas-$sufijo.pmtiles" ] || fallo "curvas-$sufijo.pmtiles esta vacio"
cp "$trabajo/relieve-$sufijo.pmtiles" "$trabajo/curvas-$sufijo.pmtiles" "$salida_abs/"
echo "relieve-$sufijo.pmtiles: $(stat -c %s "$salida_abs/relieve-$sufijo.pmtiles") bytes"
echo "curvas-$sufijo.pmtiles: $(stat -c %s "$salida_abs/curvas-$sufijo.pmtiles") bytes"
