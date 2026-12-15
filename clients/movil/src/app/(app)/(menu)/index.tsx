// Chat principal de IVO: sin barra superior ni pestañas; controles flotantes en Liquid Glass y barra estilo ChatGPT.
import * as ImagePicker from 'expo-image-picker';
import { useNavigation } from 'expo-router';
import { useDrawerProgress } from 'expo-router/drawer';
import { useRef, useState } from 'react';
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  View,
  ViewStyle,
} from 'react-native';
import type { ScrollViewInstance } from 'react-native';
import Animated, { interpolate, useAnimatedStyle } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { BarraEscritura } from '../../../componentes/BarraEscritura';
import { BotonCircular } from '../../../componentes/BotonCircular';
import { Burbuja } from '../../../componentes/Mensajes';
import { AccionSugerencia, SugerenciasInicio } from '../../../componentes/SugerenciasInicio';
import { ContenedorVidrio, useReducirMovimiento } from '../../../componentes/Vidrio';
import { useContador } from '../../../lib/contador';
import { Adjunto, Cmd, useConversacion } from '../../../lib/conversacion';
import { trato, useSesion } from '../../../lib/sesion';
import { useColores } from '../../../lib/tema';

export default function Chat() {
  const c = useColores();
  const ins = useSafeAreaInsets();
  const navigation = useNavigation<any>();
  const progreso = useDrawerProgress();
  const reducir = useReducirMovimiento();
  const { prefs } = useSesion();
  const { pendientes } = useContador();
  const { msgs, esperando, cmds, enviar, nueva, agregarAviso } = useConversacion();

  const [texto, setTexto] = useState('');
  const [adjunto, setAdjunto] = useState<Adjunto | null>(null);
  const scroll = useRef<ScrollViewInstance>(null);

  const estiloSombra = useAnimatedStyle(() => {
    if (reducir) return { shadowOpacity: 0 };
    const p = typeof progreso?.value === 'number' ? progreso.value : 0;
    return { shadowOpacity: interpolate(p, [0, 1], [0, 0.12]) };
  }, [reducir]);

  const estiloClip = useAnimatedStyle(() => {
    if (reducir) return { borderRadius: 0 };
    const p = typeof progreso?.value === 'number' ? progreso.value : 0;
    return { borderRadius: interpolate(p, [0, 1], [0, 40]) };
  }, [reducir]);

  const elegirFoto = async (camara: boolean) => {
    const op: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.85 };
    if (camara) {
      const p = await ImagePicker.requestCameraPermissionsAsync();
      if (!p.granted) return agregarAviso('Necesito permiso de cámara para leer la etiqueta.');
    }
    const r = camara ? await ImagePicker.launchCameraAsync(op) : await ImagePicker.launchImageLibraryAsync(op);
    if (r.canceled || !r.assets?.[0]) return;
    const a = r.assets[0];
    setAdjunto({ uri: a.uri, nombre: a.fileName || `foto-${Date.now()}.jpg`, tipo: a.mimeType || 'image/jpeg' });
  };

  const despachar = async (forzado?: string) => {
    const t = forzado ?? texto;
    const adj = forzado ? null : adjunto;
    if (!t.trim() && !adj) return;
    if (!forzado) {
      setTexto('');
      setAdjunto(null);
    }
    await enviar(t, adj);
  };

  const iniciarNueva = () => {
    nueva();
    setTexto('');
    setAdjunto(null);
  };

  const elegirCmd = (x: Cmd) => {
    if (['ayuda', 'pendientes', 'recordatorios'].includes(x.cmd)) despachar('/' + x.cmd);
    else setTexto('/' + x.cmd + ' ');
  };

  const elegirSugerencia = (accion: AccionSugerencia) => {
    switch (accion) {
      case 'etiqueta':
        elegirFoto(true);
        break;
      case 'pendientes':
        despachar('/pendientes');
        break;
      case 'recordar':
        setTexto('/recordar ');
        break;
      case 'buscar':
        setTexto('/buscar ');
        break;
    }
  };

  const nombre = trato(prefs);
  const vacio = msgs.length === 0 && !esperando;
  const alturaSuperior = ins.top + 60;
  const estiloDegradado: ViewStyle = {
    height: alturaSuperior + 24,
    experimental_backgroundImage: `linear-gradient(to bottom, ${c.hoja} 0%, ${c.hoja} 68%, transparent 100%)`,
  } as ViewStyle;

  return (
    <Animated.View style={[e.escena, { backgroundColor: c.hoja }, estiloSombra]}>
      <Animated.View style={[e.contenido, { backgroundColor: c.hoja }, estiloClip]}>
        {/* Degradado superior para que los mensajes no choquen con los botones flotantes */}
        <View pointerEvents="none" style={[e.degradado, estiloDegradado]} />

        {/* Controles flotantes superiores (orden de lectura: menú → marca IVO → nueva conversación) */}
        <View pointerEvents="box-none" style={[e.superior, { top: ins.top + 8 }]}>
          <ContenedorVidrio spacing={8} style={e.filaSuperior}>
            <BotonCircular
              ios="line.3.horizontal"
              md="menu"
              etiqueta={pendientes > 0 ? `Abrir menú, ${pendientes} pendientes` : 'Abrir menú'}
              punto={pendientes > 0}
              onPress={() => navigation.openDrawer?.()}
            />

            <View style={e.marca} accessible accessibilityLabel="IVO">
              <Image source={require('../../../../assets/icon.png')} style={e.logo} accessibilityIgnoresInvertColors />
              <Text style={[e.marcaTx, { color: c.texto }]}>IVO</Text>
            </View>

            <BotonCircular
              ios="square.and.pencil"
              md="edit_square"
              etiqueta="Nueva conversación"
              onPress={iniciarNueva}
            />
          </ContenedorVidrio>
        </View>

        <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : 'height'}>
          {vacio ? (
            <View style={[e.vacioCont, { paddingTop: alturaSuperior }]}>
              <View style={e.saludoCentro}>
                <Text style={[e.saludo, { color: c.texto }]}>
                  ¡Hola{nombre ? `, ${nombre}` : ''}! Soy IVO. ¿En qué puedo ayudarte?
                </Text>
                <Text style={[e.avisoIa, { color: c.nota }]}>
                  IVO usa inteligencia artificial local para responderte
                </Text>
              </View>
              <SugerenciasInicio onElegir={elegirSugerencia} />
            </View>
          ) : (
            <ScrollView
              ref={scroll}
              contentContainerStyle={[e.log, { paddingTop: alturaSuperior + 16 }]}
              onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}
              keyboardDismissMode="interactive"
              keyboardShouldPersistTaps="handled"
            >
              {msgs.map((x) => (
                <Burbuja key={x.id} m={x} c={c} />
              ))}
              {esperando && (
                <View style={e.escribiendo} accessibilityLabel="IVO está escribiendo">
                  <ActivityIndicator size="small" color={c.nota} />
                </View>
              )}
            </ScrollView>
          )}

          <BarraEscritura
            valor={texto}
            onCambio={setTexto}
            onEnviar={() => despachar()}
            onAdjuntar={() => elegirFoto(false)}
            onCamara={() => elegirFoto(true)}
            ocupado={esperando}
            adjunto={adjunto}
            onQuitarAdjunto={() => setAdjunto(null)}
            cmds={cmds}
            onElegirCmd={elegirCmd}
            paddingInferior={Math.max(ins.bottom, 8) + 4}
          />
        </KeyboardAvoidingView>
      </Animated.View>
    </Animated.View>
  );
}

const e = StyleSheet.create({
  escena: {
    flex: 1,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 0 },
    shadowRadius: 24,
  },
  contenido: { flex: 1, overflow: 'hidden' },
  degradado: { position: 'absolute', top: 0, left: 0, right: 0, zIndex: 10 },
  superior: { position: 'absolute', left: 16, right: 16, zIndex: 20 },
  filaSuperior: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  marca: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  logo: { width: 28, height: 28, borderRadius: 14 },
  marcaTx: { fontSize: 17, lineHeight: 22, fontWeight: '600' },
  vacioCont: { flex: 1, justifyContent: 'space-between' },
  saludoCentro: { flex: 1, justifyContent: 'center', alignItems: 'center', paddingHorizontal: 28 },
  saludo: { fontSize: 20, lineHeight: 24.5, fontWeight: '600', textAlign: 'center' },
  avisoIa: { fontSize: 12.5, textAlign: 'center', marginTop: 8 },
  log: { paddingHorizontal: 16, paddingBottom: 12, gap: 4 },
  escribiendo: { paddingVertical: 12, paddingHorizontal: 2, alignItems: 'flex-start' },
});
