# Despliegue en Proxmox (host `proxmox`, 10.45.36.43, PVE 9.3.1)

## Host real (pvereport 2026-12-11)
| Recurso | Valor | Implicancia |
|---|---|---|
| CPU | i7-9700, 8 núcleos / 8 hilos, AVX2, sin AVX-512 | LLM solo por CPU |
| RAM | 40 GB; 32 GB asignados (GNS3-VM 18, WAZUH-01 10, PC-GESTION 4); ~7,5 GB libres | No cabe una VM nueva de 12 GB sin liberar memoria |
| GPU | GeForce GT 710 (Kepler, 2 GB) + UHD 630 | Inservibles para LLM (sin soporte CUDA actual): no hacer passthrough |
| Disco | NVMe 512 GB: thin pool `local-lvm` 348 GB (52 % usado, 176 GB libres); SATA SSD 240 GB `LAB-CYBER` (208 GB libres) | Disco de IVO en `local-lvm` |
| Red | `vmbr0` 10.45.36.43/22, gw 10.45.36.1; Tailscale ya instalado en el host | IVO en `vmbr0` con IP fija; Tailscale dentro de la VM |

## Riesgos detectados (no tocados)
- `local-lvm` sobreasignado: `vm-101-disk-1` (GNS3) es de 1 TB en un pool de 348 GB, más 30 snapshots. Si el pool se llena, se congelan TODAS las VMs, incluida IVO.
- WAZUH-01 al 86 % de su disco de 50 GB.

## VM IVO
| Parámetro | Valor |
|---|---|
| VMID / nombre | 104 / JARVIS-TI |
| SO | Ubuntu Server 24.04 |
| CPU | 6 vCPU, `cpu: host` |
| RAM | **6 GB fijos** (sin ballooning). GNS3-VM se usa: no se toca |
| Disco | 60 GB `local-lvm`, `discard=on`, `iothread=1` |
| Red | `virtio,bridge=vmbr0`, IP fija 10.45.36.60/22 (libre en arp-scan del 11/12; reservarla en el Meraki) |
| Modelo | `qwen3.5:4b` (~3,4 GB en RAM, contexto 4096). Plan B: `qwen3.5:2b` (~1,9 GB) |

Memoria: 18 + 10 + 4 = 32 GB asignados de 40; quedan ~8 GB, de los que Proxmox necesita ~1,5-2 GB. IVO usa 6 GB:
Ollama + qwen3.5:4b ~4 GB, API + OCR ~1 GB, Ubuntu + Docker ~0,7 GB. Si el modelo queda corto de RAM
(respuestas lentas, `docker stats` cerca del límite), cambiar a `LLM_MODEL=qwen3.5:2b` en `.env`.
`qwen3.5:9b` solo si algún día se liberan ≥ 4 GB.

Rendimiento esperado en i7-9700 (estimado, a medir): OCR de etiqueta 1-3 s; `qwen3.5:4b` ~10-15 tokens/s; `qwen3.5:9b` ~5-7 tokens/s. El flujo de asignación urgente (OCR → cruce → aprobación) NO depende del LLM: es código determinista, así que responde en segundos aunque el modelo sea lento.

## Instalación automática
En el host (no toca otras VMs; se detiene si la IP responde o si no alcanza la RAM):
```bash
IP=10.45.36.60/22 bash deploy/proxmox/crear-vm.sh      # .60: libre en el arp-scan del 11/12
```
Bajar `ivo-servidor-X.Y.Z.tar.gz` de la última [Release](https://github.com/ddiegomtt/ivo-soporte-nc/releases), copiarlo a la VM e instalar:
```bash
scp ivo-servidor-0.19.0.tar.gz ivo@10.45.36.60:
ssh ivo@10.45.36.60 'sudo mkdir -p /opt/ivo && sudo tar xzf ivo-servidor-0.19.0.tar.gz -C /opt/ivo && sudo bash /opt/ivo/deploy/proxmox/instalar.sh'
# modelo más liviano: ... sudo MODELO=qwen3.5:2b bash /opt/ivo/deploy/proxmox/instalar.sh
```
`instalar.sh` deja Docker, IVO, el modelo, el timer `ivo-salud`, el servicio `ivo-actualizar` y la suspensión bloqueada.
Después se agrega `GITHUB_TOKEN` al `.env` y la VM se actualiza sola desde Releases: ver [`docs/INSTALACION.md`](../../docs/INSTALACION.md).

## Siempre encendido
- **Host**: la VM arranca sola con Proxmox y primero que las de laboratorio:
  `qm set 104 --onboot 1 --startup order=1,up=60`. En la BIOS del host: *Restore on AC power loss = Power On*.
- **VM**: `sudo systemctl enable --now docker qemu-guest-agent`; los contenedores tienen `restart: unless-stopped`.
- **Modelo**: `OLLAMA_KEEP_ALIVE=-1` y la API lo precarga al arrancar: nunca se descarga de la RAM.
- **API colgada** (proceso vivo pero sin responder): healthcheck + timer que reinicia lo que esté *unhealthy*:
```bash
sudo tee /etc/systemd/system/ivo-salud.service >/dev/null <<'X'
[Unit]
Description=Reinicia contenedores de IVO que no responden
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'docker ps -q -f health=unhealthy | xargs -r docker restart'
X
sudo tee /etc/systemd/system/ivo-salud.timer >/dev/null <<'X'
[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
[Install]
WantedBy=timers.target
X
sudo systemctl daemon-reload && sudo systemctl enable --now ivo-salud.timer
```
- **Sin suspensión**: es un servidor Ubuntu sin escritorio; por si acaso
  `sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`.

## Firewall
Permitir 443/tcp solo desde 10.45.36.0/22 y 100.64.0.0/10 (Tailscale). Nada más entrante. Caddy ya bloquea IPs fuera de esos rangos.

## Respaldo
Backup vzdump diario de la VM 104 a `LAB-CYBER` + `sqlite3 /opt/jarvis/data/jarvis.db ".backup /opt/jarvis/data/backup.db"` antes.
