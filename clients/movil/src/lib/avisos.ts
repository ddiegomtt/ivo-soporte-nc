// Avisos de IVO en el celular:
// - Con la app abierta: consulta /v1/notificaciones cada 20 s y muestra cada aviso nuevo como notificación local.
// - Con la app cerrada: push nativo (APNs/FCM vía el servicio de Expo). Se registra el token en /v1/push/expo.
//   Necesita el projectId de EAS (eas init) y, en iPhone, la cuenta Apple Developer. Sin eso queda solo lo primero.
import Constants from 'expo-constants';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect, useRef } from 'react';
import { AppState, Platform } from 'react-native';
import { useSesion } from './sesion';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

async function permiso(): Promise<boolean> {
  if (Platform.OS === 'web') return false;
  const actual = await Notifications.getPermissionsAsync();
  if (actual.granted) return true;
  if (!actual.canAskAgain) return false;
  return (await Notifications.requestPermissionsAsync()).granted;
}

function projectId(): string | undefined {
  return (Constants.expoConfig?.extra as any)?.eas?.projectId ?? (Constants as any).easConfig?.projectId;
}

let pushActivo = false; // con push nativo, el servidor ya avisa: la consulta solo avanza el contador

export function useAvisos() {
  const { api } = useSesion();
  const ultimo = useRef<number | null>(null);

  // Push nativo: registrar el token de este celular (si hay projectId de EAS)
  useEffect(() => {
    if (!api || Platform.OS === 'web') return;
    (async () => {
      if (!(await permiso())) return;
      if (Platform.OS === 'android') {
        await Notifications.setNotificationChannelAsync('avisos', {
          name: 'Avisos de IVO',
          importance: Notifications.AndroidImportance.HIGH,
        });
      }
      const pid = projectId();
      if (!pid) return;
      const t = await Notifications.getExpoPushTokenAsync({ projectId: pid });
      await api.post('/v1/push/expo', { token: t.data, plataforma: Platform.OS });
      pushActivo = true;
    })().catch(() => {});
  }, [api]);

  // Tocar un aviso abre el Panel
  useEffect(() => {
    const s = Notifications.addNotificationResponseReceivedListener(() => router.navigate('/panel'));
    return () => s.remove();
  }, []);

  // App abierta: consulta periódica
  useEffect(() => {
    if (!api) return;
    let vivo = true;
    const revisar = async () => {
      try {
        const desde = ultimo.current ?? 0;
        const r = await api.get(`/v1/notificaciones?desde=${desde}`);
        if (!vivo) return;
        if (ultimo.current === null) {
          ultimo.current = r.ultimo; // primera vez: solo lo nuevo desde ahora
          return;
        }
        for (const it of r.items ?? []) {
          ultimo.current = Math.max(ultimo.current ?? 0, it.id);
          if (Platform.OS !== 'web' && !pushActivo)
            await Notifications.scheduleNotificationAsync({
              content: { title: it.titulo, body: it.cuerpo || undefined, data: { caso_id: it.caso_id } },
              trigger: Platform.OS === 'android' ? { channelId: 'avisos' } : null,
            });
        }
      } catch {}
    };
    revisar();
    let id = setInterval(revisar, 20000);
    const sub = AppState.addEventListener('change', (st) => {
      clearInterval(id);
      if (st === 'active') {
        revisar();
        id = setInterval(revisar, 20000);
      }
    });
    return () => {
      vivo = false;
      clearInterval(id);
      sub.remove();
    };
  }, [api]);
}
