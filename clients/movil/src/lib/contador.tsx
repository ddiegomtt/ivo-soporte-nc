// Contador del Panel (aprobaciones pendientes + urgentes), consultado cada 60 s en /v1/panel.
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from 'react';
import { useSesion } from './sesion';

type Ctx = {
  pendientes: number;
  refrescar: () => Promise<void>;
};

const C = createContext<Ctx>({ pendientes: 0, refrescar: async () => {} });

export function ContadorProvider({ children }: { children: ReactNode }) {
  const { api } = useSesion();
  const [pendientes, setPendientes] = useState(0);

  const refrescar = useCallback(async () => {
    if (!api) return;
    try {
      const p = await api.get('/v1/panel');
      setPendientes((p?.aprobar?.length ?? 0) + (p?.tiempos?.urgentes ?? 0));
    } catch {}
  }, [api]);

  useEffect(() => {
    if (!api) {
      setPendientes(0);
      return;
    }
    refrescar();
    const id = setInterval(refrescar, 60000);
    return () => clearInterval(id);
  }, [api, refrescar]);

  return <C.Provider value={{ pendientes, refrescar }}>{children}</C.Provider>;
}

export function useContador(): Ctx {
  return useContext(C);
}
