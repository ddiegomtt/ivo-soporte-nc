// Guarda la sesión en el llavero del sistema (Keychain en iPhone, Keystore en Android).
// En la vista previa web cae a localStorage, que solo sirve para probar.
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const web = Platform.OS === 'web';

export async function leer(k: string): Promise<string | null> {
  if (web) return globalThis.localStorage?.getItem(k) ?? null;
  return SecureStore.getItemAsync(k);
}

export async function guardar(k: string, v: string): Promise<void> {
  if (web) return void globalThis.localStorage?.setItem(k, v);
  await SecureStore.setItemAsync(k, v, { keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY });
}

export async function borrar(k: string): Promise<void> {
  if (web) return void globalThis.localStorage?.removeItem(k);
  await SecureStore.deleteItemAsync(k);
}
