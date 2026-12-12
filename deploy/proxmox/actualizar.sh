#!/usr/bin/env bash
# Actualiza IVO en la VM SIN perder datos: respalda la base, reemplaza el código y reconstruye la API.
# Uso (en la VM): sudo bash actualizar.sh /home/ivo/ivo-vX.Y.tar.gz
# No toca /opt/ivo/.env ni /opt/ivo/data (base, pepper de claves, certificados).
set -euo pipefail
TGZ=${1:?Indica el paquete: sudo bash actualizar.sh /home/ivo/ivo-vX.Y.tar.gz}
DIR=/opt/ivo; TS=$(date +%F-%H%M)
cd "$DIR"
mkdir -p data/backups && chown 1000:1000 data/backups
# 1) Respaldo consistente de la base (API de backup de SQLite, sirve con la API corriendo)
if docker compose ps -q api | grep -q .; then
  docker compose exec -T api python -c "import sqlite3;s=sqlite3.connect('/data/jarvis.db');d=sqlite3.connect('/data/backups/jarvis-$TS.db');s.backup(d);d.close()"
  echo ">> Respaldo: $DIR/data/backups/jarvis-$TS.db"
fi
cp -a .env "data/backups/env-$TS" && chmod 600 "data/backups/env-$TS"
# 2) Código nuevo (el paquete no trae .env ni data/)
tar xzf "$TGZ" -C "$DIR"
# 3) Reconstruir y esperar a que responda
docker compose up -d --build
# el Caddyfile es un archivo montado: al reemplazarlo, Caddy sigue viendo el anterior hasta recrear el contenedor
docker compose up -d --force-recreate --no-deps caddy
for i in $(seq 1 60); do
  if docker compose exec -T api python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health',timeout=3)" 2>/dev/null; then
    echo ">> IVO actualizado y en línea."
    # certificado raíz público de Caddy (lo descarga el instalador de Windows desde /ca.crt)
    docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt data/root.crt 2>/dev/null && chown 1000:1000 data/root.crt || true
    # instalador de Windows nuevo dejado junto al paquete (IVO_x.y.z_x64-setup.exe) -> actualización automática de la app
    mkdir -p data/actualizaciones
    for f in "$(dirname "$TGZ")"/IVO_*_x64-setup.exe; do [ -f "$f" ] && cp "$f" data/actualizaciones/ && echo ">> App Windows publicada: $(basename "$f")"; done
    chown -R 1000:1000 data/actualizaciones
    exit 0
  fi
  sleep 3
done
echo "!! La API no respondió. Logs: docker compose logs --tail 80 api"; exit 1
