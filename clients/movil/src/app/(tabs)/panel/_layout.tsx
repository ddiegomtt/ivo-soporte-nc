import { Stack } from 'expo-router';
import { opcionesPila } from '../../../lib/pila';
import { useColores } from '../../../lib/tema';

export default function PilaPanel() {
  const c = useColores();
  return (
    <Stack screenOptions={opcionesPila(c)}>
      <Stack.Screen name="index" options={{ title: 'Panel', headerLargeTitle: true }} />
      <Stack.Screen name="caso/[id]" options={{ title: '' }} />
    </Stack>
  );
}
