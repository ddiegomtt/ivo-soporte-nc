// Listas agrupadas al estilo de Ajustes de iOS (tarjetas redondeadas con separadores finos).
import { Children, ReactNode } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { useColores } from '../lib/tema';
import { Icono } from './Icono';

export function Grupo({ titulo, pie, children }: { titulo?: string; pie?: string; children: ReactNode }) {
  const c = useColores();
  const hijos = Children.toArray(children).filter(Boolean);
  return (
    <View style={e.grupo}>
      {!!titulo && <Text style={[e.titulo, { color: c.nota }]}>{titulo}</Text>}
      <View style={[e.tarjeta, { backgroundColor: c.tarjeta }]}>
        {hijos.map((h, i) => (
          <View key={i}>
            {i > 0 && <View style={[e.sep, { backgroundColor: c.separador }]} />}
            {h}
          </View>
        ))}
      </View>
      {!!pie && <Text style={[e.pie, { color: c.nota }]}>{pie}</Text>}
    </View>
  );
}

export function Fila({
  titulo,
  sub,
  derecha,
  onPress,
  flecha,
  color,
  izquierda,
}: {
  titulo: string;
  sub?: string;
  derecha?: ReactNode;
  onPress?: () => void;
  flecha?: boolean;
  color?: string;
  izquierda?: ReactNode;
}) {
  const c = useColores();
  return (
    <Pressable
      onPress={onPress}
      disabled={!onPress}
      style={({ pressed }) => [e.fila, pressed && { backgroundColor: c.separador }]}
      accessibilityRole={onPress ? 'button' : undefined}
    >
      {izquierda}
      <View style={{ flex: 1 }}>
        <Text style={[e.filaTitulo, { color: color ?? c.texto }]} numberOfLines={2}>
          {titulo}
        </Text>
        {!!sub && (
          <Text style={[e.filaSub, { color: c.nota }]} numberOfLines={2}>
            {sub}
          </Text>
        )}
      </View>
      {derecha}
      {flecha && <Icono ios="chevron.right" md="chevron_right" color={c.nota} size={14} />}
    </Pressable>
  );
}

export function Vacio({ texto }: { texto: string }) {
  const c = useColores();
  return <Text style={[e.vacio, { color: c.nota }]}>{texto}</Text>;
}

const e = StyleSheet.create({
  grupo: { marginHorizontal: 16, marginBottom: 22 },
  titulo: { fontSize: 13, textTransform: 'none', marginLeft: 16, marginBottom: 6 },
  tarjeta: { borderRadius: 14, overflow: 'hidden' },
  sep: { height: StyleSheet.hairlineWidth, marginLeft: 16 },
  pie: { fontSize: 12.5, lineHeight: 17, marginHorizontal: 16, marginTop: 6 },
  fila: { flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 48, paddingHorizontal: 16, paddingVertical: 10 },
  filaTitulo: { fontSize: 16 },
  filaSub: { fontSize: 13, marginTop: 2 },
  vacio: { fontSize: 15, paddingHorizontal: 16, paddingVertical: 14 },
});
