using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Ivo.Nucleo;
using Microsoft.Win32;

namespace Ivo.Ventanas;

/// <summary>Configuración: ventana de programa al estilo de Ajustes de Windows 11 (barra lateral con buscador,
/// tarjetas de ajuste). Para administradores agrega Usuarios, Correo de acceso, Estado del servidor y Bitácora.</summary>
public sealed class ConfigVentana : Window
{
    readonly App app;
    readonly ListBox menu = new() { BorderThickness = new Thickness(0), Background = Brushes.Transparent };
    readonly TextBox buscar = new() { Margin = new Thickness(0, 0, 0, 10) };
    readonly ScrollViewer panel = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, Padding = new Thickness(32, 22, 32, 28) };
    readonly TextBlock estado = Ui.Texto("", 12.5, null, "Tenue", false);
    readonly List<(string id, string titulo, string glifo, string claves, Func<Task<UIElement>> crear, bool admin)> secciones = new();

    public ConfigVentana(App app)
    {
        this.app = app;
        Title = "Configuración de IVO"; Width = 940; Height = 680; MinWidth = 720; MinHeight = 480;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Icon = BitmapFrame.Create(new Uri("pack://application:,,,/Recursos/ivo.ico"));
        Secciones();
        var g = new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(264) });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.Children.Add(Lateral());
        var der = new DockPanel();
        estado.Margin = new Thickness(32, 0, 32, 10);
        DockPanel.SetDock(estado, Dock.Bottom); der.Children.Add(estado);
        der.Children.Add(panel);
        Grid.SetColumn(der, 1); g.Children.Add(der);
        Content = g;
        menu.SelectionChanged += async (_, _) => { if (menu.SelectedItem is ListBoxItem li) await Abrir((string)li.Tag); };
        buscar.TextChanged += (_, _) => Filtrar();
        Filtrar();
        menu.SelectedIndex = 0;
    }

    UIElement Lateral()
    {
        var sp = new DockPanel { Margin = new Thickness(14, 18, 8, 14) };
        var cuenta = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(6, 0, 0, 16) };
        cuenta.Children.Add(new Orbe { Width = 46, Height = 46 });
        var t = new StackPanel { Margin = new Thickness(10, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        t.Children.Add(Ui.Texto(app.Prefs.S("nombre_cuenta", "IVO"), 15, FontWeights.SemiBold, null, false));
        t.Children.Add(Ui.Texto(app.Usuario, 12, null, "Tenue", false));
        cuenta.Children.Add(t);
        DockPanel.SetDock(cuenta, Dock.Top); sp.Children.Add(cuenta);
        var b = new Grid();
        b.Children.Add(buscar);
        var pista = Ui.Texto("Buscar un ajuste", 13.5, null, "Tenue", false);
        pista.Margin = new Thickness(10, 7, 0, 0); pista.IsHitTestVisible = false;
        buscar.TextChanged += (_, _) => pista.Visibility = buscar.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        b.Children.Add(pista);
        DockPanel.SetDock(b, Dock.Top); sp.Children.Add(b);
        sp.Children.Add(menu);
        return sp;
    }

    void Secciones()
    {
        secciones.Add(("general", "General", "", "trato nombre apodo sonidos minimizar inicio windows", General, false));
        secciones.Add(("apariencia", "Apariencia", "", "tema oscuro claro sistema tamaño orbe vida animaciones", Apariencia, false));
        secciones.Add(("orbe", "Orbe y avisos", "", "pantalla monitor esquina posición avisos globos segundos ocultar", OrbeYAvisos, false));
        secciones.Add(("recordatorios", "Recordatorios", "", "recordatorios agenda mañana tarde olvidos pendientes", Recordatorios, false));
        secciones.Add(("cuenta", "Cuenta y seguridad", "", "cuenta contraseña verificación 2fa dispositivos celular vincular sesión estilo tono", Cuenta, false));
        secciones.Add(("usuarios", "Usuarios", "", "usuarios permisos acceso enlace invitación admin", Usuarios, true));
        secciones.Add(("correo", "Correo de acceso", "", "correo brevo smtp envío", Correo, true));
        secciones.Add(("sistema", "Estado del servidor", "", "servidor ram cpu disco memoria modelo upgrade optimizar", Sistema, true));
        secciones.Add(("bitacora", "Bitácora", "", "bitácora auditoría registro", Bitacora, true));
        secciones.Add(("acerca", "Acerca de IVO", "", "versión actualizar acerca registro", Acerca, false));
    }

    void Filtrar()
    {
        var q = buscar.Text.Trim().ToLowerInvariant();
        var actual = (menu.SelectedItem as ListBoxItem)?.Tag as string;
        menu.Items.Clear();
        foreach (var s in secciones)
        {
            if (s.admin && !app.EsAdmin) continue;
            if (q.Length > 0 && !(s.titulo.ToLowerInvariant().Contains(q) || s.claves.Contains(q))) continue;
            var sp = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(2, 3, 0, 3) };
            sp.Children.Add(Ui.Glifo(s.glifo, 15));
            sp.Children.Add(new TextBlock { Text = s.titulo, Margin = new Thickness(12, 0, 0, 0), FontSize = 14 });
            menu.Items.Add(new ListBoxItem { Content = sp, Tag = s.id });
        }
        var sel = menu.Items.Cast<ListBoxItem>().FirstOrDefault(i => (string)i.Tag == actual) ?? menu.Items.Cast<ListBoxItem>().FirstOrDefault();
        if (sel != null) menu.SelectedItem = sel;
    }

    async Task Abrir(string id)
    {
        var s = secciones.First(x => x.id == id);
        var sp = new StackPanel { MaxWidth = 760, HorizontalAlignment = HorizontalAlignment.Stretch };
        sp.Children.Add(Ui.Titulo(s.titulo));
        panel.Content = sp;
        estado.Text = "";
        try { sp.Children.Add(await s.crear()); }
        catch (Exception ex) { sp.Children.Add(Ui.Nota("No se pudo cargar: " + ex.Message)); }
        Ui.Entrar(sp, 8);
    }

    async Task Recargar() { if (menu.SelectedItem is ListBoxItem li) await Abrir((string)li.Tag); }

    void Ok(string t) { estado.Text = t; estado.Foreground = Ui.R("Tenue"); }
    void Mal(Exception ex) { estado.Text = ex.Message; estado.Foreground = Ui.R("Mal"); Sonidos.Tocar("error"); }

    async Task Pref(string k, object v)
    {
        try { await app.GuardarPref(k, v); Ok("Guardado"); }
        catch (Exception ex) { Mal(ex); }
    }

    async Task Hacer(Func<Task> a, string? listo = null)
    {
        try { await a(); if (listo != null) { Ok(listo); Sonidos.Tocar("ok"); } }
        catch (Exception ex) { Mal(ex); }
    }

    static CheckBox Interruptor(bool valor, Action<bool> alCambiar)
    {
        var c = new CheckBox { IsChecked = valor, Content = "", MinWidth = 0 };
        c.Checked += (_, _) => alCambiar(true); c.Unchecked += (_, _) => alCambiar(false);
        return c;
    }

    static ComboBox Lista((object valor, string texto)[] ops, object actual, Action<object> alCambiar, double ancho = 190)
    {
        var c = new ComboBox { Width = ancho };
        foreach (var (v, t) in ops) c.Items.Add(new ComboBoxItem { Content = t, Tag = v, IsSelected = Equals(v, actual) || v.ToString() == actual?.ToString() });
        c.SelectionChanged += (_, _) => { if (c.SelectedItem is ComboBoxItem i && i.Tag != null) alCambiar(i.Tag); };
        return c;
    }

    static StackPanel Pila(params UIElement[] hijos) { var s = new StackPanel(); foreach (var h in hijos) s.Children.Add(h); return s; }

    // ---------------- General ----------------
    Task<UIElement> General()
    {
        var p = app.Prefs;
        var sp = new StackPanel();
        var apodo = new TextBox { Text = p.S("apodo"), Width = 160, Margin = new Thickness(10, 0, 0, 0), Visibility = p.S("trato") == "apodo" ? Visibility.Visible : Visibility.Collapsed };
        apodo.LostFocus += async (_, _) => { if (apodo.Text.Trim() != p.S("apodo")) await Pref("apodo", apodo.Text.Trim()); };
        var nombre = p.S("nombre_cuenta");
        var trato = Ui.Opciones([("completo", nombre), ("nombre", nombre.Split(' ')[0]), ("apodo", "Apodo")], p.S("trato", "nombre"), async v =>
        {
            apodo.Visibility = v == "apodo" ? Visibility.Visible : Visibility.Collapsed;
            if (v == "apodo" && apodo.Text.Trim().Length == 0) { apodo.Focus(); return; }
            if (v == "apodo") await Pref("apodo", apodo.Text.Trim());
            await Pref("trato", v);
        });
        trato.Children.Add(apodo);
        sp.Children.Add(Ui.Ajuste("Cómo te llamo", "IVO usa este nombre al hablarte, aquí y en el celular.", trato));
        sp.Children.Add(Ui.Ajuste("Sonidos", "Tonos suaves al llegar un aviso, enviar un mensaje y aprobar.", Interruptor(app.P("sonidos", true), v => _ = Pref("sonidos", v))));
        sp.Children.Add(Ui.Ajuste("Minimizar el chat solo", "Si no lo usas, el chat vuelve al orbe.",
            Lista([(0, "Nunca"), (15, "A los 15 segundos"), (30, "A los 30 segundos"), (60, "Al minuto"), (120, "A los 2 minutos")], app.P("auto_min", 15), v => _ = Pref("auto_min", (int)v))));
        sp.Children.Add(Ui.Ajuste("Abrir IVO al iniciar Windows", "El orbe aparece al entrar a tu sesión.", Interruptor(InicioConWindows, v => { InicioConWindows = v; Ok("Guardado"); })));
        sp.Children.Add(Ui.Seccion("Atajos de teclado"));
        sp.Children.Add(Ui.Ajuste("Abrir el chat donde está el cursor", null, Ui.Texto("Ctrl + Alt + J", 13.5, FontWeights.SemiBold)));
        sp.Children.Add(Ui.Ajuste("Ocultar o mostrar el orbe", null, Ui.Texto("Ctrl + Alt + K", 13.5, FontWeights.SemiBold)));
        return Task.FromResult<UIElement>(sp);
    }

    const string Run = @"Software\Microsoft\Windows\CurrentVersion\Run";
    static bool InicioConWindows
    {
        get { using var k = Registry.CurrentUser.OpenSubKey(Run); return k?.GetValue("IVO") != null; }
        set
        {
            using var k = Registry.CurrentUser.CreateSubKey(Run);
            if (value) k.SetValue("IVO", "\"" + Environment.ProcessPath + "\"");
            else k.DeleteValue("IVO", false);
        }
    }

    // ---------------- Apariencia ----------------
    Task<UIElement> Apariencia()
    {
        var sp = new StackPanel();
        sp.Children.Add(Ui.Ajuste("Modo", "Oscuro grafito, claro o el mismo de Windows.",
            Ui.Opciones([("oscuro", "Oscuro"), ("claro", "Claro"), ("sistema", "Sistema")], app.Prefs.S("modo", "oscuro"), v => _ = Pref("modo", v))));
        var tam = new Slider { Minimum = 48, Maximum = 112, TickFrequency = 8, IsSnapToTickEnabled = true, Width = 220, Value = app.P("orbe_tam", 72.0) };
        tam.AddHandler(Thumb.DragCompletedEvent, new DragCompletedEventHandler((_, _) => _ = Pref("orbe_tam", (int)tam.Value)));
        tam.PreviewMouseLeftButtonUp += (_, _) => { if ((int)tam.Value != app.P("orbe_tam", 72)) _ = Pref("orbe_tam", (int)tam.Value); };
        sp.Children.Add(Ui.Ajuste("Tamaño del orbe", "De 48 a 112 puntos.", tam));
        sp.Children.Add(Ui.Ajuste("Orbe con vida", "Mira el cursor, bosteza, se duerme si no hay actividad y despierta al acercarte.",
            Interruptor(app.P("vida", true), v => _ = Pref("vida", v))));
        return Task.FromResult<UIElement>(sp);
    }

    // ---------------- Orbe y avisos ----------------
    Task<UIElement> OrbeYAvisos()
    {
        var sp = new StackPanel();
        var pantallas = Nativo.Pantallas();
        var ops = new List<(object, string)> { ("", "Donde yo lo deje") };
        int n = 1;
        foreach (var m in pantallas) ops.Add((m.Nombre, $"Pantalla {n++}{(m.Principal ? " (principal)" : "")} · {m.Ancho}×{m.Alto}"));
        sp.Children.Add(Ui.Ajuste("Pantalla del orbe", "Si eliges una, el orbe se queda en ella aunque desconectes otras.",
            Lista(ops.ToArray(), app.Cfg.Pantalla, v =>
            {
                var nombre = (string)v;
                var actual = app.Esc.PantallaActual();
                app.Cfg.Pantalla = nombre; app.Cfg.Guardar();
                var destino = pantallas.FirstOrDefault(p => p.Nombre == nombre);
                if (destino != null && destino.Nombre != actual.Nombre) app.Esc.Trasladar(actual, destino);
                app.AplicarPrefs(); Ok("Guardado");
            }, 260)));
        var esquina = Lista([("abajo-derecha", "Abajo a la derecha"), ("abajo-izquierda", "Abajo a la izquierda"), ("arriba-derecha", "Arriba a la derecha"), ("arriba-izquierda", "Arriba a la izquierda")],
            app.Prefs.S("posicion", "abajo-derecha"), v => _ = Pref("posicion", (string)v));
        var llevar = Ui.Boton("Llevar ahí", () => { app.Esc.PonerEnEsquina(app.Esc.PantallaActual(), app.Prefs.S("posicion", "abajo-derecha")); app.AplicarPrefs(); Ok("Orbe movido"); });
        llevar.Margin = new Thickness(10, 0, 0, 0);
        var fe = new StackPanel { Orientation = Orientation.Horizontal }; fe.Children.Add(esquina); fe.Children.Add(llevar);
        sp.Children.Add(Ui.Ajuste("Esquina inicial", "Puedes arrastrar el orbe a cualquier lugar; IVO recuerda dónde lo dejaste.", fe));
        sp.Children.Add(Ui.Ajuste("Mostrar el orbe", "Oculto, IVO sigue en la bandeja y los avisos llegan como notificación de Windows.",
            Interruptor(!app.Cfg.Minimizado, v => { app.OrbeVisible(v); Ok("Guardado"); })));
        sp.Children.Add(Ui.Seccion("Avisos"));
        sp.Children.Add(Ui.Ajuste("Tamaño de los globos", null,
            Ui.Opciones([("s", "Compacto"), ("m", "Normal"), ("l", "Grande")], app.Prefs.S("globo_tam", "m"), v => _ = Pref("globo_tam", v))));
        sp.Children.Add(Ui.Ajuste("Tiempo en pantalla", "Si pasas el mouse encima, el globo espera.",
            Lista([(5, "5 segundos"), (10, "10 segundos"), (15, "15 segundos"), (30, "30 segundos"), (60, "1 minuto")], app.P("aviso_seg", 15), v => _ = Pref("aviso_seg", (int)v))));
        sp.Children.Add(Ui.Ajuste("Probar", "Muestra un aviso de ejemplo junto al orbe.",
            Ui.Boton("Mostrar aviso", () => app.MostrarAviso(new Aviso("recordatorio", "Así se ven los avisos de IVO.", null)))));
        return Task.FromResult<UIElement>(sp);
    }

    // ---------------- Recordatorios ----------------
    async Task<UIElement> Recordatorios()
    {
        var sp = new StackPanel();
        TextBox Hora(string k)
        {
            var t = new TextBox { Text = app.Prefs.S(k), Width = 80 };
            t.LostFocus += async (_, _) => { if (t.Text.Trim() != app.Prefs.S(k)) await Pref(k, t.Text.Trim()); };
            return t;
        }
        sp.Children.Add(Ui.Ajuste("Aviso de la mañana", "El día anterior a un evento agendado (HH:MM).", Hora("rec_manana")));
        sp.Children.Add(Ui.Ajuste("Aviso de la tarde", "Segundo aviso del día anterior (HH:MM).", Hora("rec_tarde")));
        sp.Children.Add(Ui.Ajuste("Avisar también el mismo día", null, Interruptor(app.P("rec_mismo_dia", true), v => _ = Pref("rec_mismo_dia", v))));
        sp.Children.Add(Ui.Ajuste("Pendientes olvidados", "Un aviso al día (lunes a viernes, 8 a 19 h) por casos sin movimiento.",
            Lista([(0, "No avisar"), (24, "Tras 24 horas"), (48, "Tras 48 horas"), (72, "Tras 72 horas")], app.P("olvido_horas", 48), v => _ = Pref("olvido_horas", (int)v))));
        sp.Children.Add(Ui.Seccion("Próximos recordatorios"));
        var lista = await app.Api.Get("/v1/recordatorios") as JsonArray ?? new JsonArray();
        if (lista.Count == 0) sp.Children.Add(Ui.Nota("No tienes recordatorios pendientes. En el chat: /recordar mañana 10:00 llamar a Jean."));
        foreach (var r in lista)
        {
            var id = r.S("id");
            var quitar = Ui.Boton("Cancelar", () => _ = Hacer(async () => { await app.Api.Delete("/v1/recordatorios/" + id); await Recargar(); }, "Recordatorio cancelado"));
            sp.Children.Add(Ui.Ajuste(r.S("texto"), r.S("legible", r.S("cuando")), quitar));
        }
        return sp;
    }

    // ---------------- Cuenta y seguridad ----------------
    async Task<UIElement> Cuenta()
    {
        var sp = new StackPanel();
        sp.Children.Add(Ui.Ajuste(app.Prefs.S("nombre_cuenta"), app.Usuario + " · " + app.Api.Base,
            Ui.Boton("Cerrar sesión en este PC", () => { if (Dialogo.Confirmar(this, "¿Cerrar la sesión de IVO en este PC? La clave de este equipo dejará de servir.")) _ = app.CerrarSesion(); })));
        var dosfa = await app.Api.Get("/v1/yo/2fa");
        bool activa = dosfa.B("activo");
        sp.Children.Add(Ui.Ajuste("Verificación en dos pasos", activa ? $"Activa · quedan {dosfa.I("respaldos")} códigos de respaldo" : "Desactivada",
            activa ? Ui.Boton("Desactivar", () => _ = Hacer(async () => { if (!Dialogo.Confirmar(this, "¿Desactivar la verificación en dos pasos?")) return; await app.Api.Post("/v1/yo/2fa/desactivar"); await Recargar(); }, "Desactivada"))
                   : Ui.Boton("Activar", () => { new DosfaVentana(app, false) { Owner = this }.ShowDialog(); _ = Recargar(); }, true)));
        sp.Children.Add(Ui.Ajuste("Contraseña", "Mínimo 12 caracteres.", Ui.Boton("Cambiar", () => _ = Hacer(async () =>
        {
            var a = Dialogo.Pedir(this, "Cambiar contraseña", "Contraseña actual", "", true, "Seguir"); if (a == null) return;
            var n1 = Dialogo.Pedir(this, "Cambiar contraseña", "Contraseña nueva", "", true, "Seguir"); if (n1 == null) return;
            var n2 = Dialogo.Pedir(this, "Cambiar contraseña", "Repite la contraseña nueva", "", true, "Cambiar"); if (n2 == null) return;
            if (n1 != n2) throw new Exception("Las contraseñas nuevas no coinciden.");
            await app.Api.Post("/v1/yo/password", new { actual = a, nueva = n1 });
        }, "Contraseña cambiada"))));
        sp.Children.Add(Ui.Ajuste("Vincular el celular", "Genera un código de 10 minutos para entrar en el celular sin escribir claves.",
            Ui.Boton("Generar código", () => _ = Hacer(async () =>
            {
                var r = await app.Api.Post("/v1/yo/codigo", new { etiqueta = "Celular" });
                Dialogo.Mostrar(this, "Código de vinculación", r.S("codigo"), $"Escríbelo en la app del celular. Vence en {r.I("minutos", 10)} minutos y sirve una vez.");
            }))));
        sp.Children.Add(Ui.Seccion("Mis dispositivos"));
        foreach (var c in await app.Api.Get("/v1/yo/claves") as JsonArray ?? new JsonArray())
            sp.Children.Add(Ui.Tarjeta(Pila(Ui.Texto(c.S("etiqueta", "Dispositivo"), 14), Ui.Nota("Creada " + Fecha(c.S("creado_en")) + (c.S("ultimo_uso").Length > 0 ? " · último uso " + Fecha(c.S("ultimo_uso")) : ""))), 12));
        sp.Children.Add(Ui.Seccion("Cómo me hablas"));
        var est = await app.Api.Get("/v1/yo/estilo");
        var perfil = est?["perfil"];
        var desc = perfil == null ? "Aún estoy aprendiendo tu forma de escribir." :
            $"Aprendido de {perfil.I("muestras")} mensajes. " + est.S("instruccion");
        sp.Children.Add(Ui.Ajuste("Tono de IVO contigo", desc, Ui.Boton("Olvidar", () => _ = Hacer(async () => { await app.Api.Delete("/v1/yo/estilo"); await Recargar(); }, "Listo, empiezo de cero"))));
        return sp;
    }

    static string Fecha(string iso) => DateTime.TryParse(iso, out var d) ? d.ToString("dd-MM-yyyy HH:mm") : iso;

    // ---------------- Usuarios (admin) ----------------
    async Task<UIElement> Usuarios()
    {
        var sp = new StackPanel();
        var r = await app.Api.Get("/v1/admin/usuarios");
        var nuevo = new StackPanel { Orientation = Orientation.Horizontal };
        var upn = new TextBox { Width = 240 }; var nom = new TextBox { Width = 180, Margin = new Thickness(8, 0, 8, 0) };
        var rol = Lista([("usuario", "Usuario"), ("admin", "Administrador")], "usuario", _ => { }, 150);
        nuevo.Children.Add(Pila(Ui.Nota("Correo"), upn)); nuevo.Children.Add(Pila(Ui.Nota("Nombre"), nom)); nuevo.Children.Add(Pila(Ui.Nota("Rol"), rol));
        var crear = Ui.Boton("Agregar", () => _ = Hacer(async () =>
        {
            if (upn.Text.Trim().Length == 0) throw new Exception("Escribe el correo.");
            await app.Api.Post("/v1/admin/usuarios", new { upn = upn.Text.Trim(), nombre = nom.Text.Trim(), rol = (string)((ComboBoxItem)rol.SelectedItem).Tag });
            await Recargar();
        }, "Usuario agregado. Ahora envíale su enlace de acceso."), true);
        crear.Margin = new Thickness(10, 18, 0, 0); crear.VerticalAlignment = VerticalAlignment.Bottom;
        nuevo.Children.Add(crear);
        sp.Children.Add(Ui.Tarjeta(nuevo));
        sp.Children.Add(Ui.Seccion("Personas con acceso"));
        foreach (var u in r.A("usuarios"))
        {
            var correo = u.S("upn"); bool activo = u.B("activo", true);
            var izq = Pila(Ui.Texto((u.S("nombre").Length > 0 ? u.S("nombre") + " · " : "") + correo, 14),
                Ui.Nota($"{(u.S("rol") == "admin" ? "Administrador" : "Usuario")} · {(u.B("con_pass") ? "con contraseña" : "sin contraseña aún")} · " +
                        $"{(u.B("dosfa") ? "2FA activa" : "sin 2FA")} · {u.A("claves").Count} dispositivo(s){(activo ? "" : " · DESACTIVADO")}"));
            var acc = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
            var ruta = "/v1/admin/usuarios/" + Uri.EscapeDataString(correo);
            acc.Children.Add(Ui.Boton("Enlace de acceso", () => _ = Hacer(async () =>
            {
                var tipo = u.B("con_pass") ? "restablecer" : "invitacion";
                var enviar = Dialogo.Confirmar(this, $"¿Enviar el enlace de acceso por correo a {correo}?\n\nSí: IVO lo envía (solo el enlace).\nNo: te lo muestro para copiarlo.");
                var inv = await app.Api.Post(ruta + "/invitacion", new { tipo, enviar });
                if (enviar && inv.S("via") == "smtp") Ok("Correo enviado a " + correo);
                else if (enviar) Dialogo.Mostrar(this, "Enlace de acceso", inv.S("url"), (inv.S("smtp_error").Length > 0 ? "El envío directo falló (" + inv.S("smtp_error") + "). " : "") + "Quedó en cola para tu Outlook. Vence en " + inv.I("horas", 72) + " h.");
                else Dialogo.Mostrar(this, "Enlace de acceso", inv.S("url"), "Sirve una vez y vence en " + inv.I("horas", 72) + " h. Nunca lo pegues junto a contraseñas.");
            }), true, ""));
            acc.Children.Add(Ui.Boton("Código de vinculación", () => _ = Hacer(async () =>
            {
                var c = await app.Api.Post(ruta + "/codigo", new { etiqueta = "Vinculado por admin" });
                Dialogo.Mostrar(this, "Código para " + correo, c.S("codigo"), $"Vence en {c.I("minutos", 10)} minutos.");
            })));
            if (u.B("dosfa")) acc.Children.Add(Ui.Boton("Restablecer 2FA", () => _ = Hacer(async () =>
            {
                if (!Dialogo.Confirmar(this, $"¿Quitar la verificación en dos pasos de {correo}? Tendrá que activarla de nuevo al entrar.")) return;
                await app.Api.Post(ruta + "/2fa/restablecer"); await Recargar();
            }, "2FA restablecida")));
            if (!string.Equals(correo, app.Usuario, StringComparison.OrdinalIgnoreCase))
                acc.Children.Add(Ui.Boton(activo ? "Desactivar" : "Activar", () => _ = Hacer(async () =>
                {
                    if (activo && !Dialogo.Confirmar(this, $"¿Desactivar a {correo}? Sus dispositivos dejan de funcionar.")) return;
                    await app.Api.Patch(ruta, new { activo = !activo }); await Recargar();
                }, "Listo")));
            sp.Children.Add(Ui.Tarjeta(Pila(izq, acc)));
        }
        return sp;
    }

    // ---------------- Correo de acceso (admin) ----------------
    async Task<UIElement> Correo()
    {
        var sp = new StackPanel();
        var c = await app.Api.Get("/v1/admin/correo");
        sp.Children.Add(Ui.Nota("IVO solo envía un correo por su cuenta: el enlace de acceso a la persona invitada. El firewall de la sede bloquea SMTP, por eso se recomienda la API de Brevo (HTTPS)."));
        sp.Children.Add(Ui.Tarjeta(Ui.Texto(c.B("configurado") ? $"Configurado: {c.S("remitente")} vía {(c.S("tipo") == "brevo_api" ? "API de Brevo" : c.S("host") + ":" + c.I("puerto"))}" : "Sin configurar: los enlaces se copian o se envían desde tu Outlook.", 14)));
        string tipo = c.S("tipo", "brevo_api"); if (!c.B("configurado")) tipo = "brevo_api";
        var host = new TextBox { Text = c.S("host", "smtp-relay.brevo.com"), Width = 260 };
        var puerto = new TextBox { Text = c.I("puerto", 2525).ToString(), Width = 80 };
        var usuario = new TextBox { Text = c.S("usuario"), Width = 260 };
        var clave = new PasswordBox { Width = 260 };
        var remitente = new TextBox { Text = c.S("remitente"), Width = 260 };
        var nombre = new TextBox { Text = c.S("nombre", "IVO · Soporte TI"), Width = 260 };
        var smtp = Pila(Ui.Ajuste("Servidor SMTP", null, host), Ui.Ajuste("Puerto", "587 o 2525", puerto), Ui.Ajuste("Usuario SMTP", null, usuario));
        smtp.Visibility = tipo == "smtp" ? Visibility.Visible : Visibility.Collapsed;
        sp.Children.Add(Ui.Ajuste("Forma de envío", null, Ui.Opciones([("brevo_api", "API de Brevo (recomendado)"), ("smtp", "SMTP")], tipo, v => { tipo = v; smtp.Visibility = v == "smtp" ? Visibility.Visible : Visibility.Collapsed; })));
        sp.Children.Add(smtp);
        sp.Children.Add(Ui.Ajuste("Clave", c.B("con_password") ? "Guardada. Déjala vacía para conservarla." : "Clave API de Brevo (xkeysib-…) o contraseña SMTP.", clave));
        sp.Children.Add(Ui.Ajuste("Remitente", "Casilla verificada en Brevo.", remitente));
        sp.Children.Add(Ui.Ajuste("Nombre del remitente", null, nombre));
        var acc = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
        acc.Children.Add(Ui.Boton("Guardar", () => _ = Hacer(async () =>
        {
            await app.Api.Put("/v1/admin/correo", new
            {
                tipo, host = host.Text.Trim(), puerto = int.TryParse(puerto.Text, out var pp) ? pp : 587,
                usuario = tipo == "brevo_api" ? "api" : usuario.Text.Trim(), password = clave.Password.Length > 0 ? clave.Password : null,
                remitente = remitente.Text.Trim(), nombre = nombre.Text.Trim(),
            });
            await Recargar();
        }, "Configuración guardada"), true));
        acc.Children.Add(Ui.Boton("Enviarme una prueba", () => _ = Hacer(async () => { var r = await app.Api.Post("/v1/admin/correo/prueba", new { para = "" }); Ok("Prueba enviada a " + r.S("para")); })));
        if (c.B("configurado")) acc.Children.Add(Ui.Boton("Quitar", () => _ = Hacer(async () => { if (!Dialogo.Confirmar(this, "¿Quitar la casilla de envío?")) return; await app.Api.Delete("/v1/admin/correo"); await Recargar(); }, "Quitada")));
        sp.Children.Add(acc);
        return sp;
    }

    // ---------------- Estado del servidor (admin) ----------------
    async Task<UIElement> Sistema()
    {
        var sp = new StackPanel();
        var e = await app.Api.Get("/v1/admin/sistema");
        var salud = e.S("salud", "bien");
        var (txt, col) = salud switch { "mal" => ("Necesita atención", "Mal"), "atencion" => ("Revisar pronto", "Ojo"), _ => ("Todo bien", "Bien") };
        var cab = new StackPanel { Orientation = Orientation.Horizontal };
        cab.Children.Add(Ui.Glifo(salud == "bien" ? "" : "", 18, col));
        cab.Children.Add(new TextBlock { Text = "  " + txt, FontSize = 16, FontWeight = FontWeights.SemiBold, Foreground = Ui.R(col) });
        var refrescar = Ui.Boton("Actualizar", () => _ = Recargar(), false, "");
        var d = new DockPanel(); DockPanel.SetDock(refrescar, Dock.Right); d.Children.Add(refrescar); d.Children.Add(cab);
        sp.Children.Add(Ui.Tarjeta(d));
        UIElement Barra(string titulo, double pct, string detalle)
        {
            var c = pct >= 90 ? "Mal" : pct >= 80 ? "Ojo" : "Bien";
            var pb = new ProgressBar { Value = pct, Maximum = 100, Height = 6, Margin = new Thickness(0, 8, 0, 4), Foreground = Ui.R(c) };
            var g = new DockPanel();
            var v = Ui.Texto($"{pct:0} %", 14, FontWeights.SemiBold); DockPanel.SetDock(v, Dock.Right);
            g.Children.Add(v); g.Children.Add(Ui.Texto(titulo, 14));
            return Ui.Tarjeta(Pila(g, pb, Ui.Nota(detalle)));
        }
        var ram = e?["ram"]; var cpu = e?["cpu"]; var disco = e?["disco"]; var mod = e?["modelo"]; var resp = e?["respuesta"];
        sp.Children.Add(Barra("Memoria", ram.D("pct"), $"{ram.D("usada_gb")} de {ram.D("total_gb")} GB · swap {ram.D("swap_gb")} GB"));
        sp.Children.Add(Barra("Procesador", cpu.D("pct"), $"{cpu.I("nucleos")} núcleos · carga {cpu.D("carga_1m")} (1 min), {cpu.D("carga_15m")} (15 min)"));
        sp.Children.Add(Barra("Disco", disco.D("pct"), $"{disco.D("usado_gb")} de {disco.D("total_gb")} GB · {disco.I("respaldos")} respaldos ({disco.D("respaldos_gb")} GB)"));
        var med = resp?["mediana_s"] == null ? "sin datos aún" : $"responde en {resp.D("mediana_s")} s (mediana de {resp.I("muestras")})";
        sp.Children.Add(Ui.Ajuste("Modelo de IA", $"{mod.S("modelo")} · contexto {mod.I("contexto")} · {(mod.B("cargado") ? "cargado" : "no cargado")} · {med}{(mod.S("error").Length > 0 ? " · " + mod.S("error") : "")}",
            Ui.Texto($"encendido {e.D("encendido_h")} h", 12.5, null, "Tenue", false)));
        sp.Children.Add(Ui.Seccion("Recomendaciones"));
        var recs = e.A("recomendaciones");
        if (recs.Count == 0) sp.Children.Add(Ui.Nota("Nada que mejorar por ahora."));
        foreach (var r in recs)
        {
            var c = r.S("nivel") switch { "alto" => "Mal", "medio" => "Ojo", _ => "Tenue" };
            var fila = new DockPanel();
            var gl = Ui.Glifo(r.S("nivel") == "info" ? "" : "", 16, c); gl.Margin = new Thickness(0, 2, 12, 0); gl.VerticalAlignment = VerticalAlignment.Top;
            DockPanel.SetDock(gl, Dock.Left); fila.Children.Add(gl);
            fila.Children.Add(Pila(Ui.Texto(r.S("titulo"), 14, FontWeights.SemiBold), Ui.Nota(r.S("detalle"))));
            sp.Children.Add(Ui.Tarjeta(fila));
        }
        return sp;
    }

    // ---------------- Bitácora (admin) ----------------
    async Task<UIElement> Bitacora()
    {
        var sp = new StackPanel();
        var l = await app.Api.Get("/v1/admin/bitacora") as JsonArray ?? new JsonArray();
        if (l.Count == 0) sp.Children.Add(Ui.Nota("Sin movimientos de administración."));
        foreach (var x in l)
            sp.Children.Add(Ui.Tarjeta(Pila(Ui.Texto(x.S("evento").Replace("admin:", "").Replace('_', ' ') + (x.S("detalle").Length > 0 ? " · " + x.S("detalle") : ""), 13.5),
                Ui.Nota(Fecha(x.S("ts")) + " · " + x.S("usuario"))), 12));
        return sp;
    }

    // ---------------- Acerca ----------------
    Task<UIElement> Acerca()
    {
        var sp = new StackPanel();
        var v = Ui.Texto("", 13, null, "Tenue");
        sp.Children.Add(Ui.Ajuste("IVO para Windows " + Api.Version, "Asistente de Soporte TI. Programa nativo; el servidor y la IA corren en la red interna (" + app.Api.Base + ").",
            Ui.Boton("Buscar actualización", () => _ = Hacer(async () => { var n = await app.BuscarVersion(true); Ok(n == null ? "Tienes la última versión." : "Versión " + n + " disponible: revisa el aviso junto al orbe."); }))));
        sp.Children.Add(Ui.Ajuste("Registro de IVO", "Para soporte: errores del programa y del agente de Outlook.",
            Ui.Boton("Abrir carpeta", () =>
            {
                var d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "IVO");
                Directory.CreateDirectory(d);
                Process.Start(new ProcessStartInfo("explorer.exe", "\"" + d + "\"") { UseShellExecute = true });
            })));
        return Task.FromResult<UIElement>(sp);
    }
}
