#!/usr/bin/env bash
# Dentro de la VM (Ubuntu 24.04): instala Docker, IVO y lo deja siempre encendido.
# Uso: sudo REPO=git@github.com:<usuario>/ivo-soporte.git bash instalar.sh
#   o copia el proyecto a /opt/ivo y ejecuta: sudo bash /opt/ivo/deploy/proxmox/instalar.sh
set -euo pipefail
DIR=/opt/ivo; MODELO=${MODELO:-qwen3.5:4b}
# Primer arranque: cloud-init sigue actualizando paquetes. Esperar a que termine y suelte apt.
if command -v cloud-init >/dev/null; then echo ">> Esperando a cloud-init..."; cloud-init status --wait >/dev/null || true; fi
export DEBIAN_FRONTEND=noninteractive
APT="apt-get -o DPkg::Lock::Timeout=600 -q"    # espera hasta 10 min si otro apt tiene el lock
$APT update
$APT install -y docker.io docker-compose-v2 qemu-guest-agent git openssl
systemctl enable --now docker qemu-guest-agent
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
echo ">> Listo. Prueba: curl -k https://localhost/health"
# Certificado raíz de Caddy (para instalar en el PC con instalar-ivo.ps1 -CertificadoCA)
sleep 5; docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$DIR/data/root.crt" 2>/dev/null \
  && echo ">> Certificado para el PC: $DIR/data/root.crt (scp ivo@<ip>:$DIR/data/root.crt .)"
