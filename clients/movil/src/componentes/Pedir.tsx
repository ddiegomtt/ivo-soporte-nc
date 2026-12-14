// Hoja para pedir un dato corto: los 6 dígitos de la verificación en dos pasos, el hash para aprobar,
// el motivo de un rechazo o una nota del caso. Se usa con pedirTexto(...) desde cualquier pantalla.
import { useEffect, useRef, useState } from 'react';
import {
  KeyboardAvoidingView,
  KeyboardTypeOptions,
  Modal,
  Platform,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { registrarPedirCodigo } from '../lib/api';
import { useColores } from '../lib/tema';

export type PedirOpciones = {
  titulo: string;
  nota?: string;
  placeholder?: string;
  boton?: string;
  destructivo?: boolean;
  teclado?: KeyboardTypeOptions;
  codigo?: boolean; // campo de código de un solo uso
};

let abrir: ((o: PedirOpciones) => Promise<string | null>) | null = null;

export function pedirTexto(o: PedirOpciones): Promise<string | null> {
  return abrir ? abrir(o) : Promise.resolve(null);
}

export function Pedir() {
  const c = useColores();
  const [op, setOp] = useState<PedirOpciones | null>(null);
  const [valor, setValor] = useState('');
  const resolver = useRef<((v: string | null) => void) | null>(null);

  useEffect(() => {
    abrir = (o) =>
      new Promise((res) => {
        resolver.current?.(null);
        resolver.current = res;
        setValor('');
        setOp(o);
      });
    registrarPedirCodigo(() =>
      pedirTexto({
        titulo: 'Verificación en dos pasos',
        nota: 'Escribe el código de tu app autenticadora para confirmar.',
        placeholder: '123 456',
        boton: 'Confirmar',
        teclado: 'number-pad',
        codigo: true,
      }).then((v) => (v ? v.replace(/\s/g, '') : v)),
    );
    return () => {
      abrir = null;
      registrarPedirCodigo(null);
    };
  }, []);

  const cerrar = (v: string | null) => {
    setOp(null);
    resolver.current?.(v);
    resolver.current = null;
  };
  const ok = !!valor.trim();

  return (
    <Modal visible={!!op} transparent animationType="fade" onRequestClose={() => cerrar(null)}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={e.velo}>
        <View style={[e.caja, { backgroundColor: c.hoja }]}>
          <Text style={[e.titulo, { color: c.texto }]}>{op?.titulo}</Text>
          {!!op?.nota && <Text style={[e.nota, { color: c.nota }]}>{op.nota}</Text>}
          <TextInput
            value={valor}
            onChangeText={setValor}
            autoFocus
            keyboardType={op?.teclado ?? 'default'}
            textContentType={op?.codigo ? 'oneTimeCode' : 'none'}
            autoComplete={op?.codigo ? 'one-time-code' : 'off'}
            autoCapitalize="none"
            autoCorrect={false}
            placeholder={op?.placeholder}
            placeholderTextColor={c.nota}
            style={[e.campo, { color: c.texto, borderColor: c.chipBorde }, op?.codigo && e.campoCodigo]}
            onSubmitEditing={() => ok && cerrar(valor.trim())}
          />
          <View style={e.fila}>
            <Pressable onPress={() => cerrar(null)} style={[e.boton, { backgroundColor: c.tile }]} accessibilityRole="button">
              <Text style={{ color: c.ico, fontWeight: '600', fontSize: 16 }}>Cancelar</Text>
            </Pressable>
            <Pressable
              disabled={!ok}
              onPress={() => cerrar(valor.trim())}
              style={[e.boton, { backgroundColor: op?.destructivo ? c.error : c.boton, opacity: ok ? 1 : 0.5 }]}
              accessibilityRole="button"
            >
              <Text style={{ color: '#fff', fontWeight: '600', fontSize: 16 }}>{op?.boton ?? 'Aceptar'}</Text>
            </Pressable>
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

const e = StyleSheet.create({
  velo: { flex: 1, backgroundColor: 'rgba(0,0,0,0.35)', justifyContent: 'center', padding: 24 },
  caja: { borderRadius: 22, padding: 20, gap: 10 },
  titulo: { fontSize: 17, fontWeight: '600' },
  nota: { fontSize: 14, lineHeight: 19 },
  campo: { borderWidth: 1.5, borderRadius: 12, height: 48, paddingHorizontal: 14, fontSize: 16 },
  campoCodigo: { fontSize: 20, letterSpacing: 4 },
  fila: { flexDirection: 'row', gap: 10, marginTop: 6 },
  boton: { flex: 1, height: 44, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
});
