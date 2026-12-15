// Estado compartido del chat en memoria: permite iniciar «Nueva conversación» desde el menú lateral o el chat.
import * as Haptics from 'expo-haptics';
import type { AndroidSymbol, SFSymbol } from 'expo-symbols';
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { Platform } from 'react-native';
import { useSesion } from './sesion';

export type Adjunto = { uri: string; nombre: string; tipo: string };
export type Opcion = { texto: string; ios: SFSymbol; md: AndroidSymbol; accion: () => Promise<void> };
export type Msg =
  | { id: number; rol: 'u'; texto: string; hora: string; adjunto?: Adjunto }
  | { id: number; rol: 'a' | 't'; texto: string }
  | { id: number; rol: 'ops'; opciones: Opcion[] };
export type Cmd = { cmd: string; uso: string; desc: string };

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

type Ctx = {
  msgs: Msg[];
  esperando: boolean;
  cmds: Cmd[];
  enviar: (texto: string, adjunto?: Adjunto | null) => Promise<void>;
  nueva: () => void;
  agregarAviso: (texto: string) => void;
};

const C = createContext<Ctx | null>(null);

export function ConversacionProvider({ children }: { children: ReactNode }) {
  const { api, sesion } = useSesion();
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [esperando, setEsperando] = useState(false);
  const [cmds, setCmds] = useState<Cmd[]>([]);
  const hist = useRef<{ role: string; content: string }[]>([]);
  const archivoId = useRef<string | null>(null);

  useEffect(() => {
    if (!api) {
      setCmds([]);
      return;
    }
    api.get('/v1/comandos').then(setCmds).catch(() => {});
  }, [api]);

  const agregar = useCallback((...m: Msg[]) => setMsgs((x) => [...x, ...m]), []);
  const quitarOps = useCallback((id: number) => setMsgs((x) => x.filter((m) => m.id !== id)), []);

  const nueva = useCallback(() => {
    setMsgs([]);
    hist.current = [];
    archivoId.current = null;
  }, []);

  // Al cerrar sesión se limpia la conversación en memoria
  useEffect(() => {
    if (!sesion) nueva();
  }, [sesion, nueva]);

  const agregarAviso = useCallback(
    (texto: string) => {
      agregar({ id: ++N, rol: 'a', texto });
    },
    [agregar],
  );

  const tarjetaImportacion = useCallback(
    (r: any) => {
      const id = ++N;
      const decidir = (dec: 'aplicar' | 'rechazar') => async () => {
        try {
          const j = await api!.post(`/v1/importaciones/${r.id}/${dec}`);
          quitarOps(id);
          agregar({
            id: ++N,
            rol: 'a',
            texto:
              dec === 'aplicar'
                ? `Listo: **${j.insertados} nuevos** y **${j.actualizados} actualizados**.`
                : 'Importación descartada.',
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
    },
    [api, agregar, quitarOps],
  );

  const enviar = useCallback(
    async (texto: string, adj?: Adjunto | null) => {
      const t = texto.trim();
      if ((!t && !adj) || !api || esperando) return;
      const mensaje = t || '¿Qué ves en el adjunto?';
      agregar({ id: ++N, rol: 'u', texto: mensaje, hora: hora(), adjunto: adj ?? undefined });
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
        for (const a of j.acciones || []) {
          if (a.herramienta === 'importar_inventario' && a.resultado?.id) tarjetaImportacion(a.resultado);
        }
        hist.current = [...hist.current, { role: 'user', content: mensaje }, { role: 'assistant', content: j.respuesta || '' }].slice(-10);
        if (j.archivo_id) archivoId.current = j.archivo_id;
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success).catch(() => {});
      } catch (e: any) {
        agregar({ id: ++N, rol: 'a', texto: e.message || 'Sin conexión con el servidor.' });
        Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error).catch(() => {});
      } finally {
        setEsperando(false);
      }
    },
    [api, esperando, agregar, tarjetaImportacion],
  );

  return (
    <C.Provider value={{ msgs, esperando, cmds, enviar, nueva, agregarAviso }}>{children}</C.Provider>
  );
}

export function useConversacion(): Ctx {
  const c = useContext(C);
  if (!c) throw new Error('useConversacion fuera de ConversacionProvider');
  return c;
}
