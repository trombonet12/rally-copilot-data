# Rally Copilot · datos de Mallorca

Datos offline de **Mallorca** para la app [Rally Copilot](https://github.com/trombonet12/Rally-Copilot): mapa
vectorial, estilo, vías con límite de velocidad, mapa satélite, índice de búsqueda, relieve, curvas de nivel y radares. Un workflow de GitHub Actions los regenera cada mes
y los publica en una GitHub Release (`datos-AAAA.MM.DD-N`). No hay servidor: la app descarga los archivos de la
release y solo baja los que han cambiado.

## Contenido de cada release

| Archivo | Qué es | Origen |
|---|---|---|
| `mallorca.pmtiles` | Mapa vectorial (teselas hasta z15) generado con Planetiler y el esquema de Protomaps | OpenStreetMap vía Geofabrik |
| `estilo-mapa.zip` | Estilos MapLibre (`vectorial.json`, `satelite.json`), sprites y fuentes (glifos). Las rutas llevan el marcador `{{DIR}}`, que la app sustituye por su carpeta local | Protomaps basemaps, Noto Sans |
| `vias-mallorca.tsv.gz` | Vías circulables con `maxspeed`, `oneway`, `ref` y `name` (formato `#vias-mallorca v1`) | OpenStreetMap |
| `pnoa-mallorca-z16.pmtiles` | Ortofoto satélite z0–16 (JPEG sin recomprimir) | PNOA, IGN |
| `pnoa-mallorca-z17.pmtiles` | Ortofoto satélite solo z17 (JPEG sin recomprimir; se superpone al z16 para más detalle). **Opcional y fuera de `manifest.json`**: va en `manifest-extra.json` (`id` `satelite-z17`) | PNOA, IGN |
| `valhalla-mallorca.tar` | Teselas de enrutado de Valhalla 3.9.1 (tar de extracción con `index.bin`) para [valhalla-mobile](https://github.com/Rallista/valhalla-mobile) 0.6.4. Archivo opcional en el manifest (`id` `valhalla`) | OpenStreetMap vía Geofabrik |
| `busqueda-mallorca.sqlite` | Índice de búsqueda: SQLite con las tablas `lugares` (lugares, calles y POIs con nombre) y `palabras` (índice por palabras); sin FTS5. Opcional (`id` `busqueda`) | OpenStreetMap |
| `relieve-mallorca.pmtiles` | Relieve para sombreado (`raster-dem` Terrarium, teselas PNG de 512 px, z7–13, alturas a 0,25 m). Opcional (`id` `relieve`) | MDT05, IGN |
| `curvas-mallorca.pmtiles` | Curvas de nivel cada 10 m (capa `curvas`, z11–14; atributos `ele` e `indice` = 1 cada 50 m). Opcional (`id` `curvas`) | MDT05, IGN |
| `vias-notas-mallorca.tsv.gz` | Etiquetas de vías y nodos de OSM y perfil de altura (5 m) de cada vía, para las notas de rally (formato `#vias-notas v1`, ver abajo). Opcional (`id` `vias-notas`) | OpenStreetMap, MDT05 (IGN) |
| `radares-mallorca.tsv` | Radares fijos, de tramo y zonas de radar móvil (formato `#radares v1`, ver abajo; pocos KB). Opcional (`id` `radares`) y **en `manifest.json`**, no en el extra | DGT (NAP), OpenStreetMap, informe de cinemómetros de la DGT |
| `pk-mallorca.tsv` | Hitos kilometricos (`highway=milestone` con `ref` y `distance`) para decir el punto kilometrico en «donde estoy» (formato `#pk v1`, ver abajo; pocos KB). Opcional (`id` `pk`) y **en `manifest.json`** | OpenStreetMap |
| `rejilla-mallorca.tsv.gz` | Rejilla de tramos compartidos: cada carretera con referencia cortada en celdas fijas (en pueblos y cruces, de 1 a 8 km), en los dos sentidos, con id estable, nombre, geometria y huella (formato `#rejilla-mallorca v1`, ver abajo; ~130 KB). Opcional (`id` `rejilla`) y **en `manifest.json`**. Junto a ella se publica `rejilla-estado.json` (indices ya usados; no va en el manifest ni lo lee la app) | OpenStreetMap |
| `voz-sharvard.onnx` y `voz-sharvard-tokens.txt` | Voz Sharvard (Piper es_ES, int8, 22 050 Hz, 21 MB): el modelo y sus tokens, sacados del paquete oficial de sherpa-onnx (`scripts/voz.py`, SHA-256 fijado). Rally Copilot no la empaqueta: la baja al elegirla. Opcionales (`id` `voz-sharvard` y `voz-sharvard-tokens`) y **en `manifest.json`** | Harvard sentences, Univ. de Edimburgo (CC BY 3.0); Piper |
| `relays.json` | Relays de Nostr de los grupos: `{"v":1,"relays":["wss://…"]}`. Archivo estático versionado en `datos/relays.json` y copiado tal cual al publicar (la app lo lee de `filesDir/mapa/relays.json`: el nombre es exacto). Opcional (`id` `relays`), **en `manifest.json`** y en `base.archivos` de `regiones.json` | Rally Copilot |
| `manifest.json` | Índice: versión, tamaño, SHA-256, URL y atribución de cada archivo | Generado |
| `regiones.json` | Índice por regiones (ver «Regiones»): comunidades autónomas con sus archivos `<dato>-<región>.<ext>`, SHA-256, bytes y contorno. Convive con `manifest.json` | Generado |
| `manifest-extra.json` | Mismo formato que `manifest.json`, solo con los archivos opcionales que las apps ya instaladas no deben bajar (hoy `satelite-z17`). Se omite si no hay ninguno | Generado |

Cada archivo del manifest lleva su propia `version`. El satélite (z16 y z17) cambia rara vez: se reutiliza el de la release
anterior, verificando su SHA-256, y conserva su versión.

El z17 está en `manifest-extra.json` y no en `manifest.json` porque las apps instaladas descargan **todos** los ids que
lista `manifest.json` (no ignoran los desconocidos) y su límite de espacio es de 2 GB. Para pasarlo a `manifest.json`
hay que vaciar `SEPARADOS` en `scripts/manifest.py`, cuando ya no queden apps antiguas.

Área de Mallorca: bbox `2.30,39.26,3.50,39.97` (oeste, sur, este, norte).

## Regiones (comunidades autónomas)

Además de los archivos de Mallorca (que **no cambian**: las apps antiguas siguen bajando `manifest.json` y `*-mallorca.*`), cada
release lleva los datos por región y un índice `regiones.json`. Contrato: `docs/investigacion/espana.md` § «Contrato de regiones v1»
del repo de la app.

- **Región**: comunidad autónoma con id `es-<iso>` (`es-ib` = Illes Balears con Mallorca, Menorca, Ibiza y Formentera, `es-an`,
  `es-ct`, `es-pv`, `es-cn`…). El catálogo de las 19 (17 comunidades + Ceuta y Melilla) está en `datos/regiones-es.json`: PBF de
  Geofabrik, provincias INE, latitud de referencia, mínimos de comprobación, recuadro y contorno (`scripts/regiones.py`; el
  contorno lo genera una sola vez `scripts/contornos.py` desde los límites `admin_level=4` de OSM).
- **Archivos** (`<dato>-<región>.<ext>`; `mapa` y `vias` obligatorios, el resto opcionales): `mapa-es-ib.pmtiles`, `vias-es-ib.tsv.gz`,
  `valhalla-es-ib.tar`, `busqueda-es-ib.sqlite`, `pk-es-ib.tsv`, `rejilla-es-ib.tsv.gz`, `cinemometros-es-ib.tsv` (formato `#radares v1`),
  y solo si se pide el relieve: `relieve-es-ib.pmtiles`, `curvas-es-ib.pmtiles` y `vias-notas-es-ib.tsv.gz`. Además se publica
  `rejilla-estado-es-ib.json` (estado de ids de la región; no va en el índice). Los formatos son los de Mallorca y las cabeceras
  siguen siendo `#vias-mallorca v1` y `#rejilla-mallorca v1` (es lo que lee la app).
- **`regiones.json`**: `{"v":1,"base":{"archivos":[…]},"regiones":[{"id","nombre","bbox":[oeste,sur,este,norte],"contorno","disponible","archivos":[…]}]}`
  con `archivos` = `{"id","nombre","bytes","sha256","opcional"}`. **Lista siempre las 19 regiones del catálogo**: la que no se ha generado
  en esa release (o falló) lleva `"disponible": false` y `"archivos": []` (con su nombre, bbox y contorno para pintarla «Pronto» en el mapa);
  las demás, `"disponible": true`. Si el campo falta (índices antiguos), la app debe asumir `true`. `contorno` = polylines de Google 1e5 (simplificado a ~100 m), uno
  por isla o parte del territorio separados por `;`. Un archivo de ≥ 2 GiB se parte en `<nombre>.part1…N` y su entrada añade
  `partes: [{"nombre","bytes","sha256"}]` (con `bytes` y `sha256` del archivo entero). `base.archivos` lleva hoy solo `relays.json`
  (el pack `es-base` nacional aún no existe). Las apps nuevas leen `releases/latest/download/regiones.json` y bajan cada archivo de
  `releases/latest/download/<nombre>`.
- **Provincia INE en los ids de la rejilla**: `es.<INE>.<ref>.<c|d>.<nnn>` (`es.07.ma-10.c.012`). La provincia de cada punto sale de las
  relaciones `admin_level=6` del PBF; una carretera que cruza provincias se corta en el límite (corte duro) y lo que cae fuera de las
  provincias de la región no genera celdas. El estado (`rejilla-estado-<id>.json`) pasa a la versión 2 (claves `<provincia>.<ref>.<c|d>`);
  el de Mallorca (versión 1) se migra solo. `es-ib` hereda en su primera release los ids de la rejilla de Mallorca.
- **Regiones no regeneradas**: si una ejecución solo regenera unas regiones, las demás se copian de la release anterior verificando su
  SHA-256 contra su `regiones.json`, para que no desaparezcan de la release `latest`.
- **Pack base `es-base`** (job `base`, solo con el input `base` o `BASE_ES=true`; si no, `cerrar` copia el de la release anterior verificando su
  SHA-256): `mapa-es-base.pmtiles` (Planetiler z0–z8 de España + Canarias, sin `pois`, `buildings` ni `transit`) y `valhalla-es-base.tar` (Valhalla
  solo con motorway, trunk, primary y secondary: niveles 0 y 1) más `relays.json`; van en `base.archivos` con `id` `mapa`, `valhalla` y `relays`.
  Estimado (sin medir): mapa 5–15 MB, Valhalla 100–180 MB. VERIFICAR en la primera ejecución: RAM de Planetiler con el PBF de 1,5 GB y el disco.
- **Canarias**: usa el MDT05 en REGCAN95 / UTM 28N (`Elevacion4083_5`, EPSG:4083; cobertura y extensión comprobadas con el WCS; `mdt` en el
  catálogo). `relieve.sh` (`WCS_COBERTURA`, `EPSG_MDT`) y `vias_notas.py perfil` (lee el CRS del propio VRT) reproyectan solos. Teide: 3713 m en el MDT.
- **Relieve de las 19 regiones, por trozos**: Mallorca (job `build`) sigue con `relieve.sh` completo (un DEM único). Una región grande no cabe así
  (Andalucía = miles de millones de píxeles; el runner tiene 14 GB de disco y 6 h por job), así que `scripts/relieve_plan.py` parte cada región en
  **trozos** (una tesela de z9 con su DEM de z13 de 8192² px = 256 MB; solo los que cortan su contorno: 313 en total, Andalucía 36, Castilla y León 46,
  Ceuta y Melilla 1) y los reparte en **partes** de ≤ 10 trozos (≈ 80 min): job `relieve_parte` (matriz región × parte, `relieve.sh` con `MODO=parte`):
  por trozo, MDT05 por WCS (bloques de 20 km recortados a la cobertura) → teselas Terrarium z9–z13 añadidas al MBTiles de la parte
  (`scripts/relieve_trozos.py trozo`; guarda también la altura de z9 en coma flotante) → perfil de altura parcial de las vías
  (`vias_notas.py perfil-parcial`, con el VRT de 5 m del trozo) → curvas de nivel (`gdal_contour` + tippecanoe) → se borra el trozo. Después, el job
  `relieve_unir` (una entrada por región, `MODO=unir`) une las partes: z7 y z8 se promedian 2 × 2 desde las alturas de z9 (en coma flotante),
  comprueba la altura máxima contra `altura.dem`, convierte a PMTiles, une las curvas (`tile-join`) y el perfil (`vias_notas.py perfil-unir`) y sube
  `region-<id>-relieve`. Si falta una parte la unión falla y esa región se publica sin relieve (disponible, con aviso en rojo en la ejecución).
  Límites conocidos: las curvas de dos trozos vecinos pueden quedar separadas ≤ 1 px del DEM (~7 m) en el borde; z7–z8 de una región cuentan como
  mar (0 m) los trozos de comunidades vecinas que no toca (costura solo a poco zoom).
  Rangos `altura` del catálogo (`dem`: altura máxima del DEM de los trozos, que pueden incluir cumbres de comunidades vecinas; `vias`: altura máxima de
  sus vías; `max_valida`: por encima, el MDT es basura) para las 19; Ceuta (371 m) y Melilla (170 m) comprobados con el WCS; las cumbres
  principales (Mulhacén 3477 m, Aneto 3403 m, Torre Cerredo 2647 m, Almanzor 2588 m, Peñalara 2427 m) también.
- **Búsqueda**: `busqueda.py` parte los topónimos bilingües «A/B» en una fila por forma (`Donostia/San Sebastián`, `A Coruña/La Coruña`), añade
  `name:eu`, `name:gl` y, en lugares, `alt_name`, y no indexa signos sueltos como «/». Los artículos y preposiciones gallegos y vascos
  (`PALABRAS_VACIAS_REGIONALES`) solo se descartan con `--vacias-regionales`: la app debe descartar la misma lista (H44).
- Local: `python -I scripts/pk.py --pbf es-ib.osm.pbf --salida pk-es-ib.tsv --region es-ib`, igual con `radares.py` y `rejilla.py`.

### Teselas de enrutado (Valhalla)

- Se generan en el job `build` con la imagen oficial `ghcr.io/valhalla/valhalla:3.9.1`, fijada por digest, mediante
  `scripts/valhalla.sh`: `valhalla_build_config`, `valhalla_build_admins`, `valhalla_build_tiles` y
  `valhalla_build_extract`. La versión debe coincidir con la de Valhalla que lleva valhalla-mobile (0.6.4 usa el
  commit de Valhalla 3.9.1); al actualizar la librería hay que actualizar etiqueta y digest.
- No se generan la base de zonas horarias (solo sirve para enrutado dependiente de la hora) ni datos de elevación. La
  base de administraciones se intenta construir del mismo PBF; si falla, se avisa y se siguen generando teselas.
- No se publica ningún JSON de configuración: la app lo construye con
  `ValhallaConfigFactory.usingTileExtract(<ruta del tar>)`, que parte de los valores por defecto de Valhalla y solo
  fija `mjolnir.tile_extract`. El tar debe guardarse en el almacenamiento de la app (p. ej. con `ValhallaFile`).

### Índice de búsqueda

- `scripts/busqueda.py` (pyosmium) lee el PBF de Mallorca y escribe `busqueda-mallorca.sqlite`: una tabla normal, portable
  (sin FTS5, funciona con la SQLite de Android), con `PRAGMA user_version = 2` e índice sobre `nombre_norm`:

  ```sql
  lugares(nombre TEXT, nombre_norm TEXT, tipo TEXT, categoria TEXT, municipio TEXT, lat REAL, lon REAL, importancia INTEGER,
          municipio_norm TEXT)
  CREATE INDEX lugares_nombre_norm ON lugares (nombre_norm);
  palabras(palabra TEXT NOT NULL, lugar INTEGER NOT NULL, PRIMARY KEY (palabra, lugar)) WITHOUT ROWID
  -- lugar = rowid de lugares; la clave primaria es el índice por palabra (no hay otro)
  -- prefijo del nombre (usa el índice); la consulta se normaliza igual que `nombre_norm`
  SELECT nombre, categoria, municipio, lat, lon FROM lugares
  WHERE nombre_norm >= 'soll' AND nombre_norm < 'solm' ORDER BY importancia DESC LIMIT 20;
  -- por palabras (cada palabra de la consulta, normalizada igual, es un prefijo; «hospital son espases» -> hospital + espases)
  SELECT nombre FROM lugares
  WHERE rowid IN (SELECT lugar FROM palabras WHERE palabra >= 'hosp' AND palabra < 'hosq')
    AND rowid IN (SELECT lugar FROM palabras WHERE palabra >= 'espa' AND palabra < 'espb')
  ORDER BY importancia DESC LIMIT 20;
  ```
- `palabras`: una fila por (lugar, palabra distinta) con las palabras (`nombre_norm`, separadas por espacios) del nombre **y** del
  municipio del lugar, para encontrar «colom palma». Palabras vacías (no se indexan; la app las quita de la consulta con la
  misma lista): `de del la el les los las d l s sa es en i y a al`. Es una tabla nueva y `PRAGMA user_version` sigue en 2:
  las apps que solo conocen `lugares` la ignoran. `municipio_norm` es `nombre_norm(municipio)`, columna nueva al final de `lugares`.
- `nombre_norm` (la app la replica en Kotlin; la tabla de casos está en `scripts/test_scripts.py`): minúsculas; `l·l` y `ŀl` -> `ll`;
  NFD y quitar marcas combinantes; apóstrofos (`' ’ ʼ ` ´`), guiones y `·` restantes -> espacio; espacios colapsados y recortados.
  «Sóller» -> `soller`, «Cala d'Or» -> `cala d or`, «Col·legi» -> `collegi`.
- Contenido: `place` = city/town/village/hamlet/locality/neighbourhood; calles (`highway` con `name`, una fila por calle y
  municipio, en el punto medio de la vía); POIs con nombre (`amenity`, `tourism`, `historic`, `leisure`, `shop`,
  `natural` = beach/peak/bay/cape, `man_made=lighthouse`, `aeroway=aerodrome`; nodos, vías y multipolígonos de relación con `name`:
  hospitales, castillos, campus... entran con el centroide de su anillo exterior mayor y se descartan si repiten el nombre normalizado de otro
  lugar (no calle) a menos de 100 m). Los negocios con nombre (`shop`, `amenity`, `tourism`, `leisure`) se mantienen.
  Si `name:es` difiere de `name`, se añade una fila más con ese nombre.
- `tipo`: `clave:valor` de OSM (`place:city`, `highway:residential`, `amenity:restaurant`; solo la clave si el valor es `yes`).
  `categoria` (en español): lugares `ciudad`, `pueblo`, `aldea`, `barrio`, `paraje`; calles `calle`; POIs `playa`, `cala`, `cabo`,
  `pico`, `mirador`, `gasolinera`, `aparcamiento`, `restaurante`, `cafeteria`, `hotel`, `faro`, `monasterio`, `iglesia`,
  `museo`, `castillo`, `puerto`, `aeropuerto`, `hospital`, `farmacia`, `supermercado` u `otro`. Una playa cuyo nombre empieza por
  «Cala»/«Caló» es `cala`; `natural=bay` también.
- `importancia`: ciudad 100 > pueblo 90/80 > aldea 60 > barrio 50 > paraje 45 > playa/pico/cala/cabo 40 > aeropuerto 38 >
  turismo/histórico/faro 36–35 > amenity/ocio/tienda 32–30 > calles 20–10 (en un empate de texto, los negocios quedan por encima de las calles y por debajo de lugares y POIs naturales).
- Municipio: punto en polígono contra las relaciones `boundary=administrative` + `admin_level=8` (índice por bandas de
  latitud). Los límites se extraen del PBF completo de Baleares con `osmium tags-filter r/admin_level=8` (el recorte a
  Mallorca no trae enteras las relaciones que salen del recuadro, p. ej. Palma con Cabrera). Fuera de todo municipio: vacío.

### Relieve y curvas de nivel (MDT05)

- `scripts/relieve.sh` descarga el MDT05 (5 m) del IGN por WCS 2.0.1 (`https://servicios.idee.es/wcs-inspire/mdt`, cobertura
  `Elevacion25830_5`, formato `image/tiff`) en bloques de 20 km, los junta, los pasa a EPSG:3857 en la rejilla de teselas de
  512 px de z13 y genera:
  - `relieve-mallorca.pmtiles`: Terrarium (`R*256 + G + B/256 − 32768` m), PNG sin pérdida, z7–13, alturas redondeadas a 0,25 m;
    sin teselas de mar abierto. El remuestreo de cada zoom se hace sobre la altura antes de codificar.
  - `curvas-mallorca.pmtiles`: `gdal_contour -i 10` (sin la curva 0), teselado con tippecanoe: curvas de 50 m (`indice` = 1) desde
    z11 y las demás (`indice` = 0) desde z12, en la capa `curvas`.
- Si el WCS no responde o devuelve algo que no es un GeoTIFF, el script falla con un mensaje claro (no hay otra fuente).
- Necesita `gdal-bin`, `python3-gdal`, `python3-numpy` y `tippecanoe` (apt de Ubuntu 24.04) y `pmtiles`.
- En los estilos (`vectorial.json`, `satelite.json`) las fuentes `relieve` y `curvas` y las capas `relieve-sombra`, `curvas-linea`,
  `curvas-indice` y `curvas-etiqueta` van con `layout.visibility: "none"`: la app las enciende. Atribución: «MDT05 CC-BY 4.0 scne.es».

### Vías para las notas de rally (`vias-notas-mallorca.tsv.gz`)

- `scripts/vias_notas.py etiquetas` (pyosmium) saca las etiquetas del PBF y `scripts/vias_notas.py perfil` (Python del sistema con
  `python3-gdal`) muestrea el VRT del MDT05 que deja `relieve.sh` en `trabajo/relieve/mdt05.vrt`. No cambia `vias-mallorca.tsv.gz`.
- Formato v1: UTF-8, campos separados por tabulador, primera línea `#vias-notas v1`:

  ```
  V  id_via  bridge  tunnel  junction  lanes  width  hazard  surface  cruza_agua   (etiquetas vacías si no hay; solo vías con alguna)
  N  lat_e6,lon_e6  tipo                                                 (nodos, en millonésimas de grado)
  P  id_via  5  z0_dm,d1,d2,...                                          (una por cada vía de vias-mallorca)
  ```
- `cruza_agua` (0/1) es la última columna de `V`: `1` si la vía es un puente (`bridge` distinto de vacío o `no`) que cruza agua.
  Es una columna extra al final, retrocompatible: la cabecera sigue siendo `v1` y quien lea solo las columnas anteriores sigue
  valiendo. No cuenta para decidir qué vías llevan `V` (solo las etiquetas de OSM). Para túneles y vías sin puente es `0`.
  Cálculo (`etiquetas`, dos pasadas de pyosmium con ubicaciones): la 1.ª guarda la polilínea de cada puente y los ways `outer`
  de las relaciones multipolygon de agua; la 2.ª guarda solo el agua cuyo recuadro toca una celda de ~500 m con puente. El
  puente cruza agua si **corta o toca** (segmento con segmento, lat/lon planos, enteros exactos) una vía de agua
  (`waterway=river|stream|canal|ditch|drain`, también intermitentes; se excluyen las entubadas: `tunnel` distinto de vacío o `no`,
  `culvert` o `covered=yes`) o el contorno de un `natural=water` (también `waterway=riverbank` y miembros `outer` de relaciones
  de agua), o si un extremo del puente queda dentro de un `natural=water` cerrado. Un arroyo paralelo y cercano no cuenta. Las
  líneas `V` de los puentes se escriben al final del bloque de vías (por id).
- Un nodo con varios avisos (resalto y stop, p. ej.) lleva una línea `N` por tipo con las mismas coordenadas. `ford` solo
  se emite si el nodo es vértice de una vía circulable (se descartan los de cauces y pistas).
- `tipo` de `N`: valor de `traffic_calming` (`bump`, `hump`, `table`, `cushion`, `chicane`, `choker`…; `rumble_strip(s)` va
  como `rumble_strip`), `ford`, `level_crossing`, `stop`, `give_way`,
  `traffic_signals`, `crossing` o `crossing:<valor>` (paso de peatones; valor de `crossing=*`, `crossing=no` se descarta) o
  `hazard:<valor>`. Las clases de vía son las de `vias.py`.
- `P`: altura del MDT05 (interpolación bilineal) en decímetros enteros cada 5 m a lo largo de la polilínea de la vía en
  `vias-mallorca` (mismo `id`): muestras a 0, 5, 10… m desde el primer nodo y una última en el último nodo (L = longitud;
  nº de muestras = ceil(L/5) + 1; distancia equirrectangular, R = 6371000 m). El primer valor es absoluto y los demás,
  diferencias con el anterior. En vías con `bridge`/`tunnel` la altura interior se interpola linealmente entre los extremos
  (el MDT es terreno desnudo). Mar, sin dato o fuera del MDT: 0.
- Atribución: «© OpenStreetMap contributors; MDT05 CC-BY 4.0 scne.es» (ODbL-1.0, CC-BY-4.0).

### Radares (`radares-mallorca.tsv`)

- `scripts/radares.py` lo genera en el job `build` (sin token) justo después de recortar el PBF, con pyosmium para OSM y la
  librería estándar para el XML de la DGT. Falla (y con él el job) si salen **menos de 5 radares fijos**, si algún radar queda
  **fuera del bbox**, si hay ids repetidos o un tramo sin su pareja inicio/fin. Si solo falla la descarga del XML de la DGT,
  sale el TSV con OSM y un aviso.
- Fuentes:
  - **DGT**: XML DATEX II v1 de radares del NAP (`PredefinedLocationsPublication/radares/content.xml`), filtrado al bbox.
    Sus cabinas son `FIJO`; las que el informe de cinemómetros da como radar móvil en ese PK pasan a `ZONA_MOVIL` (ver abajo).
    Los tramos de velocidad media (`CinemometrosVelocidadMedia`, de `from` a `to`) serían `TRAMO_*`; el feed actual no trae
    ninguno en Mallorca. El XML no da límite ni sentido.
  - **OSM**: nodos `highway=speed_camera` (`maxspeed`, `direction`) y relaciones `type=enforcement`: `enforcement=maxspeed`
    (`device`, `from`, `to`) da los fijos y `enforcement=average_speed` los tramos (de `from` a `to`, o de un dispositivo al
    otro si faltan). El rumbo es `direction` o, si falta, el de `from` a `to`; un dispositivo con dos relaciones (una por
    sentido) da dos filas.
  - **Informe de cinemómetros de la DGT** (PDF, 2025-03-21), curado en `datos/cinemometros-mallorca.tsv` (filas de Baleares
    con carretera `Ma-*`; carretera, tipo, PK, sentido, fecha y fuente). No se lee el PDF en CI (la URL lleva fecha). Solo se usa
    para clasificar las cabinas del XML por PK exacto (el PDF y el XML no siempre coinciden en el nombre de la carretera).
    Los **rangos de PK** (`Ma-12 0.080 - 111.100`...) no se convierten en coordenadas: ni el PDF ni el XML dan el origen de
    los PK de cada carretera, así que hoy no salen como zonas.
- Fusión: un punto de la DGT absorbe los `FIJO` de OSM a menos de 100 m con rumbo compatible (las coordenadas de la DGT
  quedan a 8-94 m de la cámara de OSM) y conserva su posición, su tipo y su límite si lo tuviera; entre los `FIJO` restantes,
  los de menos de 50 m con rumbo compatible (menos de 90° de diferencia, o alguno sin rumbo) son uno. Los tramos no se fusionan.
- Formato `#radares v1`: UTF-8, campos separados por tabulador; línea 1 `#radares v1`, línea 2 los nombres de columna con
  `#`, y una fila por radar:

  ```
  tipo  id  lat  lon  rumbo  limite_kmh  tramo_id  fuente        (ejemplo, columnas alineadas solo para leerlas)
  FIJO          osm-n992002040      39.536760  2.728520  100  120            OSM
  FIJO          dgt-120643          39.634300  2.748535  215  120            DGT
  TRAMO_INICIO  osm-r20233503-ini   39.486943  2.746213  43   90   osm-r20233503  OSM
  TRAMO_FIN     osm-r20233503-fin   39.493085  2.753659  43   90   osm-r20233503  OSM
  ZONA_MOVIL    dgt-120651          39.456660  2.946660  270  80   dgt-120651     DGT-PDF
  ```
  - `tipo`: `FIJO`, `TRAMO_INICIO`, `TRAMO_FIN` o `ZONA_MOVIL`. `lat`/`lon`: grados decimales con 6 decimales.
  - `rumbo`: grados 0-359 hacia donde circulan los vehículos vigilados; **vacío = ambos sentidos o desconocido**. En OSM
    `direction` coincide con el sentido de la circulación (comprobado con las relaciones de Mallorca).
  - `limite_kmh`: entero o vacío. `fuente`: `DGT`, `OSM` o `DGT-PDF` (cabina que el informe de la DGT da como móvil).
  - `tramo_id`: vacío en `FIJO`. `TRAMO_INICIO` y `TRAMO_FIN` del mismo tramo comparten `tramo_id` y van en filas consecutivas
    (inicio antes que fin); `rumbo` y `limite_kmh` se repiten en las dos. Cada sentido de un tramo es otro tramo.
  - `ZONA_MOVIL`: **polilínea en filas consecutivas** con el mismo `tramo_id`, en orden de recorrido; una zona de un solo
    punto (todas las de hoy: las cabinas) es una fila con `tramo_id` = `id`. Es una zona probable, no un radar confirmado.
  - `id` es único por fila.

### Hitos kilometricos (`pk-mallorca.tsv`)

- `scripts/pk.py` lo genera en el job `build` (sin token) justo despues de los radares, con pyosmium sobre el PBF recortado:
  nodos `highway=milestone` con la carretera en `ref` (con varias, `;`, una fila por cada una) y el kilometro en `distance`
  (o `pk`): `23`, `44.8`, `23 km`, `23,5`. Se descartan los nodos sin carretera o sin kilometro legible y los repetidos (misma
  ref y km a menos de 15 m). Falla el job si salen menos de 20 hitos o alguno fuera del bbox.
- Formato `#pk v1`: UTF-8, tabuladores; linea 1 `#pk v1`, linea 2 `#ref km lat lon` (separadas por tabulador) y una fila por hito
  ordenada por carretera, km y posicion: `ref` (como en OSM, `Ma-13`), `km` (decimal con punto) y `lat`/`lon` con 6 decimales.
- Atribucion: © OpenStreetMap contributors (ODbL-1.0).

### Rejilla de tramos compartidos (`rejilla-mallorca.tsv.gz`)

- `scripts/rejilla.py` (job `build`, sin token; pyosmium solo para los `place` del PBF) parte de `vias-mallorca.tsv.gz`, de
  `pk-mallorca.tsv` y del PBF. Cada carretera con `ref` («Ma-11;Ma-10» cuenta para las dos; normalizada a `ma-10`) se encadena
  en cadenas continuas por sentido, se corta y se numera. Reglas: corte en cada cruce con otra carretera con ref (no cuentan
  los tramos que van juntos ni los pasos a distinto nivel sin nodo comun; una rotonda cuenta si otra carretera con ref entra
  en ella) y donde la via pasa a menos de 250 m (400 m si es `town`/`city`) de un `place=village|town|city`; las celdas de
  < 1 km se funden con la vecina mas corta; las de > 8 km se parten en partes iguales; una cadena suelta de < 300 m se
  descarta. Las calzadas separadas (`oneway`) solo tienen el sentido en que se circula.
- Formato v1: UTF-8, tabuladores; linea 1 `#rejilla-mallorca v1`; una celda por linea:
  `id  ref  sentido  nombre  pkDesde  pkHasta  longitudM  huella  traza`.
  - `id` = `es.07.<ref en minusculas>.<c|d>.<nnn>` (`nnn`: indice de 3 digitos en sentido de marcha en la primera release).
  - `ref` = la carretera como la escribe OSM; `sentido` = `C` (punto kilometrico creciente) o `D` (decreciente).
  - `nombre` = «Ma-10 · Deià → Sóller»: nucleo (`city|town|village|hamlet`) o cruce mas cercano a cada extremo, en sentido de
    marcha; sin ninguno a menos de 5 km, «km 12,3»; sin PK, «inicio» / «final».
  - `pkDesde`/`pkHasta`: km con 1 decimal (punto decimal) al inicio y al final **en sentido de marcha** (en `D`, `pkDesde` >
    `pkHasta`); vacios si la carretera no tiene al menos 2 hitos. Se interpola entre hitos y se extrapola con la pendiente
    del extremo (acotada a 0,9-1,1 km por km, hasta 40 km). El sentido `C` sale del PK; sin PK, `C` va hacia el este.
  - `longitudM`: entero. `huella`: 12 hex del SHA-256 de la traza simplificada (Douglas-Peucker 5 m) escrita como
    `lat,lon;lat,lon;…` con 5 decimales; cambia solo si la geometria cambia de verdad. `traza`: esa misma traza simplificada
    como polyline de Google con precision 1e6 (la de `Polyline6` de la app), en sentido de marcha.
- Herencia: el job baja `rejilla-mallorca.tsv.gz` y `rejilla-estado.json` de la ultima release (URL publica). Una celda nueva
  cuya geometria coincide con una anterior de la misma carretera y sentido (>= 90 % de la longitud de cada una a <= 20 m de la
  otra) conserva su id; el resto recibe un indice mayor que todos los usados jamas. `rejilla-estado.json` guarda por
  `<ref>.<c|d>` el indice maximo y los retirados (CI no puede hacer commit, por eso viaja como asset de la release; si no lo
  trae, se usa `datos/rejilla-estado.json` si existe).
- El archivo es determinista (gzip sin fecha ni nombre): la misma entrada da los mismos bytes.
- Local: `python -I scripts/rejilla.py --vias vias-mallorca.tsv.gz --pk pk-mallorca.tsv --pbf mallorca.osm.pbf --salida rejilla.tsv.gz
  --estado-salida estado.json [--solo ma-10,ma-15] [--bbox 2.30,39.26,3.50,39.97]` (con el PBF de todo Baleares, `--bbox` deja solo Mallorca).
- Atribucion: © OpenStreetMap contributors (ODbL-1.0).

### Placas de carretera

`estilo.mjs` sustituye la capa `roads_shields` de Protomaps (solo pinta rutas con `network`) por tres capas de símbolo con la
`ref` de la vía (la primera si hay varias) sobre un sprite propio (`sprites/placas*.json/.png`, generado en el script sin
dependencias), enlazado como sprite múltiple junto al de Protomaps (`placas:placa-azul`):

| Placa | Regla | Fondo / texto y borde |
|---|---|---|
| `placa-azul` | `kind_detail` = `motorway`, o `ref` AP-… / A-… | `#024DA1` / blanco |
| `placa-naranja` | `ref` `Ma-` de ≤ 6 caracteres (Ma-10, Ma-15A) | `#F8931D` / negro |
| `placa-amarilla` | `ref` `Ma-` de 7–8 caracteres (Ma-1110, Ma-1110a) | `#FFDD00` / negro |

Los colores no son oficiales (ver `docs/DECISIONES.md` en el repo de la app).

## URL estable

```
https://github.com/trombonet12/rally-copilot-data/releases/latest/download/manifest.json
```

La app lee ese manifest y descarga las `url` de los archivos cuyo SHA-256 no coincida con el que ya tiene.

## Cómo se lanza

- **Automático**: el día 1 de cada mes a las 03:00 UTC. Reutiliza el satélite (z16 y z17) de la última release.
- **Regiones**: input `regiones` (ids separados por coma, `todas` o `ninguna`; por defecto `es-ib`), variable de repositorio `REGIONES` en las
  ejecuciones programadas (si no existe, `es-ib`). Activar una comunidad = añadir su id (la lista de las 19 está en `datos/regiones-es.json`).
  Input `relieve_regiones` (por defecto no): MDT05, curvas y perfil de altura de las regiones elegidas, por partes de trozos (ver «Relieve de las 19
  regiones»). Cada región se genera en una matriz de jobs (`mapa`, `valhalla`, `datos`; límite de 6 h cada uno, `max-parallel` 6) más sus partes de
  relieve (`relieve_parte`, `max-parallel` 8) y su unión (`relieve_unir`, 4): con `build`, `base`, `satelite_z17` y `publicar` nunca pasan de 20 jobs a la vez.
  El PBF de cada región sale de UNA sola descarga de `spain-latest.osm.pbf` (job `pbf`: Geofabrik y, si corta, el espejo de
  download.openstreetmap.fr; `scripts/pbf.sh` con reintentos largos) recortada con un solo `osmium extract --strategy=smart` y el contorno del
  catálogo (`scripts/pbf-regiones.sh`); cada recorte se comparte como artefacto `pbf-<id>` (es-ib siempre, de ahí sale Mallorca; Canarias se baja
  aparte porque no está en el de Geofabrik). Geofabrik corta las conexiones desde las IP de GitHub («Couldn't connect to server», curl 7) y
  antes cada job de la misma región lo bajaba por su cuenta (run 47639996042: 57 trabajos fallidos; run 47662986663: 19 descargas y también
  «Generar datos» de Mallorca). Si `pbf` falla entero, solo `build` (Mallorca) baja Baleares por su cuenta (Geofabrik y su espejo).
- **Lanzar todas las regiones con relieve**: `gh workflow run datos.yml -f regiones=todas -f relieve_regiones=true -f base=true` (`base=false` reutiliza el
  pack base de la última release). Estimado (sin medir; VERIFICAR el tiempo por trozo en la primera ejecución): ≈ 8 min de runner por trozo → 313 trozos
  ≈ 42 h, más ≈ 4 h de preparación de las 38 partes y ≈ 8 h de las uniones; mapa, Valhalla y datos de las 19 regiones ≈ 12–16 h; en total **≈ 70 h de
  runner (rango 55–90 h)**, unas **9 h de reloj** por los topes de paralelismo (el relieve manda: 38 partes de ≈ 70 min entre 8, y la unión espera a todas).
  En un repositorio público los runners estándar son gratis. Los assets nuevos suman ≈ 10–14 GB por release (relieve ≈ 14 KB/km², curvas ≈ 5 KB/km²;
  Andalucía ≈ 1,2–1,5 GB de relieve: si un archivo pasa de 2 GiB, `publicar_region` lo parte en `.part1…N`).
- **Si una región falla** no se tumba la release: `publicar_region` solo sube las que tienen mapa y vías (o las de la release anterior, verificadas) y las
  demás quedan `"disponible": false` en `regiones.json`; el job `cerrar` lo avisa. Para repetir solo las que faltan: `-f regiones=es-an,es-cl`
  (las demás se copian de la release anterior).
- **Manual**: pestaña *Actions* → *Datos Mallorca y regiones* → *Run workflow*. La casilla `satelite` fuerza a descargar de nuevo
  las teselas PNOA z16 y z17 (lento: decenas de miles de peticiones al IGN) y se activa sola, para cada una, si la última
  release no la trae. Para generar el z17 por primera vez basta lanzarlo con la casilla sin marcar: el z16 se reutiliza.
- El z17 se genera en el job propio `satelite_z17` (~4–5 h estimadas, en paralelo a `build`; límite de 6 h por job). Si el
  paso de descarga no termina guarda el progreso en la caché de Actions (`satelite-z17-*`) y al relanzar el workflow
  continúa. Un fallo del z17 no impide publicar la release: se reutiliza el z17 anterior o sale sin él.
- Conserva las 3 últimas releases `datos-*`; las anteriores se borran junto con su etiqueta.
- GitHub desactiva los workflows programados tras 60 días sin actividad en el repo: si pasa, se reactiva a mano desde
  *Actions*.

Versiones fijadas en `.github/workflows/datos.yml`: Planetiler vía `protomaps/basemaps` (SHA), `basemaps-assets` (SHA),
`osmium` (pip), GDAL y tippecanoe (apt de Ubuntu 24.04, sin fijar), la imagen de Valhalla (digest) y `pmtiles` (con comprobación de SHA-256). `@protomaps/basemaps` (npm) está fijado con lockfile
(`estilo/package.json` y `estilo/package-lock.json`) y se instala con `npm ci --ignore-scripts`. Las acciones van
fijadas por SHA y las actualiza Dependabot cada mes.

## Seguridad del workflow

- Jobs: `decidir`, `build`, `satelite_z17` y `region` (matriz) solo tienen `contents: read`; el código de terceros (Maven/Planetiler,
  npm, pip, Docker) se ejecuta ahí, sin `GH_TOKEN`. Tienen `contents: write` solo `publicar` (descarga el artefacto, genera el
  manifest y crea la release **en borrador**), `publicar_region` (sube a ese borrador los archivos de cada región, solo con scripts propios,
  `gh` y utilidades del sistema) y `cerrar` (escribe `regiones.json`, publica el borrador como `latest` y aplica la retención). Si algo falla, el
  borrador no se publica y `latest` sigue siendo la release anterior.
- El satélite reutilizado de la release anterior se verifica contra el SHA-256 de su `manifest.json` (z16) o
  `manifest-extra.json` (z17) antes de usarlo.
- **Riesgos conocidos sin mitigar**: `osmium` de PyPI se fija por versión pero no por hash, y Planetiler descarga con
  `--download` fuentes auxiliares (p. ej. Natural Earth, datos de agua) sin comprobar su hash.

## Scripts

- `scripts/vias.py`: extrae las vías del PBF a TSV comprimido.
- `scripts/radares.py`: radares fijos, de tramo y zonas móviles (DGT + OSM) a `radares-mallorca.tsv`; `datos/cinemometros-mallorca.tsv` es el extracto curado del informe de la DGT y `scripts/fixtures/` un recorte real del XML para las pruebas.
- `scripts/pk.py`: hitos kilometricos de OSM a `pk-mallorca.tsv`.
- `scripts/rejilla.py`: rejilla de tramos compartidos (`rejilla-mallorca.tsv.gz` y `rejilla-estado.json`) a partir de las vias, los hitos y los `place` del PBF.
- `scripts/vias_notas.py`: etiquetas de OSM y perfil de altura de las vías (`vias-notas-mallorca.tsv.gz`; por trozos: `perfil-parcial` y `perfil-unir`).
- `scripts/busqueda.py`: genera el índice de búsqueda SQLite (`busqueda-mallorca.sqlite`: `lugares` + `palabras`).
- `scripts/relieve.sh`: MDT05 por WCS -> `relieve-mallorca.pmtiles` y `curvas-mallorca.pmtiles` (GDAL, tippecanoe); `MODO=parte` / `MODO=unir` para las regiones.
- `scripts/satelite.py`: descarga las teselas PNOA entre `--zmin` (0 por defecto) y `--zmax` a un MBTiles (reanudable; anota las teselas de mar en la tabla `sin_cobertura` para no repetirlas).
- `scripts/estilo.mjs`: genera estilos (con relieve, curvas y placas), sprites y fuentes (dependencia npm en `estilo/`).
- `scripts/valhalla.sh`: genera `valhalla-mallorca.tar` con la imagen Docker oficial de Valhalla.
- `scripts/voz.py`: baja el paquete de la voz Sharvard de sherpa-onnx, verifica su SHA-256 y publica solo `voz-sharvard.onnx` y `voz-sharvard-tokens.txt`.
- `scripts/regiones.py`: catálogo de regiones (`datos/regiones-es.json`), contornos, matrices del workflow, `regiones.json` (sha256, partes de ≥ 2 GiB) y validación de `relays.json`.
- `scripts/relieve_plan.py`: plan de trozos del relieve de una región (los que cortan su contorno) y su reparto en partes (solo librería estándar).
- `scripts/relieve_trozos.py`: teselas Terrarium de un trozo y unión de las partes con z7–z8 (GDAL y numpy; el Python de `relieve.sh`).
- `scripts/contornos.py`: rellena `bbox` y `contorno` del catálogo con los límites de OSM (herramienta de una sola vez; usa Nominatim).
- `datos/regiones-es.json`, `datos/relays.json`: catálogo de regiones y relays de Nostr (estáticos, versionados).
- `scripts/manifest.py`: escribe `manifest.json` y, si hay archivos separados (z17), `manifest-extra.json` (los opcionales ausentes se omiten).
- `scripts/test_scripts.py`: pruebas sin red (`python -I -m unittest discover -s scripts -p 'test_*.py'`).

## Atribuciones y licencias

- Mapa, vías, índice de búsqueda y teselas de enrutado: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), licencia ODbL 1.0.
- Satélite: PNOA, © Instituto Geográfico Nacional de España, CC-BY 4.0 scne.es.
- Radares: DGT, [NAP](https://nap.dgt.es) (CC BY, según la ficha del dataset; **VERIFICAR** las condiciones de reutilización con nap@dgt.es) e
  informe de cinemómetros de la DGT; cámaras y relaciones `enforcement` de © OpenStreetMap contributors, licencia ODbL 1.0.
- Relieve y curvas de nivel: MDT05, © Instituto Geográfico Nacional de España, CC-BY 4.0 scne.es.
- Índice de búsqueda: © OpenStreetMap contributors, licencia ODbL 1.0.
- Estilos y esquema de teselas: [Protomaps basemaps](https://github.com/protomaps/basemaps) (BSD-3-Clause) y
  [basemaps-assets](https://github.com/protomaps/basemaps-assets) (sprites CC0-1.0; fuentes Noto Sans, SIL OFL 1.1).
- Los scripts de este repositorio están bajo **GPL-3.0** (ver `LICENSE`). Los datos conservan las licencias de arriba.
