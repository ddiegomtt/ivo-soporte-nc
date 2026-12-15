// Activar la verificación en dos pasos desde el celular: se abre la app autenticadora con el enlace otpauth
// (o se copia el secreto a mano), se confirma con 6 dígitos y se muestran los códigos de respaldo una sola vez.
import { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, Linking, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { Encabezado, TituloGrande, useEspacioEncabezado } from '../componentes/Encabezado';
import { Fila, Grupo } from '../componentes/Grupo';
import { useSesion } from '../lib/sesion';
import { useColores } from '../lib/tema';

export default function DosPasos() {
  const c = useColores();
  const espacio = useEspacioEncabezado();
  const { api, recargar } = useSesion();
  const [ini, setIni] = useState<{ secreto: string; uri: string } | null>(null);
  const [codigo, setCodigo] = useState('');
  const [respaldo, setRespaldo] = useState<string[] | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    api
      ?.post('/v1/yo/2fa/iniciar')
      .then(setIni)
      .catch((e) => setError(e.message));
  }, [api]);

  const confirmar = async () => {
    try {
      const r = await api!.post('/v1/yo/2fa/confirmar', { codigo: codigo.replace(/\s/g, '') });
      setRespaldo(r.respaldo ?? []);
      recargar().catch(() => {});
    } catch (e: any) {
      setError(e.message);
    }
  };

  const abrirApp = () =>
    Linking.openURL(ini!.uri).catch(() =>
      Alert.alert('No hay app autenticadora', 'Instala Microsoft Authenticator, Google Authenticator o Duo, o copia el secreto a mano.'),
    );

  return (
    <View style={{ flex: 1, backgroundColor: c.fondo }}>
      <Encabezado
        etiquetaVolver={respaldo ? 'Listo' : 'Cerrar'}
        iconoVolver={{ ios: 'xmark', md: 'close' }}
      />
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingTop: espacio, paddingBottom: 40 }}
        keyboardShouldPersistTaps="handled"
      >
        <TituloGrande texto="Verificación en dos pasos" />
        {!ini && !error && <ActivityIndicator style={{ marginTop: 40 }} color={c.nota} />}
        {!!error && <Text style={[e.nota, { color: c.error }]}>{error}</Text>}

        {ini && !respaldo && (
          <>
            <Text style={[e.nota, { color: c.nota }]}>
              Protege tu cuenta: además de la contraseña, IVO te pedirá un código de 6 dígitos de tu app autenticadora.
            </Text>
            <Grupo titulo="1. Agrega IVO a tu app autenticadora">
              <Fila titulo="Abrir app autenticadora" color={c.ico} onPress={abrirApp} />
              <Fila titulo="Secreto para escribir a mano" sub={ini.secreto} />
            </Grupo>
            <Grupo titulo="2. Escribe el código que muestra">
              <TextInput
                value={codigo}
                onChangeText={setCodigo}
                keyboardType="number-pad"
                textContentType="oneTimeCode"
                autoComplete="one-time-code"
                maxLength={7}
                placeholder="123 456"
                placeholderTextColor={c.nota}
                style={[e.campo, { color: c.texto }]}
              />
            </Grupo>
            <Pressable
              disabled={codigo.replace(/\s/g, '').length < 6}
              onPress={confirmar}
              style={[e.boton, { backgroundColor: c.boton, opacity: codigo.replace(/\s/g, '').length < 6 ? 0.5 : 1 }]}
              accessibilityRole="button"
            >
              <Text style={e.botonTx}>Activar</Text>
            </Pressable>
          </>
        )}

        {respaldo && (
          <Grupo titulo="Códigos de respaldo" pie="Guárdalos en un lugar seguro. Cada uno sirve una vez si pierdes el celular. No se vuelven a mostrar.">
            <Text style={[e.codigos, { color: c.texto }]} selectable>
              {respaldo.join('\n')}
            </Text>
          </Grupo>
        )}
      </ScrollView>
    </View>
  );
}

const e = StyleSheet.create({
  nota: { fontSize: 15, lineHeight: 21, marginHorizontal: 20, marginBottom: 20 },
  campo: { height: 52, paddingHorizontal: 16, fontSize: 22, letterSpacing: 6, fontVariant: ['tabular-nums'] },
  boton: { height: 50, borderRadius: 14, alignItems: 'center', justifyContent: 'center', marginHorizontal: 16 },
  botonTx: { color: '#fff', fontSize: 17, fontWeight: '600' },
  codigos: { fontSize: 17, lineHeight: 28, padding: 16, fontVariant: ['tabular-nums'], fontFamily: Platform.select({ ios: 'Menlo', default: 'monospace' }) },
});
