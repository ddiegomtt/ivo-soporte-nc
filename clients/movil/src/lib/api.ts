// Cliente de la API de IVO: la misma que usan el PC (WPF) y la PWA. Solo JSON y multipart.
import { Platform } from 'react-native';

export class ApiError extends Error {
  constructor(mensaje: string, public estado: number) {
    super(mensaje);
  }
}

/** acceso: token de servicio de Cloudflare Access «id:secreto», solo si IVO está publicado con Cloudflare Tunnel. */
export type Sesion = { servidor: string; clave: string; usuario: string; acceso?: string };

type Opciones = { cuerpo?: unknown; otp?: string; timeoutMs?: number };

/** La app pide los 6 dígitos de la verificación en dos pasos cuando el servidor responde «2fa_requerido». */
let pedirCodigo: (() => Promise<string | null>) | null = null;
let alExpirar: (() => void) | null = null;

export function registrarPedirCodigo(f: typeof pedirCodigo) {
  pedirCodigo = f;
}
export function registrarAlExpirar(f: typeof alExpirar) {
  alExpirar = f;
}

export const ETIQUETA = `Celular (${Platform.OS === 'ios' ? 'iPhone' : Platform.OS === 'android' ? 'Android' : 'web'})`;

export function normalizarServidor(s: string): string {
  let u = s.trim().replace(/\/+$/, '');
  if (u && !/^https?:\/\//i.test(u)) u = 'https://' + u;
  return u;
}

async function llamar(base: string, clave: string, acceso: string, metodo: string, ruta: string, o: Opciones = {}): Promise<any> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (clave) headers['X-API-Key'] = clave;
  const [cid, ...resto] = acceso.trim().split(':');
  if (cid && resto.join(':')) {
    headers['CF-Access-Client-Id'] = cid;
    headers['CF-Access-Client-Secret'] = resto.join(':');
  }
  if (o.otp) headers['X-IVO-2FA'] = o.otp;
  let body: any;
  if (o.cuerpo instanceof FormData) body = o.cuerpo;
  else if (o.cuerpo !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(o.cuerpo);
  }
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), o.timeoutMs ?? 30000);
  let resp: Response;
  try {
    resp = await fetch(base + ruta, { method: metodo, headers, body, signal: ctrl.signal });
  } catch (e: any) {
    throw new ApiError(
      e?.name === 'AbortError'
        ? 'El servidor tardó demasiado en responder.'
        : 'Sin conexión con IVO. Revisa la dirección del servidor y tu conexión.',
      0,
    );
  } finally {
    clearTimeout(t);
  }
  const txt = await resp.text();
  let j: any = null;
  try {
    j = txt ? JSON.parse(txt) : null;
  } catch {}
  if (resp.ok) return j;
  if (resp.status === 403 && !j) throw new ApiError('Cloudflare bloqueó la conexión: revisa el token de acceso.', 403);
  const detalle = typeof j?.detail === 'string' ? j.detail : j?.detail ? JSON.stringify(j.detail) : String(resp.status);
  throw new ApiError(detalle, resp.status);
}

/** Llamadas sin sesión: login, vincular, health. */
export function sinSesion(servidor: string, metodo: string, ruta: string, cuerpo?: unknown, acceso = '') {
  return llamar(normalizarServidor(servidor), '', acceso, metodo, ruta, { cuerpo });
}

export function crearApi(s: Sesion) {
  const enviar = async (metodo: string, ruta: string, o: Opciones = {}): Promise<any> => {
    try {
      return await llamar(s.servidor, s.clave, s.acceso ?? '', metodo, ruta, o);
    } catch (e) {
      if (!(e instanceof ApiError) || e.estado !== 401) throw e;
      if (e.message === '2fa_requerido') {
        if (o.otp) throw new ApiError('Código incorrecto', 401);
        const cod = pedirCodigo ? await pedirCodigo() : null;
        if (!cod) throw new ApiError('Verificación cancelada', 401);
        return enviar(metodo, ruta, { ...o, otp: cod });
      }
      alExpirar?.();
      throw new ApiError('Tu sesión en este celular se cerró. Vuelve a entrar.', 401);
    }
  };
  return {
    get: (r: string) => enviar('GET', r),
    post: (r: string, c: unknown = {}) => enviar('POST', r, { cuerpo: c }),
    put: (r: string, c: unknown) => enviar('PUT', r, { cuerpo: c }),
    patch: (r: string, c: unknown) => enviar('PATCH', r, { cuerpo: c }),
    del: (r: string) => enviar('DELETE', r),
    /** Chat: el modelo local corre en CPU y puede tardar; se espera hasta 4 minutos como en el PC. */
    chat: (fd: FormData) => enviar('POST', '/v1/chat', { cuerpo: fd, timeoutMs: 240000 }),
  };
}

export type Api = ReturnType<typeof crearApi>;
