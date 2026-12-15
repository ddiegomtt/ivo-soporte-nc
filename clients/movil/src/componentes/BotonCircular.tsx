// Botón circular flotante de 44 pt sobre Vidrio (Liquid Glass o respaldo sólido).
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import { Pressable, StyleSheet, View } from 'react-native';
import { useColores } from '../lib/tema';
import { Icono } from './Icono';
import { useReducirMovimiento, Vidrio } from './Vidrio';

export function BotonCircular({
  ios,
  md,
  etiqueta,
  onPress,
  punto = false,
  deshabilitado = false,
}: {
  ios: SFSymbol;
  md: AndroidSymbol;
  etiqueta: string;
  onPress: () => void;
  punto?: boolean;
  deshabilitado?: boolean;
}) {
  const c = useColores();
  const reducir = useReducirMovimiento();

  return (
    <Pressable
      onPress={onPress}
      disabled={deshabilitado}
      accessibilityRole="button"
      accessibilityLabel={etiqueta}
      style={({ pressed }) => [
        e.envoltura,
        deshabilitado && { opacity: 0.45 },
        pressed && !reducir && { transform: [{ scale: 0.96 }] },
      ]}
    >
      <Vidrio interactivo style={e.circulo}>
        <Icono ios={ios} md={md} color={c.texto} size={20} />
      </Vidrio>
      {punto && <View style={[e.punto, { backgroundColor: c.error, borderColor: c.hoja }]} />}
    </Pressable>
  );
}

const e = StyleSheet.create({
  envoltura: { width: 44, height: 44 },
  circulo: { width: 44, height: 44, borderRadius: 22, alignItems: 'center', justifyContent: 'center' },
  punto: {
    position: 'absolute',
    top: 2,
    right: 2,
    width: 10,
    height: 10,
    borderRadius: 5,
    borderWidth: 1.5,
  },
});
