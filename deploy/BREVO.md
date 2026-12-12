# Casilla de envío con Brevo (gratis, 300 correos/día)

IVO la usa **solo** para el correo de acceso (enlace de un solo uso para crear la contraseña). Nada más.

## 1. Crear la cuenta
1. Entra a https://www.brevo.com y elige **Sign up free**. Usa una casilla dedicada (ej. una Gmail nueva
   `ivo.soporte.nc@gmail.com`), no tu correo personal.
2. Confirma el correo y completa el perfil (empresa: Soporte TI NC). Plan **Free**.

## 2. Verificar el remitente
1. Arriba a la derecha: tu nombre › **Senders, domains & dedicated IPs** › **Senders** › **Add a sender**.
2. Nombre: `IVO · Soporte TI`. Correo: la casilla dedicada. Guarda.
3. Brevo envía un código o enlace a esa casilla: ábrelo para verificarla.
   (Con remitente @gmail.com algunos correos pueden ir a spam; pídele a los usuarios revisar ahí la primera vez.)

## 3. Generar la clave de API (recomendado en la red de AIEP)
El firewall de AIEP bloquea los puertos SMTP (587/2525/465). La API de Brevo sale por HTTPS (443), que sí funciona.
1. Tu nombre › **SMTP & API** › pestaña **API Keys** › **Generate a new API key** › nombre `IVO`.
2. Copia la clave (`xkeysib-…`). Solo se muestra una vez.
3. Si Brevo muestra «IP no autorizada» al probar: **Security › Authorised IPs** y agrega la IP pública de salida
   de AIEP (la que indica el mensaje de error de Brevo), o desactiva el bloqueo por IP.

## 4. Cargarla en IVO
Configuración › **Correo de acceso** › Configurar envío › **API de Brevo (HTTPS)**:
- Clave de API: la `xkeysib-…`
- Remitente verificado: la casilla del paso 2

Guardar (pide tu código 2FA) › **Enviar correo de prueba** (te llega a tu correo).
La clave queda cifrada en la base; no se vuelve a mostrar. Para cambiarla, escribe una nueva y guarda.

### Alternativa: SMTP (solo si la red deja salir al 587, 2525 o 465)
1. **SMTP & API** › pestaña **SMTP**: copia el **Login** (`…@smtp-brevo.com`) y genera una **SMTP key** (`xsmtpsib-…`).
2. En IVO elige **SMTP**: servidor `smtp-relay.brevo.com`, el puerto que esté abierto, Login y clave.

## Si la prueba falla
- «Brevo rechazó la clave de API (o la IP no está autorizada)»: revisa la clave o el paso 3.3.
- «rechazó el usuario o la clave» (SMTP): revisa Login y clave; genera otra si dudas.
- «No se pudo conectar» (SMTP): la red no deja salir a ese puerto. Usa la API de Brevo.
- Sin casilla, o si falla el envío, el correo de acceso sale desde tu Outlook con el agente de IVO del PC.
