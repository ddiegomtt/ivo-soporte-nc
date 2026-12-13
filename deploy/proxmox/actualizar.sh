#!/usr/bin/env bash
# Actualiza IVO en la VM SIN perder datos: respalda la base, reemplaza el código y reconstruye la API.
#
#   sudo bash /opt/ivo/deploy/proxmox/actualizar.sh            # baja la última GitHub Release (lo normal)
#   sudo bash /opt/ivo/deploy/proxmox/actualizar.sh --forzar   # reinstala la Release aunque sea la misma versión
#   sudo bash /opt/ivo/deploy/proxmox/actualizar.sh paquete.tar.gz   # sin internet: paquete copiado a mano
#
# Cada ejecución deja instalado el servicio ivo-actualizar, que después hace todo solo:
#   - ivo-actualizar.path: el botón «Actualizar» de la app (admin) deja data/actualizar.pedido y la VM se actualiza.
#   - ivo-actualizar.timer: revisa cada noche a las 03:30 (desactivar con IVO_AUTOACTUALIZAR=0 en .env).
# Requiere GITHUB_TOKEN (fine-grained, solo lectura: Contents + Actions) y GITHUB_REPO en /opt/ivo/.env.
# No toca /opt/ivo/.env ni /opt/ivo/data (base, pepper de claves, certificados).
set -euo pipefail
DIR=${IVO_DIR:-/opt/ivo}; TS=$(date +%F-%H%M)
# Se ejecuta desde una copia: el paquete nuevo reemplaza este mismo archivo a mitad de camino.
# (Si llega por tubería, «curl … | sudo bash», no hay archivo que copiar.)
if [ -z "${IVO_COPIA:-}" ] && [ -f "$0" ]; then
  t=$(mktemp /tmp/ivo-actualizar.XXXXXX); cp "$0" "$t"; IVO_COPIA=1 exec bash "$t" "$@"
fi
BORRAR=""; [ -n "${IVO_COPIA:-}" ] && BORRAR=$0
trap 'rm -f $BORRAR' EXIT
[ "$(id -u)" = 0 ] || { echo "!! Ejecuta con sudo."; exit 1; }
FORZAR=0; TGZ=""
SOLO=0
for a in "$@"; do case "$a" in --forzar) FORZAR=1 ;; --solo-servicio) SOLO=1 ;; *) TGZ=$(realpath "$a") ;; esac; done
exec 9>/run/ivo-actualizar.lock; flock -n 9 || { echo ">> Ya hay una actualización en curso."; exit 0; }
cd "$DIR"
rm -f data/actualizar.pedido
env_var() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -1 | tr -d '"'"'"'\r'; }
ACTUAL=$( (tr -d ' \r\n' < VERSION) 2>/dev/null || echo 0.0.0)

instalar_servicio() {
  cat >/etc/systemd/system/ivo-actualizar.service <<X
[Unit]
Description=Actualiza IVO desde la última GitHub Release
After=network-online.target docker.service
Wants=network-online.target
[Service]
Type=oneshot
ExecStart=/bin/bash $DIR/deploy/proxmox/actualizar.sh
TimeoutStartSec=45min
X
  cat >/etc/systemd/system/ivo-actualizar.path <<X
[Unit]
Description=Botón «Actualizar» de la app: data/actualizar.pedido
[Path]
PathExists=$DIR/data/actualizar.pedido
[Install]
WantedBy=multi-user.target
X
  cat >/etc/systemd/system/ivo-actualizar.timer <<'X'
[Unit]
Description=Revisa cada noche si hay una versión nueva de IVO
[Timer]
OnCalendar=*-*-* 03:30
RandomizedDelaySec=10min
Persistent=true
[Install]
WantedBy=timers.target
X
  systemctl daemon-reload
  systemctl enable --now ivo-actualizar.path >/dev/null 2>&1 || true
  if [ "$(env_var IVO_AUTOACTUALIZAR)" = "0" ]; then systemctl disable --now ivo-actualizar.timer >/dev/null 2>&1 || true
  else systemctl enable --now ivo-actualizar.timer >/dev/null 2>&1 || true; fi
  touch data/.autoactualizar && chown 1000:1000 data/.autoactualizar
}

[ "$SOLO" = 1 ] && { instalar_servicio; echo ">> Servicio ivo-actualizar instalado."; exit 0; }

# 0) Origen del paquete: argumento (manual) o la última GitHub Release
if [ -z "$TGZ" ]; then
  TOKEN=$(env_var GITHUB_TOKEN); REPO=$(env_var GITHUB_REPO)
  if [ -z "$TOKEN" ] || [ -z "$REPO" ]; then
    echo "!! Falta GITHUB_TOKEN y GITHUB_REPO en $DIR/.env (o pasa el paquete: actualizar.sh ivo-servidor-X.Y.Z.tar.gz)"; exit 1
  fi
  H=(-H "Authorization: Bearer $TOKEN" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: ivo-vm")
  REL=$(curl -fsS --retry 3 "${H[@]}" -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$REPO/releases/latest") \
    || { echo "!! No pude leer la última Release de $REPO (¿token sin permiso Contents: Read?)."; exit 1; }
  # tag, y por cada archivo: nombre<TAB>url de la API
  mapfile -t INFO < <(python3 -c 'import json,sys
r=json.load(sys.stdin); print(r["tag_name"].lstrip("v"))
for a in r.get("assets",[]): print(a["name"]+"\t"+a["url"])' <<<"$REL")
  NUEVA=${INFO[0]:-}
  [ -n "$NUEVA" ] || { echo "!! No entendí la respuesta de GitHub."; exit 1; }
  mayor() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]; }
  if [ "$FORZAR" = 0 ] && ! mayor "$NUEVA" "$ACTUAL"; then
    echo ">> IVO $ACTUAL ya está al día (última Release: $NUEVA)."; instalar_servicio; exit 0
  fi
  TMP=$(mktemp -d /var/tmp/ivo-release.XXXXXX); trap 'rm -rf "$TMP"; rm -f $BORRAR' EXIT
  echo ">> Bajando IVO $NUEVA (tienes $ACTUAL)…"
  for linea in "${INFO[@]:1}"; do
    nombre=${linea%%$'\t'*}; url=${linea#*$'\t'}
    case "$nombre" in ivo-servidor-*.tar.gz|IVO_*_x64-setup.exe|SHA256SUMS.txt) ;; *) continue ;; esac
    curl -fsSL --retry 3 "${H[@]}" -H "Accept: application/octet-stream" -o "$TMP/$nombre" "$url"
  done
  TGZ=$(ls "$TMP"/ivo-servidor-*.tar.gz 2>/dev/null | head -1)
  [ -n "$TGZ" ] || { echo "!! La Release $NUEVA no trae ivo-servidor-*.tar.gz"; exit 1; }
  if [ -f "$TMP/SHA256SUMS.txt" ]; then
    (cd "$TMP" && grep -E ' (ivo-servidor-|IVO_).*' SHA256SUMS.txt | sha256sum -c --quiet -) || { echo "!! Descarga corrupta (SHA-256)."; exit 1; }
  fi
fi

mkdir -p data/backups && chown 1000:1000 data/backups
# 1) Respaldo consistente de la base (API de backup de SQLite, sirve con la API corriendo)
if docker compose ps -q api | grep -q .; then
  docker compose exec -T api python -c "import sqlite3;s=sqlite3.connect('/data/jarvis.db');d=sqlite3.connect('/data/backups/jarvis-$TS.db');s.backup(d);d.close()"
  echo ">> Respaldo: $DIR/data/backups/jarvis-$TS.db"
fi
cp -a .env "data/backups/env-$TS" && chmod 600 "data/backups/env-$TS"
# respaldos de más de 30 días fuera
find data/backups -name 'jarvis-*.db' -mtime +30 -delete 2>/dev/null || true
find data/backups -name 'env-*' -mtime +30 -delete 2>/dev/null || true
# 2) Código nuevo (el paquete no trae .env ni data/)
tar xzf "$TGZ" -C "$DIR"
# 3) Reconstruir y esperar a que responda
docker compose up -d --build
# el Caddyfile es un archivo montado: al reemplazarlo, Caddy sigue viendo el anterior hasta recrear el contenedor
docker compose up -d --force-recreate --no-deps caddy
docker image prune -f >/dev/null 2>&1 || true
for i in $(seq 1 60); do
  if docker compose exec -T api python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health',timeout=3)" 2>/dev/null; then
    echo ">> IVO $(tr -d ' \r\n' < VERSION 2>/dev/null || echo '?') actualizado y en línea."
    # certificado raíz público de Caddy (lo descarga el instalador de Windows desde /ca.crt)
    docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt data/root.crt 2>/dev/null && chown 1000:1000 data/root.crt || true
    # instalador de Windows (de la Release o dejado junto al paquete) -> la app avisa «Instalar»
    mkdir -p data/actualizaciones
    for f in "$(dirname "$TGZ")"/IVO_*_x64-setup.exe; do [ -f "$f" ] && cp "$f" data/actualizaciones/ && echo ">> App Windows publicada: $(basename "$f")"; done
    # deja solo los 3 instaladores más nuevos
    ls data/actualizaciones/IVO_*_x64-setup.exe 2>/dev/null | sort -V | head -n -3 | xargs -r rm -f
    chown -R 1000:1000 data/actualizaciones
    instalar_servicio
    exit 0
  fi
  sleep 3
done
echo "!! La API no respondió. Logs: docker compose logs --tail 80 api"; exit 1
