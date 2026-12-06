#!/usr/bin/env bash
# `mvn package -DskipTests` con reintentos y espejo de Maven Central (se ejecuta dentro de la carpeta del proyecto Maven).
#   MVN_INTENTOS  intentos en total (6 por defecto); los pares usan el espejo y los impares Central.
#   MVN_ESPEJO    URL del espejo (el de Google de Maven Central por defecto).
#   MVN_ESPERA    segundos de espera base entre intentos (60 por defecto; la espera crece por intento hasta 180).
# Central responde 429 a las IP de los runners durante minutos (run 47646912002, es-nc; run 47671158461, es-ce: cuatro intentos
# y diez minutos de espera contra Central no bastaron para bajar el plugin de spotless). El espejo es un bucket publico de Google
# con el mismo contenido (mismo groupId/artifactId/version, mismos hashes). `-U` fuerza a reintentar lo que Maven dio por ausente.
set -euo pipefail

intentos="${MVN_INTENTOS:-6}"
espejo="${MVN_ESPEJO:-https://maven-central.storage-download.googleapis.com/maven2/}"
espera="${MVN_ESPERA:-60}"
ajustes="$(mktemp)"
trap 'rm -f "$ajustes"' EXIT
cat > "$ajustes" << XML
<settings>
  <mirrors>
    <mirror>
      <id>central-espejo</id>
      <mirrorOf>central</mirrorOf>
      <url>${espejo}</url>
    </mirror>
  </mirrors>
</settings>
XML

for intento in $(seq 1 "$intentos"); do
  extra=()
  fuente=Central
  if [ $((intento % 2)) -eq 0 ]; then
    extra=(-s "$ajustes")
    fuente=espejo
  fi
  if mvn -B -q -U package -DskipTests ${extra[@]+"${extra[@]}"}; then
    exit 0
  fi
  [ "$intento" -lt "$intentos" ] || break
  pausa=$((intento * espera))
  [ "$pausa" -le $((espera * 3)) ] || pausa=$((espera * 3))
  echo "::warning::mvn package fallo (intento ${intento} de ${intentos}, con ${fuente}): se reintenta en ${pausa} s"
  sleep "$pausa"
done
echo "::error::mvn package fallo en los ${intentos} intentos"
exit 1
