# Mover IVO a otro servidor (servidor de casa, acceso sin VPN)

## 0. Antes de empezar: política de AIEP

IVO guarda datos de AIEP: inventario, usuarios, resúmenes de correos y resultados de AD. **Sacarlos a un servidor
personal y publicarlo en internet puede chocar con la política de TI de AIEP: confírmalo antes.** Se mantienen
el 2FA, las claves cifradas y nada de RUT. Cloudflare termina el TLS en su red, así que el tráfico pasa
descifrado por Cloudflare.

## 1. Lo que necesitas

- Servidor de casa con Ubuntu 24.04 (VM en Proxmox con `crear-vm.sh` o físico). Puede ser solo salida a internet: no se abre ningún puerto en el router.
- Un dominio en Cloudflare (plan gratis). Si no tienes uno, cómpralo en Cloudflare Registrar (~10 USD/año por un .com) o usa uno .cl de NIC Chile y cambia sus DNS a Cloudflare.
- Cuenta Cloudflare Zero Trust (gratis hasta 50 usuarios) para Tunnel y Access.

Ejemplo de dirección: `https://ivo.tudominio.cl`.

## 2. Cómo queda

`PC del trabajo / celular  ->  https://ivo.tudominio.cl (Cloudflare Access)  ->  túnel saliente  ->  cloudflared  ->  api:8000`

- El túnel lo abre el servidor de casa hacia Cloudflare por el 443. No hay VPN ni Tailscale, y no se abren puertos.
- Access deja pasar solo a quien trae el **token de servicio** (cabeceras `CF-Access-Client-Id` y `CF-Access-Client-Secret`). Lo envían la app de Windows, los agentes (Outlook, AD, Aranda, Teams, Excel) y la app del celular. Detrás de Access sigue el login propio de IVO con 2FA.
- El certificado es público (Cloudflare): ya no hace falta instalar la CA de `ivo.lan` ni editar el archivo hosts.

## 3. Modelo con 32 GB

| Caso | `LLM_MODEL` | Contexto / paralelo | RAM aprox. VM |
|---|---|---|---|
| Para partir (recomendado) | `qwen3.5:9b` | 8192 / 2 | 16 GB |
| Toda la RAM libre para IVO | `qwen3.5:35b-a3b` (MoE, 3B activos) | 8192 / 1 | 30 GB |
| Con GPU NVIDIA ≥ 16 GB | `qwen3.5:27b` | 16384 / 2 | descomentar `deploy:` de ollama |

## Etapa 1: servidor nuevo en la oficina (misma red)

Mientras el servidor esté en la oficina no se necesita Cloudflare. Se usa el DNS de AIEP, se prueba con una IP provisoria y al final el nuevo toma la IP `10.45.36.60`: así `ivo.lan`, la CA, los agentes y las apps siguen igual, sin tocar ningún cliente.

1. Servidor nuevo con Ubuntu 24.04 y una IP libre provisoria (ej. `10.45.36.61`). Si es Proxmox: `IP=10.45.36.61/22 RAM_MB=16384 CORES=8 DISCO_GB=200 bash /root/crear-vm.sh`.
2. Pasos b, c y d de abajo (copiar paquete, respaldar, restaurar) con estos cambios: usa `10.45.36.61` en vez de `192.168.1.50` y, en el paso d, agrega `DNS="172.30.10.118 172.30.10.144"` antes de `MODELO=` (el firewall de AIEP no deja usar DNS públicos). Salta el bloque «Enciende el túnel».
3. Prueba sin tocar nada más (PowerShell en el PC): `curl.exe -sk --resolve ivo.lan:443:10.45.36.61 https://ivo.lan/health`. Debe responder `"ok":true` con la versión nueva.
4. Cambio de IP, con la VM vieja ya detenida por `respaldar.sh`. Apaga la vieja (host Proxmox: `qm shutdown 104`). El nuevo toma su IP:
   - Si es VM Proxmox: `qm set <VMID> --ipconfig0 ip=10.45.36.60/22,gw=10.45.36.1` y `qm reboot <VMID>`.
   - Si es físico: edita `/etc/netplan/*.yaml` con `10.45.36.60/22`, luego `sudo netplan apply`.
5. Prueba normal: abre Ivo en el PC y revisa chat, panel y agentes. No se reinstala nada. Si algo falla: apaga el nuevo, enciende la vieja (`qm start 104`) y `cd /opt/ivo && sudo docker compose start api`.

Cuando lleves el servidor a casa, sigue desde el paso a (Cloudflare) y cambia la IP del servidor a la de tu red de casa.

## 4. Pasos

**a. Cloudflare** (panel web, una vez)

1. Zero Trust › Networks › Tunnels › Create tunnel (Cloudflared) › nombre `ivo`. Copia el **token** (lo que va después de `--token`).
2. En el túnel, Public hostname: `ivo.tudominio.cl` → Service `HTTP` `api:8000`.
3. Zero Trust › Access › Service auth › Service Tokens › Create `ivo-clientes` (sin vencimiento). Copia **Client ID** y **Client Secret**: el secreto solo se ve una vez.
4. Access › Applications › Add › Self-hosted: dominio `ivo.tudominio.cl`. Política 1: Action **Service Auth**, Include › Service Token › `ivo-clientes`.
   Opcional, para abrir IVO desde un navegador: política 2 con Action Allow, Include › Emails (tu correo y el de Jean) y login por One-time PIN.

**b. Servidor nuevo** (si es Proxmox: copia `deploy/proxmox/crear-vm.sh` a `/root/` del host y, como root):

```bash
IP=192.168.1.50/24 GW=192.168.1.1 DNS="1.1.1.1 9.9.9.9" RAM_MB=16384 CORES=8 DISCO_GB=200 bash /root/crear-vm.sh
```

Baja `ivo-servidor-0.23.1.tar.gz` de la última Release en tu PC de casa y (PowerShell):

```powershell
scp "C:\Temp\ivo-migracion\ivo-servidor-0.23.1.tar.gz" ivo@192.168.1.50:/var/tmp/
ssh ivo@192.168.1.50 "sudo mkdir -p /opt/ivo && sudo tar xzf /var/tmp/ivo-servidor-0.23.1.tar.gz -C /opt/ivo"
```

**c. Servidor viejo** (primero actualízalo a 0.23.1 con el botón Actualizar; esto deja IVO detenido ahí y pide una frase de cifrado). Desde el PC del trabajo:

```powershell
ssh -t -J root@<IP-PROXMOX> ivo@10.45.36.60 "sudo bash /opt/ivo/deploy/migrar/respaldar.sh"
scp -J root@<IP-PROXMOX> ivo@10.45.36.60:/var/tmp/ivo-migracion.tar.gz.enc "C:\Temp\ivo-migracion\"
```

Lleva `C:\Temp\ivo-migracion\ivo-migracion.tar.gz.enc` a casa (va cifrado) y cópialo al servidor nuevo:

```powershell
scp "C:\Temp\ivo-migracion\ivo-migracion.tar.gz.enc" ivo@192.168.1.50:/var/tmp/
```

**d. Restaurar** (pide la misma frase; instala Docker, baja el modelo y restaura los datos):

```powershell
ssh -t ivo@192.168.1.50 "sudo MODELO=qwen3.5:9b CONTEXTO=8192 PARALELO=2 bash /opt/ivo/deploy/migrar/restaurar.sh /var/tmp/ivo-migracion.tar.gz.enc"
```

Enciende el túnel y cambia la dirección de los enlaces de invitación (reemplaza `<TOKEN-DEL-TUNEL>` y el dominio):

```powershell
ssh -t ivo@192.168.1.50 "cd /opt/ivo && printf 'COMPOSE_PROFILES=tunel\nCLOUDFLARE_TUNNEL_TOKEN=<TOKEN-DEL-TUNEL>\n' | sudo tee -a .env >/dev/null && sudo sed -i 's|^IVO_URL=.*|IVO_URL=https://ivo.tudominio.cl|' .env && sudo docker compose up -d"
```

Prueba (debe responder `{"ok":...}`; sin las cabeceras, Access responde 403):

```powershell
curl.exe -s https://ivo.tudominio.cl/health -H "CF-Access-Client-Id: <CLIENT-ID>" -H "CF-Access-Client-Secret: <CLIENT-SECRET>"
```

**e. PC del trabajo y celular**

- App de Windows: Configuración › Cerrar sesión… y en la ventana de inicio, «Otras formas de entrar»: Servidor `https://ivo.tudominio.cl` y Token de acceso `<CLIENT-ID>:<CLIENT-SECRET>`. Luego entra con tu correo, contraseña y código. La app guarda el token cifrado (DPAPI) y reescribe `agentes.json`, así que los agentes quedan apuntando a la nueva dirección con el token.
- Archivo hosts: las líneas de `ivo.lan` ya no se usan. Puedes dejarlas o quitarlas (PowerShell como administrador):

  ```powershell
  $h = "C:\Windows\System32\drivers\etc\hosts"
  Set-Content $h (Get-Content $h | Where-Object { $_ -notmatch '\s(ivo|jarvis)\.lan\s*$' }) -Encoding ascii
  ```
- Comprobar los agentes: `& "$env:LOCALAPPDATA\Programs\IVO\agentes\ivo-agentes.exe" diagnostico`, y revisa `C:\Users\<usuario>\AppData\Local\IVO\agente-diagnostico.log`. Debe decir «Cloudflare Access sí» y `GET /agent/busquedas HTTP 200`.
- Celular: en la app, Servidor `https://ivo.tudominio.cl` y el mismo token.
- El botón Actualizar sigue funcionando igual: el `GITHUB_TOKEN` viaja en el `.env`.

Riesgo: el firewall de AIEP podría bloquear un dominio recién registrado (categoría «nuevo» o «sin categoría»). Si `diagnostico` muestra que falla la conexión TCP o TLS, ese es el motivo.

**f. Cierre**: prueba el chat, el panel y un agente, y después borra el paquete cifrado:

```powershell
Remove-Item "C:\Temp\ivo-migracion\ivo-migracion.tar.gz.enc"
ssh ivo@192.168.1.50 "shred -u /var/tmp/ivo-migracion.tar.gz.enc"
ssh -J root@<IP-PROXMOX> ivo@10.45.36.60 "shred -u /var/tmp/ivo-migracion.tar.gz.enc"
```

La VM vieja queda detenida, pero no apagada. Si algo falla: `ssh -J root@<IP-PROXMOX> ivo@10.45.36.60 "cd /opt/ivo && sudo docker compose start api"` y vuelve a poner `https://ivo.lan` en la app.

Si el token de servicio se filtra, revócalo en Zero Trust › Service Tokens, crea otro y pégalo de nuevo en cada app.
