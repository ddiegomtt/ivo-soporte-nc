// IVO para Windows: vive en el área de notificación (bandeja). Solo la burbuja (orbe + globo de aviso)
// flota encima de todo. El chat es una ventana normal junto a la bandeja y la Configuración se abre como
// programa de Windows (ventana con marco, redimensionable, con barra lateral al estilo de Ajustes de macOS).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, LogicalSize, Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, ShortcutState};
use tauri_plugin_positioner::{Position, WindowExt};

struct Modo(Mutex<String>);

fn esquina(pos: &Option<String>) -> Position {
    match pos.as_deref() {
        Some("abajo-izquierda") => Position::BottomLeft,
        Some("arriba-derecha") => Position::TopRight,
        Some("arriba-izquierda") => Position::TopLeft,
        _ => Position::BottomRight,
    }
}

/// Avisos sin revisar: se muestran en el tooltip del icono de la bandeja.
#[tauri::command]
fn contador(app: AppHandle, n: u32) {
    if let Some(t) = app.tray_by_id("ivo") {
        let txt = if n == 0 { "IVO · Soporte TI".to_string() } else { format!("IVO · {n} aviso(s) sin revisar") };
        let _ = t.set_tooltip(Some(txt));
    }
}

/// Nombre de la cuenta con que se inició sesión en el equipo (para el saludo del primer uso).
#[tauri::command]
fn nombre_equipo() -> String {
    whoami::realname()
}

/// "alerta": burbuja + globo (no roba el foco) · "chat": ventana de chat · "oculto": solo bandeja.
/// ancho/alto/pos vienen de Ajustes (tamaño del orbe y de los globos, esquina de la pantalla).
#[tauri::command]
fn modo(app: AppHandle, modo: String, ancho: Option<f64>, alto: Option<f64>, pos: Option<String>) -> Result<(), String> {
    let w = app.get_webview_window("bubble").ok_or("sin ventana")?;
    match modo.as_str() {
        "alerta" => {
            let (a, h) = (ancho.unwrap_or(380.0).clamp(200.0, 700.0), alto.unwrap_or(150.0).clamp(80.0, 400.0));
            w.set_size(LogicalSize::new(a, h)).map_err(|e| e.to_string())?;
            let _ = w.move_window(esquina(&pos));
            w.set_always_on_top(true).map_err(|e| e.to_string())?;
            let _ = w.set_skip_taskbar(true);
            w.show().map_err(|e| e.to_string())?;
        }
        "chat" => {
            // ventana normal: no queda encima de los demás programas y aparece en la barra de tareas
            w.set_size(LogicalSize::new(420.0, 680.0)).map_err(|e| e.to_string())?;
            let _ = w.move_window(esquina(&pos));
            w.set_always_on_top(false).map_err(|e| e.to_string())?;
            let _ = w.set_skip_taskbar(false);
            w.show().map_err(|e| e.to_string())?;
            w.set_focus().map_err(|e| e.to_string())?;
        }
        _ => w.hide().map_err(|e| e.to_string())?,
    }
    *app.state::<Modo>().0.lock().unwrap() = modo.clone();
    let _ = app.emit("modo", modo);
    Ok(())
}

/// Configuración como programa de Windows. Async: crear ventanas desde un comando síncrono bloquea en Windows.
#[tauri::command]
async fn abrir_panel(app: AppHandle, seccion: Option<String>) -> Result<(), String> {
    let sec: String = seccion.unwrap_or_default().chars().filter(|c| c.is_ascii_lowercase()).take(20).collect();
    if let Some(p) = app.get_webview_window("panel") {
        let _ = p.unminimize();
        p.show().map_err(|e| e.to_string())?;
        p.set_focus().map_err(|e| e.to_string())?;
        if !sec.is_empty() {
            let _ = p.eval(&format!("window.irSeccion&&window.irSeccion('{sec}')"));
        }
        return Ok(());
    }
    let mut url = app.get_webview_window("bubble").ok_or("sin ventana")?.url().map_err(|e| e.to_string())?;
    url.set_path("/");
    url.set_query(Some(&if sec.is_empty() { "mode=panel".to_string() } else { format!("mode=panel&s={sec}") }));
    url.set_fragment(None);
    WebviewWindowBuilder::new(&app, "panel", WebviewUrl::External(url))
        .title("Configuración de IVO")
        .inner_size(1000.0, 700.0)
        .min_inner_size(760.0, 520.0)
        .center()
        .resizable(true)
        .decorations(true)
        .always_on_top(false)
        .build()
        .map_err(|e| e.to_string())?;
    Ok(())
}

fn alternar_chat(app: &AppHandle) {
    let actual = app.state::<Modo>().0.lock().unwrap().clone();
    let _ = modo(app.clone(), if actual == "chat" { "oculto".into() } else { "chat".into() }, None, None, None);
}

/// "Que nada lo suspenda": mientras IVO corre, Windows no entra en suspensión (la pantalla sí puede
/// apagarse) y el proceso queda fuera del modo eficiencia / EcoQoS que frena apps en segundo plano.
#[cfg(windows)]
fn siempre_activo() {
    use windows_sys::Win32::System::Power::{SetThreadExecutionState, ES_CONTINUOUS, ES_SYSTEM_REQUIRED};
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcess, ProcessPowerThrottling, SetProcessInformation, PROCESS_POWER_THROTTLING_CURRENT_VERSION,
        PROCESS_POWER_THROTTLING_EXECUTION_SPEED, PROCESS_POWER_THROTTLING_STATE,
    };
    unsafe {
        // ES_CONTINUOUS: queda vigente hasta que el proceso termine (lo llama el hilo principal, que vive todo el tiempo)
        SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED);
        let st = PROCESS_POWER_THROTTLING_STATE {
            Version: PROCESS_POWER_THROTTLING_CURRENT_VERSION,
            ControlMask: PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
            StateMask: 0, // 0 = sin limitación de velocidad
        };
        SetProcessInformation(
            GetCurrentProcess(),
            ProcessPowerThrottling,
            &st as *const _ as *const core::ffi::c_void,
            std::mem::size_of::<PROCESS_POWER_THROTTLING_STATE>() as u32,
        );
    }
}
#[cfg(not(windows))]
fn siempre_activo() {}

fn main() {
    tauri::Builder::default()
        .manage(Modo(Mutex::new("oculto".into())))
        .plugin(tauri_plugin_single_instance::init(|app, _, _| alternar_chat(app)))
        .plugin(tauri_plugin_positioner::init())
        .plugin(tauri_plugin_autostart::init(
            tauri_plugin_autostart::MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _sc, ev| {
                    if ev.state() == ShortcutState::Pressed {
                        alternar_chat(app)
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![modo, nombre_equipo, contador, abrir_panel])
        .setup(|app| {
            use tauri_plugin_autostart::ManagerExt;
            let _ = app.autolaunch().enable();             // arranca con Windows
            siempre_activo();
            app.global_shortcut().register("ctrl+alt+j")?;
            let abrir = MenuItem::with_id(app, "abrir", "Abrir chat (Ctrl+Alt+J)", true, None::<&str>)?;
            let config = MenuItem::with_id(app, "config", "Configuración…", true, None::<&str>)?;
            let salir = MenuItem::with_id(app, "salir", "Salir", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&abrir, &config, &salir])?;
            TrayIconBuilder::with_id("ivo")
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("IVO · Soporte TI")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, ev| match ev.id.as_ref() {
                    "abrir" => { let _ = modo(app.clone(), "chat".into(), None, None, None); }
                    "config" => {
                        let a = app.clone();
                        tauri::async_runtime::spawn(async move { let _ = abrir_panel(a, None).await; });
                    }
                    "salir" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, ev| {
                    tauri_plugin_positioner::on_tray_event(tray.app_handle(), &ev);
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = ev {
                        alternar_chat(tray.app_handle());
                    }
                })
                .build(app)?;
            Ok(())
        })
        .on_window_event(|w, ev| {
            // Cerrar la burbuja/chat = volver a la bandeja; el asistente sigue escuchando avisos.
            // La ventana de Configuración sí se cierra (se crea de nuevo al abrirla).
            if let WindowEvent::CloseRequested { api, .. } = ev {
                if w.label() != "bubble" {
                    return;
                }
                api.prevent_close();
                let _ = modo(w.app_handle().clone(), "oculto".into(), None, None, None);
            }
        })
        .run(tauri::generate_context!())
        .expect("error al iniciar IVO");
}
