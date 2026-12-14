#!/usr/bin/env bash
# En el servidor NUEVO (Ubuntu 24.04, VM o físico): instala IVO con los datos del paquete de respaldar.sh.
# Antes: extrae ivo-servidor-X.Y.Z.tar.gz (Release igual o más nueva que la vieja) en /opt/ivo.
#   sudo MODELO=qwen3.5:9b bash /opt/ivo/deploy/migrar/restaurar.sh /var/tmp/ivo-migracion.tar.gz.enc
# Opcionales: MODELO (cambia LLM_MODEL), CONTEXTO (OLLAMA_CONTEXT_LENGTH), PARALELO (OLLAMA_NUM_PARALLEL),
#             DNS (por defecto públicos: los DNS de AIEP no existen fuera de su red).
set -euo pipefail
DIR=${IVO_DIR:-/opt/ivo}; ENC=$(realpath "${1:?Uso: restaurar.sh ivo-migracion.tar.gz.enc}")
[ "$(id -u)" = 0 ] || { echo "!! Ejecuta con sudo."; exit 1; }
[ -f "$DIR/docker-compose.yml" ] || { echo "!! Primero extrae ivo-servidor-X.Y.Z.tar.gz en $DIR."; exit 1; }
[ -e "$DIR/data/jarvis.db" ] && { echo "!! $DIR/data ya tiene una base: no la piso."; exit 1; }
T=$(mktemp -d /var/tmp/ivo-mig.XXXXXX); chmod 700 "$T"; trap 'rm -rf "$T"' EXIT
openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in "$ENC" -out "$T/ivo.tgz" || { echo "!! Frase incorrecta o archivo dañado."; exit 1; }
tar xzf "$T/ivo.tgz" -C "$T"
VIEJA=$(tr -d ' \r\n' < "$T/VERSION"); NUEVA=$(tr -d ' \r\n' < "$DIR/VERSION")
[ "$(printf '%s\n%s\n' "$VIEJA" "$NUEVA" | sort -V | tail -1)" = "$NUEVA" ] \
  || { echo "!! Los datos son de IVO $VIEJA y el código es $NUEVA (más viejo). Usa la Release $VIEJA o más nueva."; exit 1; }
cp -a "$T/.env" "$DIR/.env"; chmod 600 "$DIR/.env"
mkdir -p "$DIR/data"; cp -a "$T/data/." "$DIR/data/"; chown -R 1000:1000 "$DIR/data"
fijar() { grep -q "^$1=" "$DIR/.env" && sed -i "s|^$1=.*|$1=$2|" "$DIR/.env" || echo "$1=$2" >> "$DIR/.env"; }
[ -n "${MODELO:-}" ] && fijar LLM_MODEL "$MODELO"
[ -n "${CONTEXTO:-}" ] && fijar OLLAMA_CONTEXT_LENGTH "$CONTEXTO"
[ -n "${PARALELO:-}" ] && fijar OLLAMA_NUM_PARALLEL "$PARALELO"
MOD=$(sed -n 's/^LLM_MODEL=//p' "$DIR/.env" | tail -1 | tr -d '"'"'"'\r')
echo ">> Instalando Docker e IVO $NUEVA con el modelo $MOD (la descarga del modelo puede tardar)…"
DNS=${DNS:-"1.1.1.1 9.9.9.9"} MODELO=$MOD bash "$DIR/deploy/proxmox/instalar.sh"
cd "$DIR"
echo ">> Restaurando la CA de Caddy (misma CA: PC y celulares no reinstalan el certificado)…"
docker compose stop caddy
docker cp "$T/caddy/." "$(docker compose ps -aq caddy)":/data/caddy/
docker compose start caddy
sleep 3
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt data/root.crt && chown 1000:1000 data/root.crt
curl -fsk --resolve ivo.lan:443:127.0.0.1 https://ivo.lan/health >/dev/null && echo ">> IVO $NUEVA en línea con los datos migrados." \
  || echo "!! No responde aún. Revisa: docker compose logs --tail 80 api caddy"
