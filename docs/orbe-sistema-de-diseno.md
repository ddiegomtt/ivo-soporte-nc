# Componente: Orbe de IVO

## Problema
El orbe es la cara de IVO: vive flotando sobre el escritorio, abre el chat y comunica estado (disponible, pensando, aviso, listo, error, dormido). Tiene que leerse en una mirada, no distraer y verse como material del sistema (vidrio líquido de Apple, iOS/macOS 27), con rendimiento fluido en una ventana transparente de Windows.

## Anatomía (de atrás hacia adelante)
| Capa | Qué es | Regla de diseño |
|---|---|---|
| Halo | Degradado radial del color de estado | Solo comunica estado; pulsa lento en reposo y rápido con aviso |
| Sombra | Degradado radial bajo la bola | Elevación sin efecto de píxel (fluidez) |
| Bola | Degradado radial K1→K3 del tema | Origen de luz arriba-izquierda, como el sistema |
| Luz interior | 2 manchas A/B que giran y respiran | «Líquido» dentro del vidrio; 30 cps |
| Cáustica | Luz concentrada abajo | La luz atraviesa el vidrio y se junta en el borde opuesto |
| Espesor | Anillo interior oscuro→color | Simula el canto de la lente (refracción) |
| Canto de luz | Borde 1,2 px blanco arriba → color abajo | Borde especular de Liquid Glass |
| Reflejo + chispa | Brillo especular arriba-izquierda | Se mueve al revés de la mirada (paralaje) |
| Destello | Barra diagonal que cruza | Ocasional (6–14 s), nunca en bucle |
| Visor y cara | Píldora, Puntos, Robot o Anime | Siempre alto contraste con la bola |
| Cara sin ojos | Luz líquida, Ondas o Aura (v0.17) | Reemplaza luz interior, visor y ojos; el estado cambia la forma de la luz. Aura es mate: sin reflejo, canto ni filo |

## Tokens
**Colores (tema → A, B, K1, K2, K3, Ojo):** Noche, Océano, Boreal, Atardecer, Grafito (predeterminado), Claro.
**Estado (semánticos, colores del sistema):** aviso = naranja, listo = verde, error = rojo, pensando = color B del tema, disponible = color A.
**Tamaños:** chat 30, vistas previas 52, escritorio 48–112 (predeterminado 72), Acerca 92, Apariencia 110. Mínimo en escritorio 48 DIP (zona táctil ≥ 44 pt de Apple).
**Movimiento:**
| Token | Valor | Uso |
|---|---|---|
| ambiente | 1,8–5,3 s, seno, 30 cps | respirar, flotar, luz |
| mirada | 420 ms, ease-out | seguir el cursor |
| gesto | 400–900 ms, resorte (Elastic/Back) | saltar, asentir, negar, girar |
| entrada | 460 ms, resorte suave | chat y avisos |

## Estados
| Estado | Visual | Además del color (no depender solo del color) |
|---|---|---|
| Disponible | Halo A, pulso lento | Respira y mira el cursor |
| Pensando | Halo B, luz gira rápido | Ojos → tres puntos que saltan |
| Aviso | Halo naranja, pulso rápido | Salta una vez y queda alerta |
| Listo | Halo verde | Ojos felices + asiente |
| Error | Halo rojo | Niega con la cabeza |
| Dormido | Luz baja | Ojos cerrados + «z z z», tras 75 s sin uso |

## Caras sin ojos (v0.17)
| Estado | Luz líquida | Ondas | Aura |
|---|---|---|---|
| Disponible | 3 manchas azul, rosa y celeste giran lento (14 s) | 3 ondas calmas | 3 arcos de color giran lento + punto |
| Pensando | Se encogen y giran rápido (2,2 s) | Ondas altas y rápidas | 2 arcos que se persiguen (1,1 s) |
| Aviso | Suben y se vuelven naranja | Un pico naranja | Anillo naranja que late |
| Listo | Se funden en un núcleo verde con un pulso | Un visto que se dibuja | El anillo verde se cierra |
| Error | Se separan a los lados, rojo | Línea quebrada roja | Anillo rojo cortado |
| Dormido | Se hunden y se apagan | Línea plana gris | Solo un arco abajo |

Brillos del vidrio (reflejo, canto, cáustica y filo en reposo) al 50 % desde v0.16.2.

## Accesibilidad
- Nombre para lectores de pantalla: «IVO, asistente de Soporte TI»; el estado va como texto de ayuda.
- Windows con efectos de animación apagados (equivalente a «Reducir movimiento»): sin animación de ambiente, solo los gestos que comunican estado.
- Clic abre el chat; Ctrl+Alt+J lo abre desde el teclado; Ctrl+Alt+K oculta el orbe.
- Cada estado se distingue por forma o movimiento, no solo por color.

## Sí y no
| ✅ Sí | ❌ No |
|---|---|
| Degradados para luz y sombra | Blur o DropShadow (traban la ventana transparente) |
| Un gesto a la vez y breve | Animaciones que se pisan o que cambian el contenido |
| Mismo orbe en app, chat, avisos e ícono | Orbes distintos por pantalla |
| Movimiento lento y continuo, gestos con resorte | Rebotes largos o en bucle |
