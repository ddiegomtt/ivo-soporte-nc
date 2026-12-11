#!/usr/bin/env bash
# Crea la VM de IVO en el host Proxmox con Ubuntu 24.04 cloud image (sin instalar a mano desde ISO).
# NO toca otras VMs. Uso (en el host, como root):
#   IP=10.45.36.XX/22 bash crear-vm.sh            # obligatorio: IP libre de la red vmbr0
# Opcionales: VMID=104 RAM_MB=6144 CORES=6 DISCO_GB=60 STORAGE=local-lvm SSH_KEY=/root/.ssh/id_ed25519.pub
set -euo pipefail
VMID=${VMID:-104}; NAME=${NAME:-IVO}; RAM_MB=${RAM_MB:-6144}; CORES=${CORES:-6}; DISCO_GB=${DISCO_GB:-60}
STORAGE=${STORAGE:-local-lvm}; BRIDGE=${BRIDGE:-vmbr0}; GW=${GW:-10.45.36.1}; DNS=${DNS:-"172.30.10.118 172.30.10.144"}; SSH_KEY=${SSH_KEY:-/root/.ssh/authorized_keys}
IMG_URL=https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
IMG=/var/lib/vz/template/iso/noble-server-cloudimg-amd64.img
: "${IP:?Define IP=10.45.36.XX/22 (una IP libre)}"

qm status "$VMID" >/dev/null 2>&1 && { echo "La VM $VMID ya existe: no hago nada."; exit 1; }
# IP libre: ping + ARP (un equipo con firewall no responde ping, pero sí ARP)
ip_ocupada() {
  ping -c2 -W1 "$1" >/dev/null 2>&1 && return 0
  if command -v arping >/dev/null; then arping -c2 -w3 -I "$BRIDGE" "$1" >/dev/null 2>&1 && return 0; fi
  if command -v arp-scan >/dev/null; then arp-scan -q -I "$BRIDGE" "$1" 2>/dev/null | grep -q "^$1[[:space:]]" && return 0; fi
  ip neigh show "$1" | grep -qE "lladdr" && return 0
  return 1
}
ip_ocupada "${IP%/*}" && { echo "La IP ${IP%/*} responde (ping o ARP): está ocupada. Elige otra."; exit 1; }

# Memoria: no quitar RAM a otras VMs. Avisar si no alcanza.
LIBRE_MB=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
echo "RAM disponible en el host: ${LIBRE_MB} MB; la VM pide ${RAM_MB} MB."
if (( LIBRE_MB < RAM_MB + 1024 )); then
  echo "No alcanza dejando 1 GB al host. Baja RAM_MB (mín. 5120 con qwen3.5:4b, 4096 con qwen3.5:2b)."; exit 1
fi

[ -f "$IMG" ] || wget -q --show-progress -O "$IMG" "$IMG_URL"
qm create "$VMID" --name "$NAME" --ostype l26 --cpu host --cores "$CORES" --memory "$RAM_MB" --balloon 0 \
  --scsihw virtio-scsi-single --net0 virtio,bridge="$BRIDGE" --agent enabled=1 \
  --onboot 1 --startup order=1,up=60 --serial0 socket --vga serial0
qm set "$VMID" --scsi0 "$STORAGE:0,import-from=$IMG,discard=on,iothread=1"
qm resize "$VMID" scsi0 "${DISCO_GB}G"
qm set "$VMID" --ide2 "$STORAGE:cloudinit" --boot order=scsi0 \
  --ciuser ivo --ipconfig0 "ip=$IP,gw=$GW" --nameserver "$DNS" --ciupgrade 0   # la VM no actualiza por HTTP en el primer arranque; instalar.sh lo hace por HTTPS
if [ -s "$SSH_KEY" ]; then
  qm set "$VMID" --sshkeys "$SSH_KEY"
else                                   # sin llaves SSH en el host: contraseña para el usuario ivo
  read -rsp "Contraseña para el usuario 'ivo' de la VM: " PW; echo
  qm set "$VMID" --cipassword "$PW"; unset PW
fi
qm start "$VMID"
echo "VM $VMID creada. En ~1 min: ssh ivo@${IP%/*}  y luego:  sudo bash instalar.sh"
