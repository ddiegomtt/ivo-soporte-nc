// Configuración: lo que tiene sentido en el celular. Lo del orbe y el PC queda en IVO para Windows.
import Constants from 'expo-constants';
import { router, useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { Alert, ScrollView, Text, View } from 'react-native';
import { Encabezado, TituloGrande, useEspacioEncabezado } from '../../componentes/Encabezado';
import { Fila, Grupo } from '../../componentes/Grupo';
import { Icono } from '../../componentes/Icono';
import { pedirTexto } from '../../componentes/Pedir';
import { Prefs, trato, useSesion } from '../../lib/sesion';
import { useColores } from '../../lib/tema';

export default function Ajustes() {
  const c = useColores();
  const espacio = useEspacioEncabezado();
  const { api, sesion, prefs, guardarPrefs, salir } = useSesion();
  const [dosPasos, setDosPasos] = useState<boolean | null>(null);

  useFocusEffect(
    useCallback(() => {
      api
        ?.get('/v1/yo/2fa')
        .then((r) => setDosPasos(!!r.activo))
        .catch(() => {});
    }, [api]),
  );

  const guardar = (cambios: Partial<Prefs>) => guardarPrefs(cambios).catch((e) => Alert.alert('No se guardó', e.message));
  const marca = (si: boolean) => (si ? <Icono ios="checkmark" md="check" color={c.ico} size={17} /> : null);

  const apodo = async () => {
    const a = await pedirTexto({ titulo: '¿Cómo te llamo?', nota: 'Tu apodo, como quieres que IVO te salude.', boton: 'Guardar' });
    if (a) guardar({ trato: 'apodo', apodo: a });
  };

  const cambiarClave = async () => {
    const actual = await pedirTexto({ titulo: 'Contraseña actual', boton: 'Siguiente' });
    if (!actual) return;
    const nueva = await pedirTexto({ titulo: 'Contraseña nueva', nota: 'Mínimo 12 caracteres.', boton: 'Siguiente' });
    if (!nueva) return;
    const otra = await pedirTexto({ titulo: 'Repite la contraseña nueva', boton: 'Cambiar' });
    if (otra !== nueva) return Alert.alert('No coinciden', 'Las dos contraseñas nuevas deben ser iguales.');
    try {
      await api!.post('/v1/yo/password', { actual, nueva });
      Alert.alert('Listo', 'Contraseña cambiada.');
    } catch (e: any) {
      Alert.alert('No se cambió', e.message);
    }
  };

  const cerrar = () =>
    Alert.alert('¿Cerrar sesión en este celular?', 'La clave de este dispositivo deja de servir. El PC sigue conectado.', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Cerrar sesión', style: 'destructive', onPress: salir },
    ]);

  const nombre = prefs?.nombre_cuenta || sesion?.usuario || '';
  const valor = (t: string) => <Text style={{ color: c.nota, fontSize: 16 }}>{t}</Text>;

  return (
    <View style={{ flex: 1, backgroundColor: c.fondo }}>
      <Encabezado />
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingTop: espacio, paddingBottom: 32 }}>
        <TituloGrande texto="Configuración" />

        <Grupo>
          <Fila titulo={nombre} sub={sesion?.usuario} />
        </Grupo>

        <Grupo titulo="Cómo te llama IVO" pie={`IVO te saluda como «${trato(prefs) || '…'}».`}>
          <Fila titulo="Nombre completo" derecha={marca(prefs?.trato === 'completo')} onPress={() => guardar({ trato: 'completo' })} />
          <Fila titulo="Solo el nombre" derecha={marca(prefs?.trato === 'nombre')} onPress={() => guardar({ trato: 'nombre' })} />
          <Fila
            titulo="Apodo"
            sub={prefs?.apodo || undefined}
            derecha={marca(prefs?.trato === 'apodo')}
            onPress={apodo}
          />
        </Grupo>

        <Grupo titulo="Apariencia">
          <Fila titulo="Automática" derecha={marca(prefs?.modo === 'sistema')} onPress={() => guardar({ modo: 'sistema' })} />
          <Fila titulo="Clara" derecha={marca(prefs?.modo === 'claro')} onPress={() => guardar({ modo: 'claro' })} />
          <Fila titulo="Oscura" derecha={marca(prefs?.modo === 'oscuro')} onPress={() => guardar({ modo: 'oscuro' })} />
        </Grupo>

        <Grupo titulo="Seguridad">
          <Fila
            titulo="Verificación en dos pasos"
            derecha={dosPasos == null ? null : valor(dosPasos ? 'Activa' : 'Desactivada')}
            flecha={!dosPasos}
            onPress={dosPasos ? undefined : () => router.push('/dos-pasos')}
          />
          <Fila titulo="Cambiar contraseña" flecha onPress={cambiarClave} />
        </Grupo>

        <Grupo titulo="Conexión" pie="Fuera de la oficina se usa la dirección pública de IVO con el token de acceso.">
          <Fila titulo="Servidor" derecha={valor(sesion?.servidor.replace(/^https?:\/\//, '') ?? '')} />
          <Fila titulo="Versión de la app" derecha={valor(Constants.expoConfig?.version ?? '')} />
        </Grupo>

        <Grupo>
          <Fila titulo="Cerrar sesión" color={c.error} onPress={cerrar} />
        </Grupo>
      </ScrollView>
    </View>
  );
}
