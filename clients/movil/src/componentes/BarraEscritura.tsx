// Barra de escritura en cápsula de Liquid Glass (~56 pt, radio 28), con +, campo de texto, cámara y enviar índigo.
import { Image, Platform, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import type { Adjunto, Cmd } from '../lib/conversacion';
import { useColores } from '../lib/tema';
import { Icono } from './Icono';
import { useReducirMovimiento, Vidrio } from './Vidrio';

const quitarTildes = (s: string) => s.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');

export function BarraEscritura({
  valor,
  onCambio,
  onEnviar,
  onAdjuntar,
  onCamara,
  ocupado,
  adjunto,
  onQuitarAdjunto,
  cmds,
  onElegirCmd,
  paddingInferior,
}: {
  valor: string;
  onCambio: (t: string) => void;
  onEnviar: () => void;
  onAdjuntar: () => void;
  onCamara: () => void;
  ocupado: boolean;
  adjunto: Adjunto | null;
  onQuitarAdjunto: () => void;
  cmds: Cmd[];
  onElegirCmd: (x: Cmd) => void;
  paddingInferior: number;
}) {
  const c = useColores();
  const reducir = useReducirMovimiento();

  const m = valor.match(/^\/(\S*)$/);
  const sugerencias = m ? cmds.filter((x) => x.cmd.startsWith(quitarTildes(m[1]))).slice(0, 6) : [];
  const puedeEnviar = (!!valor.trim() || !!adjunto) && !ocupado;

  return (
    <View style={{ paddingBottom: paddingInferior }}>
      {sugerencias.length > 0 && (
        <View style={[e.sug, { backgroundColor: c.chip, borderColor: c.chipBorde }]}>
          {sugerencias.map((x) => (
            <Pressable
              key={x.cmd}
              onPress={() => onElegirCmd(x)}
              accessibilityRole="button"
              style={({ pressed }) => [e.sugFila, pressed && { backgroundColor: c.separador }]}
            >
              <Text style={[e.sugUso, { color: c.ico }]}>{x.uso}</Text>
              <Text style={[e.sugDesc, { color: c.nota }]} numberOfLines={1}>
                {x.desc}
              </Text>
            </Pressable>
          ))}
        </View>
      )}

      {adjunto && (
        <View style={[e.adjunto, { backgroundColor: c.tile }]}>
          <Image source={{ uri: adjunto.uri }} style={e.miniatura} />
          <Text style={{ color: c.texto, flex: 1, fontSize: 14 }} numberOfLines={1}>
            {adjunto.nombre}
          </Text>
          <Pressable onPress={onQuitarAdjunto} accessibilityRole="button" accessibilityLabel="Quitar adjunto" hitSlop={10}>
            <Icono ios="xmark.circle.fill" md="cancel" color={c.nota} size={20} />
          </Pressable>
        </View>
      )}

      <Vidrio style={e.capsula}>
        <Pressable
          onPress={onAdjuntar}
          hitSlop={6}
          style={({ pressed }) => [e.btnIcono, pressed && !reducir && { transform: [{ scale: 0.96 }] }]}
          accessibilityRole="button"
          accessibilityLabel="Adjuntar foto"
        >
          <Icono ios="plus" md="add" color={c.texto} size={20} />
        </Pressable>

        <TextInput
          value={valor}
          onChangeText={onCambio}
          placeholder="Pregúntale a IVO"
          placeholderTextColor={c.nota}
          style={[e.entrada, { color: c.texto }, Platform.OS === 'web' && ({ outlineStyle: 'none' } as any)]}
          multiline
          numberOfLines={1}
          onSubmitEditing={() => onEnviar()}
          onKeyPress={(ev: any) => {
            if (Platform.OS === 'web' && ev.nativeEvent.key === 'Enter' && !ev.nativeEvent.shiftKey) {
              ev.preventDefault();
              onEnviar();
            }
          }}
          submitBehavior="submit"
          returnKeyType="send"
        />

        <Pressable
          onPress={onCamara}
          hitSlop={6}
          style={({ pressed }) => [e.btnIcono, pressed && !reducir && { transform: [{ scale: 0.96 }] }]}
          accessibilityRole="button"
          accessibilityLabel="Tomar foto de la etiqueta"
        >
          <Icono ios="camera" md="photo_camera" color={c.texto} size={20} />
        </Pressable>

        <Pressable
          onPress={onEnviar}
          disabled={!puedeEnviar}
          hitSlop={4}
          style={({ pressed }) => [
            e.enviar,
            { backgroundColor: c.boton, opacity: puedeEnviar ? 1 : 0.45 },
            pressed && !reducir && { transform: [{ scale: 0.96 }] },
          ]}
          accessibilityRole="button"
          accessibilityLabel="Enviar"
        >
          <Icono ios="arrow.up" md="arrow_upward" color="#fff" size={18} />
        </Pressable>
      </Vidrio>
    </View>
  );
}

const e = StyleSheet.create({
  sug: { marginHorizontal: 12, marginBottom: 6, borderWidth: 1, borderRadius: 14, paddingVertical: 4, overflow: 'hidden' },
  sugFila: { gap: 2, paddingHorizontal: 12, paddingVertical: 8 },
  sugUso: { fontFamily: Platform.select({ ios: 'Menlo', default: 'monospace' }), fontSize: 13 },
  sugDesc: { fontSize: 13 },
  adjunto: { flexDirection: 'row', alignItems: 'center', gap: 10, marginHorizontal: 12, marginBottom: 6, padding: 8, borderRadius: 14 },
  miniatura: { width: 36, height: 36, borderRadius: 8 },
  capsula: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    minHeight: 56,
    marginHorizontal: 12,
    paddingVertical: 10,
    paddingHorizontal: 10,
    borderRadius: 28,
    gap: 4,
  },
  btnIcono: { width: 32, height: 36, alignItems: 'center', justifyContent: 'center' },
  entrada: {
    flex: 1,
    fontSize: 17,
    lineHeight: 22,
    paddingHorizontal: 6,
    paddingTop: Platform.OS === 'ios' ? 7 : 6,
    paddingBottom: Platform.OS === 'ios' ? 7 : 6,
    maxHeight: 126, // ~5 líneas
  },
  enviar: { width: 36, height: 36, borderRadius: 18, alignItems: 'center', justifyContent: 'center' },
});
