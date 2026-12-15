import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { ActivityIndicator, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { Pedir } from '../componentes/Pedir';
import { ConversacionProvider } from '../lib/conversacion';
import { SesionProvider, useSesion } from '../lib/sesion';
import { useColores } from '../lib/tema';

function Raiz() {
  const { listo, sesion } = useSesion();
  const c = useColores();
  const base = c.oscuro ? DarkTheme : DefaultTheme;
  const tema = { ...base, colors: { ...base.colors, primary: c.ico, background: c.fondo, card: c.hoja, text: c.texto } };

  if (!listo)
    return (
      <View style={{ flex: 1, alignItems: 'center', justifyContent: 'center', backgroundColor: c.hoja }}>
        <ActivityIndicator color={c.ico} />
      </View>
    );

  return (
    <ThemeProvider value={tema}>
      <StatusBar style={c.oscuro ? 'light' : 'dark'} />
      <Stack screenOptions={{ headerShown: false }}>
        <Stack.Protected guard={!!sesion}>
          <Stack.Screen name="(app)" />
          <Stack.Screen name="dos-pasos" options={{ presentation: 'modal' }} />
        </Stack.Protected>
        <Stack.Protected guard={!sesion}>
          <Stack.Screen name="entrar" />
        </Stack.Protected>
      </Stack>
      <Pedir />
    </ThemeProvider>
  );
}

export default function Layout() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <SesionProvider>
          <ConversacionProvider>
            <Raiz />
          </ConversacionProvider>
        </SesionProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}
