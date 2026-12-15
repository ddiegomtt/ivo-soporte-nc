// Agenda y recordatorios: lee agenda.eventos y agenda.recordatorios desde GET /v1/panel.
import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { Alert, RefreshControl, ScrollView, View } from 'react-native';
import { Encabezado, TituloGrande, useEspacioEncabezado } from '../../componentes/Encabezado';
import { Fila, Grupo, Vacio } from '../../componentes/Grupo';
import { useSesion } from '../../lib/sesion';
import { useColores } from '../../lib/tema';

export default function Agenda() {
  const c = useColores();
  const espacio = useEspacioEncabezado();
  const { api } = useSesion();
  const [datos, setDatos] = useState<any>(null);
  const [error, setError] = useState('');
  const [cargando, setCargando] = useState(false);

  const cargar = useCallback(async () => {
    if (!api) return;
    setCargando(true);
    try {
      setDatos(await api.get('/v1/panel'));
      setError('');
    } catch (e: any) {
      setError(e.message);
    } finally {
      setCargando(false);
    }
  }, [api]);

  useFocusEffect(
    useCallback(() => {
      cargar();
    }, [cargar]),
  );

  const eliminarRecordatorio = (r: any) => {
    Alert.alert('¿Borrar este recordatorio?', r.texto, [
      { text: 'Cancelar', style: 'cancel' },
      {
        text: 'Borrar',
        style: 'destructive',
        onPress: async () => {
          try {
            await api!.del(`/v1/recordatorios/${encodeURIComponent(String(r.id))}`);
            cargar();
          } catch (e: any) {
            Alert.alert('No se borró', e.message);
          }
        },
      },
    ]);
  };

  const eventos: any[] = datos?.agenda?.eventos ?? [];
  const recs: any[] = datos?.agenda?.recordatorios ?? [];
  const vacio = datos && eventos.length === 0 && recs.length === 0;

  return (
    <View style={{ flex: 1, backgroundColor: c.fondo }}>
      <Encabezado />
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingTop: espacio, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={cargando} onRefresh={cargar} />}
      >
        <TituloGrande texto="Agenda" />

        {!!error && (
          <Grupo>
            <Fila titulo="No pude cargar la Agenda" sub={error} color={c.error} onPress={cargar} />
          </Grupo>
        )}

        {vacio && (
          <Grupo>
            <Vacio texto="No hay nada agendado." />
          </Grupo>
        )}

        {eventos.length > 0 && (
          <Grupo titulo="Próximos eventos">
            {eventos.map((ev) => (
              <Fila
                key={'e' + ev.id}
                titulo={ev.titulo}
                sub={`${ev.fecha}${ev.hora ? ' ' + ev.hora : ''}`}
              />
            ))}
          </Grupo>
        )}

        {recs.length > 0 && (
          <Grupo titulo="Recordatorios" pie="Toca un recordatorio si quieres borrarlo.">
            {recs.map((r) => (
              <Fila
                key={'r' + r.id}
                titulo={r.texto}
                sub={String(r.cuando).replace('T', ' ').slice(0, 16)}
                onPress={() => eliminarRecordatorio(r)}
              />
            ))}
          </Grupo>
        )}
      </ScrollView>
    </View>
  );
}
