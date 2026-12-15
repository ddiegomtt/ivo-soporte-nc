// Menú lateral estilo ChatGPT iOS: hoja sólida `hoja`, sin lista de chats ni proyectos.
import type { DrawerContentComponentProps } from 'expo-router/drawer';
import { router } from 'expo-router';
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import { Image, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useContador } from '../lib/contador';
import { useConversacion } from '../lib/conversacion';
import { useSesion } from '../lib/sesion';
import { useColores } from '../lib/tema';
import { BotonCircular } from './BotonCircular';
import { Icono } from './Icono';
import { useReducirMovimiento } from './Vidrio';

function inicialesDe(nombre?: string, usuario?: string): string {
  const fuente = (nombre || usuario || 'IV').trim();
  const partes = fuente.split(/[\s.@_-]+/).filter(Boolean);
  if (partes.length >= 2) return (partes[0][0] + partes[1][0]).toUpperCase();
  return fuente.slice(0, 2).toUpperCase();
}

export function MenuLateral({ navigation }: DrawerContentComponentProps) {
  const c = useColores();
  const ins = useSafeAreaInsets();
  const reducir = useReducirMovimiento();
  const { prefs, sesion } = useSesion();
  const { pendientes } = useContador();
  const { nueva } = useConversacion();

  const ir = (ruta: '/panel' | '/agenda' | '/ajustes') => {
    navigation.closeDrawer();
    router.push(ruta);
  };

  const iniciarNueva = () => {
    nueva();
    navigation.closeDrawer();
  };

  const ini = inicialesDe(prefs?.nombre_cuenta, sesion?.usuario);

  return (
    <View style={[e.raiz, { backgroundColor: c.hoja, paddingTop: ins.top + 8, paddingBottom: Math.max(ins.bottom, 12) + 8 }]}>
      <View style={e.cabecera}>
        <View style={e.marca}>
          <Image source={require('../../assets/icon.png')} style={e.logo} accessibilityIgnoresInvertColors />
          <Text style={[e.titulo, { color: c.texto }]} accessibilityRole="header">
            IVO
          </Text>
        </View>
        <BotonCircular ios="xmark" md="close" etiqueta="Cerrar menú" onPress={() => navigation.closeDrawer()} />
      </View>

      <ScrollView contentContainerStyle={e.lista} showsVerticalScrollIndicator={false}>
        <FilaMenu
          titulo="Panel"
          ios="tray"
          md="inbox"
          insignia={pendientes}
          etiquetaAccesible={pendientes > 0 ? `Panel, ${pendientes} pendientes` : 'Panel'}
          onPress={() => ir('/panel')}
        />
        <FilaMenu
          titulo="Agenda y recordatorios"
          ios="calendar"
          md="calendar_month"
          onPress={() => ir('/agenda')}
        />
        <FilaMenu
          titulo="Configuración"
          ios="gearshape"
          md="settings"
          onPress={() => ir('/ajustes')}
        />
      </ScrollView>

      <View style={e.pie}>
        <Pressable
          onPress={iniciarNueva}
          accessibilityRole="button"
          accessibilityLabel="Nueva conversación"
          style={({ pressed }) => [
            e.nueva,
            { backgroundColor: c.boton },
            pressed && !reducir && { transform: [{ scale: 0.96 }] },
          ]}
        >
          <Icono ios="square.and.pencil" md="edit_square" color="#fff" size={18} />
          <Text style={e.nuevaTx} numberOfLines={1}>
            Nueva conversación
          </Text>
        </Pressable>

        <Pressable
          onPress={() => ir('/ajustes')}
          accessibilityRole="button"
          accessibilityLabel="Configuración de cuenta"
          style={({ pressed }) => [
            e.avatar,
            { backgroundColor: c.tile },
            pressed && !reducir && { transform: [{ scale: 0.96 }] },
          ]}
        >
          <Text style={[e.avatarTx, { color: c.ico }]}>{ini}</Text>
        </Pressable>
      </View>
    </View>
  );
}

function FilaMenu({
  titulo,
  ios,
  md,
  insignia = 0,
  etiquetaAccesible,
  onPress,
}: {
  titulo: string;
  ios: SFSymbol;
  md: AndroidSymbol;
  insignia?: number;
  etiquetaAccesible?: string;
  onPress: () => void;
}) {
  const c = useColores();
  return (
    <Pressable
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={etiquetaAccesible ?? titulo}
      style={({ pressed }) => [e.fila, pressed && { backgroundColor: c.separador }]}
    >
      <Icono ios={ios} md={md} color={c.texto} size={22} />
      <Text style={[e.filaTx, { color: c.texto }]} numberOfLines={2}>
        {titulo}
      </Text>
      {insignia > 0 && (
        <View style={[e.insignia, { backgroundColor: c.error }]}>
          <Text style={e.insigniaTx}>{insignia}</Text>
        </View>
      )}
    </Pressable>
  );
}

const e = StyleSheet.create({
  raiz: { flex: 1, paddingHorizontal: 16 },
  cabecera: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 24 },
  marca: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  logo: { width: 28, height: 28, borderRadius: 14 },
  titulo: { fontSize: 28, lineHeight: 34, fontWeight: '700' },
  lista: { gap: 4, paddingBottom: 16 },
  fila: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 16,
    minHeight: 52,
    paddingHorizontal: 10,
    paddingVertical: 10,
    borderRadius: 12,
  },
  filaTx: { fontSize: 20, lineHeight: 25, fontWeight: '400', flex: 1 },
  insignia: {
    minWidth: 24,
    height: 24,
    borderRadius: 12,
    paddingHorizontal: 7,
    alignItems: 'center',
    justifyContent: 'center',
  },
  insigniaTx: { color: '#fff', fontSize: 13, fontWeight: '600', fontVariant: ['tabular-nums'] },
  pie: { flexDirection: 'row', alignItems: 'center', gap: 12, paddingTop: 12 },
  nueva: {
    flex: 1,
    height: 52,
    borderRadius: 26,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    paddingHorizontal: 16,
  },
  nuevaTx: { color: '#fff', fontSize: 16, fontWeight: '600' },
  avatar: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  avatarTx: { fontSize: 15, fontWeight: '700' },
});
