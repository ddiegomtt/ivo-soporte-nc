// Cuatro sugerencias rápidas del chat vacío, pegadas sobre la barra de escritura. Desaparecen tras el primer mensaje.
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useColores } from '../lib/tema';
import { Icono } from './Icono';

export type AccionSugerencia = 'etiqueta' | 'pendientes' | 'recordar' | 'buscar';

const ITEMS: { id: AccionSugerencia; texto: string; ios: SFSymbol; md: AndroidSymbol }[] = [
  { id: 'etiqueta', texto: 'Leer la etiqueta de un equipo', ios: 'barcode.viewfinder', md: 'qr_code_scanner' },
  { id: 'pendientes', texto: 'Ver mis pendientes', ios: 'checklist', md: 'checklist' },
  { id: 'recordar', texto: 'Recordarme algo', ios: 'bell', md: 'notifications' },
  { id: 'buscar', texto: 'Buscar un equipo', ios: 'magnifyingglass', md: 'search' },
];

export function SugerenciasInicio({ onElegir }: { onElegir: (accion: AccionSugerencia) => void }) {
  const c = useColores();

  return (
    <View style={e.cont}>
      {ITEMS.map((it) => (
        <Pressable
          key={it.id}
          onPress={() => onElegir(it.id)}
          accessibilityRole="button"
          accessibilityLabel={it.texto}
          style={({ pressed }) => [e.fila, pressed && { backgroundColor: c.separador }]}
        >
          <Icono ios={it.ios} md={it.md} color={c.nota} size={20} />
          <Text style={[e.texto, { color: c.nota }]} numberOfLines={2}>
            {it.texto}
          </Text>
        </Pressable>
      ))}
    </View>
  );
}

const e = StyleSheet.create({
  cont: { paddingHorizontal: 16, paddingBottom: 8, gap: 2 },
  fila: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 14,
    minHeight: 44,
    paddingHorizontal: 8,
    paddingVertical: 8,
    borderRadius: 12,
  },
  texto: { fontSize: 16, lineHeight: 21, flex: 1 },
});
