import { Stack } from 'expo-router';
import { opcionesPila } from '../../../lib/pila';
import { useColores } from '../../../lib/tema';

export default function PilaChat() {
  const c = useColores();
  return (
    <Stack screenOptions={{ ...opcionesPila(c), contentStyle: { backgroundColor: c.hoja } }}>
      <Stack.Screen name="index" options={{ title: 'IVO' }} />
    </Stack>
  );
}
