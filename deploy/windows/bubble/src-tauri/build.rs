fn main() {
    // Declara el comando propio para poder permitirlo explícitamente en la capability (allow-modo).
    tauri_build::try_build(
        tauri_build::Attributes::new()
            .app_manifest(tauri_build::AppManifest::new().commands(&[
                "modo", "nombre_equipo", "contador", "abrir_panel", "colocar", "pantallas", "fijar_pantalla", "menu_orbe", "agentes", "actualizar",
            ])),
    )
    .expect("tauri-build");
}
