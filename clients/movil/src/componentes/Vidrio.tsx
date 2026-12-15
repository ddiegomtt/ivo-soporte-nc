// Contenedor con Liquid Glass en iOS 26/27 y respaldo sólido en Android, web, iOS < 26 o «Reducir transparencia».
import { GlassContainer, GlassView, isLiquidGlassAvailable } from 'expo-glass-effect';
import { ReactNode, useEffect, useState } from 'react';
import { AccessibilityInfo, Platform, StyleProp, StyleSheet, View, ViewStyle } from 'react-native';
import { useColores } from '../lib/tema';

let soportaVidrioCache: boolean | null = null;

export function useVidrioActivo(): boolean {
  const [reducir, setReducir] = useState(false);

  useEffect(() => {
    let vivo = true;
    AccessibilityInfo.isReduceTransparencyEnabled()
      .then((v) => {
        if (vivo) setReducir(v);
      })
      .catch(() => {});
    const sub = AccessibilityInfo.addEventListener('reduceTransparencyChanged', setReducir);
    return () => {
      vivo = false;
      sub.remove();
    };
  }, []);

  if (Platform.OS !== 'ios') return false;
  if (soportaVidrioCache === null) {
    try {
      soportaVidrioCache = isLiquidGlassAvailable();
    } catch {
      soportaVidrioCache = false;
    }
  }
  return soportaVidrioCache && !reducir;
}

export function useReducirMovimiento(): boolean {
  const [reducir, setReducir] = useState(false);

  useEffect(() => {
    let vivo = true;
    AccessibilityInfo.isReduceMotionEnabled()
      .then((v) => {
        if (vivo) setReducir(v);
      })
      .catch(() => {});
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReducir);
    return () => {
      vivo = false;
      sub.remove();
    };
  }, []);

  return reducir;
}

export function Vidrio({
  style,
  interactivo = false,
  children,
}: {
  style?: StyleProp<ViewStyle>;
  interactivo?: boolean;
  children?: ReactNode;
}) {
  const c = useColores();
  const activo = useVidrioActivo();

  if (activo) {
    return (
      <GlassView
        glassEffectStyle="regular"
        isInteractive={interactivo}
        colorScheme={c.oscuro ? 'dark' : 'light'}
        style={style}
      >
        {children}
      </GlassView>
    );
  }

  return (
    <View
      style={[
        { backgroundColor: c.chip, borderWidth: 1, borderColor: c.chipBorde },
        !c.oscuro && e.sombraClaro,
        style,
      ]}
    >
      {children}
    </View>
  );
}

export function ContenedorVidrio({
  spacing = 8,
  style,
  children,
}: {
  spacing?: number;
  style?: StyleProp<ViewStyle>;
  children?: ReactNode;
}) {
  const activo = useVidrioActivo();
  if (activo) {
    return (
      <GlassContainer spacing={spacing} style={style}>
        {children}
      </GlassContainer>
    );
  }
  return <View style={style}>{children}</View>;
}

const e = StyleSheet.create({
  sombraClaro: Platform.select({
    web: { boxShadow: '0 4px 16px rgba(0,0,0,0.08)' } as ViewStyle,
    default: {
      shadowColor: '#000',
      shadowOffset: { width: 0, height: 4 },
      shadowOpacity: 0.08,
      shadowRadius: 16,
      elevation: 3,
    },
  }),
});
