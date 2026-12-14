#!/usr/bin/env bash
# Dentro de la VM (Ubuntu 24.04): instala Docker, IVO y lo deja siempre encendido.
# Uso: copia y extrae ivo-servidor-X.Y.Z.tar.gz (de la última GitHub Release) en /opt/ivo y ejecuta:
#   sudo bash /opt/ivo/deploy/proxmox/instalar.sh
# Luego agrega GITHUB_TOKEN y GITHUB_REPO a /opt/ivo/.env: desde ahí se actualiza solo (ver docs/INSTALACION.md).
set -euo pipefail
DIR=/opt/ivo; MODELO=${MODELO:-qwen3.5:4b}
# Red AIEP: el firewall bloquea HTTP plano y el DNS del gateway no resuelve -> HTTPS, IPv4 y DNS internos
DNS=${DNS:-"172.30.10.118 172.30.10.144"}
# Primer arranque: cloud-init sigue actualizando paquetes. Esperar a que termine y suelte apt.
if command -v cloud-init >/dev/null; then echo ">> Esperando a cloud-init..."; cloud-init status --wait >/dev/null || true; fi
export DEBIAN_FRONTEND=noninteractive
echo 'Acquire::ForceIPv4 "true";' > /etc/apt/apt.conf.d/99ivo-ipv4
sed -i 's#http://\([a-z.]*\)\(archive\|security\)\.ubuntu\.com#https://\1\2.ubuntu.com#g' \
  /etc/apt/sources.list.d/ubuntu.sources /etc/apt/sources.list 2>/dev/null || true
APT="apt-get -o DPkg::Lock::Timeout=600 -q"    # espera hasta 10 min si otro apt tiene el lock
$APT update
$APT install -y docker.io docker-compose-v2 docker-buildx qemu-guest-agent git openssl
# DNS para los contenedores (build y ejecución)
mkdir -p /etc/docker
python3 - "$DNS" <<'PY'
import json, os, sys
p = "/etc/docker/daemon.json"
d = json.load(open(p)) if os.path.exists(p) else {}
d["dns"] = sys.argv[1].split()
json.dump(d, open(p, "w"), indent=2)
PY
systemctl restart docker
systemctl enable --now docker
systemctl enable --now qemu-guest-agent 2>/dev/null || true   # solo existe dentro de una VM
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
if [ -n "${REPO:-}" ] && [ ! -d "$DIR/.git" ]; then git clone "$REPO" "$DIR"; fi
cd "$DIR"
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s/^LLM_MODEL=.*/LLM_MODEL=$MODELO/" .env
  # Claves aleatorias (cámbialas o repártelas desde aquí; nunca se registran en logs)
  for n in 1 2 3; do sed -i "0,/CAMBIAR$n/s//$(openssl rand -hex 16)/" .env; done
  echo ">> Revisa /opt/ivo/.env: claves generadas, correos y VAPID (python -m app.notify)."
fi
mkdir -p data && chown 1000:1000 data
docker compose up -d --build
docker compose exec -T ollama ollama pull "$MODELO"
docker compose restart api               # precarga el modelo en RAM
# Reinicia lo que quede colgado (healthcheck unhealthy)
cat >/etc/systemd/system/ivo-salud.service <<'X'
[Unit]
Description=Reinicia contenedores de IVO que no responden
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'docker ps -q -f health=unhealthy | xargs -r docker restart'
X
cat >/etc/systemd/system/ivo-salud.timer <<'X'
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
X
systemctl daemon-reload && systemctl enable --now ivo-salud.timer
# Actualización automática desde GitHub Releases (botón «Actualizar» de la app + revisión nocturna)
bash "$DIR/deploy/proxmox/actualizar.sh" --solo-servicio || true
echo ">> Listo. Prueba: curl -k https://localhost/health"
# Certificado raíz de Caddy (para instalar en el PC con instalar-ivo.ps1 -CertificadoCA)
sleep 5; docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/data/root.crt" 2>/dev/null \
  && echo ">> Certificado para el PC: $DIR/data/root.crt (scp ivo@<ip>:$DIR/data/root.crt .)"
