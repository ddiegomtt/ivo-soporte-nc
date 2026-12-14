import { Stack } from 'expo-router';
import { opcionesPila } from '../../../lib/pila';
import { useColores } from '../../../lib/tema';

export default function PilaAjustes() {
  const c = useColores();
  return (
    <Stack screenOptions={opcionesPila(c)}>
      <Stack.Screen name="index" options={{ title: 'Ajustes', headerLargeTitle: true }} />
    </Stack>
  );
}
