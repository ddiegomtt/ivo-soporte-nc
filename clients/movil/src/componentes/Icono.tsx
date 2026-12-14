// Íconos del sistema: SF Symbols en iPhone y Material Symbols en Android (y en la vista previa web).
import { SymbolView } from 'expo-symbols';
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import type { ColorValue } from 'react-native';

export function Icono({ ios, md, color, size = 20 }: { ios: SFSymbol; md: AndroidSymbol; color: ColorValue; size?: number }) {
  return <SymbolView name={{ ios, android: md, web: md }} tintColor={color} size={size} />;
}
