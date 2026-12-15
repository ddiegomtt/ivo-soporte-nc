// Encabezado para pantallas secundarias: botón atrás flotante en Liquid Glass + título grande en el contenido.
import { router } from 'expo-router';
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import { ReactNode } from 'react';
import { StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useColores } from '../lib/tema';
import { BotonCircular } from './BotonCircular';

export function useEspacioEncabezado(): number {
  const ins = useSafeAreaInsets();
  return ins.top + 60;
}

export function Encabezado({
  derecha,
  alVolver,
  etiquetaVolver = 'Volver',
  iconoVolver,
}: {
  derecha?: ReactNode;
  alVolver?: () => void;
  etiquetaVolver?: string;
  iconoVolver?: { ios: SFSymbol; md: AndroidSymbol };
}) {
  const ins = useSafeAreaInsets();
  const volver = alVolver ?? (() => router.back());

  return (
    <View pointerEvents="box-none" style={[e.barra, { top: ins.top + 8 }]}>
      <BotonCircular
        ios={iconoVolver?.ios ?? 'chevron.left'}
        md={iconoVolver?.md ?? 'arrow_back'}
        etiqueta={etiquetaVolver}
        onPress={volver}
      />
      <View pointerEvents="box-none">{derecha}</View>
    </View>
  );
}

export function TituloGrande({ texto }: { texto: string }) {
  const c = useColores();
  return (
    <Text style={[e.titulo, { color: c.texto }]} accessibilityRole="header">
      {texto}
    </Text>
  );
}

const e = StyleSheet.create({
  barra: {
    position: 'absolute',
    left: 16,
    right: 16,
    zIndex: 20,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  titulo: {
    fontSize: 34,
    lineHeight: 41,
    fontWeight: '700',
    marginHorizontal: 16,
    marginBottom: 16,
  },
});
