export const TIPOS: Record<string, string> = {
  ticket: 'Ticket',
  cuenta: 'Cuenta',
  cambio: 'Cambio',
  asignacion: 'Asignación',
  devolucion: 'Devolución',
  prestamo: 'Préstamo',
  baja: 'Baja',
  respuesta: 'Respuesta',
  otro: 'Otro',
  ticket_respaldo: 'Ticket de respaldo',
};

export const ESTADOS: Record<string, string> = {
  nuevo: 'Nuevo',
  en_curso: 'En curso',
  esperando: 'Esperando',
  hecho: 'Hecho',
  descartado: 'Descartado',
};

export function hace(horas: number | null | undefined): string {
  if (horas == null) return '';
  if (horas < 1) return `hace ${Math.max(1, Math.floor(horas * 60))} min`;
  if (horas < 24) return `hace ${Math.floor(horas)} h`;
  return `hace ${Math.floor(horas / 24)} d`;
}

/** Fecha corta local «13-12 18:40» desde UTC del servidor («2026-12-13 21:40:00»). */
export function corto(ts: string): string {
  if (!ts) return '';
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : ts.replace(' ', 'T') + 'Z');
  if (isNaN(d.getTime())) return ts;
  const p = (n: number) => String(n).padStart(2, '0');
  return `${p(d.getDate())}-${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
