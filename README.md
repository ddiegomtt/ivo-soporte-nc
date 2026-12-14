# IVO · Soporte TI NC: núcleo local + Teams + OCR de etiquetas

**Versión**: la del archivo [`VERSION`](VERSION) (única fuente; no se escribe en ningún otro lado).
**Instalar y actualizar**: [`docs/INSTALACION.md`](docs/INSTALACION.md). Paquetes oficiales en
[GitHub Releases](https://github.com/ddiegomtt/ivo-soporte-nc/releases): servidor (`ivo-servidor-X.Y.Z.tar.gz`) e
instalador de Windows (`IVO_X.Y.Z_x64-setup.exe`). Publicar = subir `VERSION` en el PR y mergear a `main`;
la VM y la app se actualizan solas.

## 1. Arquitectura

```
 Teams (chat 1:1/grupal)      IVO para Windows (WPF nativo)    App iPhone/Android (Expo)     
        │  Graph polling saliente       │  HTTPS 443 LAN/VPN            │  HTTPS 443 vía Tailscale
        ▼                               ▼                               ▼
┌──────────────────────── VM Ubuntu 24.04 en Proxmox (docker compose) ────────────────────────┐
│ caddy :443 (tls internal, solo IP LAN/VPN) → api :8000 (FastAPI, X-API-Key por usuario)     │
│   ├─ ocr/pipeline   zxing-cpp (barras/QR) → RapidOCR PP-OCRv5 ONNX → regex → VLM Ollama*    │
│   ├─ matching       SQLite + FTS5 (espejo inventario) + rapidfuzz (colaboradores)          │
│   ├─ approvals      needs_clarification | pending_approval (payload_hash SHA-256)           │
│   └─ executors      cola JSONL: excel_ops / tickets / borradores                            │
│ teams (perfil)      graph_poller: lee chats, baja imágenes, responde                        │
│ ollama              qwen3.5:4b (texto, CPU) · VLM opcional                                       │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
        ▲ GET /agent/excel-ops (X-API-Key windows-agent)
┌──────── Nodo Windows 11 ────────┐
│ excel_agent.py: .bak → verifica fila (COM/serie) → escribe → ack │
│ OneDrive sincroniza Excel oficial                                │
└──────────────────────────────────┘
 * VLM solo como fallback, nunca decide solo.
```

### Decisión Teams: polling por Graph vs bot Bot Framework

| Opción | Exposición | Imágenes | 1:1 / grupal | Veredicto |
|---|---|---|---|---|
| **Chat consigo mismo + cuenta del PC (elegido)** | Ninguna; agente en Windows con WAM, salida a graph.microsoft.com | `hostedContents` → núcleo local | Chat propio de cada técnico | Sin cuenta de servicio; respuestas marcadas `✦ IVO:`; ver `deploy/entra/README.md` |
| Graph polling con cuenta de servicio (`app/teams/graph_poller.py`) | Ninguna entrante | Sí | Chats grupales | Requiere cuenta y consentimiento admin |
| Bot Framework (Azure Bot) | Endpoint HTTPS alcanzable por Microsoft (o túnel) | Sí | Sí | Tarjetas con botones, pero exige registro Azure + exposición |
| Outgoing Webhook | Endpoint HTTPS público, respuesta < 10 s | Limitado | Solo canales | Descartado |

Nota: Teams en sí es nube M365; "100% local" aplica a procesamiento (OCR, LLM, datos). Ninguna imagen sale a servicios de terceros.

## 2. Flujo de asignación urgente

```
mensaje/foto ─► extract() ─► normalizar ─► cruzar ─► reglas ─► solicitud ─► aprobación ─► ejecución
                 barras        O→0, I→1    AF↔serie   guía AF    hash        hash8 +       JSONL / .bak
                 OCR           hostname≠SN  colaborador          SHA-256     aprobador
                 VLM*                       estado
```

| Paso | Regla | Si falla |
|---|---|---|
| Lectura | ≥1 AF o serie; prioridad barras > OCR > VLM; corrección O/0 penaliza ×0.85; dos motores coinciden +0.1 | `needs_clarification`: "envía foto más cercana o escribe COM/serie" |
| Confianza | `≥ MIN_AUTO_CONFIDENCE` (0.90) | Pregunta "¿confirmas X?" |
| Unicidad | Un solo AF y una sola serie distintos | Lista candidatos y pregunta |
| Cruce | AF y serie deben caer en la MISMA fila | Bloquea: "COM y serie no corresponden" |
| Existencia | Equipo en inventario importado | Pregunta si es equipo nuevo (OC/factura) |
| Colaborador | Correo exacto o nombre fuzzy ≥85 sin empate (<5 pts) | Pide correo institucional |
| Guía AF | Equipo asignado a otro → exige devolución (proc. 4) en la misma operación; estados BAJA/FUERA DE POLITICA/DAÑADO bloquean | Problema visible antes de aprobar |
| Aprobación | Solo `JARVIS_APPROVERS`; debe escribir los 8 primeros caracteres del hash; hash recalculado debe coincidir | 409 / mensaje en chat |
| Escritura Excel | `.bak` con timestamp + verificación de COM/serie en la fila antes de escribir | `failed` + motivo, no escribe |
| Aclaración | Nunca edita: rechaza la solicitud y crea otra con nuevo hash | — |

Comandos Teams: `ivo asignar a <correo>` (+foto) · `ivo aprobar <id> <hash8>` · `ivo rechazar <id> <hash8> <motivo>` · `ivo aclarar <id> <dato>`.

Burbuja/móvil: misma API (`POST /v1/solicitudes`, `POST /v1/ocr`), cámara en móvil, Ctrl+V de captura en Windows.

## 3. Esquemas

### Extracción OCR (`Extraccion`)
```json
{
  "image_sha256": "9f2c…",
  "ids": [
    {"value": "COM133582010003", "kind": "af", "pattern": "af_com", "corrected": false,
     "sources": ["barcode", "ocr"], "confidence": 1.0},
    {"value": "5CG013FYFS", "kind": "serial", "pattern": "sn_hp", "corrected": false,
     "sources": ["ocr"], "confidence": 0.97}
  ],
  "nombres": ["Raul Andres Lagos Guzman"],
  "texto_usuario": "a raul.lagos@aiep.cl urgente",
  "warnings": []
}
```

### Payload firmado (lo que se hashea)
```json
{
  "v": 1, "canal": "teams", "solicitante": "jean.soto@aiep.cl", "generado_en": "2026-12-11T17:10:00+00:00",
  "propuesta": {
    "accion": "asignacion",
    "equipo": {"af": "COM133582010003", "serie": "5CG013FYFS", "marca": "HP", "modelo": "EliteBook 830 G6",
               "estado": "DISPONIBLE", "fuente": "INVENTARIO GENERAL SOPORTE NC.xlsx|NOTEBOOK NC", "fila": 10},
    "colaborador": {"nombre": "Raul Andres Lagos Guzman", "correo": "raul.lagos@aiep.cl", "score": 1.0},
    "operaciones": [
      {"tipo": "excel_update", "destino": "INVENTARIO GENERAL SOPORTE NC.xlsx|NOTEBOOK NC#fila10",
       "datos": {"ESTADO": "EN USO", "COLABORADOR": "RAUL ANDRES LAGOS GUZMAN", "CORREO": "raul.lagos@aiep.cl"},
       "verificar": {"COM": "COM133582010003", "N° SERIE": "5CG013FYFS"}},
      {"tipo": "ticket_handoff", "destino": "aranda", "datos": {"categoria": "Administración / Guía de despacho", "…": "…"}},
      {"tipo": "borrador_correo", "destino": "plantilla:gd", "datos": {"para": "raul.lagos@aiep.cl"}}
    ],
    "evidencia": {"…": "Extraccion"}, "problemas": [], "preguntas": []
  }
}
```
`payload_hash = SHA-256(json.dumps(payload, sort_keys=True, separators=(",",":"), ensure_ascii=False))`

### Estados
`needs_clarification` → (aclarar = nueva solicitud) · `pending_approval` → `approved` → `executed` | `failed` · `rejected`

## 4. Módulos

```
app/
  main.py               API: /v1/chat, /v1/ocr, /v1/solicitudes, /decision, /v1/equipos,
                        /v1/plantillas, /v1/borradores, /agent/borradores, /agent/excel-ops
  casos.py              registro de lo hecho y por hacer (casos + bitácora), ticket de respaldo con compuerta
  classifier.py         correo → cuenta | ticket | cambio | asignacion | devolucion | prestamo | baja | otro
  notify.py             avisos: /v1/stream (burbuja Windows) + Web Push (celular, sin datos personales)
  assistant.py          chat Ollama con tools (buscar_equipo, crear_solicitud, generar_borrador, analizar_archivo)
  mail_templates.py     plantillas de la guía AF (CC fijo, respuesta en hilo, bloqueo RUT/clave)
  drafts.py             borradores por usuario (pending → created/error)
  files.py              Excel/CSV/PDF/DOCX/TXT locales: describir, filtrar, contar_por, duplicados, buscar
  config.py             variables de entorno
  security.py           X-API-Key por usuario + scopes (crear, aprobar, borradores, chat, agente), sanitize()
  db.py                 SQLite WAL + FTS5, auditoría
  schemas.py            Extraccion, Propuesta, Operacion, SolicitudOut
  nomenclature.py       carga Reglas_Nomenclatura_AIEP.csv (sobrescribe patrones)
  ocr/patterns.py       patrones AF/serie observados + corrección O/0
  ocr/pipeline.py       barras → OCR → regex → VLM
  matching.py           cruce inventario + reglas de la guía + operaciones propuestas
  approvals.py          compuerta, hash, aclaración
  executors/            colas JSONL (excel, tickets, borradores)
  teams/graph_poller.py conector Teams
  importers/            Excel/CSV → SQLite
  web/                  PWA del celular
deploy/proxmox/         Caddyfile, dimensionamiento
deploy/windows/         excel_agent.py, outlook_agent.py (borradores COM, nunca envía),
                        teams_agent.py, ivo_agentes.py (lanzador empaquetado con PyInstaller)
clients/windows/IVO/    programa nativo de Windows (WPF .NET 10, tema Fluent): orbe flotante, avisos,
                        bandeja, chat, Por hacer, Aprobar, Configuración y panel de administración
clients/windows/instalador/  instalador Inno Setup (IVO.iss) + recursos (configurar.ps1, quitar.ps1, servidor.json)
tests/                  50 tests
```

## 5. Uso local

```bash
cp .env.example .env            # completar claves
docker compose up -d --build
docker compose exec ollama ollama pull qwen3.5:4b
docker compose exec api python -m app.importers.inventory_import "/data/INVENTARIO GENERAL SOPORTE NC.xlsx" --hoja "NOTEBOOK NC"
docker compose exec api python -m app.importers.inventory_import /data/dotacion.xlsx --colaboradores
docker compose --profile teams up -d   # cuando exista la cuenta de servicio
```

En cada PC Windows (con la cuenta M365 del usuario): instalar `IVO_x.y.z_x64-setup.exe` (bandeja, arranca con
Windows y evita la suspensión) y luego, como administrador, `deploy\windows\instalar-ivo.ps1` (tareas programadas
que mantienen vivos los agentes y energía sin suspensión). Manual, para pruebas:

```powershell
pip install pywin32 httpx
$env:JARVIS_URL="https://ivo.lan"; $env:JARVIS_KEY="<clave del usuario>"
python deploy\windows\outlook_agent.py      # Bandeja en tiempo real → casos + borradores (nunca envía)
python deploy\windows\teams_agent.py        # chat consigo mismo en Teams
```

## 5b. Comandos, recordatorios y primer uso (v0.8)
- **Primer uso** (PC y celular): presentación de IVO → diseño (tema, cara, modo) → cómo te llamo → funciones y
  comandos → listo. Se repite desde Configuración › «Ver presentación y comandos».
- **Comandos** (`app/comandos.py`, sin pasar por el modelo; escribe `/` en el chat para la lista):
  `/asignar`, `/devolucion`, `/cambio`, `/prestamo … hasta <fecha>`, `/buscar`, `/pendientes`, `/ticket <caso>`,
  `/cerrar <caso>`, `/recordar <cuándo> <qué>`, `/agendar <fecha> [hora] <qué> [#caso]`, `/recordatorios`,
  `/cancelar <id>`, `/aprobar <solicitud> <hash8>`, `/ad <usuario>` (v0.18). Lo que toca inventario o Aranda sigue naciendo en `pending_approval`.
- **Fechas en español** (`app/fechas.py`): «mañana 9:00», «pasado mañana», «el lunes en la tarde», «15/12 10:00»,
  «20 de diciembre», «en 2 horas». Zona America/Santiago.
- **Recordatorios** (`app/recordatorios.py`, hilo cada 60 s en la API):
  - agenda: día anterior a `rec_manana` (09:00) y `rec_tarde` (15:30), y el mismo día en la mañana (`rec_mismo_dia`);
  - pendientes olvidados: casos abiertos sin movimiento y solicitudes sin aprobar tras `olvido_horas` (24/48/72; 0 = nunca),
    un aviso por día, lunes a viernes 8-19 h;
  - salen como globo en Windows y push en el celular (tipos `recordatorio` y `olvido`).
- Endpoints: `GET /v1/comandos`, `GET|POST /v1/recordatorios`, `DELETE /v1/recordatorios/{id}`, `POST /v1/eventos`.

## 5c. Usuarios, claves y acceso (v0.9)
- Usuarios y permisos en la base (`app/usuarios.py`); panel ⚙︎ › Tu acceso › **Panel de administración** (rol admin):
  crear/desactivar usuarios, permisos (chat, crear, aprobar, borradores, correos, agente), admin sí/no, claves por
  dispositivo (rotar/revocar), códigos de vinculación y bitácora. Siempre queda al menos un admin activo.
- Claves: HMAC-SHA256 con pepper local (`data/secrets/pepper`), nunca en claro; una clave nueva se muestra una vez.
  Una por dispositivo: rotar la del celular no corta el PC ni los agentes.
- **Vincular dispositivo**: código de un solo uso (8 caracteres, 10 min) desde el panel o desde «Vincular otro
  dispositivo»; el equipo nuevo lo canjea por su propia clave en `/v1/vincular` (máx. 10 intentos fallidos/min).
- **Iniciar sesión con Microsoft** (`app/ms_login.py`, OIDC + PKCE, firma validada con las llaves de Entra):
  se activa con `MS_TENANT_ID` y `MS_CLIENT_ID`. Solo entra quien ya está activo en el panel.
- Migración: al primer arranque de v0.9 las claves de `JARVIS_API_KEYS` pasan a la base (etiqueta «Clave del .env
  (rotar)») y siguen funcionando hasta que se roten. Aprobador = permiso «aprobar».
- Actualizar sin perder datos: automático desde GitHub Releases (`deploy/proxmox/actualizar.sh`, ver `docs/INSTALACION.md`).

## 5d. Invitación, contraseña y verificación en dos pasos (v0.10)
- **Alta**: el admin crea al usuario y IVO genera un **enlace de un solo uso** (72 h, `?invitacion=…`). Se copia
  y se manda por Teams, o con «✉ Correo de acceso» queda como **borrador** en el Outlook del admin (plantilla
  `invitacion_ivo`; IVO nunca envía). Pedir otro enlace invalida el anterior. El token se guarda con HMAC.
- **Contraseña**: la crea la persona al abrir el enlace; se guarda con **Argon2id** (`argon2-cffi`), mínimo 12
  caracteres, sin el usuario. «Enlace para nueva contraseña» la restablece; ⚙︎ › Tu acceso permite cambiarla.
- **Verificación en dos pasos (TOTP, RFC 6238)**: obligatoria tras crear la contraseña. QR compatible con Duo
  Mobile, Google/Microsoft Authenticator y Contraseñas de Apple; secreto cifrado con Fernet (llave del pepper);
  10 códigos de respaldo; el admin puede restablecerla si se pierde el teléfono. 100 % local.
- **Inicio de sesión**: correo + contraseña + 6 dígitos (`POST /v1/login`). Cada sesión es una clave propia del
  dispositivo (revocable en el panel); «Desconectar» la anula (`/v1/yo/salir`). 5 intentos fallidos por
  usuario cada 5 min; errores genéricos. Aprobar, vincular y administrar piden el código (gracia de 10 min).
- **Envío del correo de acceso** (única excepción a «IVO nunca envía», decisión de Diego 12/12): un destinatario
  (el usuario invitado), sin copias, solo el enlace. Sale por la casilla SMTP del panel si está configurada
  (`app/correo_smtp.py`, TLS verificado, clave cifrada); si no, el agente Outlook del admin lo envía
  (`enviar_invitacion`, la única llamada a `Send`). Si el agente no está conectado queda en cola y avisa.
  Guía Brevo: `deploy/BREVO.md`.
- `IVO_URL` (por defecto `https://ivo.lan`) define la dirección de los enlaces.
- Base SQLite compartida entre hilos: cada sentencia y transacción va con candado (`db.Conexion`).

## 5e. Active Directory (v0.18, solo lectura)
- El servidor no está en el dominio: la consulta queda en cola (`consultas_ad`) y el **agente AD** del PC del usuario
  (`deploy/windows/ad_agent.py`, tarea programada `IVO\AD`, `ivo-agentes.exe ad`) la ejecuta con su sesión de Windows en
  `aiep.corp` y el módulo `ActiveDirectory` de RSAT. Solo `Get-*`/`Search-ADAccount`: no desbloquea ni cambia nada.
- La app de Windows crea la tarea `IVO\AD` solo si el PC tiene RSAT y está en el dominio. Sin RSAT:
  `Get-WindowsCapability -Online -Name Rsat.ActiveDirectory* | Add-WindowsCapability -Online`.
- Script de PowerShell fijo; el texto del chat llega como dato (variable `IVO_AD_Q`) y los filtros LDAP se escapan (RFC 4515).
  Nunca se devuelven RUT, `employeeID` ni contraseñas. Prueba local: `python ad_agent.py --probar juan.perez`.
- Chat: `/ad juan.perez` (ficha: habilitada, bloqueada, intentos fallidos, último inicio, contraseña y vencimiento,
  OU, grupos), `/ad juan perez` (buscar por nombre), `/ad grupos <usuario>`, `/ad grupo <grupo>` (miembros),
  `/ad equipo <PC>`, `/ad bloqueados`. En lenguaje natural («¿está bloqueada la cuenta de juan.perez?») usa la
  herramienta `consultar_ad`. Endpoints: `GET /v1/ad?tipo=&q=`, agente `GET /agent/ad`, `POST /agent/ad/{id}`.
- Opcional en el PC: `AD_SERVER` (DC concreto), `AD_TIMEOUT_SECONDS` (25).

## 5f. IA externa complementaria (v0.20, opcional)
- Apagada por defecto. Un admin la activa en **Configuración › IA externa** con su propia clave de API:
  **Gemini** (clave de aistudio.google.com), **ChatGPT/OpenAI** (platform.openai.com), **Nemotron 3 Ultra/NVIDIA**
  (build.nvidia.com, modelo `nvidia/nemotron-3-ultra-550b-a55b` en integrate.api.nvidia.com) u
  **otra compatible con OpenAI** (Azure OpenAI, etc., con URL base https). Gemini se usa por su endpoint compatible
  con OpenAI, así que un solo cliente (`app/ia_externa.py`) sirve para los tres.
- Modos: **Apagada** · **Solo /ia** (`/ia <pregunta>`, alias `/gpt`, `/gemini`) · **Respaldo** (además, cuando Ollama
  falla, no responde o no cierra la respuesta *sin haber ejecutado herramientas*, para no crear nada dos veces) ·
  **Siempre** (toda consulta de trabajo; la charla, AD y el resumen de correos siguen locales). Si la externa falla,
  responde el modelo local y lo dice.
- Privacidad: correos, RUT y teléfonos salen como marcadores (`[CORREO_1]`…) y se restauran al volver, también en los
  argumentos de herramientas (desactivable, con confirmación). Las herramientas corren en el servidor y la compuerta
  humana es la misma. Fotos: sale solo el texto que leyó el OCR local. Clave cifrada (Fernet), nunca vuelve al navegador.
  Bitácora `ia_externa:consulta` con proveedor, modelo y tokens, sin contenido. Tope diario de consultas (200 por defecto).
- Microsoft 365 Copilot no se incluye: su API exige una app registrada en Entra ID y licencia Copilot (pasa por
  Plataforma / Blueprint AIEP).
- Endpoints: `GET/PUT/DELETE /v1/admin/ia-externa`, `POST /v1/admin/ia-externa/probar`, `GET /v1/ia-externa`.
  La VM necesita salida HTTPS (443) a `generativelanguage.googleapis.com`, `api.openai.com` o `integrate.api.nvidia.com`.

## 5g. Si el agente de Outlook no responde (v0.20.4)

El chat dice la causa: el agente nunca se conectó, dejó de conectarse (con la hora), tomó la búsqueda y no terminó
(se le dan 150 s más) u Outlook clásico no abre (el Outlook nuevo, `olk.exe`, no tiene COM). Diagnóstico en el PC:

```powershell
Get-ScheduledTask -TaskPath '\IVO\' | Get-ScheduledTaskInfo | Format-Table TaskName,LastRunTime,LastTaskResult
Get-Process ivo-agentes,OUTLOOK,olk -ErrorAction SilentlyContinue | Format-Table Name,Id,StartTime
Get-Content "$env:LOCALAPPDATA\IVO\agente-outlook.log" -Tail 25
Start-ScheduledTask -TaskPath '\IVO\' -TaskName 'Outlook'
```

Al abrirse, la app relanza las tareas `\IVO\Outlook` y `\IVO\AD` (si el agente moría, no volvía hasta el próximo
inicio de sesión). Las primeras líneas de cada registro (`agente-outlook.log`, `agente-ad.log`) dicen URL, IP resuelta,
TCP y HTTPS con tiempos. Para probar solo la conexión, con el mismo exe:

```powershell
& "$env:LOCALAPPDATA\Programs\IVO\agentes\ivo-agentes.exe" diagnostico
Get-Content "$env:LOCALAPPDATA\IVO\agente-diagnostico.log" -Tail 8
```

## 5h. Revisar correos de semanas, meses o un año, y gestiones sin cerrar (v0.23.3)

«Revisa los correos del último mes y haz una lista de las gestiones no hechas», «lee los correos de un año atrás»: si el
período pasa de 14 días, o se piden gestiones pendientes (sin período = último mes), el chat responde al instante y el
agente Outlook del PC lee en segundo plano por lotes de una semana (Bandeja con subcarpetas y Enviados, con el cuerpo),
clasifica con las mismas reglas de los casos y avisa al terminar (burbuja y celular). «¿Cómo va la revisión?» da el avance.

- Gestión sin cerrar: hilo (ConversationID) con un pedido de asignación, devolución, cambio, préstamo, baja o cuenta
  que llegó a la Bandeja y en el que ningún mensaje, sin contar lo citado, dice «fue entregado / quedó listo / se
  realizó / recibido conforme…» (`buzon.CIERRE`, viaja en cada revisión), ni tiene un caso hecho o descartado en IVO.
- Cada lote se guarda en el servidor al terminarlo. Si el agente se reinicia o el PC se apaga, el servidor le vuelve a
  ofrecer la revisión (3 min sin latido) con los lotes hechos y sigue donde quedó. Un lote que falla dos veces queda
  anotado («semanas que no pude leer») y el resto sigue.
- Al servidor llegan conteos, el asunto/remitente/fecha de las gestiones y el ID del hilo; ningún cuerpo. Queda 24 h.
- Búsqueda corta (≤ 14 días): el agente corta a los 75 s y a los 500 correos en total (antes eran 500 por carpeta y sin
  tope de tiempo: leía minutos sin atender al servidor y el chat decía que el agente no estaba conectado).
- Agente siempre vivo (v0.23.3): la tarea \IVO\Outlook tiene un vigía cada 5 min (IgnoreNew: no duplica, relanza si
  murió); tras 5 min sin servidor el agente relee `agentes.json` y reconecta (IP o URL nuevas). Cada consulta lleva su
  latido (`X-IVO-Agente`): «¿está conectado el agente de Outlook?» responde en el chat. Prueba de punta a punta en el PC:
  `powershell -ExecutionPolicy Bypass -File deploy\windows\probar-agente-outlook.ps1 [-Matar]` (usa `GET /agent/outlook/prueba`).
- Requisitos: PC encendido con Outlook clásico (el nuevo no tiene COM). Tiempo: ~20-50 ms por correo: un mes, unos
  minutos; un año, 5-30 min. Correos no descargados por el modo caché no se ven: «Correo para mantener sin conexión» a «Todo».
- Endpoints: `GET /v1/correos/revision`, `POST /agent/busquedas/{id}/progreso`.

## 5i. Chat más inteligente (v0.21)

El modelo local (qwen3.5 de 2-4B en CPU, contexto 4096) fallaba en lo más común: se quedaba llamando la misma
herramienta hasta «No pude cerrar la respuesta en pocos pasos», el historial (10 mensajes de hasta 4000 caracteres)
más el esquema de 15 herramientas no cabía en el contexto, y la IA externa no entraba de respaldo si el local ya
había leído algo. Cambios:

- **Enrutador de intenciones** (`app/intenciones.py`): inventario (resumen, listas por marca/sede/estado/sin asignar,
  «¿quién tiene la COM…?»), «qué tengo pendiente», «qué puedes hacer» y procedimientos se responden con código y datos
  reales, al instante. Usa el tema de la conversación: «¿puedo verlo?» después del inventario ofrece el Excel.
- **Procedimientos de la Guía de Soporte NC** (`app/conocimiento.py`): «cómo hago una devolución», «a quién va la GD»…
- **Inventario visible**: `GET /v1/equipos/exportar` (Excel con filtros); el chat muestra «Descargar inventario en Excel».
- **El modelo recibe solo las herramientas que vienen al caso** (2-4 en vez de 15) y ninguna en dudas generales de
  soporte; historial corto (6 mensajes, 700 caracteres); si repite una llamada o se le acaban las vueltas, se le pide
  una respuesta final sin herramientas con lo que ya tiene.
- **IA externa de respaldo** también cuando el local solo leyó (nunca si creó algo, para no duplicar).
- **Evaluación** (`app/evaluacion.py`): 33 preguntas reales de soporte. `pytest` mide el enrutador (100 %); en vivo:
  `python -m app.evaluacion --url https://ivo.lan --clave <X-API-Key>` da la tasa de respuestas útiles y los tiempos,
  para comparar modelos (4b ↔ 2b) o prompts.

## 5j. Asignación de punta a punta (v0.22)

`/asignar <COM o serie> a <correo o nombre>` (o `/asigna`) abre un caso que avanza solo con cada respuesta que
llega a la Bandeja (agente Outlook → `/agent/correos` → `app/flujos.py`). Solo envía el formulario de GD (Diego,
14/12); lo demás queda como borrador o solicitud con compuerta.

| Paso | Ivo deja | Avanza cuando llega |
|---|---|---|
| 1 autorización | borrador «Autorización entrega de equipo <Nombre>» a Michael Arce, CC SoporteNC, ServiciosTI, R. Villalobos | respuesta de Michael con «Autorizado» en el mismo hilo |
| 2 datos | envía en el hilo al colaborador el formulario de la GD (nombre, equipo, serie, AF ya puestos); si falta el AF o el modelo, o el hilo tiene externos, queda como borrador | respuesta del colaborador con cargo, jefatura y sede |
| 3 ticket | solicitud por aprobar: ticket Aranda «Administración / Guía de despacho» (asignado a José Adames) + fila del inventario | «Requerimiento N° NNNNNN asignado» con la serie o el AF |
| 4 AF | aviso | «requerimiento atendido» → caso hecho (si AF pregunta por otro equipo, avisa: proc. 6) |

Lo que falta (cargo, AF…) va marcado `[COMPLETAR …]` y en una nota amarilla que se borra antes de enviar. El RUT
no se guarda nunca: el colaborador lo escribe y se copia al ticket desde su correo. Quien autoriza se cambia con
`IVO_AUTORIZAN` (por defecto michael.arce@aiep.cl). `/pendientes` muestra en qué paso va cada caso.

## 5k. Tickets a Aranda desde el PC (v0.23)
Tras `/aprobar`, el ticket (GD o respaldo) queda en `tickets_outbox`. El **agente Aranda** del PC del usuario
(`ivo-agentes.exe aranda`, tarea programada `\IVO\Aranda`) lo pide en `GET /agent/tickets` (solo los suyos y sin RUT),
abre mesadeayuda.aiep.cl con Edge sin ventana (GD en el portal de clientes USDKV8; respaldo, cambio y
préstamo en el portal de especialista ASDKV8, grupo SOPORTE NIVEL CENTRAL, urgencia LOW) con Playwright y perfil propio en
`%LOCALAPPDATA%\IVO\aranda\perfil`), llena el formulario y devuelve el número (`POST /agent/tickets/ack`): el caso
queda con `ticket_ref` y pasa a «esperando AF».
- Configuración: copiar `deploy/windows/aranda.ejemplo.json` a `%APPDATA%\IVO\aranda.json` (un formulario por portal,
  selectores del levantamiento del 14/12/2026). Con el archivo presente, IVO registra la tarea al iniciar.
- RUT (decisión de Diego, 14/12): Aranda lo exige en la GD. El servidor nunca lo tiene; el agente lo lee de la respuesta
  del colaborador en el Outlook del PC (valida el dígito verificador), lo escribe en el campo y lo tapa en las capturas.
- La devolución va por correo, no por Aranda: no está en el catálogo.
- Categorías: solo las del catálogo del servidor (`data/aranda_categorias.json`, ejemplo en `deploy/aranda_categorias.ejemplo.json`):
  por cada categoría de Ivo, la ruta en Aranda, grupo, datos obligatorios y campos fijos. Si un ticket no encaja, no se sube:
  queda pendiente y Ivo avisa qué falta o pregunta qué categoría usar. `/ticket categorias` las lista.
- `"modo": "prueba"` (por defecto) llena y saca captura sin enviar; `ivo-agentes.exe aranda --prueba` hace una pasada en seco.
- Sesión: `ivo-agentes.exe aranda --login` abre Edge con ventana para iniciar sesión (SSO/MFA). IVO no guarda la clave.
  Si Aranda pide sesión, el ticket queda pendiente y llega un aviso con la causa (uno por causa, no por reintento).
- Si hizo clic en Enviar y no leyó el número, no reintenta (evita duplicados) y avisa para revisar Aranda.
- Capturas de cada intento en `%LOCALAPPDATA%\IVO\aranda\capturas` (últimas 40, solo locales). Log en `agente-aranda.log`.

## 6. Supuestos y pendientes

| # | Supuesto / pendiente | Impacto |
|---|---|---|
| 1 | Specs Proxmox recibidas: i7-9700, 40 GB, sin GPU útil. Falta IP libre y decidir RAM de GNS3-VM | Ver `deploy/proxmox/README.md` |
| 2 | `Reglas_Nomenclatura_AIEP.csv` no existe: borrador generado desde 2.400 registros reales en `deploy/Reglas_Nomenclatura_AIEP.borrador.csv` | Validar con Soporte/AF |
| 3 | Cuenta de servicio M365 + app registrada en Entra ID con permisos delegados `Chat.ReadWrite`, `ChatMessage.Send` | Sin esto no hay Teams |
| 4 | Aranda: API desconocida → handoff `tickets.jsonl` | Conector real cuando se confirme API o correo |
| 5 | Excel oficial de asignaciones (INVENTARIO GENERAL vs Maestro_Equipos_v3) | Define `fuente` y columnas a escribir |
| 6 | Intune / OCS: no integrados aún; importables como CSV | Cruce de "último usuario conectado" |
| 7 | OCR probado solo con texto; falta set de 20-30 fotos reales de etiquetas | Ajustar umbrales y patrones |
| 8 | Tag exacto del VLM en Ollama sin verificar | Fallback desactivado por defecto |
