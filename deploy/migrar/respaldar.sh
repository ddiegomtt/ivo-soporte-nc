#!/usr/bin/env bash
# En el servidor VIEJO: congela IVO y empaqueta todo lo necesario para mudarlo, cifrado con una frase.
#   sudo bash /opt/ivo/deploy/migrar/respaldar.sh       -> /var/tmp/ivo-migracion.tar.gz.enc
# Incluye .env (claves, tokens), data/ (base, pepper, adjuntos, preferencias; sin backups ni instaladores)
# y la CA de Caddy: con la misma CA, los PC y celulares siguen confiando en https://ivo.lan sin reinstalar nada.
# Deja detenidos api y teams para que nadie escriba en la base vieja. Para volver atrás: docker compose start api
set -euo pipefail
DIR=${IVO_DIR:-/opt/ivo}; OUT=${1:-/var/tmp/ivo-migracion.tar.gz.enc}
[ "$(id -u)" = 0 ] || { echo "!! Ejecuta con sudo."; exit 1; }
cd "$DIR"
T=$(mktemp -d /var/tmp/ivo-mig.XXXXXX); chmod 700 "$T"; trap 'rm -rf "$T"' EXIT
echo ">> Deteniendo la API (la base queda cerrada y consistente)…"
docker compose stop api teams >/dev/null 2>&1 || docker compose stop api
CADDY=$(docker compose ps -aq caddy)
[ -n "$CADDY" ] || { echo "!! No encuentro el contenedor caddy."; exit 1; }
docker cp "$CADDY":/data/caddy "$T/caddy"
tar czf "$T/ivo.tgz" --exclude=data/backups --exclude=data/actualizaciones .env VERSION data -C "$T" caddy
echo ">> Paquete: $(du -h "$T/ivo.tgz" | cut -f1). Elige una frase para cifrarlo (la pide de nuevo al restaurar):"
openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -in "$T/ivo.tgz" -out "$OUT"
chmod 600 "$OUT"; [ -n "${SUDO_USER:-}" ] && chown "$SUDO_USER" "$OUT"
sha256sum "$OUT"
echo ">> Listo: $OUT  (IVO $(tr -d ' \r\n' < VERSION) detenido aquí; no lo vuelvas a encender si ya migraste)."
