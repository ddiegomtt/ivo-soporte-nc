// Acceso: correo + contraseña (+ código de la app autenticadora) o código de vinculación que se genera en
// IVO para Windows (Configuración › Tu acceso › Vincular celular). Cada celular recibe su propia clave.
import { useState } from 'react';
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ApiError, ETIQUETA, normalizarServidor, sinSesion } from '../lib/api';
import { useSesion } from '../lib/sesion';
import { useColores } from '../lib/tema';

type Modo = 'clave' | 'codigo';

export default function Entrar() {
  const c = useColores();
  const ins = useSafeAreaInsets();
  const { entrar } = useSesion();
  const [modo, setModo] = useState<Modo>('clave');
  const [servidor, setServidor] = useState('https://ivo.lan');
  const [acceso, setAcceso] = useState('');
  const [correo, setCorreo] = useState('');
  const [password, setPassword] = useState('');
  const [codigo, setCodigo] = useState('');
  const [otp, setOtp] = useState('');
  const [pideOtp, setPideOtp] = useState(false);
  const [error, setError] = useState('');
  const [ocupado, setOcupado] = useState(false);

  const enviar = async () => {
    setError('');
    setOcupado(true);
    const srv = normalizarServidor(servidor);
    try {
      const r =
        modo === 'clave'
          ? await sinSesion(srv, 'POST', '/v1/login', {
              usuario: correo.trim(),
              password,
              otp: otp.replace(/\s/g, ''),
              etiqueta: ETIQUETA,
            }, acceso)
          : await sinSesion(srv, 'POST', '/v1/vincular', {
              codigo: codigo.trim(),
              otp: otp.replace(/\s/g, ''),
              etiqueta: ETIQUETA,
            }, acceso);
      await entrar({ servidor: srv, clave: r.clave, usuario: r.usuario, acceso: acceso.trim() });
    } catch (e) {
      if (e instanceof ApiError && e.message === '2fa_requerido') {
        if (pideOtp && otp) setError('El código de la app autenticadora no es válido.');
        setPideOtp(true);
      } else setError(e instanceof Error ? e.message : String(e));
    } finally {
      setOcupado(false);
    }
  };

  const listo =
    servidor.trim() && (modo === 'clave' ? correo.trim() && password : codigo.trim()) && (!pideOtp || otp.trim());

  const campo = [e.campo, { color: c.texto, backgroundColor: c.chip, borderColor: c.chipBorde }];

  return (
    <KeyboardAvoidingView style={{ flex: 1, backgroundColor: c.hoja }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView
        contentContainerStyle={[e.cont, { paddingTop: ins.top + 48, paddingBottom: ins.bottom + 24 }]}
        keyboardShouldPersistTaps="handled"
      >
        <Image source={require('../../assets/icon.png')} style={e.logo} accessibilityIgnoresInvertColors />
        <Text style={[e.titulo, { color: c.texto }]}>Entrar a IVO</Text>
        <Text style={[e.nota, { color: c.nota }]}>Tu asistente de Soporte TI, también en el celular.</Text>

        <View style={[e.segmento, { backgroundColor: c.tile }]}>
          {(['clave', 'codigo'] as Modo[]).map((m) => (
            <Pressable
              key={m}
              onPress={() => {
                setModo(m);
                setError('');
              }}
              style={[e.seg, modo === m && { backgroundColor: c.hoja }]}
              accessibilityRole="button"
              accessibilityState={{ selected: modo === m }}
            >
              <Text style={{ color: modo === m ? c.texto : c.nota, fontWeight: '600', fontSize: 14 }}>
                {m === 'clave' ? 'Correo y contraseña' : 'Código del PC'}
              </Text>
            </Pressable>
          ))}
        </View>

        <Text style={[e.etq, { color: c.nota }]}>Servidor</Text>
        <TextInput
          value={servidor}
          onChangeText={setServidor}
          autoCapitalize="none"
          autoCorrect={false}
          keyboardType="url"
          style={campo}
        />

        <Text style={[e.etq, { color: c.nota }]}>Token de acceso (solo fuera de la red local)</Text>
        <TextInput
          value={acceso}
          onChangeText={setAcceso}
          placeholder="id:secreto de Cloudflare, si soporte te lo dio"
          placeholderTextColor={c.nota}
          autoCapitalize="none"
          autoCorrect={false}
          secureTextEntry
          style={campo}
        />

        {modo === 'clave' ? (
          <>
            <Text style={[e.etq, { color: c.nota }]}>Correo</Text>
            <TextInput
              value={correo}
              onChangeText={setCorreo}
              autoCapitalize="none"
              autoCorrect={false}
              keyboardType="email-address"
              textContentType="username"
              autoComplete="email"
              placeholder="nombre@aiep.cl"
              placeholderTextColor={c.nota}
              style={campo}
            />
            <Text style={[e.etq, { color: c.nota }]}>Contraseña</Text>
            <TextInput
              value={password}
              onChangeText={setPassword}
              secureTextEntry
              textContentType="password"
              autoComplete="password"
              style={campo}
            />
          </>
        ) : (
          <>
            <Text style={[e.etq, { color: c.nota }]}>Código de vinculación</Text>
            <TextInput
              value={codigo}
              onChangeText={setCodigo}
              autoCapitalize="characters"
              autoCorrect={false}
              placeholder="Lo ves en IVO para Windows › Configuración"
              placeholderTextColor={c.nota}
              style={campo}
            />
          </>
        )}

        {pideOtp && (
          <>
            <Text style={[e.etq, { color: c.nota }]}>Código de la app autenticadora</Text>
            <TextInput
              value={otp}
              onChangeText={setOtp}
              keyboardType="number-pad"
              textContentType="oneTimeCode"
              autoComplete="one-time-code"
              autoFocus
              maxLength={12}
              placeholder="123 456"
              placeholderTextColor={c.nota}
              style={campo}
            />
          </>
        )}

        {!!error && <Text style={[e.error, { color: c.error }]}>{error}</Text>}

        <Pressable
          disabled={!listo || ocupado}
          onPress={enviar}
          style={[e.boton, { backgroundColor: c.boton, opacity: !listo || ocupado ? 0.5 : 1 }]}
          accessibilityRole="button"
        >
          {ocupado ? <ActivityIndicator color="#fff" /> : <Text style={e.botonTx}>Entrar</Text>}
        </Pressable>

        <Text style={[e.pie, { color: c.nota }]}>
          Con https://ivo.lan (red local), la primera vez instala el certificado de IVO desde{' '}
          {normalizarServidor(servidor) || 'https://ivo.lan'}/ca.crt. Con la dirección pública no hace falta.
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const e = StyleSheet.create({
  cont: { paddingHorizontal: 24, gap: 8 },
  logo: { width: 72, height: 72, borderRadius: 18, alignSelf: 'center' },
  titulo: { fontSize: 28, fontWeight: '700', textAlign: 'center', marginTop: 16 },
  nota: { fontSize: 15, textAlign: 'center', marginBottom: 20 },
  segmento: { flexDirection: 'row', borderRadius: 12, padding: 3, marginBottom: 8 },
  seg: { flex: 1, height: 36, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  etq: { fontSize: 13, marginTop: 8, marginLeft: 4 },
  campo: { height: 48, borderRadius: 12, borderWidth: 1, paddingHorizontal: 14, fontSize: 16 },
  error: { fontSize: 14, marginTop: 8 },
  boton: { height: 50, borderRadius: 14, alignItems: 'center', justifyContent: 'center', marginTop: 20 },
  botonTx: { color: '#fff', fontSize: 17, fontWeight: '600' },
  pie: { fontSize: 12.5, lineHeight: 17, textAlign: 'center', marginTop: 20 },
});
