// IVO para Windows. El orbe flota siempre encima (se puede arrastrar y recuerda dónde lo dejas, también la
// pantalla); al tocarlo se abre el chat, que es una ventana normal. Los avisos salen como globos junto al orbe.
// Ctrl+Alt+J abre el chat en la pantalla donde está el cursor; Ctrl+Alt+K minimiza el orbe a la bandeja.
// La Configuración se abre como programa de Windows (ventana con marco, estilo Ajustes de macOS).
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{
    menu::{Menu, MenuItem, PredefinedMenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    AppHandle, Emitter, Manager, Monitor, PhysicalPosition, PhysicalSize, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

/// Argumentos de WebView2: iguales para todas las ventanas (si difieren, Windows no crea la segunda).
/// Los sonidos de aviso suenan sin que antes se haya hecho clic en la ventana.
const ARGS_WEBVIEW: &str =
    "--disable-features=msWebOOUI,msPdfOOUI,msSmartScreenProtection --autoplay-policy=no-user-gesture-required";
const CHAT: (f64, f64) = (420.0, 680.0);
const BARRA_TAREAS: f64 = 52.0; // margen inferior aproximado (lógico) para no tapar la barra de tareas

#[derive(Serialize, Deserialize, Clone, Default)]
struct Guardado {
    x: f64,
    y: f64,
    #[serde(default)]
    pantalla: String,
}

struct Estado {
    modo: String,
    minimizado: bool,
    ancla: Option<(f64, f64)>, // centro del orbe en píxeles físicos de escritorio
    pantalla: String,          // pantalla fija elegida en Configuración ("" = donde lo dejes)
    tam: f64,                  // diámetro del orbe (lógico)
    der: bool,
    arriba: bool,
    alerta: (f64, f64),        // tamaño de la ventana de avisos (lógico)
}
struct App(Mutex<Estado>);
static GEN_GUARDADO: AtomicU64 = AtomicU64::new(0);

#[derive(Serialize, Clone)]
struct Lado {
    der: bool,
    arriba: bool,
}

fn pad(tam: f64) -> f64 {
    (tam * 0.35).max(14.0).round()
}

fn archivo(app: &AppHandle) -> Option<PathBuf> {
    app.path().app_config_dir().ok().map(|d| d.join("ancla.json"))
}

fn leer(app: &AppHandle) -> Guardado {
    archivo(app)
        .and_then(|f| std::fs::read_to_string(f).ok())
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default()
}

/// Guarda la posición 600 ms después del último movimiento (arrastrar genera muchos eventos).
fn guardar_luego(app: &AppHandle) {
    let g = GEN_GUARDADO.fetch_add(1, Ordering::SeqCst) + 1;
    let app = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(600));
        if GEN_GUARDADO.load(Ordering::SeqCst) != g {
            return;
        }
        let e = app.state::<App>();
        let e = e.0.lock().unwrap();
        if let (Some((x, y)), Some(f)) = (e.ancla, archivo(&app)) {
            let _ = std::fs::create_dir_all(f.parent().unwrap());
            let _ = std::fs::write(f, serde_json::to_string(&Guardado { x, y, pantalla: e.pantalla.clone() }).unwrap());
        }
    });
}

fn ventana(app: &AppHandle) -> Option<WebviewWindow> {
    app.get_webview_window("bubble")
}

fn monitores(w: &WebviewWindow) -> Vec<Monitor> {
    w.available_monitors().unwrap_or_default()
}

fn contiene(m: &Monitor, x: f64, y: f64) -> bool {
    let (p, s) = (m.position(), m.size());
    x >= p.x as f64 && y >= p.y as f64 && x < p.x as f64 + s.width as f64 && y < p.y as f64 + s.height as f64
}

fn monitor_en(w: &WebviewWindow, x: f64, y: f64) -> Option<Monitor> {
    monitores(w).into_iter().find(|m| contiene(m, x, y)).or_else(|| w.primary_monitor().ok().flatten())
}

fn monitor_nombre(w: &WebviewWindow, nombre: &str) -> Option<Monitor> {
    monitores(w).into_iter().find(|m| m.name().map(|n| n == nombre).unwrap_or(false))
}

/// Ancla por defecto: la esquina elegida en Configuración, en la pantalla indicada.
fn ancla_esquina(m: &Monitor, tam: f64, pos: &str) -> (f64, f64) {
    let (p, s, f) = (m.position(), m.size(), m.scale_factor());
    let r = (tam / 2.0 + 24.0) * f;
    let x = if pos.ends_with("izquierda") { p.x as f64 + r } else { p.x as f64 + s.width as f64 - r };
    let y = if pos.starts_with("arriba") { p.y as f64 + r } else { p.y as f64 + s.height as f64 - r - BARRA_TAREAS * f };
    (x, y)
}

/// Lleva el ancla a otra pantalla conservando su posición relativa (misma esquina, misma proporción).
fn trasladar(a: (f64, f64), de: &Monitor, a_m: &Monitor) -> (f64, f64) {
    let (p0, s0, p1, s1) = (de.position(), de.size(), a_m.position(), a_m.size());
    let fx = ((a.0 - p0.x as f64) / s0.width as f64).clamp(0.02, 0.98);
    let fy = ((a.1 - p0.y as f64) / s0.height as f64).clamp(0.02, 0.98);
    (p1.x as f64 + fx * s1.width as f64, p1.y as f64 + fy * s1.height as f64)
}

/// Mantiene el ancla dentro de su pantalla (por si se desconectó un monitor o cambió la resolución).
fn ancla_valida(w: &WebviewWindow, e: &mut Estado, pos: &str) -> (f64, f64, Monitor) {
    if !e.pantalla.is_empty() {
        if let Some(m) = monitor_nombre(w, &e.pantalla) {
            let a = match e.ancla {
                Some(a) if contiene(&m, a.0, a.1) => a,
                Some(a) => monitor_en(w, a.0, a.1).map(|de| trasladar(a, &de, &m)).unwrap_or_else(|| ancla_esquina(&m, e.tam, pos)),
                None => ancla_esquina(&m, e.tam, pos),
            };
            e.ancla = Some(a);
            return (a.0, a.1, m);
        }
    }
    let a = e.ancla.filter(|a| monitores(w).iter().any(|m| contiene(m, a.0, a.1)));
    let m = match a {
        Some(a) => monitor_en(w, a.0, a.1),
        None => w.primary_monitor().ok().flatten(),
    };
    let m = m.or_else(|| monitores(w).into_iter().next()).expect("sin pantallas");
    let a = a.unwrap_or_else(|| ancla_esquina(&m, e.tam, pos));
    e.ancla = Some(a);
    (a.0, a.1, m)
}

fn acotar(m: &Monitor, x: f64, y: f64, w: f64, h: f64) -> (f64, f64) {
    let (p, s, f) = (m.position(), m.size(), m.scale_factor());
    let x = x.clamp(p.x as f64, (p.x as f64 + s.width as f64 - w).max(p.x as f64));
    let y = y.clamp(p.y as f64, (p.y as f64 + s.height as f64 - h - BARRA_TAREAS * f * 0.5).max(p.y as f64));
    (x, y)
}

/// Coloca la ventana según el modo: el centro del orbe queda siempre sobre el ancla.
fn aplicar(app: &AppHandle, w: &WebviewWindow, e: &mut Estado, pos: &str) -> Result<Lado, String> {
    let (ax, ay, m) = ancla_valida(w, e, pos);
    let f = m.scale_factor();
    let (mp, ms) = (m.position(), m.size());
    e.der = ax > mp.x as f64 + ms.width as f64 / 2.0;
    e.arriba = ay < mp.y as f64 + ms.height as f64 / 2.0;
    let (s, p) = (e.tam, pad(e.tam));
    let lado = Lado { der: e.der, arriba: e.arriba };
    let _ = app.emit_to("bubble", "lado", lado.clone());
    let e_str = |r: tauri::Result<()>| r.map_err(|x| x.to_string());
    match e.modo.as_str() {
        "orbe" | "alerta" => {
            let (lw, lh) = if e.modo == "orbe" { (s + 2.0 * p, s + 2.0 * p) } else { e.alerta };
            let (ww, wh) = (lw * f, lh * f);
            let cx = if e.der { ww - (p + s / 2.0) * f } else { (p + s / 2.0) * f };
            let cy = if e.arriba { (p + s / 2.0) * f } else { wh - (p + s / 2.0) * f };
            e_str(w.set_size(PhysicalSize::new(ww.round() as u32, wh.round() as u32)))?;
            e_str(w.set_position(PhysicalPosition::new((ax - cx).round() as i32, (ay - cy).round() as i32)))?;
            let _ = w.set_always_on_top(true);
            let _ = w.set_skip_taskbar(true);
            e_str(w.show())?;
        }
        "chat" => {
            let (ww, wh) = (CHAT.0 * f, CHAT.1 * f);
            let r = (p + s / 2.0) * f;
            let x = if e.der { ax + r - ww } else { ax - r };
            let y = if e.arriba { ay - r } else { ay + r - wh };
            let (x, y) = acotar(&m, x, y, ww, wh);
            e_str(w.set_size(PhysicalSize::new(ww.round() as u32, wh.round() as u32)))?;
            e_str(w.set_position(PhysicalPosition::new(x.round() as i32, y.round() as i32)))?;
            let _ = w.set_always_on_top(false); // ventana normal: no tapa otros programas
            let _ = w.set_skip_taskbar(false);
            e_str(w.show())?;
            let _ = w.unminimize();
            e_str(w.set_focus())?;
        }
        _ => e_str(w.hide())?,
    }
    Ok(lado)
}

/// orbe · alerta (orbe + globos, no roba el foco) · chat · oculto (bandeja) · reposo (orbe u oculto si está minimizado).
#[tauri::command]
fn modo(app: AppHandle, modo: String, ancho: Option<f64>, alto: Option<f64>, tam: Option<f64>, pos: Option<String>) -> Result<Lado, String> {
    let w = ventana(&app).ok_or("sin ventana")?;
    let lado;
    let destino;
    {
        let st = app.state::<App>();
        let mut e = st.0.lock().unwrap();
        if let Some(t) = tam {
            e.tam = t.clamp(40.0, 140.0);
        }
        if let (Some(a), Some(h)) = (ancho, alto) {
            e.alerta = (a.clamp(200.0, 760.0), h.clamp(80.0, 480.0));
        }
        destino = match modo.as_str() {
            "reposo" => if e.minimizado { "oculto" } else { "orbe" }.to_string(),
            "orbe" | "alerta" | "chat" | "oculto" => modo.clone(),
            _ => return Err("modo desconocido".into()),
        };
        if destino == "chat" || destino == "alerta" {
            e.minimizado = false; // un aviso o abrir el chat lo traen de vuelta
        }
        e.modo = destino.clone();
        lado = aplicar(&app, &w, &mut e, pos.as_deref().unwrap_or("abajo-derecha"))?;
    }
    let _ = app.emit_to("bubble", "modo", destino);
    Ok(lado)
}

/// Esquina elegida en Configuración: mueve el orbe allí (en su pantalla actual).
#[tauri::command]
fn colocar(app: AppHandle, pos: String) -> Result<(), String> {
    let w = ventana(&app).ok_or("sin ventana")?;
    let st = app.state::<App>();
    let mut e = st.0.lock().unwrap();
    let (ax, ay, _) = ancla_valida(&w, &mut e, &pos);
    let m = monitor_en(&w, ax, ay).ok_or("sin pantalla")?;
    e.ancla = Some(ancla_esquina(&m, e.tam, &pos));
    aplicar(&app, &w, &mut e, &pos)?;
    drop(e);
    guardar_luego(&app);
    Ok(())
}

#[derive(Serialize)]
struct Pantalla {
    nombre: String,
    ancho: u32,
    alto: u32,
    principal: bool,
}
#[derive(Serialize)]
struct Pantallas {
    lista: Vec<Pantalla>,
    fija: String,
}

#[tauri::command]
fn pantallas(app: AppHandle) -> Result<Pantallas, String> {
    let w = ventana(&app).ok_or("sin ventana")?;
    let prim = w.primary_monitor().ok().flatten().and_then(|m| m.name().cloned());
    let lista = monitores(&w)
        .iter()
        .map(|m| {
            let n = m.name().cloned().unwrap_or_default();
            Pantalla { principal: prim.as_ref() == Some(&n), nombre: n, ancho: m.size().width, alto: m.size().height }
        })
        .collect();
    Ok(Pantallas { lista, fija: app.state::<App>().0.lock().unwrap().pantalla.clone() })
}

/// Fija el orbe en una pantalla ("" = donde lo dejes). Se traslada al instante.
#[tauri::command]
fn fijar_pantalla(app: AppHandle, nombre: String) -> Result<(), String> {
    let w = ventana(&app).ok_or("sin ventana")?;
    let st = app.state::<App>();
    let mut e = st.0.lock().unwrap();
    e.pantalla = nombre.chars().take(200).collect();
    aplicar(&app, &w, &mut e, "abajo-derecha")?;
    drop(e);
    guardar_luego(&app);
    Ok(())
}

/// Menú del clic derecho sobre el orbe.
#[tauri::command]
fn menu_orbe(app: AppHandle) -> Result<(), String> {
    let w = ventana(&app).ok_or("sin ventana")?;
    let m = Menu::with_items(
        &app,
        &[
            &MenuItem::with_id(&app, "o_chat", "Abrir chat\tCtrl+Alt+J", true, None::<&str>).map_err(|e| e.to_string())?,
            &MenuItem::with_id(&app, "config", "Abrir configuración", true, None::<&str>).map_err(|e| e.to_string())?,
            &PredefinedMenuItem::separator(&app).map_err(|e| e.to_string())?,
            &MenuItem::with_id(&app, "o_min", "Minimizar a la bandeja\tCtrl+Alt+K", true, None::<&str>).map_err(|e| e.to_string())?,
            &MenuItem::with_id(&app, "salir", "Salir de IVO", true, None::<&str>).map_err(|e| e.to_string())?,
        ],
    )
    .map_err(|e| e.to_string())?;
    w.popup_menu(&m).map_err(|e| e.to_string())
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
    let mut url = ventana(&app).ok_or("sin ventana")?.url().map_err(|e| e.to_string())?;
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
        .additional_browser_args(ARGS_WEBVIEW)
        .build()
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(windows)]
fn powershell(script: &str, envs: &[(&str, &str)]) -> std::io::Result<std::process::Child> {
    use std::os::windows::process::CommandExt;
    let mut c = std::process::Command::new("powershell.exe");
    c.args(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-Command", script])
        .creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    for (k, v) in envs {
        c.env(k, v);
    }
    c.spawn()
}
#[cfg(not(windows))]
fn powershell(_: &str, _: &[(&str, &str)]) -> std::io::Result<std::process::Child> {
    Err(std::io::Error::new(std::io::ErrorKind::Unsupported, "solo Windows"))
}

/// Deja listo el agente de Outlook de este PC con la clave del usuario (sin Python ni pasos manuales):
/// guarda %APPDATA%\IVO\agentes.json y registra la tarea programada IVO\Outlook, que se relanza sola.
#[tauri::command]
async fn agentes(app: AppHandle, clave: String, url: String) -> Result<bool, String> {
    if clave.len() < 8 || clave.len() > 200 || !clave.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c)) {
        return Err("clave inválida".into());
    }
    if !url.starts_with("https://") || url.len() > 100 || url.chars().any(|c| c.is_whitespace() || "'\"`$;".contains(c)) {
        return Err("dirección inválida".into());
    }
    let exe = app.path().resource_dir().map_err(|e| e.to_string())?.join("agentes").join("ivo-agentes.exe");
    if !exe.exists() {
        return Ok(false); // instalación sin agentes (desarrollo)
    }
    let dir = PathBuf::from(std::env::var("APPDATA").map_err(|e| e.to_string())?).join("IVO");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let cfg = serde_json::json!({ "JARVIS_URL": url, "JARVIS_KEY": clave });
    std::fs::write(dir.join("agentes.json"), cfg.to_string()).map_err(|e| e.to_string())?;
    let ruta = exe.to_string_lossy().replace('\'', "''");
    let script = format!(
        "$ErrorActionPreference='Stop'; $exe='{ruta}'; Get-Process ivo-agentes -ErrorAction SilentlyContinue | Stop-Process -Force; \
         $a=New-ScheduledTaskAction -Execute $exe -Argument 'outlook' -WorkingDirectory (Split-Path $exe); \
         $t=New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"; \
         $s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -RestartCount 9999 \
            -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew; \
         $p=New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" -LogonType Interactive -RunLevel Limited; \
         Register-ScheduledTask -TaskPath '\\IVO\\' -TaskName 'Outlook' -Action $a -Trigger $t -Settings $s -Principal $p -Force | Out-Null; \
         Start-ScheduledTask -TaskPath '\\IVO\\' -TaskName 'Outlook'"
    );
    let st = powershell(&script, &[]).map_err(|e| e.to_string())?.wait().map_err(|e| e.to_string())?;
    Ok(st.success())
}

/// Actualización automática: descarga el instalador desde el mismo servidor, comprueba su SHA-256,
/// lo instala en modo pasivo y vuelve a abrir IVO.
#[tauri::command]
fn actualizar(app: AppHandle, url: String, sha256: String) -> Result<(), String> {
    let base = ventana(&app).ok_or("sin ventana")?.url().map_err(|e| e.to_string())?;
    let origen = format!("{}://{}/descargas/", base.scheme(), base.host_str().unwrap_or(""));
    let nombre = url.strip_prefix(&origen).ok_or("el instalador debe venir del servidor de IVO")?;
    let ok_nombre = nombre.starts_with("IVO_") && nombre.ends_with("_x64-setup.exe") && nombre.len() < 60
        && nombre.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c));
    if !ok_nombre || sha256.len() != 64 || !sha256.chars().all(|c| c.is_ascii_hexdigit()) {
        return Err("actualización inválida".into());
    }
    let yo = std::env::current_exe().map_err(|e| e.to_string())?.to_string_lossy().replace('\'', "''");
    let script = format!(
        "$ErrorActionPreference='Stop'; $f=Join-Path $env:TEMP '{nombre}'; \
         Invoke-WebRequest -UseBasicParsing -Uri '{url}' -OutFile $f; \
         if ((Get-FileHash $f -Algorithm SHA256).Hash -ne '{h}') {{ Remove-Item $f; exit 3 }}; \
         Start-Sleep -Seconds 2; Start-Process -FilePath $f -ArgumentList '/P' -Wait; Remove-Item $f -ErrorAction SilentlyContinue; \
         Start-Process -FilePath '{yo}'",
        h = sha256.to_uppercase()
    );
    powershell(&script, &[]).map_err(|e| e.to_string())?;
    // da tiempo a que empiece la descarga; el instalador cierra IVO si sigue abierto
    let a = app.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(1));
        a.exit(0)
    });
    Ok(())
}

fn alternar_chat(app: &AppHandle) {
    let actual = app.state::<App>().0.lock().unwrap().modo.clone();
    let _ = modo(app.clone(), if actual == "chat" { "reposo".into() } else { "chat".into() }, None, None, None, None);
}

/// Ctrl+Alt+J: abre el chat en la pantalla donde está el cursor (si el orbe está en otra, se cambia de pantalla).
fn abrir_donde_cursor(app: &AppHandle) {
    let Some(w) = ventana(app) else { return };
    if let Ok(c) = w.cursor_position() {
        let st = app.state::<App>();
        let mut e = st.0.lock().unwrap();
        if let (Some(a), Some(m_cursor)) = (e.ancla, monitor_en(&w, c.x, c.y)) {
            let otra = !contiene(&m_cursor, a.0, a.1);
            if otra {
                if let Some(de) = monitor_en(&w, a.0, a.1) {
                    e.ancla = Some(trasladar(a, &de, &m_cursor));
                    if !e.pantalla.is_empty() {
                        e.pantalla = m_cursor.name().cloned().unwrap_or_default();
                    }
                }
                e.modo = "oculto".into(); // así el atajo abre (no cierra) el chat en la pantalla nueva
            }
            drop(e);
            if otra {
                guardar_luego(app);
            }
        }
    }
    alternar_chat(app);
}

/// Ctrl+Alt+K: minimiza el orbe a la bandeja o lo trae de vuelta.
fn alternar_minimizado(app: &AppHandle) {
    let min = {
        let st = app.state::<App>();
        let mut e = st.0.lock().unwrap();
        e.minimizado = !(e.minimizado || e.modo == "oculto");
        e.minimizado
    };
    let _ = modo(app.clone(), if min { "oculto".into() } else { "orbe".into() }, None, None, None, None);
}

/// Posición del cursor respecto del orbe (lógica), ~8 veces por segundo, para que el orbe lo mire.
fn seguir_cursor(app: AppHandle) {
    std::thread::spawn(move || {
        let mut ultimo = (f64::NAN, f64::NAN);
        loop {
            std::thread::sleep(Duration::from_millis(120));
            let Some(w) = ventana(&app) else { continue };
            let (ancla, modo) = {
                let e = app.state::<App>();
                let e = e.0.lock().unwrap();
                (e.ancla, e.modo.clone())
            };
            if modo != "orbe" && modo != "alerta" {
                continue;
            }
            let (Some(a), Ok(c)) = (ancla, w.cursor_position()) else { continue };
            if (c.x - ultimo.0).abs() < 2.0 && (c.y - ultimo.1).abs() < 2.0 {
                continue;
            }
            ultimo = (c.x, c.y);
            let f = w.scale_factor().unwrap_or(1.0);
            let (dx, dy) = ((c.x - a.0) / f, (c.y - a.1) / f);
            let _ = app.emit_to("bubble", "cursor", serde_json::json!({ "dx": dx, "dy": dy, "dist": dx.hypot(dy) }));
        }
    });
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
        SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED);
        let st = PROCESS_POWER_THROTTLING_STATE {
            Version: PROCESS_POWER_THROTTLING_CURRENT_VERSION,
            ControlMask: PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
            StateMask: 0,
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

fn atajo(c: Code) -> Shortcut {
    Shortcut::new(Some(Modifiers::CONTROL | Modifiers::ALT), c)
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| alternar_chat(app)))
        .plugin(tauri_plugin_autostart::init(tauri_plugin_autostart::MacosLauncher::LaunchAgent, None))
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, sc, ev| {
                    if ev.state() != ShortcutState::Pressed {
                        return;
                    }
                    if *sc == atajo(Code::KeyJ) {
                        abrir_donde_cursor(app)
                    } else if *sc == atajo(Code::KeyK) {
                        alternar_minimizado(app)
                    }
                })
                .build(),
        )
        .invoke_handler(tauri::generate_handler![
            modo, nombre_equipo, contador, abrir_panel, colocar, pantallas, fijar_pantalla, menu_orbe, agentes, actualizar
        ])
        // menú de la bandeja y del clic derecho sobre el orbe
        .on_menu_event(|app, ev| match ev.id.as_ref() {
            "abrir" | "o_chat" => {
                let _ = modo(app.clone(), "chat".into(), None, None, None, None);
            }
            "config" => {
                let a = app.clone();
                tauri::async_runtime::spawn(async move {
                    let _ = abrir_panel(a, None).await;
                });
            }
            "o_min" | "minimizar" => alternar_minimizado(app),
            "salir" => app.exit(0),
            _ => {}
        })
        .setup(|app| {
            use tauri_plugin_autostart::ManagerExt;
            let _ = app.autolaunch().enable(); // arranca con Windows
            siempre_activo();
            let g = leer(app.handle());
            app.manage(App(Mutex::new(Estado {
                modo: "oculto".into(),
                minimizado: false,
                ancla: if g.x == 0.0 && g.y == 0.0 { None } else { Some((g.x, g.y)) },
                pantalla: g.pantalla,
                tam: 72.0,
                der: true,
                arriba: false,
                alerta: (420.0, 150.0),
            })));
            // ventana del orbe/chat (sin marco, transparente); la interfaz la sirve el servidor
            WebviewWindowBuilder::new(app, "bubble", WebviewUrl::External("https://ivo.lan/?mode=tray".parse().unwrap()))
                .title("IVO")
                .inner_size(140.0, 140.0)
                .decorations(false)
                .transparent(true)
                .shadow(false)
                .always_on_top(true)
                .skip_taskbar(true)
                .resizable(false)
                .visible(false)
                .focused(false)
                .additional_browser_args(ARGS_WEBVIEW)
                .build()?;
            app.global_shortcut().register(atajo(Code::KeyJ))?;
            app.global_shortcut().register(atajo(Code::KeyK))?;
            let abrir = MenuItem::with_id(app, "abrir", "Abrir chat (Ctrl+Alt+J)", true, None::<&str>)?;
            let config = MenuItem::with_id(app, "config", "Configuración…", true, None::<&str>)?;
            let min = MenuItem::with_id(app, "minimizar", "Mostrar u ocultar el orbe (Ctrl+Alt+K)", true, None::<&str>)?;
            let salir = MenuItem::with_id(app, "salir", "Salir", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&abrir, &config, &min, &salir])?;
            TrayIconBuilder::with_id("ivo")
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("IVO · Soporte TI")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_tray_icon_event(|tray, ev| {
                    if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = ev {
                        alternar_chat(tray.app_handle());
                    }
                })
                .build(app)?;
            seguir_cursor(app.handle().clone());
            Ok(())
        })
        .on_window_event(|w, ev| {
            if w.label() != "bubble" {
                return; // la Configuración se cierra de verdad (se crea de nuevo al abrirla)
            }
            match ev {
                // Cerrar el chat = volver al orbe; el asistente sigue escuchando avisos.
                WindowEvent::CloseRequested { api, .. } => {
                    api.prevent_close();
                    let _ = modo(w.app_handle().clone(), "reposo".into(), None, None, None, None);
                }
                // Arrastrar el orbe: se recalcula y guarda el ancla (centro del orbe)
                WindowEvent::Moved(p) => {
                    let app = w.app_handle();
                    let st = app.state::<App>();
                    // si está tomado es porque nosotros mismos estamos moviendo la ventana
                    let Ok(mut e) = st.0.try_lock() else { return };
                    if e.modo != "orbe" && e.modo != "alerta" {
                        return;
                    }
                    let f = w.scale_factor().unwrap_or(1.0);
                    let (s, pd) = (e.tam, pad(e.tam));
                    let (lw, lh) = if e.modo == "orbe" { (s + 2.0 * pd, s + 2.0 * pd) } else { e.alerta };
                    let cx = if e.der { (lw - pd - s / 2.0) * f } else { (pd + s / 2.0) * f };
                    let cy = if e.arriba { (pd + s / 2.0) * f } else { (lh - pd - s / 2.0) * f };
                    let nueva = (p.x as f64 + cx, p.y as f64 + cy);
                    if e.ancla.map(|a| (a.0 - nueva.0).abs() < 1.5 && (a.1 - nueva.1).abs() < 1.5).unwrap_or(false) {
                        return; // fue nuestro propio set_position
                    }
                    e.ancla = Some(nueva);
                    drop(e);
                    guardar_luego(app);
                }
                _ => {}
            }
        })
        .run(tauri::generate_context!())
        .expect("error al iniciar IVO");
}
