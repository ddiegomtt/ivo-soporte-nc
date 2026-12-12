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

## 3. Generar la clave SMTP
1. Tu nombre › **SMTP & API** › pestaña **SMTP**.
2. Copia el **Login** (algo como `9a1b2c001@smtp-brevo.com`). Es el usuario SMTP, **no** el remitente.
3. **Generate a new SMTP key** › nombre `IVO` › copia la clave (`xsmtpsib-…`). Solo se muestra una vez.
4. Si Brevo pide activar la cuenta para transaccionales, sigue su formulario (a veces revisa la cuenta 24 h).

## 4. Cargarla en IVO
⚙︎ › Panel de administración › **Correo de acceso** › Configurar:
- Servidor `smtp-relay.brevo.com`, puerto `587 STARTTLS`
- Usuario SMTP: el Login del paso 3
- Clave SMTP: la `xsmtpsib-…`
- Remitente verificado: la casilla del paso 2

Guardar (pide tu código 2FA) › **Enviar correo de prueba** (te llega a tu correo).
La clave queda cifrada en la base; no se vuelve a mostrar. Para cambiarla, escribe una nueva y guarda.

## Si la prueba falla
- «rechazó el usuario o la clave»: revisa Login y clave; genera otra clave si dudas.
- «No se pudo conectar»: la red no deja salir al 587. Prueba desde la VM:
  `docker compose exec -T api python -c "import smtplib,ssl;s=smtplib.SMTP('smtp-relay.brevo.com',587,timeout=10);s.starttls(context=ssl.create_default_context());print('ok')"`
  Si falla, pide a redes permitir salida TCP 587 (o 465) a smtp-relay.brevo.com desde 10.45.36.60.
- Sin casilla, o si falla el envío, el correo de acceso sale desde tu Outlook con el agente de IVO del PC.
