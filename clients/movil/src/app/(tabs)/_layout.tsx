import { NativeTabs } from 'expo-router/native-tabs';
import { router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { useAvisos } from '../../lib/avisos';
import { useSesion } from '../../lib/sesion';
import { useColores } from '../../lib/tema';

export default function Pestanas() {
  const c = useColores();
  const { api, yo } = useSesion();
  const [pendientes, setPendientes] = useState(0);
  const ofrecido = useRef(false);
  useAvisos();

  // Quien entra con contraseña debe tener 2FA: se ofrece una vez al abrir la app
  useEffect(() => {
    if (yo?.configurar_2fa && !ofrecido.current) {
      ofrecido.current = true;
      router.push('/dos-pasos');
    }
  }, [yo]);

  // Insignia del Panel: lo que espera aprobación + urgentes
  useEffect(() => {
    if (!api) return;
    const cargar = () =>
      api
        .get('/v1/panel')
        .then((p) => setPendientes((p?.aprobar?.length ?? 0) + (p?.tiempos?.urgentes ?? 0)))
        .catch(() => {});
    cargar();
    const id = setInterval(cargar, 60000);
    return () => clearInterval(id);
  }, [api]);

  return (
    <NativeTabs tintColor={c.ico}>
      <NativeTabs.Trigger name="(chat)">
        <NativeTabs.Trigger.Label>Chat</NativeTabs.Trigger.Label>
        <NativeTabs.Trigger.Icon sf={{ default: 'bubble.left', selected: 'bubble.left.fill' }} md="chat" />
      </NativeTabs.Trigger>
      <NativeTabs.Trigger name="panel">
        <NativeTabs.Trigger.Label>Panel</NativeTabs.Trigger.Label>
        <NativeTabs.Trigger.Icon sf={{ default: 'tray', selected: 'tray.fill' }} md="inbox" />
        <NativeTabs.Trigger.Badge hidden={!pendientes}>{String(pendientes)}</NativeTabs.Trigger.Badge>
      </NativeTabs.Trigger>
      <NativeTabs.Trigger name="ajustes">
        <NativeTabs.Trigger.Label>Ajustes</NativeTabs.Trigger.Label>
        <NativeTabs.Trigger.Icon sf={{ default: 'gearshape', selected: 'gearshape.fill' }} md="settings" />
      </NativeTabs.Trigger>
    </NativeTabs>
  );
}
