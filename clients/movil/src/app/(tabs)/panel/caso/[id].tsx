// Detalle de un caso (pantalla empujada desde el Panel). Acción principal «Hecho» en la barra;
// las demás en su grupo; «Descartar» pide confirmación.
import { router, Stack, useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Alert, Pressable, ScrollView, StyleSheet, Text } from 'react-native';
import { Fila, Grupo } from '../../../../componentes/Grupo';
import { pedirTexto } from '../../../../componentes/Pedir';
import { useSesion } from '../../../../lib/sesion';
import { useColores } from '../../../../lib/tema';
import { corto, ESTADOS, TIPOS } from '../../../../lib/textos';

export default function Caso() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const c = useColores();
  const { api, yo } = useSesion();
  const [caso, setCaso] = useState<any>(null);
  const [error, setError] = useState('');
  const [ocupado, setOcupado] = useState(false);

  const cargar = useCallback(async () => {
    try {
      setCaso(await api!.get(`/v1/casos/${encodeURIComponent(id)}`));
      setError('');
    } catch (e: any) {
      setError(e.message);
    }
  }, [api, id]);

  useEffect(() => {
    cargar();
  }, [cargar]);

  const cambiar = async (cuerpo: object, volver = false) => {
    setOcupado(true);
    try {
      await api!.patch(`/v1/casos/${encodeURIComponent(id)}`, cuerpo);
      if (volver) router.back();
      else await cargar();
    } catch (e: any) {
      Alert.alert('No se guardó', e.message);
    } finally {
      setOcupado(false);
    }
  };

  const nota = async () => {
    const n = await pedirTexto({ titulo: 'Agregar nota', nota: 'Queda en el registro del caso.', boton: 'Agregar' });
    if (n) cambiar({ nota: n });
  };

  const ticket = async () => {
    setOcupado(true);
    try {
      const r = await api!.post(`/v1/casos/${encodeURIComponent(id)}/ticket-respaldo`);
      Alert.alert('Ticket de respaldo', `${r.id} · hash ${String(r.payload_hash).slice(0, 8)}\nQueda en «Por aprobar». Nada se ejecuta sin tu aprobación.`);
    } catch (e: any) {
      Alert.alert('No se creó', e.message);
    } finally {
      setOcupado(false);
    }
  };

  const descartar = () =>
    Alert.alert('¿Descartar este caso?', 'Sale de pendientes.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Descartar', style: 'destructive', onPress: () => cambiar({ estado: 'descartado' }, true) },
    ]);

  const abierto = caso && !['hecho', 'descartado'].includes(caso.estado);
  const esMio = caso && (caso.asignado_a ?? '').toLowerCase() === (yo?.usuario ?? '').toLowerCase();

  return (
    <ScrollView contentInsetAdjustmentBehavior="automatic" style={{ backgroundColor: c.fondo }} contentContainerStyle={{ paddingBottom: 32 }}>
      <Stack.Screen
        options={{
          title: caso ? TIPOS[caso.tipo] ?? caso.tipo : '',
          headerRight: abierto
            ? () => (
                <Pressable
                  disabled={ocupado}
                  onPress={() => cambiar({ estado: 'hecho' }, true)}
                  hitSlop={8}
                  accessibilityRole="button"
                  style={{ paddingHorizontal: 6 }}
                >
                  <Text style={{ color: c.ico, fontSize: 17, fontWeight: '600', opacity: ocupado ? 0.4 : 1 }}>Hecho</Text>
                </Pressable>
              )
            : undefined,
        }}
      />
      {!caso && !error && <ActivityIndicator style={{ marginTop: 40 }} color={c.nota} />}
      {!!error && (
        <Grupo>
          <Fila titulo="No pude abrir el caso" sub={error} color={c.error} onPress={cargar} />
        </Grupo>
      )}
      {caso && (
        <>
          <Text style={[e.titulo, { color: c.texto }]} selectable>
            {caso.titulo}
          </Text>
          <Grupo>
            <Fila titulo="Estado" derecha={<Valor t={ESTADOS[caso.estado] ?? caso.estado} />} />
            <Fila titulo="Prioridad" derecha={<Valor t={caso.prioridad.charAt(0).toUpperCase() + caso.prioridad.slice(1)} />} />
            {!!caso.solicitante && <Fila titulo="Solicitante" derecha={<Valor t={caso.solicitante} />} />}
            <Fila titulo="Asignado a" derecha={<Valor t={caso.asignado_a ? caso.asignado_a.split('@')[0] : 'Sin asignar'} />} />
            {!!caso.ticket_ref && <Fila titulo="Ticket Aranda" derecha={<Valor t={caso.ticket_ref} />} />}
            <Fila titulo="Creado" derecha={<Valor t={corto(caso.creado_en)} />} />
          </Grupo>

          {!!caso.detalle && (
            <Grupo titulo="Detalle">
              <Text style={[e.detalle, { color: c.texto }]} selectable>
                {caso.detalle}
              </Text>
            </Grupo>
          )}

          {abierto && (
            <Grupo titulo="Acciones">
              {!esMio && <Fila titulo="Tomar el caso" color={c.ico} onPress={() => cambiar({ estado: 'en_curso', asignado_a: yo?.usuario })} />}
              {caso.estado !== 'esperando' && <Fila titulo="Poner en espera" color={c.ico} onPress={() => cambiar({ estado: 'esperando' })} />}
              <Fila titulo="Agregar nota" color={c.ico} onPress={nota} />
              <Fila titulo="Crear ticket de respaldo" color={c.ico} onPress={ticket} />
              <Fila titulo="Descartar caso" color={c.error} onPress={descartar} />
            </Grupo>
          )}

          {caso.eventos?.length > 0 && (
            <Grupo titulo="Historial">
              {[...caso.eventos]
                .reverse()
                .slice(0, 10)
                .map((ev: any, i: number) => (
                  <Fila
                    key={i}
                    titulo={[ev.evento, ev.detalle].filter(Boolean).join(' ')}
                    sub={`${corto(ev.ts)} · ${String(ev.usuario || '').split('@')[0]}`}
                  />
                ))}
            </Grupo>
          )}
        </>
      )}
    </ScrollView>
  );

  function Valor({ t }: { t: string }) {
    return (
      <Text style={{ color: c.nota, fontSize: 16, maxWidth: 200 }} numberOfLines={1}>
        {t}
      </Text>
    );
  }
}

const e = StyleSheet.create({
  titulo: { fontSize: 22, fontWeight: '700', marginHorizontal: 20, marginTop: 8, marginBottom: 16 },
  detalle: { fontSize: 15, lineHeight: 21, padding: 16 },
});
