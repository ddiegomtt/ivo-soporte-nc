// Opciones de navegación comunes: título grande en las pantallas raíz y barra de vidrio del sistema en iOS 26/27.
import { Platform } from 'react-native';
import type { Colores } from './tema';

export function opcionesPila(c: Colores) {
  const ios = Platform.OS === 'ios';
  return {
    headerTransparent: ios, // en iOS 26+ la barra es vidrio y el contenido pasa por debajo
    headerShadowVisible: false,
    headerLargeTitleShadowVisible: false,
    headerTintColor: c.ico,
    headerTitleStyle: { color: c.texto },
    headerStyle: ios ? undefined : { backgroundColor: c.fondo },
    contentStyle: { backgroundColor: c.fondo },
    headerBackButtonDisplayMode: 'minimal' as const, // solo el chevrón, sin texto
  };
}
