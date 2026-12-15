// Panel: lo que necesita atención hoy, agrupado. Tocar un pendiente abre su detalle en /caso/[id].
import { router, useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { Alert, RefreshControl, ScrollView, StyleSheet, Text, View } from 'react-native';
import { Encabezado, TituloGrande, useEspacioEncabezado } from '../../componentes/Encabezado';
import { Fila, Grupo, Vacio } from '../../componentes/Grupo';
import { pedirTexto } from '../../componentes/Pedir';
import { useContador } from '../../lib/contador';
import { useSesion } from '../../lib/sesion';
import { Colores, useColores } from '../../lib/tema';
import { hace, TIPOS } from '../../lib/textos';

type Caso = {
  id: string;
  tipo: string;
  titulo: string;
  solicitante?: string;
  prioridad: string;
  asignado_a?: string;
  horas?: number;
};

function colorEdad(c: Colores, h?: number) {
  return h == null ? c.nota : h < 24 ? c.ok : h < 48 ? c.aviso : c.error;
}

export default function Panel() {
  const c = useColores();
  const espacio = useEspacioEncabezado();
  const { api, yo } = useSesion();
  const { refrescar } = useContador();
  const [datos, setDatos] = useState<any>(null);
  const [error, setError] = useState('');
  const [cargando, setCargando] = useState(false);

  const cargar = useCallback(async () => {
    if (!api) return;
    setCargando(true);
    try {
      setDatos(await api.get('/v1/panel'));
      setError('');
      refrescar().catch(() => {});
    } catch (e: any) {
      setError(e.message);
    } finally {
      setCargando(false);
    }
  }, [api, refrescar]);

  useFocusEffect(
    useCallback(() => {
      cargar();
    }, [cargar]),
  );

  const decidir = (s: any) => {
    const h8 = String(s.payload_hash || '').slice(0, 8);
    const titulo = `${TIPOS[s.accion] ?? s.accion} · ${s.solicitante}`;
    Alert.alert(titulo, `Nada se ejecuta sin tu aprobación. Hash ${h8}.`, [
      {
        text: 'Aprobar…',
        onPress: async () => {
          const x = await pedirTexto({
            titulo: 'Aprobar solicitud',
            nota: `Escribe los 8 primeros caracteres del hash para confirmar (${h8}).`,
            placeholder: h8,
            boton: 'Aprobar',
          });
          if (!x) return;
          try {
            await api!.post(`/v1/solicitudes/${s.id}/decision`, { aprobar: true, hash_prefix: x });
            cargar();
          } catch (e: any) {
            Alert.alert('No se aprobó', e.message);
          }
        },
      },
      {
        text: 'Rechazar…',
        style: 'destructive',
        onPress: async () => {
          const m = await pedirTexto({ titulo: 'Rechazar solicitud', nota: 'Motivo del rechazo', boton: 'Rechazar', destructivo: true });
          if (!m) return;
          try {
            await api!.post(`/v1/solicitudes/${s.id}/decision`, { aprobar: false, hash_prefix: h8, motivo: m });
            cargar();
          } catch (e: any) {
            Alert.alert('No se rechazó', e.message);
          }
        },
      },
      { text: 'Cancelar', style: 'cancel' },
    ]);
  };

  const t = datos?.tiempos ?? {};
  const pend: Caso[] = datos?.pendientes ?? [];
  const yoU = (yo?.usuario ?? '').toLowerCase();
  const urgentes = pend.filter((x) => x.prioridad === 'urgente' || x.prioridad === 'alta');
  const resto = pend.filter((x) => !urgentes.includes(x));
  const mios = resto.filter((x) => (x.asignado_a ?? '').toLowerCase() === yoU);
  const sinAsignar = resto.filter((x) => !x.asignado_a);
  const otros = resto.filter((x) => x.asignado_a && (x.asignado_a ?? '').toLowerCase() !== yoU);
  const aprobar: any[] = datos?.aprobar ?? [];
  const totalAgenda = (datos?.agenda?.eventos?.length ?? 0) + (datos?.agenda?.recordatorios?.length ?? 0);
  const libres = datos?.por_asignar?.equipos_total ?? 0;

  const filaCaso = (x: Caso) => (
    <Fila
      key={x.id}
      titulo={x.titulo}
      sub={[TIPOS[x.tipo] ?? x.tipo, x.solicitante, hace(x.horas)].filter(Boolean).join(' · ')}
      izquierda={<View style={[e.punto, { backgroundColor: colorEdad(c, x.horas) }]} />}
      flecha
      onPress={() => router.push({ pathname: '/caso/[id]', params: { id: x.id } })}
    />
  );

  return (
    <View style={{ flex: 1, backgroundColor: c.fondo }}>
      <Encabezado />
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingTop: espacio, paddingBottom: 32 }}
        refreshControl={<RefreshControl refreshing={cargando} onRefresh={cargar} />}
      >
        <TituloGrande texto="Panel" />

        {!!error && (
          <Grupo>
            <Fila titulo="No pude cargar el Panel" sub={error} color={c.error} onPress={cargar} />
          </Grupo>
        )}

        {datos && (
          <View style={[e.cifras, { backgroundColor: c.tarjeta }]}>
            <Cifra n={t.abiertos} etq="Abiertos" c={c} />
            <Cifra n={t.urgentes} etq="Urgentes" c={c} color={t.urgentes ? c.error : undefined} />
            <Cifra n={t.mas_48h} etq="Más de 48 h" c={c} color={t.mas_48h ? c.aviso : undefined} />
            <Cifra n={t.hechos_hoy} etq="Hechos hoy" c={c} />
          </View>
        )}

        {yo?.aprobador && aprobar.length > 0 && (
          <Grupo titulo="Por aprobar" pie="Nada se ejecuta sin tu aprobación.">
            {aprobar.map((s) => (
              <Fila
                key={s.id}
                titulo={`${TIPOS[s.accion] ?? s.accion} · ${s.solicitante}`}
                sub={`${s.id} · ${hace(s.horas)} · hash ${String(s.payload_hash).slice(0, 8)}`}
                onPress={() => decidir(s)}
              />
            ))}
          </Grupo>
        )}

        {datos && pend.length === 0 && (
          <Grupo>
            <Vacio texto="Todo al día. No hay pendientes abiertos." />
          </Grupo>
        )}
        {urgentes.length > 0 && <Grupo titulo="Urgentes">{urgentes.map(filaCaso)}</Grupo>}
        {mios.length > 0 && <Grupo titulo="Asignados a ti">{mios.map(filaCaso)}</Grupo>}
        {sinAsignar.length > 0 && <Grupo titulo="Sin asignar">{sinAsignar.map(filaCaso)}</Grupo>}
        {otros.length > 0 && <Grupo titulo="Del resto del equipo">{otros.map(filaCaso)}</Grupo>}

        {datos && (
          <Grupo>
            <Fila
              titulo="Ver agenda y recordatorios"
              derecha={totalAgenda > 0 ? <Text style={[e.valor, { color: c.nota }]}>{totalAgenda}</Text> : undefined}
              flecha
              onPress={() => router.push('/agenda')}
            />
          </Grupo>
        )}

        {datos && (
          <Grupo pie="Equipos en bodega listos para asignar, según el inventario.">
            <Fila titulo="Equipos disponibles" derecha={<Text style={[e.valor, { color: c.nota }]}>{libres}</Text>} />
          </Grupo>
        )}
      </ScrollView>
    </View>
  );
}

function Cifra({ n, etq, c, color }: { n?: number; etq: string; c: Colores; color?: string }) {
  return (
    <View style={e.cifra} accessible accessibilityLabel={`${etq}: ${n ?? 0}`}>
      <Text style={[e.cifraN, { color: color ?? c.texto }]}>{n ?? 0}</Text>
      <Text style={[e.cifraEtq, { color: c.nota }]} numberOfLines={1}>
        {etq}
      </Text>
    </View>
  );
}

const e = StyleSheet.create({
  cifras: { flexDirection: 'row', marginHorizontal: 16, marginBottom: 22, borderRadius: 14, paddingVertical: 14 },
  cifra: { flex: 1, alignItems: 'center', gap: 2 },
  cifraN: { fontSize: 22, fontWeight: '600', fontVariant: ['tabular-nums'] },
  cifraEtq: { fontSize: 12 },
  punto: { width: 8, height: 8, borderRadius: 4 },
  valor: { fontSize: 16, fontVariant: ['tabular-nums'] },
});
