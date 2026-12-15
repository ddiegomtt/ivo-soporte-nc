// Drawer lateral estilo ChatGPT iOS: el chat se desplaza a la derecha y el menú queda debajo.
import { Drawer } from 'expo-router/drawer';
import { useWindowDimensions } from 'react-native';
import { MenuLateral } from '../../../componentes/MenuLateral';
import { useColores } from '../../../lib/tema';

export default function MenuLayout() {
  const c = useColores();
  const { width } = useWindowDimensions();
  const ancho = Math.min(300, Math.round(width * 0.8));

  return (
    <Drawer
      drawerContent={(props) => <MenuLateral {...props} />}
      screenOptions={{
        headerShown: false,
        drawerType: 'slide',
        drawerStyle: { width: ancho, backgroundColor: c.hoja },
        sceneStyle: { backgroundColor: c.hoja },
        overlayColor: 'transparent',
        overlayAccessibilityLabel: 'Cerrar menú',
        swipeEdgeWidth: 40,
      }}
    >
      <Drawer.Screen name="index" />
    </Drawer>
  );
}
