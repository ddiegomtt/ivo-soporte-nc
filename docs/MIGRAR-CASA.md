# Mover IVO a otro servidor (servidor de casa, acceso sin VPN)

## 0. Antes de empezar: política de AIEP

IVO guarda datos de AIEP: inventario, usuarios y colaboradores, resúmenes de correos, resultados de AD,
conversaciones y claves cifradas. **Sacarlos de la red AIEP a un servidor personal puede chocar con la
política de seguridad de TI de AIEP** (datos fuera de infraestructura institucional, Tailscale en un PC
corporativo). Confírmalo con tu jefatura o con Seguridad antes de migrar. Lo que se mantiene igual: 2FA,
claves cifradas con el pepper, nada de RUT guardado, IVO no queda publicado en internet.

## 1. Datos que faltan

- SO del servidor de casa: Proxmox (crear una VM Ubuntu 24.04 con `crear-vm.sh`) o Ubuntu directo.
- CPU (modelo y núcleos) y si tiene GPU (NVIDIA y cuánta VRAM).
- Si comparte la RAM con otras cosas (cuánta queda libre para IVO).

## 2. Acceso sin VPN corporativa: Tailscale

| | Tailscale (recomendado) | Cloudflare Tunnel + Access |
|---|---|---|
| Exposición | Ninguna: solo tus equipos de la tailnet | URL pública con login de Cloudflare delante |
| Puertos del router | Ninguno | Ninguno |
| Dominio propio | No | Sí (~10 USD/año en Cloudflare) |
| Agentes, app Windows y app móvil | Sin cambios de código | Hay que agregarles tokens de servicio (Access bloquea a todo lo que no sea navegador) |
| Quién ve el tráfico | Cifrado punta a punta (WireGuard) | Cloudflare descifra el TLS en su borde |
| Requisito | App Tailscale en PC del trabajo y celular | Nada en los clientes |

Tailscale gana porque no exige tocar código ni deja nada abierto a internet. El Caddyfile ya acepta la
red de Tailscale (100.64.0.0/10). **No abras el 443 en el router de tu casa.**

## 3. Modelo local con 32 GB

| Caso | Modelo | `.env` | RAM aprox. VM |
|---|---|---|---|
| Servidor compartido o prudente (recomendado para partir) | `qwen3.5:9b` | `OLLAMA_CONTEXT_LENGTH=8192`, `OLLAMA_NUM_PARALLEL=2` | 16 GB |
| Toda la RAM libre para IVO | `qwen3.5:35b-a3b` (MoE, 3B activos: en CPU va casi tan rápido como el 4b) | contexto 8192, paralelo 1 | 30 GB |
| GPU NVIDIA ≥ 16 GB | `qwen3.5:27b` o `35b-a3b` en GPU | contexto 16384 | — (descomentar `deploy:` de ollama en docker-compose.yml) |

Cambiar después: editar `LLM_MODEL` en `/opt/ivo/.env`, `sudo docker compose -f /opt/ivo/docker-compose.yml exec ollama ollama pull <modelo>`
y `sudo docker compose -f /opt/ivo/docker-compose.yml up -d`. Ajustes › Sistema avisa si falta RAM o responde lento.

## 4. Pasos

Reemplaza `<IP-PROXMOX>` (host Proxmox del trabajo), `100.X.Y.Z` y `<tailnet>` por los tuyos.

**a. Servidor de casa** (si es Proxmox: copia `deploy/proxmox/crear-vm.sh` a `/root/` del host y, como root):

```bash
IP=192.168.1.50/24 GW=192.168.1.1 DNS="1.1.1.1 9.9.9.9" RAM_MB=16384 CORES=8 DISCO_GB=200 bash /root/crear-vm.sh
```

Dentro de la VM nueva, Tailscale:

```bash
curl -fsSL https://tailscale.com/install.sh | sudo sh
sudo tailscale up --hostname=ivo --ssh   # --ssh: entras con tu cuenta Tailscale, sin llaves
tailscale ip -4                     # anota la 100.X.Y.Z
```

**b. PC del trabajo**: instala Tailscale para Windows con tu misma cuenta y baja `ivo-servidor-0.23.1.tar.gz`
de la última Release a `C:\Temp\ivo-migracion\`. Cópialo al servidor nuevo y extráelo (PowerShell):

```powershell
scp "C:\Temp\ivo-migracion\ivo-servidor-0.23.1.tar.gz" ivo@ivo:/var/tmp/
ssh ivo@ivo "sudo mkdir -p /opt/ivo && sudo tar xzf /var/tmp/ivo-servidor-0.23.1.tar.gz -C /opt/ivo"
```

**c. Servidor viejo** (deja IVO detenido ahí; pide una frase de cifrado):

```powershell
ssh -t -J root@<IP-PROXMOX> ivo@10.45.36.60 "sudo bash /opt/ivo/deploy/migrar/respaldar.sh"
scp -J root@<IP-PROXMOX> ivo@10.45.36.60:/var/tmp/ivo-migracion.tar.gz.enc "C:\Temp\ivo-migracion\"
scp "C:\Temp\ivo-migracion\ivo-migracion.tar.gz.enc" ivo@ivo:/var/tmp/
```

Si la VM vieja aún es 0.23.0, primero actualízala (botón Actualizar o `sudo bash /opt/ivo/deploy/proxmox/actualizar.sh`) para que tenga `deploy/migrar/`.

**d. Servidor nuevo** (pide la misma frase; instala Docker, baja el modelo y restaura datos y CA):

```powershell
ssh -t ivo@ivo "sudo MODELO=qwen3.5:9b CONTEXTO=8192 PARALELO=2 bash /opt/ivo/deploy/migrar/restaurar.sh /var/tmp/ivo-migracion.tar.gz.enc"
```

Agrega el nombre de Tailscale para el celular y recrea Caddy:

```powershell
ssh -t ivo@ivo "echo 'IVO_SITIOS=ivo.lan, jarvis.lan, ivo.<tailnet>.ts.net' | sudo tee -a /opt/ivo/.env && cd /opt/ivo && sudo docker compose up -d --force-recreate caddy"
```

**e. Cambios de dirección**

- PC del trabajo (PowerShell como administrador): `ivo.lan` pasa a la IP de Tailscale. La app, `agentes.json`
  y los agentes (Outlook, AD, Aranda, Teams, Excel) siguen usando `https://ivo.lan`: no cambian.

  ```powershell
  $h = "C:\Windows\System32\drivers\etc\hosts"
  $l = Get-Content $h | Where-Object { $_ -notmatch '\s(ivo|jarvis)\.lan\s*$' }
  Set-Content $h ($l + "100.X.Y.Z`tivo.lan" + "100.X.Y.Z`tjarvis.lan") -Encoding ascii
  ipconfig /flushdns
  ```

  Luego cierra y abre IVO desde la bandeja para que los agentes se reconecten.
- Certificado: `restaurar.sh` lleva la misma CA de Caddy, así que el PC y el celular no reinstalan nada.
- Celular: app Tailscale (misma cuenta) y en IVO › servidor `https://ivo.<tailnet>.ts.net`.
- Jean u otra persona: comparte la máquina `ivo` desde el panel de Tailscale (Share) en vez de sumarla a tu tailnet.
- Botón Actualizar y revisión nocturna: siguen igual (el `GITHUB_TOKEN` viaja en el `.env`).
- Instalaciones nuevas del cliente Windows: `clients/windows/instalador/recursos/servidor.json` aún apunta a 10.45.36.60;
  cambiar a la 100.X.Y.Z cuando quede fija.

**f. Cierre**: prueba chat, panel y un agente. Después borra el paquete cifrado en los tres lados:

```powershell
Remove-Item "C:\Temp\ivo-migracion\ivo-migracion.tar.gz.enc"
ssh ivo@ivo "shred -u /var/tmp/ivo-migracion.tar.gz.enc"
ssh -J root@<IP-PROXMOX> ivo@10.45.36.60 "shred -u /var/tmp/ivo-migracion.tar.gz.enc"
```

La VM vieja queda detenida (no apagada): si algo falla, `ssh -J root@<IP-PROXMOX> ivo@10.45.36.60 "cd /opt/ivo && sudo docker compose start api"` y vuelve el hosts a 10.45.36.60.
