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
using System.Windows.Input;
using System.Windows.Media;
using Ivo.Nucleo;
using Microsoft.Win32;

namespace Ivo.Ventanas;

/// <summary>Configuración con la forma de Ajustes del Sistema de macOS: barra lateral con buscador, tarjeta de la
/// cuenta, íconos de color en cuadrados redondeados y secciones en listas agrupadas con controles a la derecha.</summary>
public sealed class ConfigVentana : Window
{
    readonly App app;
    readonly ListBox menu = new() { BorderThickness = new Thickness(0), Background = Brushes.Transparent };
    readonly TextBox buscar = new() { Padding = new Thickness(26, 4, 8, 4), FontSize = 13 };
    readonly ScrollViewer panel = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    readonly TextBlock tituloPanel = Ui.Texto("", 15, FontWeights.Bold, "Tinta", false);
    readonly TextBlock estado = Ui.Texto("", 12, null, "Tenue", false);
    readonly Stack<string> atras = new();
    string? actual;
    readonly List<(string id, string titulo, string glifo, string color, string claves, Func<Task<UIElement>> crear, bool admin, bool corte)> secciones = new();

    public ConfigVentana(App app)
    {
        this.app = app;
        Title = "Configuración de IVO"; Width = 820; Height = 640; MinWidth = 700; MinHeight = 460;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Ui.Ventana(this);
        guardar = Ui.Boton("Guardar cambios", () => _ = Guardar(), true);
        descartar = Ui.Boton("Descartar", () => _ = Descartar());
        guardar.IsEnabled = descartar.IsEnabled = false;
        aviso.SetResourceReference(TextBlock.ForegroundProperty, "Ojo");
        Closing += (_, e) =>
        {
            if (pendientes.Count == 0 || app.Saliendo) return;
            var si = Dialogo.Confirmar(this, "Tienes cambios sin guardar. ¿Guardarlos antes de cerrar?", "Configuración", "Guardar", "Descartar");
            if (si) { e.Cancel = true; _ = Guardar().ContinueWith(_ => Dispatcher.Invoke(() => { if (pendientes.Count == 0) Close(); })); }
            else pendientes.Clear();
        };
        Secciones();
        var g = new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(236) });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.Children.Add(Lateral());
        var der = new DockPanel();
        // barra superior del panel: atrás + título (como la barra de Ajustes del Sistema)
        var barra = new DockPanel { Margin = new Thickness(14, 12, 20, 6) };
        var volver = Ui.Icono("\uE76B", "Atrás", () => { if (atras.Count > 0) { var id = atras.Pop(); Seleccionar(id, false); } });
        volver.FontSize = 12;
        DockPanel.SetDock(volver, Dock.Left); barra.Children.Add(volver);
        tituloPanel.VerticalAlignment = VerticalAlignment.Center; tituloPanel.Margin = new Thickness(6, 0, 0, 0);
        barra.Children.Add(tituloPanel);
        DockPanel.SetDock(barra, Dock.Top); der.Children.Add(barra);
        var pie = BarraGuardar();
        DockPanel.SetDock(pie, Dock.Bottom); der.Children.Add(pie);
        der.Children.Add(panel);
        Grid.SetColumn(der, 1); g.Children.Add(der);
        Content = g;
        menu.SelectionChanged += async (_, _) => { if (menu.SelectedItem is ListBoxItem li && (string)li.Tag != "" && (string)li.Tag != actual) { if (actual != null) atras.Push(actual); await Abrir((string)li.Tag); } };
        buscar.TextChanged += (_, _) => Filtrar();
        Filtrar();
        Seleccionar("general", false);
    }

    void Seleccionar(string id, bool historial)
    {
        var li = menu.Items.Cast<object>().OfType<ListBoxItem>().FirstOrDefault(i => (string)i.Tag == id);
        if (li == null) return;
        if (!historial) actual = null;
        menu.SelectedItem = li;
    }

    UIElement Lateral()
    {
        var d = new DockPanel { Margin = new Thickness(10, 14, 10, 10) };
        // buscador redondeado con lupa
        var b = new Grid { Margin = new Thickness(2, 0, 2, 12) };
        b.Children.Add(buscar);
        var lupa = Ui.Glifo("\uE721", 11.5, "Tenue"); lupa.Margin = new Thickness(9, 0, 0, 0); lupa.IsHitTestVisible = false; lupa.HorizontalAlignment = HorizontalAlignment.Left;
        var pista = Ui.Texto("Buscar", 13, null, "Tenue", false); pista.Margin = new Thickness(27, 0, 0, 0); pista.VerticalAlignment = VerticalAlignment.Center; pista.IsHitTestVisible = false;
        buscar.TextChanged += (_, _) => pista.Visibility = buscar.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        b.Children.Add(lupa); b.Children.Add(pista);
        DockPanel.SetDock(b, Dock.Top); d.Children.Add(b);
        // tarjeta de la cuenta (como el Apple ID arriba de Ajustes)
        var cuenta = new ListBoxItem { Tag = "cuenta", Style = (Style)Application.Current.Resources["ItemLateral"] };
        var c = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 2, 0, 2) };
        c.Children.Add(Avatar(S("nombre_cuenta", app.Usuario), 38));
        var t = new StackPanel { Margin = new Thickness(10, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        t.Children.Add(new TextBlock { Text = S("nombre_cuenta", "Mi cuenta"), FontSize = 13.5, FontWeight = FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis, MaxWidth = 150 });
        t.Children.Add(new TextBlock { Text = "Cuenta de IVO", FontSize = 11.5, Opacity = .65 });
        c.Children.Add(t);
        cuenta.Content = c;
        cuentaItem = cuenta;
        d.Children.Add(menu);
        var bd = new Border { Child = d, BorderThickness = new Thickness(0, 0, 1, 0) };
        bd.SetResourceReference(Border.BackgroundProperty, "Lateral");
        bd.SetResourceReference(Border.BorderBrushProperty, "Linea");
        return bd;
    }

    ListBoxItem? cuentaItem;

    static Border Avatar(string nombre, double lado)
    {
        var ini = string.Concat(nombre.Split(' ', StringSplitOptions.RemoveEmptyEntries).Take(2).Select(p => char.ToUpperInvariant(p[0])));
        return new Border
        {
            Width = lado, Height = lado, CornerRadius = new CornerRadius(lado / 2),
            Background = new LinearGradientBrush((Color)ColorConverter.ConvertFromString("#9A9AA2"), (Color)ColorConverter.ConvertFromString("#5F5F66"), 90),
            Child = new TextBlock { Text = ini, Foreground = Brushes.White, FontWeight = FontWeights.SemiBold, FontSize = lado * .4, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center },
        };
    }

    void Secciones()
    {
        secciones.Add(("cuenta", "Cuenta de IVO", "", "", "cuenta contraseña verificación 2fa dispositivos celular vincular sesión estilo tono", Cuenta, false, false));
        secciones.Add(("general", "General", "\uE713", "Gris", "trato nombre apodo sonidos minimizar inicio windows atajos teclado", General, false, true));
        secciones.Add(("apariencia", "Apariencia", "\uE790", "Indigo", "tema oscuro claro sistema tamaño orbe vida animaciones", Apariencia, false, false));
        secciones.Add(("orbe", "Orbe y avisos", "\uEA8F", "Mal", "pantalla monitor esquina posición avisos notificaciones globos segundos ocultar", OrbeYAvisos, false, false));
        secciones.Add(("recordatorios", "Recordatorios", "\uE787", "Ojo", "recordatorios agenda mañana tarde olvidos pendientes", Recordatorios, false, false));
        secciones.Add(("equipo", "Este equipo", "\uE7F8", "Celeste", "equipo pc apps microsoft 365 office teams outlook onedrive versión canal", EsteEquipo, false, false));
        secciones.Add(("seguridad", "Privacidad y seguridad", "\uE72E", "Acento", "contraseña verificación 2fa dispositivos sesión privacidad", Seguridad, false, false));
        secciones.Add(("usuarios", "Usuarios", "\uE716", "Acento", "usuarios permisos acceso enlace invitación admin", Usuarios, true, true));
        secciones.Add(("correo", "Correo, SMS y WhatsApp", "\uE715", "Celeste", "correo brevo smtp envío sms whatsapp celular", Correo, true, false));
        secciones.Add(("ia", "IA externa", "\uE945", "Morado", "ia externa chatgpt openai gemini google nvidia nemotron copilot nube api modelo potencia respaldo", IaExterna, true, false));
        secciones.Add(("sistema", "Estado del servidor", "\uE9D9", "Bien", "servidor ram cpu disco memoria modelo upgrade optimizar", Sistema, true, false));
        secciones.Add(("bitacora", "Bitácora", "\uE81C", "Gris", "bitácora auditoría registro", Bitacora, true, false));
        secciones.Add(("acerca", "Acerca de IVO", "\uE946", "Gris", "versión actualizar acerca registro", Acerca, false, true));
    }

    void Filtrar()
    {
        var q = buscar.Text.Trim().ToLowerInvariant();
        var sel = (menu.SelectedItem as ListBoxItem)?.Tag as string;
        menu.Items.Clear();
        var estilo = (Style)Application.Current.Resources["ItemLateral"];
        bool primero = true;
        foreach (var s in secciones)
        {
            if (s.admin && !app.EsAdmin) continue;
            if (q.Length > 0 && !(s.titulo.ToLowerInvariant().Contains(q) || s.claves.Contains(q))) continue;
            if (s.id == "cuenta" && cuentaItem != null)
            {
                menu.Items.Add(cuentaItem); menu.Items.Add(Espacio(10, estilo));
                continue;
            }
            if (s.corte && !primero && q.Length == 0) menu.Items.Add(Espacio(12, estilo));
            primero = false;
            var sp = new StackPanel { Orientation = Orientation.Horizontal };
            sp.Children.Add(Ui.Cuadro(s.glifo, s.color, 22));
            sp.Children.Add(new TextBlock { Text = s.titulo, Margin = new Thickness(9, 0, 0, 0), FontSize = 13, VerticalAlignment = VerticalAlignment.Center });
            menu.Items.Add(new ListBoxItem { Content = sp, Tag = s.id, Style = estilo });
        }
        var it = menu.Items.OfType<ListBoxItem>().FirstOrDefault(i => (string)i.Tag == sel && sel != "") ?? menu.Items.OfType<ListBoxItem>().FirstOrDefault(i => (string)i.Tag != "" && ((string)i.Tag != "cuenta" || q.Length > 0));
        if (it != null) menu.SelectedItem = it;
    }

    static ListBoxItem Espacio(double alto, Style estilo) => new() { Tag = "", Height = alto, IsEnabled = false, Focusable = false, Style = estilo };

    async Task Abrir(string id)
    {
        actual = id;
        var s = secciones.First(x => x.id == id);
        tituloPanel.Text = s.titulo;
        var sp = new StackPanel { Margin = new Thickness(28, 8, 28, 28), MaxWidth = 620 };
        panel.Content = sp;
        estado.Text = "";
        try { sp.Children.Add(await s.crear()); }
        catch (Exception ex) { sp.Children.Add(Ui.Grupo(Fila("No se pudo cargar", ex.Message, new TextBlock()))); }
        Ui.Entrar(sp, 6);
    }

    async Task Recargar() { if (actual != null) { var id = actual; await Abrir(id); } }

    void Ok(string t) { estado.Text = t; estado.SetResourceReference(TextBlock.ForegroundProperty, "Tenue"); }
    void Mal(Exception ex) { estado.Text = ex.Message; estado.SetResourceReference(TextBlock.ForegroundProperty, "Mal"); Sonidos.Tocar("error"); }

    // ---- «Guardar cambios»: las preferencias se juntan y se aplican de una vez con el botón ----
    readonly Dictionary<string, object> pendientes = new();
    readonly Button guardar, descartar;
    readonly TextBlock aviso = Ui.Texto("", 12, null, "Tenue", false);

    T P<T>(string k, T def)
    {
        if (pendientes.TryGetValue(k, out var v)) { try { return (T)Convert.ChangeType(v, typeof(T)); } catch { } }
        return app.P(k, def);
    }

    string S(string k, string def = "") => pendientes.TryGetValue(k, out var v) ? v.ToString() ?? def : app.Prefs.S(k, def);

    Task Pref(string k, object v)
    {
        if (app.Prefs[k] is JsonNode n && n.ToJsonString() == JsonValue.Create(v)?.ToJsonString()) pendientes.Remove(k);
        else pendientes[k] = v;
        Pendientes();
        return Task.CompletedTask;
    }

    void Pendientes()
    {
        int n = pendientes.Count;
        guardar.IsEnabled = descartar.IsEnabled = n > 0;
        aviso.Text = n == 0 ? "" : n == 1 ? "1 cambio sin guardar" : $"{n} cambios sin guardar";
        if (n > 0) estado.Text = "";
    }

    async Task Guardar()
    {
        if (pendientes.Count == 0) return;
        guardar.IsEnabled = false; aviso.Text = "Guardando…";
        try
        {
            await app.GuardarPrefs(new Dictionary<string, object>(pendientes));
            pendientes.Clear(); Pendientes(); Ok("Cambios guardados"); Sonidos.Tocar("ok");
        }
        catch (Exception ex) { Pendientes(); Mal(ex); }
    }

    async Task Descartar()
    {
        pendientes.Clear(); Pendientes(); Ok("Cambios descartados");
        await Recargar();
    }

    UIElement BarraGuardar()
    {
        var d = new DockPanel { Margin = new Thickness(20, 8, 20, 10) };
        var bs = new StackPanel { Orientation = Orientation.Horizontal };
        descartar.Margin = new Thickness(0, 0, 8, 0); guardar.Margin = new Thickness(0);
        bs.Children.Add(descartar); bs.Children.Add(guardar);
        DockPanel.SetDock(bs, Dock.Right); d.Children.Add(bs);
        var izq = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
        izq.Children.Add(aviso); izq.Children.Add(estado);
        estado.Margin = new Thickness(0);
        d.Children.Add(izq);
        var b = new Border { Child = d, BorderThickness = new Thickness(0, .5, 0, 0) };
        b.SetResourceReference(Border.BorderBrushProperty, "Linea");
        return b;
    }

    async Task Hacer(Func<Task> a, string? listo = null)
    {
        try { await a(); if (listo != null) { Ok(listo); Sonidos.Tocar("ok"); } }
        catch (Exception ex) { Mal(ex); }
    }

    static Grid Fila(string t, string? d, UIElement c) => Ui.Ajuste(t, d, c);

    static CheckBox Interruptor(bool valor, Action<bool> alCambiar)
    {
        var c = new CheckBox { IsChecked = valor };
        c.Checked += (_, _) => alCambiar(true); c.Unchecked += (_, _) => alCambiar(false);
        return c;
    }

    static ComboBox Lista((object valor, string texto)[] ops, object actual, Action<object> alCambiar, double ancho = 180)
    {
        var c = new ComboBox { Width = ancho, FontSize = 13 };
        foreach (var (v, t) in ops) c.Items.Add(new ComboBoxItem { Content = t, Tag = v, IsSelected = Equals(v, actual) || v.ToString() == actual?.ToString() });
        c.SelectionChanged += (_, _) => { if (c.SelectedItem is ComboBoxItem i && i.Tag != null) alCambiar(i.Tag); };
        return c;
    }

    static UIElement Valor(string t) => Ui.Texto(t, 13, null, "Tenue", false);

    /// <summary>Cabecera grande de una sección (ícono + título + explicación), como en Ajustes del Sistema.</summary>
    static UIElement Portada(string glifo, string color, string titulo, string texto)
    {
        var sp = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 6, 0, 18) };
        var c = Ui.Cuadro(glifo, color, 54); c.CornerRadius = new CornerRadius(13); c.HorizontalAlignment = HorizontalAlignment.Center;
        sp.Children.Add(c);
        var t = Ui.Texto(titulo, 17, FontWeights.Bold); t.TextAlignment = TextAlignment.Center; t.Margin = new Thickness(0, 10, 0, 4);
        sp.Children.Add(t);
        var n = Ui.Nota(texto); n.TextAlignment = TextAlignment.Center; n.MaxWidth = 420;
        sp.Children.Add(n);
        return sp;
    }

    // ---------------- General ----------------
    Task<UIElement> General()
    {
        var p = app.Prefs;
        var sp = new StackPanel();
        var nombre = p.S("nombre_cuenta");
        var apodo = new TextBox { Text = p.S("apodo"), Width = 150 };
        apodo.LostFocus += async (_, _) => { if (apodo.Text.Trim() != p.S("apodo") && apodo.Text.Trim().Length > 0) { await Pref("apodo", apodo.Text.Trim()); if (p.S("trato") != "apodo") await Pref("trato", "apodo"); } };
        var filaApodo = Fila("Apodo", "Si lo escribes, IVO te llama así.", apodo);
        filaApodo.Visibility = p.S("trato") == "apodo" ? Visibility.Visible : Visibility.Collapsed;
        var trato = Ui.Opciones([("completo", "Completo"), ("nombre", "Nombre"), ("apodo", "Apodo")], p.S("trato", "nombre"), async v =>
        {
            filaApodo.Visibility = v == "apodo" ? Visibility.Visible : Visibility.Collapsed;
            if (v == "apodo" && apodo.Text.Trim().Length == 0) { apodo.Focus(); return; }
            await Pref("trato", v);
        });
        sp.Children.Add(Ui.Bloque("Cómo te llamo", $"«{nombre}», «{nombre.Split(' ')[0]}» o tu apodo. Vale en el PC y en el celular.", Fila("Trato", null, trato), filaApodo));
        sp.Children.Add(Ui.Bloque("Uso", null,
            Fila("Sonidos", "Tonos suaves al llegar un aviso, enviar y aprobar.", Interruptor(P("sonidos", true), v => _ = Pref("sonidos", v))),
            Fila("Volver al orbe solo", "Si no usas el chat, se minimiza.",
                Lista([(0, "Nunca"), (15, "A los 15 s"), (30, "A los 30 s"), (60, "Al minuto"), (120, "A los 2 min")], P("auto_min", 15), v => _ = Pref("auto_min", (int)v), 140)),
            Fila("Abrir al iniciar sesión en Windows", null, Interruptor(InicioConWindows, v => { InicioConWindows = v; Ok("Guardado"); }))));
        sp.Children.Add(Ui.Bloque("Atajos de teclado", null,
            Fila("Abrir el chat donde está el cursor", null, Tecla("Ctrl", "Alt", "J")),
            Fila("Ocultar o mostrar el orbe", null, Tecla("Ctrl", "Alt", "K")),
            Fila("Enviar mensaje · salto de línea", null, Tecla("Enter", "·", "Mayús+Enter"))));
        return Task.FromResult<UIElement>(sp);
    }

    static UIElement Tecla(params string[] teclas)
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        foreach (var t in teclas)
        {
            if (t == "·") { sp.Children.Add(Ui.Texto(" · ", 12, null, "Tenue", false)); continue; }
            var b = new Border { CornerRadius = new CornerRadius(5), Padding = new Thickness(7, 1, 7, 2), Margin = new Thickness(3, 0, 0, 0), BorderThickness = new Thickness(.5),
                Child = Ui.Texto(t, 12, FontWeights.SemiBold, "Tinta", false) };
            b.SetResourceReference(Border.BackgroundProperty, "Pista");
            b.SetResourceReference(Border.BorderBrushProperty, "Linea");
            sp.Children.Add(b);
        }
        return sp;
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
        // tres miniaturas como en macOS: Claro, Oscuro, Automático
        var modos = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 12, 0, 12) };
        var actualModo = S("modo", "oscuro");
        var marcos = new List<Border>();
        foreach (var (v, t, fondo, barra) in new[] { ("claro", "Claro", "#F5F5F7", "#FFFFFF"), ("oscuro", "Oscuro", "#1E1E20", "#2C2C2F"), ("sistema", "Automático", "#8E8E93", "#C7C7CC") })
        {
            var mini = new Border { Width = 96, Height = 62, CornerRadius = new CornerRadius(8), BorderThickness = new Thickness(3), Background = (Brush)new BrushConverter().ConvertFromString(fondo)!, Cursor = Cursors.Hand };
            var dentro = new Grid { Margin = new Thickness(6) };
            dentro.Children.Add(new Border { Width = 26, HorizontalAlignment = HorizontalAlignment.Left, CornerRadius = new CornerRadius(4), Background = (Brush)new BrushConverter().ConvertFromString(barra)! });
            var ac = new Border { Width = 34, Height = 8, CornerRadius = new CornerRadius(4), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Bottom };
            ac.SetResourceReference(Border.BackgroundProperty, "Acento");
            dentro.Children.Add(ac);
            mini.Child = dentro;
            if (v == actualModo) mini.SetResourceReference(Border.BorderBrushProperty, "Acento"); else mini.BorderBrush = Brushes.Transparent;
            marcos.Add(mini);
            var col = new StackPanel { Margin = new Thickness(10, 0, 10, 0) };
            col.Children.Add(mini);
            var tt = Ui.Texto(t, 12, null, "Tinta", false); tt.HorizontalAlignment = HorizontalAlignment.Center; tt.Margin = new Thickness(0, 6, 0, 0);
            col.Children.Add(tt);
            mini.MouseLeftButtonUp += async (_, _) =>
            {
                foreach (var m in marcos) m.BorderBrush = Brushes.Transparent;
                mini.SetResourceReference(Border.BorderBrushProperty, "Acento");
                await Pref("modo", v);
            };
            modos.Children.Add(col);
        }
        sp.Children.Add(Ui.Bloque(null, null, Ui.Pila(Fila("Apariencia", null, new TextBlock()), modos)));
        sp.Children.Add(Ui.Bloque("Aspecto del orbe", "Se aplica al orbe, al chat, a los avisos y al ícono de IVO al guardar.", ElegirOrbe()));
        var tam = new Slider { Minimum = 56, Maximum = 112, TickFrequency = 8, IsSnapToTickEnabled = true, Width = 200, Value = P("orbe_tam", 72.0) };
        tam.PreviewMouseLeftButtonUp += (_, _) => { if ((int)tam.Value != P("orbe_tam", 72)) _ = Pref("orbe_tam", (int)tam.Value); };
        tam.KeyUp += (_, _) => { if ((int)tam.Value != P("orbe_tam", 72)) _ = Pref("orbe_tam", (int)tam.Value); };
        sp.Children.Add(Ui.Bloque("Orbe", null,
            Fila("Tamaño", null, tam),
            Fila("Orbe con vida", "Mira el cursor, bosteza, se duerme y despierta al acercarte.", Interruptor(P("vida", true), v => _ = Pref("vida", v)))));
        return Task.FromResult<UIElement>(sp);
    }

    /// <summary>Vista previa grande y dos filas de opciones (colores y cara) con orbes vivos, como el selector de
    /// Memoji o de fondos de iOS: lo elegido queda marcado con un anillo de acento.</summary>
    UIElement ElegirOrbe()
    {
        var tema = S("tema", "grafito"); var cara = S("cara", "pildora");
        var grande = new Orbe { Width = 110, Height = 110, Tema = tema, Cara = cara, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 14, 0, 6) };
        var nombre = Ui.Texto("", 13, FontWeights.SemiBold, "Tinta", false); nombre.HorizontalAlignment = HorizontalAlignment.Center;
        void Nombre() => nombre.Text = Orbe.Temas[grande.Tema ?? "grafito"].Nombre + " · " + Orbe.Caras.First(c => c.Id == (grande.Cara ?? "pildora")).Nombre;
        Nombre();
        var sp = new StackPanel { Margin = new Thickness(12, 0, 12, 12) };
        sp.Children.Add(grande); sp.Children.Add(nombre);
        WrapPanel Opciones<TK>(string titulo, IEnumerable<(string id, string texto)> ops, string actualId, Func<string, Orbe> crear, Action<string> elegir)
        {
            var t = Ui.Texto(titulo, 12, FontWeights.SemiBold, "Tenue", false); t.Margin = new Thickness(4, 14, 0, 6);
            sp.Children.Add(t);
            var w = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Center };
            var anillos = new List<Border>();
            foreach (var (id, texto) in ops)
            {
                var o = crear(id); o.Width = o.Height = 52;
                var anillo = new Border { CornerRadius = new CornerRadius(32), BorderThickness = new Thickness(2.5), Padding = new Thickness(3), Child = o, Cursor = Cursors.Hand, ToolTip = texto };
                if (id == actualId) anillo.SetResourceReference(Border.BorderBrushProperty, "Acento"); else anillo.BorderBrush = Brushes.Transparent;
                anillos.Add(anillo);
                var col = new StackPanel { Margin = new Thickness(6, 0, 6, 0) };
                col.Children.Add(anillo);
                var tt = Ui.Texto(texto, 11.5, null, "Tinta", false); tt.HorizontalAlignment = HorizontalAlignment.Center; tt.Margin = new Thickness(0, 4, 0, 0);
                col.Children.Add(tt);
                anillo.MouseLeftButtonUp += (_, _) =>
                {
                    foreach (var x in anillos) x.BorderBrush = Brushes.Transparent;
                    anillo.SetResourceReference(Border.BorderBrushProperty, "Acento");
                    elegir(id); Nombre(); grande.Saltar();
                };
                w.Children.Add(col);
            }
            sp.Children.Add(w);
            return w;
        }
        Opciones<string>("Colores", Orbe.Temas.Select(k => (k.Key, k.Value.Nombre)), tema, id => new Orbe { Tema = id, Cara = cara, Tranquilo = true },
            id => { grande.Tema = id; _ = Pref("tema", id); });
        Opciones<string>("Cara", Orbe.Caras.Select(c => (c.Id, c.Nombre)), cara, id => new Orbe { Tema = tema, Cara = id, Tranquilo = true },
            id => { grande.Cara = id; _ = Pref("cara", id); });
        return sp;
    }

    Button BotonActualizar()
    {
        Button? b = null;
        b = Ui.Boton("Actualizar", () => _ = Hacer(async () =>
        {
            b!.IsEnabled = false; b.Content = "Buscando…";
            try { Ok(await app.ActualizarAhora()); }
            finally { b.IsEnabled = true; b.Content = "Actualizar"; }
        }), true, "\uE896");
        return b;
    }

    // ---------------- Este equipo: apps de Microsoft 365 ----------------
    async Task<UIElement> EsteEquipo()
    {
        var sp = new StackPanel();
        sp.Children.Add(Portada("\uE7F8", "Celeste", "Este equipo", "Apps de Microsoft 365 instaladas en " + Environment.MachineName + ". IVO también lo sabe: pregúntale en el chat."));
        var o = await app.InformarEquipo() ?? await Task.Run(Equipo.Revisar);
        if (o["office"] is JsonObject of)
            sp.Children.Add(Ui.Bloque("Microsoft 365 Apps", null,
                Fila("Versión", null, Valor(of.S("version"))),
                Fila("Canal de actualización", null, Valor(of.S("canal"))),
                Fila("Arquitectura", null, Valor(of.S("arquitectura"))),
                Fila("Productos", null, Valor(of.S("productos").Replace(",", ", "))),
                Fila("Actualizaciones automáticas", null, Valor(of.S("actualizaciones") == "True" ? "Sí" : of.S("actualizaciones")))));
        else sp.Children.Add(Ui.Bloque("Microsoft 365 Apps", null, Fila("No instalado", "No encontré Office «Hacer clic y ejecutar» en este PC.", new TextBlock())));
        var filas = new List<UIElement>();
        foreach (var a in o["apps"]?.AsArray() ?? new JsonArray())
        {
            var glifo = a.S("tipo") == "Tienda" ? "\uE719" : a.S("tipo") == "Office" ? "\uE8A5" : "\uE7B8";
            var color = a.S("nombre").Contains("Teams") ? "Indigo" : a.S("nombre").Contains("Outlook") ? "Acento" : a.S("nombre").Contains("Excel") ? "Bien"
                : a.S("nombre").Contains("Word") ? "Acento" : a.S("nombre").Contains("PowerPoint") ? "Ojo" : "Gris";
            filas.Add(Ui.Ajuste(a.S("nombre"), a.S("tipo"), Valor(a.S("version")), glifo, color));
        }
        if (filas.Count > 0) sp.Children.Add(Ui.Bloque("Apps", "Revisado " + o.S("revisado"), filas.ToArray()));
        sp.Children.Add(Ui.Fila(
            Ui.Boton("Revisar de nuevo", () => _ = Recargar(), false, "\uE72C"),
            Ui.Boton("Copiar informe", () => { Clipboard.SetText(Equipo.Informe(o)); Ok("Informe copiado"); }, false, "\uE8C8")));
        return sp;
    }

    // ---------------- Orbe y avisos ----------------
    Task<UIElement> OrbeYAvisos()
    {
        var sp = new StackPanel();
        var pantallas = Nativo.Pantallas();
        var ops = new List<(object, string)> { ("", "Donde yo lo deje") };
        int n = 1;
        foreach (var m in pantallas) ops.Add((m.Nombre, $"Pantalla {n++}{(m.Principal ? " (principal)" : "")} · {m.Ancho}×{m.Alto}"));
        var esquina = Lista([("abajo-derecha", "Abajo a la derecha"), ("abajo-izquierda", "Abajo a la izquierda"), ("arriba-derecha", "Arriba a la derecha"), ("arriba-izquierda", "Arriba a la izquierda")],
            S("posicion", "abajo-derecha"), v => _ = Pref("posicion", (string)v), 190);
        var llevar = Ui.Boton("Llevar ahí", () => { app.Esc.PonerEnEsquina(app.Esc.PantallaActual(), S("posicion", "abajo-derecha")); app.AplicarPrefs(); Ok("Orbe movido"); });
        llevar.Margin = new Thickness(8, 0, 0, 0);
        var fe = new StackPanel { Orientation = Orientation.Horizontal }; fe.Children.Add(esquina); fe.Children.Add(llevar);
        sp.Children.Add(Ui.Bloque("Orbe", "Puedes arrastrar el orbe a cualquier lugar: IVO recuerda dónde y en qué pantalla lo dejaste.",
            Fila("Mostrar el orbe", "Oculto, IVO sigue en la bandeja de Windows.", Interruptor(!app.Cfg.Minimizado, v => { app.OrbeVisible(v); Ok("Guardado"); })),
            Fila("Pantalla", null, Lista(ops.ToArray(), app.Cfg.Pantalla, v =>
            {
                var nombre = (string)v;
                var actualP = app.Esc.PantallaActual();
                app.Cfg.Pantalla = nombre; app.Cfg.Guardar();
                var destino = pantallas.FirstOrDefault(p => p.Nombre == nombre);
                if (destino != null && destino.Nombre != actualP.Nombre) app.Esc.Trasladar(actualP, destino);
                app.AplicarPrefs(); Ok("Guardado");
            }, 240)),
            Fila("Esquina", null, fe)));
        sp.Children.Add(Ui.Bloque("Avisos", "Los avisos aparecen junto al orbe. Si pasas el mouse encima, esperan.",
            Fila("Estilo", null, Ui.Opciones([("s", "Compacto"), ("m", "Normal"), ("l", "Grande")], S("globo_tam", "m"), v => _ = Pref("globo_tam", v))),
            Fila("Tiempo en pantalla", null, Lista([(5, "5 segundos"), (10, "10 segundos"), (15, "15 segundos"), (30, "30 segundos"), (60, "1 minuto")], P("aviso_seg", 15), v => _ = Pref("aviso_seg", (int)v), 140)),
            Fila("Vista previa", null, Ui.Boton("Mostrar aviso", () => app.MostrarAviso(new Aviso("recordatorio", "Así se ven los avisos de IVO.", null))))));
        return Task.FromResult<UIElement>(sp);
    }

    // ---------------- Recordatorios ----------------
    Task<UIElement> Recordatorios()
    {
        var sp = new StackPanel();
        TextBox Hora(string k)
        {
            var t = new TextBox { Text = S(k), Width = 70, TextAlignment = TextAlignment.Center };
            t.LostFocus += async (_, _) => { if (t.Text.Trim() != S(k)) await Pref(k, t.Text.Trim()); };
            return t;
        }
        sp.Children.Add(Ui.Bloque("Eventos agendados", "Cuando agendas un cambio o entrega, IVO te avisa el día anterior dos veces y, si quieres, el mismo día.",
            Fila("Aviso de la mañana", "Día anterior", Hora("rec_manana")),
            Fila("Aviso de la tarde", "Día anterior", Hora("rec_tarde")),
            Fila("Avisar también el mismo día", null, Interruptor(P("rec_mismo_dia", true), v => _ = Pref("rec_mismo_dia", v)))));
        sp.Children.Add(Ui.Bloque("Pendientes olvidados", "Un aviso al día, de lunes a viernes entre 8 y 19 h.",
            Fila("Avisar si un caso no se mueve", null, Lista([(0, "Nunca"), (24, "Tras 24 horas"), (48, "Tras 48 horas"), (72, "Tras 72 horas")], P("olvido_horas", 48), v => _ = Pref("olvido_horas", (int)v), 150))));
        sp.Children.Add(Ui.Bloque(null, null, Fila("Ver la agenda completa", "Eventos y recordatorios de los próximos 14 días.", Ui.Boton("Abrir Panel", () => app.AbrirPanel("agenda")))));
        return Task.FromResult<UIElement>(sp);
    }

    // ---------------- Cuenta ----------------
    async Task<UIElement> Cuenta()
    {
        var sp = new StackPanel();
        var cab = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 6, 0, 18) };
        var av = Avatar(S("nombre_cuenta", app.Usuario), 72); av.HorizontalAlignment = HorizontalAlignment.Center;
        cab.Children.Add(av);
        var n = Ui.Texto(S("nombre_cuenta"), 18, FontWeights.Bold); n.TextAlignment = TextAlignment.Center; n.Margin = new Thickness(0, 10, 0, 2);
        cab.Children.Add(n);
        var u = Ui.Nota(app.Usuario); u.TextAlignment = TextAlignment.Center; cab.Children.Add(u);
        sp.Children.Add(cab);
        sp.Children.Add(Ui.Bloque(null, null,
            Ui.Ajuste("Privacidad y seguridad", "Contraseña, verificación en dos pasos y dispositivos", Ui.Glifo("\uE76C", 11, "Tenue"), "\uE72E", "Acento") is var fs ? Clic(fs, () => Seleccionar("seguridad", true)) : null!,
            Ui.Ajuste("Rol", null, Valor(app.EsAdmin ? "Administrador" : "Usuario"), "\uE77B", "Gris"),
            Ui.Ajuste("Servidor", null, Valor(app.Api.Base.Replace("https://", "")), "\uE968", "Gris")));
        sp.Children.Add(Ui.Bloque("Cómo me hablas", "IVO adapta su tono a tu forma de escribir. Solo guarda contadores, nunca tus mensajes.", await Estilo()));
        var salir = Ui.Boton("Cerrar sesión…", () => { if (Dialogo.Confirmar(this, "La clave de este PC dejará de servir. Para volver a entrar necesitas tu contraseña y tu código.", "¿Cerrar sesión en este PC?", "Cerrar sesión")) _ = app.CerrarSesion(); });
        salir.HorizontalAlignment = HorizontalAlignment.Right;
        sp.Children.Add(salir);
        return sp;
    }

    static T Clic<T>(T e, Action a) where T : FrameworkElement
    {
        e.Cursor = Cursors.Hand;
        if (e is Panel p) p.Background ??= Brushes.Transparent;
        e.MouseLeftButtonUp += (_, _) => a();
        return e;
    }

    async Task<UIElement> Estilo()
    {
        var est = await app.Api.Get("/v1/yo/estilo");
        var perfil = est?["perfil"];
        var desc = perfil == null ? "Aún estoy aprendiendo tu forma de escribir." : $"Aprendido de {perfil.I("muestras")} mensajes. {est.S("instruccion")}";
        return Fila("Tono de IVO contigo", desc, Ui.Boton("Olvidar", () => _ = Hacer(async () => { await app.Api.Delete("/v1/yo/estilo"); await Recargar(); }, "Listo, empiezo de cero")));
    }

    // ---------------- Privacidad y seguridad ----------------
    async Task<UIElement> Seguridad()
    {
        var sp = new StackPanel();
        sp.Children.Add(Portada("\uE72E", "Acento", "Privacidad y seguridad", "IVO corre en la red interna. Nada sale a nubes públicas (salvo la IA externa, si un administrador la activa) y cada PC o celular tiene su propia clave."));
        var dosfa = await app.Api.Get("/v1/yo/2fa");
        bool activa = dosfa.B("activo");
        sp.Children.Add(Ui.Bloque("Inicio de sesión", null,
            Fila("Contraseña", "Mínimo 12 caracteres.", Ui.Boton("Cambiar…", () => _ = Hacer(async () =>
            {
                var a = Dialogo.Pedir(this, "Cambiar contraseña", "Contraseña actual", "", true, "Seguir"); if (a == null) return;
                var n1 = Dialogo.Pedir(this, "Cambiar contraseña", "Contraseña nueva", "", true, "Seguir"); if (n1 == null) return;
                var n2 = Dialogo.Pedir(this, "Cambiar contraseña", "Repite la contraseña nueva", "", true, "Cambiar"); if (n2 == null) return;
                if (n1 != n2) throw new Exception("Las contraseñas nuevas no coinciden.");
                await app.Api.Post("/v1/yo/password", new { actual = a, nueva = n1 });
            }, "Contraseña cambiada"))),
            Fila("Verificación en dos pasos", activa ? $"Activada · quedan {dosfa.I("respaldos")} códigos de respaldo" : "Desactivada",
                activa ? Ui.Boton("Desactivar…", () => _ = Hacer(async () => { if (!Dialogo.Confirmar(this, "Tu cuenta quedará protegida solo por la contraseña.", "¿Desactivar la verificación?", "Desactivar")) return; await app.Api.Post("/v1/yo/2fa/desactivar"); await Recargar(); }, "Desactivada"))
                       : Ui.Boton("Activar…", () => { new DosfaVentana(app, false) { Owner = this }.ShowDialog(); _ = Recargar(); }, true))));
        var dispositivos = (await app.Api.Get("/v1/yo/claves") as JsonArray ?? new JsonArray()).Select(c =>
            (UIElement)Ui.Ajuste(c.S("etiqueta", "Dispositivo"), "Desde " + Fecha(c.S("creado_en")) + (c.S("ultimo_uso").Length > 0 ? " · último uso " + Fecha(c.S("ultimo_uso")) : ""),
                new TextBlock(), c.S("etiqueta").StartsWith("PC") ? "\uE7F8" : "\uE8EA", "Gris")).ToList();
        dispositivos.Add(Fila("Vincular el celular", "Código de 10 minutos para entrar sin escribir claves.", Ui.Boton("Generar código", () => _ = Hacer(async () =>
        {
            var r = await app.Api.Post("/v1/yo/codigo", new { etiqueta = "Celular" });
            Dialogo.Mostrar(this, "Código de vinculación", r.S("codigo"), $"Escríbelo en la app del celular. Vence en {r.I("minutos", 10)} minutos y sirve una vez.");
        }))));
        sp.Children.Add(Ui.Bloque("Mis dispositivos", null, dispositivos.ToArray()));
        return sp;
    }

    static string Fecha(string iso) => DateTime.TryParse(iso, out var d) ? d.ToString("dd-MM-yyyy HH:mm") : iso;

    // ---------------- Usuarios (admin) ----------------
    async Task<UIElement> Usuarios()
    {
        var sp = new StackPanel();
        var r = await app.Api.Get("/v1/admin/usuarios");
        var filas = new List<UIElement>();
        foreach (var u in r.A("usuarios"))
        {
            var correo = u.S("upn"); bool activo = u.B("activo", true);
            var desc = $"{correo} · {(u.S("rol") == "admin" ? "Administrador" : "Usuario")} · {(u.B("dosfa") ? "2FA activa" : "sin 2FA")} · {u.A("claves").Count} dispositivo(s){(activo ? "" : " · desactivado")}";
            var ruta = "/v1/admin/usuarios/" + Uri.EscapeDataString(correo);
            var mas = new Button { Content = "Opciones", Padding = new Thickness(12, 3, 10, 3) };
            var menu = new ContextMenu();
            void Item(string t, Action a) { var i = new MenuItem { Header = t }; i.Click += (_, _) => a(); menu.Items.Add(i); }
            // enlace de acceso: correo, SMS, WhatsApp o solo mostrarlo
            var tipoEnlace = u.B("con_pass") ? "restablecer" : "invitacion";
            var enlace = new MenuItem { Header = u.B("con_pass") ? "Enlace para cambiar contraseña" : "Enviar enlace de acceso", Icon = Ui.Glifo("\uE71B", 13) };
            void Sub(string t, string glifo, string canal, bool enviar) { var i = new MenuItem { Header = t, Icon = Ui.Glifo(glifo, 13) }; i.Click += (_, _) => _ = Hacer(() => EnviarEnlace(ruta, correo, u.S("telefono"), tipoEnlace, canal, enviar)); enlace.Items.Add(i); }
            Sub("Por correo", "\uE715", "correo", true);
            Sub("Por SMS", "\uE8BD", "sms", true);
            Sub("Por WhatsApp", "\uE8EA", "whatsapp", true);
            enlace.Items.Add(new Separator());
            Sub("Solo mostrar el enlace", "\uE8C8", "correo", false);
            menu.Items.Add(enlace);
            Item(u.S("telefono").Length > 0 ? "Celular: +" + u.S("telefono") + "…" : "Agregar celular…", () => _ = Hacer(async () =>
            {
                var tel = Dialogo.Pedir(this, "Celular de " + correo, "Para enviarle el enlace de acceso por SMS o WhatsApp. Déjalo vacío para quitarlo.", u.S("telefono").Length > 0 ? "+" + u.S("telefono") : "+56 9 ", false, "Guardar");
                if (tel == null) return;
                await app.Api.Patch(ruta, new { telefono = tel.Trim() == "+56 9" ? "" : tel.Trim() }); await Recargar();
            }, "Celular guardado"));
            Item("Código de vinculación…", () => _ = Hacer(async () =>
            {
                var c = await app.Api.Post(ruta + "/codigo", new { etiqueta = "Vinculado por admin" });
                Dialogo.Mostrar(this, "Código para " + correo, c.S("codigo"), $"Vence en {c.I("minutos", 10)} minutos.");
            }));
            if (u.B("dosfa")) Item("Restablecer verificación en dos pasos…", () => _ = Hacer(async () =>
            {
                if (!Dialogo.Confirmar(this, $"{correo} tendrá que activarla de nuevo al entrar.", "¿Restablecer 2FA?", "Restablecer")) return;
                await app.Api.Post(ruta + "/2fa/restablecer"); await Recargar();
            }, "2FA restablecida"));
            if (!string.Equals(correo, app.Usuario, StringComparison.OrdinalIgnoreCase))
                Item(activo ? "Desactivar usuario…" : "Activar usuario", () => _ = Hacer(async () =>
                {
                    if (activo && !Dialogo.Confirmar(this, "Sus dispositivos dejan de funcionar.", $"¿Desactivar a {correo}?", "Desactivar")) return;
                    await app.Api.Patch(ruta, new { activo = !activo }); await Recargar();
                }, "Listo"));
            mas.Click += (_, _) => { menu.PlacementTarget = mas; menu.Placement = PlacementMode.Bottom; menu.IsOpen = true; };
            var fila = new Grid { Margin = new Thickness(14, 9, 12, 9) };
            fila.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            fila.ColumnDefinitions.Add(new ColumnDefinition());
            fila.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            var av = Avatar(u.S("nombre").Length > 0 ? u.S("nombre") : correo, 32); av.Margin = new Thickness(0, 0, 10, 0); av.Opacity = activo ? 1 : .45;
            fila.Children.Add(av);
            var t = Ui.Pila(Ui.Texto(u.S("nombre").Length > 0 ? u.S("nombre") : correo.Split('@')[0], 13.5), Ui.Nota(desc));
            t.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(t, 1); fila.Children.Add(t);
            Grid.SetColumn(mas, 2); mas.VerticalAlignment = VerticalAlignment.Center; fila.Children.Add(mas);
            filas.Add(fila);
        }
        sp.Children.Add(Ui.Bloque("Personas con acceso", null, filas.ToArray()));
        var upn = new TextBox { Width = 230 }; var nom = new TextBox { Width = 230 };
        var rol = Lista([("usuario", "Usuario"), ("admin", "Administrador")], "usuario", _ => { }, 230);
        sp.Children.Add(Ui.Bloque("Agregar persona", "Después envíale su enlace de acceso: crea su contraseña y activa la verificación en dos pasos.",
            Fila("Correo", null, upn), Fila("Nombre", null, nom), Fila("Rol", null, rol),
            Fila("", null, Ui.Boton("Agregar", () => _ = Hacer(async () =>
            {
                if (upn.Text.Trim().Length == 0) throw new Exception("Escribe el correo.");
                await app.Api.Post("/v1/admin/usuarios", new { upn = upn.Text.Trim(), nombre = nom.Text.Trim(), rol = (string)((ComboBoxItem)rol.SelectedItem).Tag });
                await Recargar();
            }, "Usuario agregado"), true))));
        return sp;
    }

    async Task EnviarEnlace(string ruta, string correo, string telefono, string tipo, string canal, bool enviar)
    {
        string? tel = null;
        if (enviar && canal != "correo" && telefono.Length == 0)
        {
            tel = Dialogo.Pedir(this, "Celular de " + correo, "¿A qué celular le envío el enlace? Queda guardado para la próxima.", "+56 9 ", false, canal == "sms" ? "Enviar SMS" : "Enviar WhatsApp");
            if (string.IsNullOrWhiteSpace(tel) || tel.Trim() == "+56 9") return;
        }
        var inv = await app.Api.Post(ruta + "/invitacion", new { tipo, enviar, canal, telefono = tel ?? "" });
        switch (inv.S("via"))
        {
            case "smtp": Ok("Correo enviado a " + correo); break;
            case "sms": Ok("SMS enviado al +" + inv.S("telefono")); Sonidos.Tocar("ok"); break;
            case "whatsapp": Ok("WhatsApp enviado al +" + inv.S("telefono")); Sonidos.Tocar("ok"); break;
            case "whatsapp_web":
                Process.Start(new ProcessStartInfo(inv.S("whatsapp_url")) { UseShellExecute = true });
                Ok("Se abrió WhatsApp con el mensaje listo: solo presiona Enviar.");
                break;
            default:
                Dialogo.Mostrar(this, "Enlace de acceso", inv.S("url"), (enviar ? (inv.S("smtp_error").Length > 0 ? "El envío directo falló (" + inv.S("smtp_error") + "). " : "") + "Quedó en cola para tu Outlook. " : "") + "Sirve una vez y vence en " + inv.I("horas", 72) + " h.");
                break;
        }
        if (tel != null) await Recargar();
    }

    // ---------------- Correo de acceso (admin) ----------------
    async Task<UIElement> Correo()
    {
        var sp = new StackPanel();
        var c = await app.Api.Get("/v1/admin/correo");
        sp.Children.Add(Portada("\uE715", "Celeste", "Correo de acceso", "IVO solo envía un correo por su cuenta: el enlace de acceso a la persona invitada. El firewall de la sede bloquea SMTP, por eso se recomienda la API de Brevo (HTTPS)."));
        string tipo = c.B("configurado") ? c.S("tipo", "brevo_api") : "brevo_api";
        var host = new TextBox { Text = c.S("host", "smtp-relay.brevo.com"), Width = 230 };
        var puerto = new TextBox { Text = c.I("puerto", 2525).ToString(), Width = 80 };
        var usuario = new TextBox { Text = c.S("usuario"), Width = 230 };
        var clave = new PasswordBox { Width = 230 };
        var remitente = new TextBox { Text = c.S("remitente"), Width = 230 };
        var nombre = new TextBox { Text = c.S("nombre", "IVO · Soporte TI"), Width = 230 };
        var fHost = Fila("Servidor SMTP", null, host); var fPuerto = Fila("Puerto", "587 o 2525", puerto); var fUsuario = Fila("Usuario SMTP", null, usuario);
        void Ver() { foreach (var f in new[] { fHost, fPuerto, fUsuario }) f.Visibility = tipo == "smtp" ? Visibility.Visible : Visibility.Collapsed; }
        Ver();
        sp.Children.Add(Ui.Bloque(null, null,
            Fila("Estado", null, Valor(c.B("configurado") ? $"{c.S("remitente")} vía {(c.S("tipo") == "brevo_api" ? "API de Brevo" : c.S("host"))}" : "Sin configurar"))));
        sp.Children.Add(Ui.Bloque("Envío", null,
            Fila("Forma de envío", null, Ui.Opciones([("brevo_api", "API de Brevo"), ("smtp", "SMTP")], tipo, v => { tipo = v; Ver(); })),
            fHost, fPuerto, fUsuario,
            Fila("Clave", c.B("con_password") ? "Guardada. Déjala vacía para conservarla." : "Clave API (xkeysib-…) o contraseña SMTP", clave),
            Fila("Remitente", "Casilla verificada en Brevo", remitente),
            Fila("Nombre del remitente", null, nombre)));
        var acc = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        if (c.B("configurado")) acc.Children.Add(Ui.Boton("Quitar…", () => _ = Hacer(async () => { if (!Dialogo.Confirmar(this, "Los enlaces se copiarán o saldrán desde tu Outlook.", "¿Quitar la casilla de envío?", "Quitar")) return; await app.Api.Delete("/v1/admin/correo"); await Recargar(); }, "Quitada")));
        acc.Children.Add(Ui.Boton("Enviarme una prueba", () => _ = Hacer(async () => { var r = await app.Api.Post("/v1/admin/correo/prueba", new { para = "" }); Ok("Prueba enviada a " + r.S("para")); })));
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
        sp.Children.Add(acc);
        // SMS y WhatsApp con la misma clave de API de Brevo
        var k = await app.Api.Get("/v1/admin/canales");
        var rem = new TextBox { Text = k.S("sms_remitente", "IVOSoporte"), Width = 160, MaxLength = 11 };
        var waNum = new TextBox { Text = k.S("wa_numero").Length > 0 ? "+" + k.S("wa_numero") : "", Width = 160 };
        var waPl = new TextBox { Text = k.S("wa_plantilla") is var pl && pl != "null" ? pl : "", Width = 80 };
        sp.Children.Add(Ui.Bloque("SMS y WhatsApp", "Usan la clave de API de Brevo de arriba. El mensaje lleva solo el enlace (sin nombres ni datos). " +
            "Sin número de WhatsApp en Brevo, IVO abre WhatsApp en tu PC con el mensaje listo para que lo envíes tú. " +
            "Para enviarlo directo por Brevo, la plantilla aprobada debe tener la variable {{params.ENLACE}}.",
            Fila("Remitente de SMS", "Hasta 11 letras o números", rem),
            Fila("Número de WhatsApp en Brevo", "Opcional", waNum),
            Fila("ID de plantilla de WhatsApp", "Opcional", waPl),
            Fila("", null, Ui.Boton("Guardar SMS y WhatsApp", () => _ = Hacer(async () =>
            {
                await app.Api.Put("/v1/admin/canales", new { sms_remitente = rem.Text.Trim(), wa_numero = waNum.Text.Trim(), wa_plantilla = int.TryParse(waPl.Text, out var n) ? n : (int?)null });
                await Recargar();
            }, "Guardado")))));
        return sp;
    }

    // ---------------- IA externa complementaria (admin) ----------------
    async Task<UIElement> IaExterna()
    {
        var sp = new StackPanel();
        var c = await app.Api.Get("/v1/admin/ia-externa");
        sp.Children.Add(Portada("\uE945", "Morado", "IA externa", "Complementa al modelo local con ChatGPT, Gemini, Nemotron u otra IA compatible. " +
            "Lo que se le pregunta (y los resultados de herramientas como el inventario) sale a la empresa del proveedor. " +
            "Las herramientas corren en el servidor de IVO y las aprobaciones siguen siendo humanas."));
        string prov = c.S("proveedor").Length > 0 ? c.S("proveedor") : "gemini";
        string modo = c.S("modo", "apagado");
        bool anon = c?["anonimizar"]?.GetValue<bool>() ?? true;
        var modelo = new TextBox { Text = c.S("proveedor").Length > 0 ? c.S("modelo") : "", Width = 230 };
        var baseUrl = new TextBox { Text = prov == "compatible" ? c.S("base_url") : "", Width = 230 };
        var clave = new PasswordBox { Width = 230 };
        var tope = new TextBox { Text = c.I("limite_diario", 200).ToString(), Width = 80 };
        var fBase = Fila("URL base", "https://…/v1 (Azure OpenAI u otra compatible)", baseUrl);
        void Ver() => fBase.Visibility = prov == "compatible" ? Visibility.Visible : Visibility.Collapsed;
        Ver();
        var notaModo = Ui.Nota("");
        void Nota() => notaModo.Text = modo switch
        {
            "manual" => "Solo cuando alguien escribe «/ia pregunta». El resto lo responde el modelo local.",
            "respaldo" => "«/ia» y además cuando el modelo local falla o no logra responder (sin haber ejecutado acciones).",
            "analisis" => "La IA externa interpreta toda instrucción y razona. Las consultas de datos simples (inventario, una COM, pendientes) siguen locales.",
            "siempre" => "Toda consulta de trabajo va a la IA externa. La charla, Active Directory y el resumen de correos siguen locales.",
            _ => "Nada sale del servidor.",
        };
        Nota();
        string estado = c.B("activa") ? $"Activa con {c.S("proveedor_nombre")} ({c.S("modelo")}) · {c.I("usadas_hoy")} de {c.I("limite_diario")} consultas hoy" : "Apagada";
        sp.Children.Add(Ui.Bloque(null, null, Fila("Estado", null, Valor(estado))));
        sp.Children.Add(Ui.Bloque("Proveedor", null,
            Fila("Proveedor", null, Lista([("gemini", "Gemini (Google)"), ("openai", "ChatGPT (OpenAI)"), ("nvidia", "Nemotron 3 Ultra (NVIDIA)"), ("compatible", "Otra compatible con OpenAI")], prov, v => { prov = (string)v; Ver(); }, 230)),
            Fila("Clave de API", c.B("con_clave") ? "Guardada. Déjala vacía para conservarla." : "Gemini: aistudio.google.com · OpenAI: platform.openai.com · NVIDIA: build.nvidia.com", clave),
            Fila("Modelo", "Vacío = el recomendado del proveedor", modelo),
            fBase));
        sp.Children.Add(Ui.Bloque("Cuándo se usa", null,
            Fila("Modo", null, Ui.Opciones([("apagado", "Apagada"), ("manual", "Solo /ia"), ("respaldo", "Respaldo"), ("analisis", "Para razonar"), ("siempre", "Siempre")], modo, v => { modo = v; Nota(); })),
            Fila("", null, notaModo),
            Fila("Ocultar correos, RUT y teléfonos", "Se cambian por marcadores antes de salir y se restauran al volver.", Interruptor(anon, v => anon = v)),
            Fila("Tope diario de consultas", null, tope)));
        var acc = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        if (c.B("con_clave"))
        {
            acc.Children.Add(Ui.Boton("Quitar…", () => _ = Hacer(async () => { if (!Dialogo.Confirmar(this, "IVO volverá a usar solo el modelo local.", "¿Quitar la IA externa y su clave?", "Quitar")) return; await app.Api.Delete("/v1/admin/ia-externa"); await Recargar(); }, "Quitada")));
            acc.Children.Add(Ui.Boton("Probar conexión", () => _ = Hacer(async () => { var r = await app.Api.Post("/v1/admin/ia-externa/probar"); Ok($"{r.S("proveedor")} respondió ({r.S("modelo")}, {r.S("segundos")} s)"); })));
        }
        acc.Children.Add(Ui.Boton("Guardar", () => _ = Hacer(async () =>
        {
            if (modo != "apagado" && !anon && !Dialogo.Confirmar(this, "Los correos, RUT y teléfonos saldrán tal cual al proveedor.", "¿Guardar sin ocultar datos?", "Guardar")) return;
            await app.Api.Put("/v1/admin/ia-externa", new
            {
                proveedor = prov, modo, clave = clave.Password.Length > 0 ? clave.Password : null, modelo = modelo.Text.Trim(),
                base_url = baseUrl.Text.Trim(), anonimizar = anon, limite_diario = int.TryParse(tope.Text, out var n) ? n : 200,
            });
            await Recargar();
        }, "Configuración guardada"), true));
        sp.Children.Add(acc);
        return sp;
    }

    // ---------------- Estado del servidor (admin) ----------------
    async Task<UIElement> Sistema()
    {
        var sp = new StackPanel();
        var e = await app.Api.Get("/v1/admin/sistema");
        var salud = e.S("salud", "bien");
        var (txt, col, gl) = salud switch { "mal" => ("Necesita atención", "Mal", "\uE7BA"), "atencion" => ("Revisar pronto", "Ojo", "\uE7BA"), _ => ("Todo funciona bien", "Bien", "\uE73E") };
        sp.Children.Add(Portada(gl, col, txt, $"Servidor de IVO · encendido hace {e.D("encendido_h")} h"));
        UIElement Barra(string titulo, string glifo, string color, double pct, string detalle)
        {
            var c = pct >= 90 ? "Mal" : pct >= 80 ? "Ojo" : color;
            var g = new Grid { Margin = new Thickness(14, 10, 14, 10) };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); g.ColumnDefinitions.Add(new ColumnDefinition());
            var q = Ui.Cuadro(glifo, color, 22); q.Margin = new Thickness(0, 0, 10, 0); q.VerticalAlignment = VerticalAlignment.Top;
            g.Children.Add(q);
            var d = new DockPanel();
            var v = Ui.Texto($"{pct:0} %", 13, FontWeights.SemiBold); DockPanel.SetDock(v, Dock.Right); d.Children.Add(v);
            d.Children.Add(Ui.Texto(titulo, 13.5));
            var pista = new Border { Height = 6, CornerRadius = new CornerRadius(3), Margin = new Thickness(0, 7, 0, 5) };
            pista.SetResourceReference(Border.BackgroundProperty, "Pista");
            var barra = new Border { Height = 6, CornerRadius = new CornerRadius(3), HorizontalAlignment = HorizontalAlignment.Left, Margin = pista.Margin };
            barra.SetResourceReference(Border.BackgroundProperty, c);
            var cont = new Grid(); cont.Children.Add(pista); cont.Children.Add(barra);
            cont.SizeChanged += (_, a) => barra.Width = a.NewSize.Width * Math.Clamp(pct, 0, 100) / 100;
            var der = Ui.Pila(d, cont, Ui.Nota(detalle));
            Grid.SetColumn(der, 1); g.Children.Add(der);
            return g;
        }
        var ram = e?["ram"]; var cpu = e?["cpu"]; var disco = e?["disco"]; var mod = e?["modelo"]; var resp = e?["respuesta"];
        sp.Children.Add(Ui.Bloque("Recursos de la máquina", null,
            Barra("Memoria", "\uE964", "Acento", ram.D("pct"), $"{ram.D("usada_gb")} de {ram.D("total_gb")} GB · swap {ram.D("swap_gb")} GB"),
            Barra("Procesador", "\uE9D9", "Indigo", cpu.D("pct"), $"{cpu.I("nucleos")} núcleos · carga {cpu.D("carga_1m")} (1 min), {cpu.D("carga_15m")} (15 min)"),
            Barra("Disco", "\uEDA2", "Gris", disco.D("pct"), $"{disco.D("usado_gb")} de {disco.D("total_gb")} GB · {disco.I("respaldos")} respaldos ({disco.D("respaldos_gb")} GB)")));
        var med = resp?["mediana_s"] == null ? "sin datos aún" : $"{resp.D("mediana_s")} s";
        sp.Children.Add(Ui.Bloque("Inteligencia artificial", null,
            Ui.Ajuste("Modelo", null, Valor(mod.S("modelo")), "\uE99A", "Morado"),
            Ui.Ajuste("Contexto", null, Valor(mod.I("contexto") + " tokens"), "\uE8F1", "Gris"),
            Ui.Ajuste("En memoria", null, Valor(mod.B("cargado") ? "Sí" : "No" + (mod.S("error").Length > 0 ? " · " + mod.S("error") : "")), "\uE964", "Gris"),
            Ui.Ajuste("Tiempo de respuesta", $"Mediana de {resp.I("muestras")} respuestas", Valor(med), "\uE823", "Gris")));
        var recs = e.A("recomendaciones");
        sp.Children.Add(Ui.Bloque("Recomendaciones", null, recs.Count == 0 ? [Fila("Nada que mejorar por ahora", null, new TextBlock())] :
            recs.Select(r => (UIElement)Ui.Ajuste(r.S("titulo"), r.S("detalle"), new TextBlock(), r.S("nivel") == "info" ? "\uE946" : "\uE7BA",
                r.S("nivel") switch { "alto" => "Mal", "medio" => "Ojo", _ => "Acento" })).ToArray()));
        var b = Ui.Boton("Actualizar", () => _ = Recargar()); b.HorizontalAlignment = HorizontalAlignment.Right;
        sp.Children.Add(b);
        return sp;
    }

    // ---------------- Bitácora (admin) ----------------
    async Task<UIElement> Bitacora()
    {
        var l = await app.Api.Get("/v1/admin/bitacora") as JsonArray ?? new JsonArray();
        var filas = l.Select(x => (UIElement)Ui.Ajuste(
            char.ToUpper(x.S("evento").Replace("admin:", "").Replace('_', ' ')[0]) + x.S("evento").Replace("admin:", "").Replace('_', ' ')[1..] + (x.S("detalle").Length > 0 ? " · " + x.S("detalle") : ""),
            x.S("usuario"), Valor(Fecha(x.S("ts"))))).ToArray();
        return Ui.Bloque("Últimos movimientos de administración", null, filas.Length == 0 ? [Fila("Sin movimientos", null, new TextBlock())] : filas);
    }

    // ---------------- Acerca ----------------
    Task<UIElement> Acerca()
    {
        var sp = new StackPanel();
        var cab = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 10, 0, 20) };
        cab.Children.Add(new Orbe { Width = 92, Height = 92, HorizontalAlignment = HorizontalAlignment.Center });
        var t = Ui.Texto("IVO", 24, FontWeights.Bold); t.TextAlignment = TextAlignment.Center; t.Margin = new Thickness(0, 10, 0, 0);
        cab.Children.Add(t);
        var v = Ui.Nota("Versión " + Api.Version + " · Asistente de Soporte TI"); v.TextAlignment = TextAlignment.Center;
        cab.Children.Add(v);
        sp.Children.Add(cab);
        sp.Children.Add(Ui.Bloque(null, null,
            Fila("Actualizar", app.EsAdmin ? "Trae la última versión compilada, la verifica y se instala sola. IVO se cierra y vuelve a abrir."
                                         : "Busca una versión nueva en el servidor y se instala sola. IVO se cierra y vuelve a abrir.",
                BotonActualizar()),
            Fila("Servidor", null, Valor(app.Api.Base)),
            Fila("Registro", "Para soporte: errores del programa y del agente de Outlook.", Ui.Boton("Mostrar en el Explorador", () =>
            {
                var d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "IVO");
                Directory.CreateDirectory(d);
                Process.Start(new ProcessStartInfo("explorer.exe", "\"" + d + "\"") { UseShellExecute = true });
            }))));
        return Task.FromResult<UIElement>(sp);
    }
}
