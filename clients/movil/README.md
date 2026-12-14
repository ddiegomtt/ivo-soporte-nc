# IVO para iPhone y Android

App nativa (Expo / React Native, SDK 58) que habla con la misma API que IVO para Windows. Un solo código
para los dos celulares; los controles son los del sistema (barra de pestañas y de navegación nativas, con
Liquid Glass en iOS 26/27).

## Qué hay

| Pestaña | Qué hace |
| --- | --- |
| **Chat** | Conversar con IVO (estilo del chat del PC), comandos con `/`, foto de la etiqueta con la cámara o desde fotos. |
| **Panel** | Lo que necesita atención hoy, agrupado: por aprobar, urgentes, asignados a ti, sin asignar, del resto, agenda. Tocar un caso abre su detalle: **Hecho** arriba a la derecha; tomar, en espera, nota, ticket de respaldo y descartar (con confirmación). |
| **Ajustes** | Cómo te llama IVO, apariencia, verificación en dos pasos (se activa desde el celular), cambiar contraseña, cerrar sesión. |

Acceso: correo + contraseña (+ código de la app autenticadora) o **código del PC** (IVO para Windows ›
Configuración › Tu acceso › Vincular celular). Cada celular recibe su propia clave, guardada en el llavero
del sistema (Keychain / Keystore).

Avisos: con la app abierta, consulta `/v1/notificaciones` cada 20 s. Con la app cerrada, push nativo vía el
servicio de Expo (`/v1/push/expo` en el servidor). El push nunca lleva nombres ni asuntos salvo `PUSH_DETALLE=1`.

## Requisitos de red

- El celular llega a `https://ivo.lan` en la red de la oficina o con **Tailscale** fuera de ella.
- El certificado de IVO es de la CA interna de Caddy. Instálalo una vez abriendo `https://ivo.lan/ca.crt`:
  - **iPhone:** Ajustes › General › VPN y gestión de dispositivos › instalar perfil; luego Ajustes › General ›
    Información › Ajustes de confianza de certificados › activar «Caddy Local Authority».
  - **Android:** Ajustes › Seguridad › Cifrado y credenciales › Instalar certificado › Certificado de CA.
    La app acepta CA instaladas por el usuario (plugin `plugins/certificados-usuario.js`).
- Para el push el servidor sale a `https://exp.host` (si el firewall AIEP lo bloquea, quedan solo los avisos con la app abierta).

## Probar hoy, sin cuenta de Apple

Necesita Node.js 22 en el PC.

```powershell
git clone https://github.com/ddiegomtt/ivo-soporte-nc.git "C:\Proyectos\DeWacOS\Jarvis Soporte\ivo-soporte-nc"
cd "C:\Proyectos\DeWacOS\Jarvis Soporte\ivo-soporte-nc\clients\movil"
npm ci
npx expo start
```

Escanea el QR con la cámara del iPhone (abre **Expo Go**, gratis en App Store) o con Expo Go en Android.
El PC y el celular deben estar en la misma red. En Expo Go no hay push con la app cerrada.

## Compilar las apps (EAS, sin Mac)

Una vez: crear cuenta gratis en expo.dev, luego

```powershell
npx eas-cli@latest login
npx eas-cli@latest init          # agrega el projectId a app.json (lo usa el push)
```

- **Android (APK directo, gratis):** `npx eas-cli@latest build -p android --profile preview` → enlace de descarga del APK.
- **iPhone (TestFlight):** necesita la cuenta Apple Developer (99 USD/año).
  `npx eas-cli@latest build -p ios --profile production` y luego `npx eas-cli@latest submit -p ios`.
  Jean y Diego instalan desde TestFlight; no pasa por la revisión pública de App Store.

La versión sale del archivo `VERSION` de la raíz (`app.config.js`), igual que el servidor y Windows.

## Desarrollo

```powershell
npx tsc --noEmit        # tipos
npx expo export -p web  # vista previa web (solo para revisar pantallas; las barras nativas se ven distinto)
```

Pantallas en `src/app` (Expo Router): `entrar`, `(tabs)/(chat)`, `(tabs)/panel` (+ `caso/[id]`),
`(tabs)/ajustes`, `dos-pasos`. Colores en `src/lib/tema.ts` (mismos del chat del PC).
