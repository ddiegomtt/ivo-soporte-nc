// Chat con IVO, estética «Mago» (igual que el PC) dentro de la barra del sistema: título IVO + botón de nueva conversación, saludo,
// burbuja celeste del usuario con la hora, respuestas en texto plano con **negritas**, opciones como chips
// con flecha y barra de escritura en cápsula baja con [+] [cámara] y enviar índigo.
import * as Haptics from 'expo-haptics';
import * as ImagePicker from 'expo-image-picker';
import { Stack } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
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
import type { ScrollViewInstance } from 'react-native';
import { Icono } from '../../../componentes/Icono';
import { TextoIvo } from '../../../componentes/TextoIvo';
import { trato, useSesion } from '../../../lib/sesion';
import { Colores, useColores } from '../../../lib/tema';

type Adjunto = { uri: string; nombre: string; tipo: string };
type Opcion = { texto: string; ios: any; md: any; accion: () => Promise<void> };
type Msg =
  | { id: number; rol: 'u'; texto: string; hora: string; adjunto?: Adjunto }
  | { id: number; rol: 'a' | 't'; texto: string }
  | { id: number; rol: 'ops'; opciones: Opcion[] };
type Cmd = { cmd: string; uso: string; desc: string };

let N = 0;
const hora = () => new Date().toLocaleTimeString('es-CL', { hour: '2-digit', minute: '2-digit' });

function resumenAccion(a: any): string {
  const r = a.resultado || {};
  if (r.error) return `${a.herramienta} falló: ${r.error}`;
  switch (a.herramienta) {
    case 'crear_solicitud':
    case 'ticket_respaldo':
      return `Solicitud ${r.id}, ${r.estado}, hash ${r.hash8}`;
    case 'generar_borrador':
      return `Borrador: ${r.asunto}, para ${(r.para || []).join(', ')}`;
    case 'buscar_equipo':
      return `Inventario: ${r.total} resultado(s)`;
    case 'listar_casos':
      return `Casos: ${r.total}`;
    case 'gestionar_caso':
      return `Caso ${r.id}: ${r.estado}`;
    case 'recordar':
      return `Recordatorio: ${r.legible}`;
    case 'agendar':
      return `Agendado ${r.fecha}${r.hora ? ' ' + r.hora : ''}`;
    default:
      return `${a.herramienta}: hecho`;
  }
}

export default function Chat() {
  const c = useColores();
  const { api, prefs } = useSesion();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [texto, setTexto] = useState('');
  const [adjunto, setAdjunto] = useState<Adjunto | null>(null);
  const [esperando, setEsperando] = useState(false);
  const [cmds, setCmds] = useState<Cmd[]>([]);
  const hist = useRef<{ role: string; content: string }[]>([]);
  const archivoId = useRef<string | null>(null);
  const scroll = useRef<ScrollViewInstance>(null);

  useEffect(() => {
    api?.get('/v1/comandos').then(setCmds).catch(() => {});
  }, [api]);

  const agregar = (...m: Msg[]) => setMsgs((x) => [...x, ...m]);
  const quitarOps = (id: number) => setMsgs((x) => x.filter((m) => m.id !== id));

  const nueva = () => {
    setMsgs([]);
    hist.current = [];
    archivoId.current = null;
    setAdjunto(null);
  };

  const elegirFoto = async (camara: boolean) => {
    const op: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.85 };
    if (camara) {
      const p = await ImagePicker.requestCameraPermissionsAsync();
      if (!p.granted) return agregar({ id: ++N, rol: 'a', texto: 'Necesito permiso de cámara para leer la etiqueta.' });
    }
    const r = camara ? await ImagePicker.launchCameraAsync(op) : await ImagePicker.launchImageLibraryAsync(op);
    if (r.canceled || !r.assets?.[0]) return;
    const a = r.assets[0];
    setAdjunto({ uri: a.uri, nombre: a.fileName || `foto-${Date.now()}.jpg`, tipo: a.mimeType || 'image/jpeg' });
  };

  const tarjetaImportacion = (r: any) => {
    const id = ++N;
    const decidir = (dec: 'aplicar' | 'rechazar') => async () => {
      try {
        const j = await api!.post(`/v1/importaciones/${r.id}/${dec}`);
        quitarOps(id);
        agregar({
          id: ++N,
          rol: 'a',
          texto: dec === 'aplicar' ? `Listo: **${j.insertados} nuevos** y **${j.actualizados} actualizados**.` : 'Importación descartada.',
        });
      } catch (e: any) {
        agregar({ id: ++N, rol: 'a', texto: 'No se aplicó: ' + e.message });
      }
    };
    agregar(
      {
        id: ++N,
        rol: 'a',
        texto: `**Actualizar base de equipos**: ${r.nuevos} nuevos, ${r.cambios} cambios y ${r.sin_cambios} iguales. No se escribe nada hasta que apruebes.`,
      },
      {
        id,
        rol: 'ops',
        opciones: [
          { texto: 'Aplicar los cambios', ios: 'checkmark', md: 'check', accion: decidir('aplicar') },
          { texto: 'Descartar', ios: 'xmark', md: 'close', accion: decidir('rechazar') },
        ],
      },
    );
  };

  const enviar = async (forzado?: string) => {
    const t = (forzado ?? texto).trim();
    if ((!t && !adjunto) || !api || esperando) return;
    const mensaje = t || '¿Qué ves en el adjunto?';
    const adj = adjunto;
    agregar({ id: ++N, rol: 'u', texto: mensaje, hora: hora(), adjunto: adj ?? undefined });
    setTexto('');
    setAdjunto(null);
    setEsperando(true);
    Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Light).catch(() => {});
    try {
      const fd = new FormData();
      fd.append('mensaje', mensaje);
      fd.append('historial', JSON.stringify(hist.current));
      fd.append('canal', 'movil');
      if (archivoId.current) fd.append('archivo_id', archivoId.current);
      if (adj) {
        if (Platform.OS === 'web') fd.append('archivo', await (await fetch(adj.uri)).blob(), adj.nombre);
        else fd.append('archivo', { uri: adj.uri, name: adj.nombre, type: adj.tipo } as any);
      }
      const j = await api.chat(fd);
      const nuevos: Msg[] = [];
      if (!j.comando) for (const a of j.acciones || []) nuevos.push({ id: ++N, rol: 't', texto: resumenAccion(a) });
      nuevos.push({ id: ++N, rol: 'a', texto: j.respuesta || '(sin respuesta)' });
      agregar(...nuevos);
      for (const a of j.acciones || []) if (a.herramienta === 'importar_inventario' && a.resultado?.id) tarjetaImportacion(a.resultado);
      hist.current = [...hist.current, { role: 'user', content: mensaje }, { role: 'assistant', content: j.respuesta || '' }].slice(-10);
      if (j.archivo_id) archivoId.current = j.archivo_id;
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
    } catch (e: any) {
      agregar({ id: ++N, rol: 'a', texto: e.message || 'Sin conexión con el servidor.' });
      Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
    } finally {
      setEsperando(false);
    }
  };

  const m = texto.match(/^\/(\S*)$/);
  const quitarTildes = (s: string) => s.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
  const sugerencias = m ? cmds.filter((x) => x.cmd.startsWith(quitarTildes(m[1]))).slice(0, 6) : [];
  const elegirCmd = (x: Cmd) => {
    if (['ayuda', 'pendientes', 'recordatorios'].includes(x.cmd)) enviar('/' + x.cmd);
    else setTexto('/' + x.cmd + ' ');
  };

  const nombre = trato(prefs);
  const puedeEnviar = (!!texto.trim() || !!adjunto) && !esperando;

  return (
    <View style={{ flex: 1, backgroundColor: c.hoja }}>
      <Stack.Screen
        options={{
          headerRight: () => (
            <Pressable onPress={nueva} hitSlop={8} style={e.barBtn} accessibilityLabel="Nueva conversación">
              <Icono ios="square.and.pencil" md="edit_square" color={c.ico} size={20} />
            </Pressable>
          ),
        }}
      />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView
          ref={scroll}
          contentInsetAdjustmentBehavior="automatic"
          contentContainerStyle={e.log}
          onContentSizeChange={() => scroll.current?.scrollToEnd({ animated: true })}
          keyboardDismissMode="interactive"
          keyboardShouldPersistTaps="handled"
        >
          <Text style={[e.saludo, { color: c.texto }]}>
            ¡Hola{nombre ? `, ${nombre}` : ''}! Soy IVO. ¿En qué puedo ayudarte?
          </Text>
          <Text style={[e.avisoIa, { color: c.nota }]}>IVO usa inteligencia artificial local para responderte</Text>
          {msgs.map((x) => (
            <Burbuja key={x.id} m={x} c={c} />
          ))}
          {esperando && (
            <View style={e.escribiendo} accessibilityLabel="IVO está escribiendo">
              <ActivityIndicator size="small" color={c.nota} />
            </View>
          )}
        </ScrollView>

        {sugerencias.length > 0 && (
          <View style={[e.sug, { backgroundColor: c.chip, borderColor: c.chipBorde }]}>
            {sugerencias.map((x) => (
              <Pressable key={x.cmd} onPress={() => elegirCmd(x)} style={e.sugFila}>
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
            <Text style={{ color: c.texto, flex: 1 }} numberOfLines={1}>
              {adjunto.nombre}
            </Text>
            <Pressable onPress={() => setAdjunto(null)} accessibilityLabel="Quitar adjunto" hitSlop={10}>
              <Icono ios="xmark.circle.fill" md="cancel" color={c.nota} size={20} />
            </Pressable>
          </View>
        )}

        <View style={[e.barra, { backgroundColor: c.chip, borderColor: c.chipBorde }]}>
          <Pressable onPress={() => elegirFoto(false)} style={e.barraBtn} accessibilityLabel="Adjuntar foto">
            <Icono ios="plus" md="add" color={c.texto} size={18} />
          </Pressable>
          <TextInput
            value={texto}
            onChangeText={setTexto}
            placeholder="Escribe a IVO, / para comandos"
            placeholderTextColor={c.nota}
            style={[e.entrada, { color: c.texto }, Platform.OS === 'web' && ({ outlineStyle: 'none' } as any)]}
            multiline
            numberOfLines={1}
            onSubmitEditing={() => enviar()}
            onKeyPress={(ev: any) => {
              // en la vista previa web Enter envía y Mayús+Enter salta de línea, como en el PC
              if (Platform.OS === 'web' && ev.nativeEvent.key === 'Enter' && !ev.nativeEvent.shiftKey) {
                ev.preventDefault();
                enviar();
              }
            }}
            submitBehavior="submit"
            returnKeyType="send"
          />
          <Pressable onPress={() => elegirFoto(true)} style={e.barraBtn} accessibilityLabel="Tomar foto de la etiqueta">
            <Icono ios="camera" md="photo_camera" color={c.texto} size={18} />
          </Pressable>
          <Pressable
            onPress={() => enviar()}
            disabled={!puedeEnviar}
            style={[e.enviar, { backgroundColor: c.boton, opacity: puedeEnviar ? 1 : 0.45 }]}
            accessibilityLabel="Enviar"
          >
            <Icono ios="arrow.up" md="arrow_upward" color="#fff" size={17} />
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </View>
  );
}

function Burbuja({ m, c }: { m: Msg; c: Colores }) {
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

function Opciones({ ops, c }: { ops: Opcion[]; c: Colores }) {
  const [ocupado, setOcupado] = useState(false);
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
          style={({ pressed }) => [
            e.op,
            { borderColor: c.chipBorde, backgroundColor: c.chip, opacity: ocupado ? 0.45 : 1, transform: [{ scale: pressed ? 0.97 : 1 }] },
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
  barBtn: { width: 36, height: 36, alignItems: 'center', justifyContent: 'center' },
  log: { paddingHorizontal: 16, paddingBottom: 12, gap: 4 },
  saludo: { fontSize: 20, lineHeight: 24.5, fontWeight: '600', marginTop: 16 },
  avisoIa: { fontSize: 12.5, paddingTop: 4, paddingBottom: 10 },
  burbuja: { borderRadius: 22, borderBottomRightRadius: 6, paddingHorizontal: 16, paddingTop: 11, paddingBottom: 12, maxWidth: '82%', marginTop: 8 },
  fotoMsg: { width: 180, height: 135, borderRadius: 14, marginBottom: 8 },
  txt: { fontSize: 15.5, lineHeight: 21 },
  hora: { fontSize: 11, marginTop: 3, marginHorizontal: 4, marginBottom: 6, fontVariant: ['tabular-nums'] },
  ivo: { paddingVertical: 6, paddingHorizontal: 2 },
  accion: { flexDirection: 'row', alignItems: 'center', gap: 6, borderWidth: 1, borderRadius: 10, paddingHorizontal: 10, paddingVertical: 6, marginTop: 4 },
  escribiendo: { paddingVertical: 12, paddingHorizontal: 2, alignItems: 'flex-start' },
  ops: { alignItems: 'flex-end', gap: 8, marginTop: 4, marginBottom: 6 },
  op: { height: 44, borderRadius: 22, borderWidth: 1.5, paddingLeft: 18, paddingRight: 58, justifyContent: 'center', maxWidth: '88%' },
  flecha: { position: 'absolute', right: -2, top: -2, width: 46, height: 46, borderRadius: 23, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  sug: { marginHorizontal: 12, marginBottom: 6, borderWidth: 1, borderRadius: 14, paddingVertical: 4 },
  sugFila: { gap: 2, paddingHorizontal: 12, paddingVertical: 8 },
  sugUso: { fontFamily: Platform.select({ ios: 'Menlo', default: 'monospace' }), fontSize: 13 },
  sugDesc: { fontSize: 13 },
  adjunto: { flexDirection: 'row', alignItems: 'center', gap: 10, marginHorizontal: 12, marginBottom: 6, padding: 8, borderRadius: 14 },
  miniatura: { width: 36, height: 36, borderRadius: 8 },
  barra: {
    flexDirection: 'row',
    alignItems: 'flex-end',
    minHeight: 40,
    marginHorizontal: 12,
    marginBottom: 8,
    paddingVertical: 3,
    paddingHorizontal: 4,
    borderRadius: 21,
    borderWidth: 1,
  },
  barraBtn: { width: 32, height: 32, alignItems: 'center', justifyContent: 'center' },
  entrada: { flex: 1, fontSize: 15, lineHeight: 19.5, paddingHorizontal: 4, paddingTop: 6, paddingBottom: 6, maxHeight: 120 },
  enviar: { width: 32, height: 32, borderRadius: 16, alignItems: 'center', justifyContent: 'center' },
});
