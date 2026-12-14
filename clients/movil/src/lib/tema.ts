// Colores del chat estilo «Mago» (mismos valores que app/web/chat-mago.css y el cliente WPF)
// y colores de estado del sistema de Apple, iguales en el PC y el celular.
import { useColorScheme } from 'react-native';
import { useSesion } from './sesion';

const claro = {
  oscuro: false,
  hoja: '#FFFFFF',
  fondo: '#F2F2F7', // fondo agrupado de iOS para Panel y Ajustes
  tarjeta: '#FFFFFF',
  texto: '#111114',
  nota: '#5A5F7A',
  tile: '#E9EEFC',
  ico: '#3D4FD8',
  burbuja: '#E9EEFC',
  chip: '#FFFFFF',
  chipBorde: '#D9DCEA',
  boton: '#3D4FD8',
  separador: '#E3E4EA',
  aviso: '#FF9500',
  ok: '#34C759',
  error: '#FF3B30',
};

const oscuro: typeof claro = {
  oscuro: true,
  hoja: '#1C1C1E',
  fondo: '#000000',
  tarjeta: '#1C1C1E',
  texto: '#F2F2F7',
  nota: '#9A9FB5',
  tile: '#262A3A',
  ico: '#8C9BFF',
  burbuja: '#262B3D',
  chip: '#1C1C1E',
  chipBorde: '#3A3D4A',
  boton: '#5B6BFF',
  separador: '#2C2C30',
  aviso: '#FF9F0A',
  ok: '#30D158',
  error: '#FF453A',
};

export type Colores = typeof claro;

export function useColores(): Colores {
  const sistema = useColorScheme();
  const { prefs } = useSesion();
  const modo = prefs?.modo ?? 'sistema';
  const esOscuro = modo === 'oscuro' || (modo !== 'claro' && sistema === 'dark');
  return esOscuro ? oscuro : claro;
}
