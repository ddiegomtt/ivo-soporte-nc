# Instalar y actualizar IVO (desde 0.19)

Una sola fuente de versión y una sola fuente de paquetes:

| Qué | Dónde |
|---|---|
| Número de versión | archivo `VERSION` en la raíz (lo leen servidor, programa de Windows, instalador y VM) |
| Paquetes oficiales | **GitHub Releases** del repo: `ivo-servidor-X.Y.Z.tar.gz`, `IVO_X.Y.Z_x64-setup.exe`, `IVO-agentes.zip`, `SHA256SUMS.txt` |
| Quién publica | `.github/workflows/windows.yml`, solo, al integrar en `main` un cambio que sube `VERSION` |

Ya no se suben `ivo-vX.Y.tar.gz` sueltos ni se copian por SCP. Las versiones viejas viven en el historial de git.

## Publicar una versión nueva

1. En el PR, cambia `VERSION` (por ejemplo `0.19.0` → `0.19.1`). No escribas la versión en ningún otro archivo.
2. Mergea el PR a `main`.
3. GitHub Actions corre pruebas, compila el instalador y crea la Release `v0.19.1` (≈10 min). Si `VERSION` no cambió, no publica nada.

## Cómo llega a la VM y a los PC

- **Servidor (VM)**: el servicio `ivo-actualizar` revisa la última Release cada noche a las 03:30 y se actualiza solo
  (respaldo de la base y del `.env`, código nuevo, rebuild). También se actualiza en el momento cuando un admin
  presiona **Actualizar** en la app de Windows.
- **App de Windows**: cuando el servidor tiene un instalador más nuevo, la app avisa «Hay una versión nueva» →
  **Instalar** (descarga, verifica SHA-256 e instala sola). **Actualizar** en Configuración › Acerca de lo hace al tiro.

Resumen del día a día: **mergear el PR con `VERSION` subido**. Nada más. Si quieres no esperar a la noche:
abre IVO → Configuración → Acerca de → **Actualizar** (como admin): el servidor se actualiza (unos minutos sin
servicio) y la app se instala sola.

## Requisito: token de GitHub en la VM (una vez)

GitHub → Settings → Developer settings → Fine-grained tokens → token con acceso **solo** a `ivo-soporte-nc` y
permisos **Contents: Read-only** y **Actions: Read-only**. En la VM, `/opt/ivo/.env`:

```
GITHUB_TOKEN=github_pat_...
GITHUB_REPO=ddiegomtt/ivo-soporte-nc
IVO_AUTOACTUALIZAR=1        # 0 = sin revisión nocturna (el botón sigue funcionando)
```

Luego `cd /opt/ivo && sudo docker compose up -d api` para que la API lea el token.

## Migración desde 0.17 / 0.18 (una sola vez)

El servidor viejo no trae el servicio de actualización; hay que correr el actualizador nuevo una vez. En la VM:

```bash
ssh ivo@10.45.36.60
TOKEN=$(sudo sed -n 's/^GITHUB_TOKEN=//p' /opt/ivo/.env | tr -d '"')
curl -fsSL -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github.raw" \
  -o /tmp/actualizar.sh https://api.github.com/repos/ddiegomtt/ivo-soporte-nc/contents/deploy/proxmox/actualizar.sh
sudo bash /tmp/actualizar.sh
```

Debe terminar con `IVO 0.19.0 actualizado y en línea.` y `App Windows publicada: IVO_0.19.0_x64-setup.exe`.
En el PC, IVO avisará «Hay una versión nueva» → **Instalar**. Desde aquí en adelante no se vuelve a tocar la VM.

## Comandos útiles en la VM

```bash
sudo bash /opt/ivo/deploy/proxmox/actualizar.sh            # actualizar ahora a la última Release
sudo bash /opt/ivo/deploy/proxmox/actualizar.sh --forzar   # reinstalar la misma versión
sudo bash /opt/ivo/deploy/proxmox/actualizar.sh ivo-servidor-0.19.0.tar.gz   # sin internet, paquete a mano
cat /opt/ivo/VERSION                                       # versión instalada
journalctl -u ivo-actualizar -n 50                         # qué hizo la última actualización
systemctl list-timers ivo-actualizar.timer                 # próxima revisión nocturna
```

Respaldos en `/opt/ivo/data/backups/` (se borran los de más de 30 días). Para volver atrás:
`sudo bash actualizar.sh ivo-servidor-<versión anterior>.tar.gz` (bájalo de Releases) y restaura la base del respaldo si hace falta.

## Instalación desde cero

1. Proxmox: `IP=10.45.36.60/22 bash deploy/proxmox/crear-vm.sh` (ver `deploy/proxmox/README.md`).
2. Baja `ivo-servidor-X.Y.Z.tar.gz` de la última Release, cópialo a la VM y:
   `sudo mkdir -p /opt/ivo && sudo tar xzf ivo-servidor-*.tar.gz -C /opt/ivo && sudo bash /opt/ivo/deploy/proxmox/instalar.sh`
3. Agrega el token al `.env` (sección anterior). Desde ahí se actualiza solo.
4. PC: instala `IVO_X.Y.Z_x64-setup.exe` de la misma Release (una vez; después se actualiza solo).

## Mudar IVO a otro servidor

Ver `docs/MIGRAR-CASA.md` (respaldo cifrado, restauración y acceso desde fuera con Cloudflare Tunnel + Access).
