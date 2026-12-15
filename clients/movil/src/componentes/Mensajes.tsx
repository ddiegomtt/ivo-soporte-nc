// Render de mensajes del chat (estilo «Mago» del PC, sin cambios visuales).
import { useState } from 'react';
import { Image, Pressable, StyleSheet, Text, View } from 'react-native';
import type { Msg, Opcion } from '../lib/conversacion';
import type { Colores } from '../lib/tema';
import { Icono } from './Icono';
import { TextoIvo } from './TextoIvo';
import { useReducirMovimiento } from './Vidrio';

export function Burbuja({ m, c }: { m: Msg; c: Colores }) {
  if (m.rol === 'u')
    return (
      <View style={{ alignItems: 'flex-end' }}>
        <View style={[e.burbuja, { backgroundColor: c.burbuja }]}>
          {m.adjunto && <Image source={{ uri: m.adjunto.uri }} style={e.fotoMsg} />}
          <Text style={[e.txt, { color: c.texto }]}>{m.texto}</Text>
        </View>
        <Text style={[e.hora, { color: c.nota }]}>{m.hora}</Text>
      </View>
    );
  if (m.rol === 't')
    return (
      <View style={[e.accion, { borderColor: c.chipBorde }]}>
        <Icono ios="checkmark.circle" md="check_circle" color={c.ok} size={15} />
        <Text style={{ color: c.nota, fontSize: 13, flex: 1 }}>{m.texto}</Text>
      </View>
    );
  if (m.rol === 'ops') return <Opciones ops={m.opciones} c={c} />;
  return (
    <View style={e.ivo}>
      <TextoIvo texto={m.texto} color={c.texto} />
    </View>
  );
}

export function Opciones({ ops, c }: { ops: Opcion[]; c: Colores }) {
  const [ocupado, setOcupado] = useState(false);
  const reducir = useReducirMovimiento();

  return (
    <View style={e.ops}>
      {ops.map((o) => (
        <Pressable
          key={o.texto}
          disabled={ocupado}
          onPress={async () => {
            setOcupado(true);
            try {
              await o.accion();
            } finally {
              setOcupado(false);
            }
          }}
          accessibilityRole="button"
          style={({ pressed }) => [
            e.op,
            {
              borderColor: c.chipBorde,
              backgroundColor: c.chip,
              opacity: ocupado ? 0.45 : 1,
              transform: [{ scale: pressed && !reducir ? 0.96 : 1 }],
            },
          ]}
        >
          <Text style={{ color: c.texto, fontSize: 14.5 }} numberOfLines={1}>
            {o.texto}
          </Text>
          <View style={[e.flecha, { backgroundColor: c.chip, borderColor: c.chipBorde }]}>
            <Icono ios={o.ios} md={o.md} color={c.texto} size={17} />
          </View>
        </Pressable>
      ))}
    </View>
  );
}

const e = StyleSheet.create({
  burbuja: {
    borderRadius: 22,
    borderBottomRightRadius: 6,
    paddingHorizontal: 16,
    paddingTop: 11,
    paddingBottom: 12,
    maxWidth: '82%',
    marginTop: 8,
  },
  fotoMsg: { width: 180, height: 135, borderRadius: 14, marginBottom: 8 },
  txt: { fontSize: 15.5, lineHeight: 21 },
  hora: { fontSize: 11, marginTop: 3, marginHorizontal: 4, marginBottom: 6, fontVariant: ['tabular-nums'] },
  ivo: { paddingVertical: 6, paddingHorizontal: 2 },
  accion: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    borderWidth: 1,
    borderRadius: 10,
    paddingHorizontal: 10,
    paddingVertical: 6,
    marginTop: 4,
  },
  ops: { alignItems: 'flex-end', gap: 8, marginTop: 4, marginBottom: 6 },
  op: {
    height: 44,
    borderRadius: 22,
    borderWidth: 1.5,
    paddingLeft: 18,
    paddingRight: 58,
    justifyContent: 'center',
    maxWidth: '88%',
  },
  flecha: {
    position: 'absolute',
    right: -2,
    top: -2,
    width: 46,
    height: 46,
    borderRadius: 23,
    borderWidth: 1,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
