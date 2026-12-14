// Sesión del celular: servidor + clave propia de este dispositivo (la entrega /v1/login o /v1/vincular).
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { Api, crearApi, registrarAlExpirar, Sesion } from './api';
import { borrar, guardar, leer } from './almacen';

export type Prefs = {
  trato: string;
  apodo: string;
  nombre_cuenta: string;
  modo: 'oscuro' | 'claro' | 'sistema';
  sonidos: boolean;
  [k: string]: unknown;
};

export type Yo = { usuario: string; scopes: string[]; aprobador: boolean; admin: boolean; configurar_2fa: boolean };

type Ctx = {
  listo: boolean;
  sesion: Sesion | null;
  api: Api | null;
  yo: Yo | null;
  prefs: Prefs | null;
  entrar: (s: Sesion) => Promise<void>;
  salir: () => Promise<void>;
  recargar: () => Promise<void>;
  guardarPrefs: (c: Partial<Prefs>) => Promise<void>;
};

const C = createContext<Ctx | null>(null);
const K = 'ivo.sesion';

export function trato(p: Prefs | null): string {
  if (!p) return '';
  if (p.trato === 'apodo' && p.apodo) return p.apodo;
  const n = p.nombre_cuenta || '';
  return p.trato === 'completo' ? n : n.split(' ')[0];
}

export function SesionProvider({ children }: { children: ReactNode }) {
  const [listo, setListo] = useState(false);
  const [sesion, setSesion] = useState<Sesion | null>(null);
  const [yo, setYo] = useState<Yo | null>(null);
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  const api = useMemo(() => (sesion ? crearApi(sesion) : null), [sesion]);

  useEffect(() => {
    leer(K)
      .then((t) => t && setSesion(JSON.parse(t)))
      .catch(() => {})
      .finally(() => setListo(true));
  }, []);

  const olvidar = useCallback(async () => {
    await borrar(K);
    setSesion(null);
    setYo(null);
    setPrefs(null);
  }, []);

  useEffect(() => registrarAlExpirar(() => void olvidar()), [olvidar]);

  const recargar = useCallback(async () => {
    if (!api) return;
    const [y, p] = await Promise.all([api.get('/v1/yo'), api.get('/v1/preferencias')]);
    setYo(y);
    setPrefs(p?.datos ?? null);
  }, [api]);

  useEffect(() => {
    recargar().catch(() => {});
  }, [recargar]);

  const entrar = useCallback(async (s: Sesion) => {
    await guardar(K, JSON.stringify(s));
    setSesion(s);
  }, []);

  const salir = useCallback(async () => {
    try {
      await api?.post('/v1/yo/salir');
    } catch {}
    await olvidar();
  }, [api, olvidar]);

  const guardarPrefs = useCallback(
    async (c: Partial<Prefs>) => {
      if (!api) return;
      const r = await api.put('/v1/preferencias', c);
      setPrefs(r?.datos ?? null);
    },
    [api],
  );

  return (
    <C.Provider value={{ listo, sesion, api, yo, prefs, entrar, salir, recargar, guardarPrefs }}>{children}</C.Provider>
  );
}

export function useSesion(): Ctx {
  const c = useContext(C);
  if (!c) throw new Error('useSesion fuera de SesionProvider');
  return c;
}
