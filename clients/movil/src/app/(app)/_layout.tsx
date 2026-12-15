// Stack autenticado sin cabecera nativa: monta avisos, contador del Panel y aviso de 2FA pendiente.
import { router, Stack } from 'expo-router';
import { useEffect, useRef } from 'react';
import { useAvisos } from '../../lib/avisos';
import { ContadorProvider } from '../../lib/contador';
import { useSesion } from '../../lib/sesion';
import { useColores } from '../../lib/tema';

function ContenidoApp() {
  const c = useColores();
  const { yo } = useSesion();
  const ofrecido = useRef(false);

  useAvisos();

  // Quien entra con contraseña debe tener 2FA: se ofrece una vez al abrir la app
  useEffect(() => {
    if (yo?.configurar_2fa && !ofrecido.current) {
      ofrecido.current = true;
      router.push('/dos-pasos');
    }
  }, [yo]);

  return (
    <Stack
      screenOptions={{
        headerShown: false,
        gestureEnabled: true,
        contentStyle: { backgroundColor: c.fondo },
      }}
    >
      <Stack.Screen name="(menu)" options={{ contentStyle: { backgroundColor: c.hoja } }} />
      <Stack.Screen name="panel" />
      <Stack.Screen name="caso/[id]" />
      <Stack.Screen name="agenda" />
      <Stack.Screen name="ajustes" />
    </Stack>
  );
}

export default function AppLayout() {
  return (
    <ContadorProvider>
      <ContenidoApp />
    </ContadorProvider>
  );
}
