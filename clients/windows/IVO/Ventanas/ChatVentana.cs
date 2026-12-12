using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Ventana del chat: programa normal de Windows (barra de título del sistema, tema Fluent).
/// Pestañas Chat, Por hacer y Aprobar. Minimizar o cerrar = volver al orbe.</summary>
public sealed class ChatVentana : Window
{
    readonly App app;
    readonly Api api;
    readonly Orbe mini = new() { Width = 38, Height = 38 };
    readonly TextBlock estado = Ui.Texto("conectando…", 12, null, "Tenue", false);
    readonly Ellipse punto = new() { Width = 7, Height = 7, Fill = Brushes.Gray, Margin = new Thickness(0, 0, 6, 0) };
    readonly TabControl pestanas = new() { Margin = new Thickness(12, 0, 12, 0) };
    readonly TabItem tChat = new(), tCasos = new(), tAprobar = new();
    // chat
    readonly StackPanel log = new() { Margin = new Thickness(4, 8, 8, 8) };
    readonly ScrollViewer desliz = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    readonly TextBox entrada = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 140, VerticalContentAlignment = VerticalAlignment.Center, BorderThickness = new Thickness(0), Background = Brushes.Transparent, FontSize = 14.5 };
    readonly TextBlock pista = Ui.Texto("Escribe o usa / para comandos", 14.5, null, "Tenue", false);
    readonly TextBlock adjuntoTxt = Ui.Texto("", 12, null, "Tenue", false);
    readonly Popup sugerencias = new() { StaysOpen = false, AllowsTransparency = true, Placement = PlacementMode.Top };
    readonly ListBox listaSug = new() { MaxHeight = 260, MinWidth = 340 };
    readonly List<JsonObject> historial = new();
    List<(string cmd, string uso, string desc)> comandos = new();
    string? archivoId, adjunto;
    int esperando;
    // por hacer / aprobar
    readonly StackPanel listaCasos = new(), listaPend = new(), listaRec = new(), chips = new() { Orientation = Orientation.Horizontal };
    readonly ComboBox filtro = new() { Width = 170, Margin = new Thickness(0, 0, 0, 8) };
    // minimizar solo
    DateTime ultimoUso = DateTime.Now;
    readonly DispatcherTimer inactivo = new() { Interval = TimeSpan.FromSeconds(1) };
    public int SegundosMinimizar { get; set; } = 15;

    public ChatVentana(App app, Api api)
    {
        this.app = app; this.api = api;
        Title = "IVO"; Width = 420; Height = 680; MinWidth = 360; MinHeight = 460;
        Icon = BitmapFrame.Create(new Uri("pack://application:,,,/Recursos/ivo.ico"));
        ShowInTaskbar = true;
        var raiz = new Grid();
        raiz.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        raiz.RowDefinitions.Add(new RowDefinition());
        raiz.Children.Add(Cabecera());
        pestanas.Items.Add(Pestana(tChat, "Chat", PanelChat()));
        pestanas.Items.Add(Pestana(tCasos, "Por hacer", PanelCasos()));
        pestanas.Items.Add(Pestana(tAprobar, "Aprobar", PanelAprobar()));
        pestanas.SelectionChanged += async (_, e) => { if (e.Source != pestanas) return; if (pestanas.SelectedItem == tCasos) await CargarCasos(); if (pestanas.SelectedItem == tAprobar) await CargarPendientes(); };
        Grid.SetRow(pestanas, 1); raiz.Children.Add(pestanas);
        Content = raiz;
        // minimizar o cerrar = volver al orbe (IVO sigue escuchando avisos)
        StateChanged += (_, _) => { if (WindowState == WindowState.Minimized) { WindowState = WindowState.Normal; app.VolverAlOrbe(); } };
        Closing += (_, e) => { if (!app.Saliendo) { e.Cancel = true; app.VolverAlOrbe(); } };
        PreviewKeyDown += (_, e) => { Tocar(); if (e.Key == Key.Escape && !sugerencias.IsOpen) app.VolverAlOrbe(); };
        PreviewMouseMove += (_, _) => Tocar(); PreviewMouseDown += (_, _) => Tocar(); PreviewMouseWheel += (_, _) => Tocar();
        inactivo.Tick += (_, _) => RevisarInactividad();
        IsVisibleChanged += (_, _) => { if (IsVisible) { Tocar(); inactivo.Start(); entrada.Focus(); } else inactivo.Stop(); };
        AllowDrop = true;
        Drop += (_, e) => { if (e.Data.GetData(DataFormats.FileDrop) is string[] f && f.Length > 0) Adjuntar(f[0]); };
    }

    static TabItem Pestana(TabItem t, string titulo, UIElement contenido) { t.Header = titulo; t.Content = contenido; return t; }

    UIElement Cabecera()
    {
        var d = new DockPanel { Margin = new Thickness(16, 10, 10, 6), LastChildFill = true };
        var der = new StackPanel { Orientation = Orientation.Horizontal };
        der.Children.Add(Ui.Icono("", "Configuración", () => app.AbrirConfig()));
        der.Children.Add(Ui.Icono("", "Minimizar al orbe (Ctrl+Alt+K)", () => app.VolverAlOrbe()));
        DockPanel.SetDock(der, Dock.Right); d.Children.Add(der);
        DockPanel.SetDock(mini, Dock.Left); d.Children.Add(mini);
        var txt = new StackPanel { Margin = new Thickness(10, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        txt.Children.Add(Ui.Texto("IVO", 19, FontWeights.SemiBold));
        var est = new StackPanel { Orientation = Orientation.Horizontal };
        est.Children.Add(punto); est.Children.Add(estado);
        txt.Children.Add(est);
        d.Children.Add(txt);
        return d;
    }

    public void EnLinea(bool si)
    {
        estado.Text = si ? "en línea" : "reconectando…";
        punto.Fill = si ? Ui.R("Bien") : Ui.R("Mal");
    }

    public string EstadoOrbe { set => mini.Estado = value; }

    // ---------------- chat ----------------
    UIElement PanelChat()
    {
        var g = new Grid();
        g.RowDefinitions.Add(new RowDefinition());
        g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        desliz.Content = log;
        g.Children.Add(desliz);
        adjuntoTxt.Margin = new Thickness(8, 0, 0, 4);
        Grid.SetRow(adjuntoTxt, 1); g.Children.Add(adjuntoTxt);
        // barra de escritura (cápsula)
        var barra = new Border { CornerRadius = new CornerRadius(22), Background = Ui.R("Tarjeta"), BorderBrush = Ui.R("Linea"), BorderThickness = new Thickness(1), Padding = new Thickness(4), Margin = new Thickness(0, 4, 0, 12) };
        var bg = new Grid();
        bg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        bg.ColumnDefinitions.Add(new ColumnDefinition());
        bg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var clip = Ui.Icono("", "Adjuntar foto, Excel, CSV, PDF o Word", ElegirArchivo);
        bg.Children.Add(clip);
        var capa = new Grid();
        pista.Margin = new Thickness(6, 0, 0, 0); pista.VerticalAlignment = VerticalAlignment.Center; pista.IsHitTestVisible = false;
        capa.Children.Add(entrada); capa.Children.Add(pista);
        Grid.SetColumn(capa, 1); bg.Children.Add(capa);
        var enviar = new Button { Content = "", FontFamily = Ui.Iconos, FontSize = 14, Width = 36, Height = 36, Padding = new Thickness(0), Style = (Style)Application.Current.Resources["BotonPrimario"], ToolTip = "Enviar (Enter)" };
        enviar.Resources.Add(typeof(Border), new Style(typeof(Border)) { Setters = { new Setter(Border.CornerRadiusProperty, new CornerRadius(18)) } });
        enviar.Click += async (_, _) => await Enviar();
        Grid.SetColumn(enviar, 2); bg.Children.Add(enviar);
        barra.Child = bg;
        Grid.SetRow(barra, 2); g.Children.Add(barra);
        entrada.TextChanged += (_, _) => { pista.Visibility = entrada.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed; Sugerir(); };
        entrada.PreviewKeyDown += async (_, e) =>
        {
            if (sugerencias.IsOpen && (e.Key is Key.Down or Key.Up))
            { listaSug.SelectedIndex = Math.Clamp(listaSug.SelectedIndex + (e.Key == Key.Down ? 1 : -1), 0, listaSug.Items.Count - 1); e.Handled = true; return; }
            if (sugerencias.IsOpen && (e.Key is Key.Tab or Key.Enter) && listaSug.SelectedItem is ListBoxItem li) { ElegirComando((string)li.Tag); e.Handled = true; return; }
            if (e.Key == Key.Enter && Keyboard.Modifiers != ModifierKeys.Shift) { e.Handled = true; await Enviar(); }
            if (e.Key == Key.V && Keyboard.Modifiers == ModifierKeys.Control && Clipboard.ContainsImage()) { e.Handled = true; PegarImagen(); }
        };
        sugerencias.PlacementTarget = barra; sugerencias.Child = new Border { CornerRadius = new CornerRadius(10), Background = Ui.R("Tarjeta"), BorderBrush = Ui.R("Linea"), BorderThickness = new Thickness(1), Padding = new Thickness(4), Child = listaSug };
        listaSug.MouseUp += (_, _) => { if (listaSug.SelectedItem is ListBoxItem li) ElegirComando((string)li.Tag); };
        return g;
    }

    void Tocar() => ultimoUso = DateTime.Now;

    void RevisarInactividad()
    {
        if (SegundosMinimizar <= 0 || !IsVisible) return;
        bool ocupado = esperando > 0 || entrada.Text.Trim().Length > 0 || adjunto != null || IsMouseOver || OwnedWindows.Count > 0 || sugerencias.IsOpen;
        if (ocupado) { if (IsMouseOver) Tocar(); return; }
        if ((DateTime.Now - ultimoUso).TotalSeconds > SegundosMinimizar) app.VolverAlOrbe();
    }

    void ElegirArchivo()
    {
        var d = new Microsoft.Win32.OpenFileDialog { Filter = "Fotos y documentos|*.png;*.jpg;*.jpeg;*.heic;*.webp;*.xlsx;*.xlsm;*.csv;*.tsv;*.pdf;*.docx;*.txt|Todos|*.*" };
        if (d.ShowDialog(this) == true) Adjuntar(d.FileName);
    }

    void Adjuntar(string? ruta)
    {
        adjunto = ruta;
        adjuntoTxt.Text = ruta != null ? "  " + System.IO.Path.GetFileName(ruta) : archivoId != null ? "Archivo activo para analizar" : "";
        adjuntoTxt.FontFamily = new FontFamily("Segoe UI Variable Text, Segoe UI, " + Ui.Iconos.Source);
        entrada.Focus();
    }

    void PegarImagen()
    {
        var img = Clipboard.GetImage();
        if (img == null) return;
        var ruta = System.IO.Path.Combine(System.IO.Path.GetTempPath(), $"ivo-captura-{DateTime.Now:HHmmss}.png");
        using (var f = File.Create(ruta)) { var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(img)); enc.Save(f); }
        Adjuntar(ruta);
    }

    Border Burbuja(string texto, bool usuario)
    {
        var tb = new TextBlock { Text = texto, TextWrapping = TextWrapping.Wrap, FontSize = 14.5, LineHeight = 20, Foreground = usuario ? Ui.R("SobreTinta") : null };
        var menu = new ContextMenu();
        var copiar = new MenuItem { Header = "Copiar", Icon = Ui.Glifo("", 13) };
        copiar.Click += (_, _) => Clipboard.SetText(texto);
        menu.Items.Add(copiar);
        var b = new Border
        {
            Child = tb, Padding = new Thickness(13, 8, 13, 9), MaxWidth = 300, Margin = new Thickness(0, 3, 0, 3), ContextMenu = menu,
            CornerRadius = usuario ? new CornerRadius(18, 18, 6, 18) : new CornerRadius(18, 18, 18, 6),
            Background = usuario ? Ui.R("Tinta") : Ui.R("BurbujaIvo"),
            HorizontalAlignment = usuario ? HorizontalAlignment.Right : HorizontalAlignment.Left,
        };
        return b;
    }

    void Agregar(FrameworkElement e) { log.Children.Add(e); Ui.Entrar(e); desliz.ScrollToEnd(); }
    public void Mensaje(string texto, bool usuario) => Agregar(Burbuja(texto, usuario));

    void LineaAccion(string texto)
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(6, 2, 0, 2) };
        sp.Children.Add(Ui.Glifo("", 12, "Tenue"));
        sp.Children.Add(new TextBlock { Text = texto, FontSize = 12, Foreground = Ui.R("Tenue"), Margin = new Thickness(6, 0, 0, 0), TextWrapping = TextWrapping.Wrap, MaxWidth = 320 });
        Agregar(sp);
    }

    Border Escribiendo()
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        for (int i = 0; i < 3; i++)
        {
            var p = new Ellipse { Width = 7, Height = 7, Fill = Ui.R("Tenue"), Margin = new Thickness(2, 0, 2, 0), RenderTransform = new TranslateTransform() };
            var a = new DoubleAnimationUsingKeyFrames { RepeatBehavior = RepeatBehavior.Forever, BeginTime = TimeSpan.FromMilliseconds(150 * i), Duration = TimeSpan.FromSeconds(1.2) };
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(0)));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(-4, KeyTime.FromPercent(.35), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(.7), new SineEase()));
            p.RenderTransform.BeginAnimation(TranslateTransform.YProperty, a);
            sp.Children.Add(p);
        }
        return new Border { Child = sp, Padding = new Thickness(14, 12, 14, 12), CornerRadius = new CornerRadius(18, 18, 18, 6), Background = Ui.R("BurbujaIvo"), HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 3, 0, 3), ToolTip = "IVO está escribiendo" };
    }

    static string Resumen(JsonNode? a)
    {
        var r = a?["resultado"]; var h = a.S("herramienta");
        if (r?["error"] != null) return $"{h} falló: {r.S("error")}";
        return h switch
        {
            "crear_solicitud" or "ticket_respaldo" => $"Solicitud {r.S("id")}, {r.S("estado")}, hash {r.S("hash8")}",
            "generar_borrador" => $"Borrador: {r.S("asunto")}",
            "buscar_equipo" => $"Inventario: {r.S("total")} resultado(s)",
            "listar_casos" => $"Casos: {r.S("total")}",
            "gestionar_caso" => $"Caso {r.S("id")}: {r.S("estado")}",
            "recordar" => $"Recordatorio: {r.S("legible")}",
            "agendar" => $"Agendado {r.S("fecha")} {r.S("hora")}",
            "importar_inventario" => $"Importación {r.S("id")}: {r.S("nuevos")} nuevos, {r.S("cambios")} cambios",
            _ => $"{h}: hecho",
        };
    }

    public async Task Enviar(string? texto = null)
    {
        var t = (texto ?? entrada.Text).Trim();
        if (t.Length == 0 && adjunto == null) return;
        if (t.Length == 0) t = "¿Qué ves en el adjunto?";
        sugerencias.IsOpen = false;
        var adj = adjunto;
        Mensaje(t + (adj != null ? "\nAdjunto: " + System.IO.Path.GetFileName(adj) : ""), true);
        Sonidos.Tocar("envio");
        entrada.Clear(); Adjuntar(null);
        app.EstadoOrbe("thinking");
        var esc = Escribiendo(); Agregar(esc); esperando++;
        try
        {
            var j = await api.Chat(t, new JsonArray(historial.Select(x => (JsonNode)x.DeepClone()).ToArray()).ToJsonString(), archivoId, adj);
            log.Children.Remove(esc);
            if (!j.B("comando")) foreach (var a in j.A("acciones")) LineaAccion(Resumen(a));
            Mensaje(j.S("respuesta", "(sin respuesta)"), false);
            Sonidos.Tocar("recibe");
            foreach (var a in j.A("acciones"))
                if (a.S("herramienta") == "importar_inventario" && a?["resultado"]?["id"] != null) TarjetaImportacion(a!["resultado"]!);
            historial.Add(new JsonObject { ["role"] = "user", ["content"] = t });
            historial.Add(new JsonObject { ["role"] = "assistant", ["content"] = j.S("respuesta") });
            while (historial.Count > 10) historial.RemoveAt(0);
            if (!string.IsNullOrEmpty(j.S("archivo_id"))) { archivoId = j.S("archivo_id"); Adjuntar(null); }
            app.EstadoOrbe("ok");
            _ = Task.Delay(2500).ContinueWith(_ => Dispatcher.Invoke(() => app.EstadoOrbe("idle")));
            _ = ActualizarContadores();
        }
        catch (Exception ex)
        {
            log.Children.Remove(esc);
            Mensaje(ex is ApiError ? "Error: " + ex.Message : "Sin conexión con el servidor.", false);
            Sonidos.Tocar("error"); app.EstadoOrbe("error");
        }
        finally { esperando--; }
    }

    void TarjetaImportacion(JsonNode r)
    {
        var sp = new StackPanel();
        sp.Children.Add(Ui.Texto("Actualizar base de equipos", 14, FontWeights.SemiBold));
        sp.Children.Add(Ui.Nota($"{r.S("nuevos")} nuevos, {r.S("cambios")} cambios, {r.S("sin_cambios")} iguales. Hoja «{r.S("hoja")}»."));
        var fila = new WrapPanel { Margin = new Thickness(0, 10, 0, 0) };
        async Task Decidir(string dec)
        {
            foreach (Button b in fila.Children) b.IsEnabled = false;
            try
            {
                var j = await api.Post($"/v1/importaciones/{r.S("id")}/{dec}");
                fila.Children.Clear();
                fila.Children.Add(Ui.Nota(dec == "aplicar" ? $"Listo: {j.S("insertados")} nuevos y {j.S("actualizados")} actualizados." : "Descartada."));
                Sonidos.Tocar("ok");
            }
            catch (Exception ex) { foreach (Button b in fila.Children) b.IsEnabled = true; Mensaje("No se aplicó: " + ex.Message, false); }
        }
        fila.Children.Add(Ui.Boton("Aplicar", () => _ = Decidir("aplicar"), true, ""));
        fila.Children.Add(Ui.Boton("Descartar", () => _ = Decidir("rechazar")));
        sp.Children.Add(fila);
        var b = Ui.Tarjeta(sp, 14); b.MaxWidth = 330; b.HorizontalAlignment = HorizontalAlignment.Left; b.CornerRadius = new CornerRadius(14);
        Agregar(b);
    }

    // comandos «/»
    public async Task CargarComandos()
    {
        try
        {
            var j = await api.Get("/v1/comandos");
            comandos = (j as JsonArray ?? new JsonArray()).Select(c => (c.S("cmd"), c.S("uso"), c.S("desc"))).ToList();
        }
        catch { }
    }

    void Sugerir()
    {
        var v = entrada.Text;
        if (!v.StartsWith('/') || v.Contains(' ') || comandos.Count == 0) { sugerencias.IsOpen = false; return; }
        var q = v[1..].ToLowerInvariant();
        listaSug.Items.Clear();
        foreach (var c in comandos.Where(c => c.cmd.StartsWith(q)))
        {
            var sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = c.uso, FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 13 });
            sp.Children.Add(Ui.Nota(c.desc));
            listaSug.Items.Add(new ListBoxItem { Content = sp, Tag = c.cmd, Padding = new Thickness(8, 5, 8, 5) });
        }
        listaSug.SelectedIndex = 0;
        sugerencias.IsOpen = listaSug.Items.Count > 0;
        sugerencias.Width = Math.Max(340, ((FrameworkElement)sugerencias.PlacementTarget).ActualWidth);
    }

    void ElegirComando(string cmd) { entrada.Text = "/" + cmd + " "; entrada.CaretIndex = entrada.Text.Length; sugerencias.IsOpen = false; entrada.Focus(); }

    // ---------------- por hacer ----------------
    static readonly (string v, string t)[] Filtros = [("abiertos", "Abiertos"), ("hoy", "Hechos hoy"), ("esperando", "Esperando"), ("hecho", "Hechos"), ("descartado", "Descartados")];
    static readonly Dictionary<string, string> Etiquetas = new()
    {
        ["ticket"] = "Ticket", ["cuenta"] = "Cuenta", ["cambio"] = "Cambio", ["asignacion"] = "Asignación", ["devolucion"] = "Devolución",
        ["prestamo"] = "Préstamo", ["baja"] = "Baja", ["respuesta"] = "Respuesta", ["otro"] = "Otro",
    };

    UIElement PanelCasos()
    {
        var sp = new StackPanel { Margin = new Thickness(2, 10, 8, 10) };
        sp.Children.Add(chips);
        // recordatorios
        var rec = new Expander { Header = "Próximos recordatorios", IsExpanded = true, Margin = new Thickness(0, 10, 0, 8) };
        var rsp = new StackPanel();
        rsp.Children.Add(listaRec);
        var nuevo = new Grid { Margin = new Thickness(0, 6, 0, 0) };
        nuevo.ColumnDefinitions.Add(new ColumnDefinition()); nuevo.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var txt = new TextBox { ToolTip = "Ej.: mañana 9:00 llamar a Jean, o 15/12 cambio sala 204" };
        var nota = Ui.Nota("Ej.: «mañana 9:00 llamar a Jean» o «15/12 cambio sala 204».");
        async Task AgregarRec()
        {
            if (txt.Text.Trim().Length == 0) return;
            try { var r = await api.Post("/v1/recordatorios", new { cuando = txt.Text.Trim() }); txt.Clear(); nota.Text = "Te aviso " + r.S("legible") + "."; await CargarRecordatorios(); }
            catch (Exception ex) { nota.Text = ex.Message; }
        }
        txt.KeyDown += async (_, e) => { if (e.Key == Key.Enter) await AgregarRec(); };
        nuevo.Children.Add(txt);
        var bAg = Ui.Boton("Agregar", () => _ = AgregarRec()); bAg.Margin = new Thickness(8, 0, 0, 0);
        Grid.SetColumn(bAg, 1); nuevo.Children.Add(bAg);
        rsp.Children.Add(nuevo); rsp.Children.Add(nota);
        rec.Content = rsp; sp.Children.Add(rec);
        foreach (var (v, t) in Filtros) filtro.Items.Add(new ComboBoxItem { Content = t, Tag = v });
        filtro.SelectedIndex = 0;
        filtro.SelectionChanged += async (_, _) => await CargarCasos();
        sp.Children.Add(filtro);
        sp.Children.Add(listaCasos);
        return new ScrollViewer { Content = sp, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    }

    Border Chip(string n, string t)
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        sp.Children.Add(Ui.Texto(n, 14, FontWeights.SemiBold)); sp.Children.Add(Ui.Texto(" " + t, 13, null, "Tenue"));
        return new Border { Child = sp, CornerRadius = new CornerRadius(14), Background = Ui.R("Tarjeta"), BorderBrush = Ui.R("Linea"), BorderThickness = new Thickness(1), Padding = new Thickness(11, 4, 11, 4), Margin = new Thickness(0, 0, 6, 0) };
    }

    public async Task ActualizarContadores()
    {
        try
        {
            var res = await api.Get("/v1/casos/resumen");
            int ab = new[] { "nuevo", "en_curso", "esperando" }.Sum(k => res?["por_estado"].I(k) ?? 0);
            tCasos.Header = ab > 0 ? $"Por hacer ({ab})" : "Por hacer";
            chips.Children.Clear();
            chips.Children.Add(Chip(ab.ToString(), "abiertos")); chips.Children.Add(Chip(res.I("urgentes_abiertos").ToString(), "urgentes")); chips.Children.Add(Chip(res.I("hechos_hoy").ToString(), "hechos hoy"));
            var p = await api.Get("/v1/solicitudes") as JsonArray;
            tAprobar.Header = p is { Count: > 0 } ? $"Aprobar ({p.Count})" : "Aprobar";
        }
        catch { }
    }

    async Task CargarRecordatorios()
    {
        try
        {
            var l = await api.Get("/v1/recordatorios") as JsonArray ?? new JsonArray();
            listaRec.Children.Clear();
            if (l.Count == 0) listaRec.Children.Add(Ui.Nota("Nada agendado."));
            foreach (var r in l)
            {
                var g = new DockPanel { Margin = new Thickness(0, 2, 0, 2) };
                var x = Ui.Icono("", "Cancelar recordatorio", async () => { try { await api.Delete("/v1/recordatorios/" + r.S("id")); await CargarRecordatorios(); } catch { } });
                x.Padding = new Thickness(6); x.FontSize = 10;
                DockPanel.SetDock(x, Dock.Right); g.Children.Add(x);
                var t = new TextBlock { TextTrimming = TextTrimming.CharacterEllipsis, VerticalAlignment = VerticalAlignment.Center };
                t.Inlines.Add(new System.Windows.Documents.Run(r.S("legible") + "  ") { FontWeight = FontWeights.SemiBold });
                t.Inlines.Add(new System.Windows.Documents.Run(r.S("texto")));
                g.Children.Add(t);
                listaRec.Children.Add(g);
            }
        }
        catch { }
    }

    public async Task CargarCasos(string? abrir = null)
    {
        _ = CargarRecordatorios(); _ = ActualizarContadores();
        try
        {
            var est = (string)((ComboBoxItem)filtro.SelectedItem).Tag;
            var l = await api.Get("/v1/casos?estado=" + est) as JsonArray ?? new JsonArray();
            listaCasos.Children.Clear();
            if (l.Count == 0) listaCasos.Children.Add(Ui.Tarjeta(Ui.Nota("Nada por aquí.")));
            foreach (var c in l) listaCasos.Children.Add(TarjetaCaso(c!, c.S("id") == abrir));
        }
        catch (Exception ex) { listaCasos.Children.Clear(); listaCasos.Children.Add(Ui.Nota(ex.Message)); }
    }

    UIElement TarjetaCaso(JsonNode c, bool abierto)
    {
        var cab = new StackPanel();
        var l1 = new StackPanel { Orientation = Orientation.Horizontal };
        l1.Children.Add(Pildora(Etiquetas.GetValueOrDefault(c.S("tipo"), c.S("tipo"))));
        var pr = c.S("prioridad");
        l1.Children.Add(Pildora(pr, pr is "urgente" or "alta" ? "Mal" : null));
        l1.Children.Add(Ui.Texto($"  {c.S("estado").Replace('_', ' ')}, {Corto(c.S("creado_en"))}{(c.S("asignado_a") != "" ? ", " + c.S("asignado_a").Split('@')[0] : "")}", 12, null, "Tenue", false));
        cab.Children.Add(l1);
        cab.Children.Add(new TextBlock { Text = c.S("titulo"), FontSize = 14, FontWeight = FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 4, 0, 0) });
        if (c.S("solicitante") != "") cab.Children.Add(Ui.Nota(c.S("solicitante")));
        var cuerpo = new StackPanel { Margin = new Thickness(0, 8, 0, 0) };
        var res = Ui.Nota("");
        var ex = new Expander { Header = cab, IsExpanded = abierto, Content = cuerpo };
        string id = c.S("id");
        async Task Accion(Func<Task> f) { try { await f(); await CargarCasos(); } catch (Exception e) { res.Text = e.Message; } }
        Task Patch(object b) => api.Patch("/v1/casos/" + id, b);
        cuerpo.Children.Add(Ui.Fila(
            Ui.Boton("Lo tomo", () => _ = Accion(() => Patch(new { estado = "en_curso", asignado_a = app.Usuario })), false, ""),
            Ui.Boton("Esperando", () => _ = Accion(() => Patch(new { estado = "esperando" })), false, ""),
            Ui.Boton("Hecho", () => _ = Accion(() => Patch(new { estado = "hecho" })), true, ""),
            Ui.Boton("Ticket de respaldo", () => _ = Accion(async () =>
            {
                var r = await api.Post($"/v1/casos/{id}/ticket-respaldo");
                Dialogo.Mostrar(this, "Ticket de respaldo", $"Solicitud {r.S("id")}  ·  hash {r.S("payload_hash")[..Math.Min(8, r.S("payload_hash").Length)]}", "Queda pendiente de aprobación en la pestaña Aprobar.");
            }), false, ""),
            Ui.Boton("Nota", () => { var n = Dialogo.Pedir(this, "Nota", "Nota para el registro del caso"); if (!string.IsNullOrWhiteSpace(n)) _ = Accion(() => Patch(new { nota = n })); }, false, "")));
        cuerpo.Children.Add(res);
        var eventos = new StackPanel();
        cuerpo.Children.Add(eventos);
        ex.Expanded += async (_, _) =>
        {
            try
            {
                var d = await api.Get("/v1/casos/" + id);
                eventos.Children.Clear();
                foreach (var e in d.A("eventos").TakeLast(6))
                    eventos.Children.Add(Ui.Nota($"{Corto(e.S("ts"))}  {e.S("usuario").Split('@')[0]}: {e.S("tipo")} {e.S("detalle")}".Trim()));
            }
            catch { }
        };
        return Ui.Tarjeta(ex, 10);
    }

    static string Corto(string ts) => ts.Length >= 16 ? ts.Substring(5, 11).Replace('T', ' ') : ts;

    static Border Pildora(string t, string? color = null) => new()
    {
        Child = new TextBlock { Text = t, FontSize = 11.5, Foreground = color == null ? null : Ui.R(color) },
        CornerRadius = new CornerRadius(9), BorderBrush = color == null ? Ui.R("Linea") : Ui.R(color), BorderThickness = new Thickness(1), Padding = new Thickness(7, 1, 7, 1), Margin = new Thickness(0, 0, 5, 0),
    };

    // ---------------- aprobar ----------------
    UIElement PanelAprobar()
    {
        var sp = new StackPanel { Margin = new Thickness(2, 10, 8, 10) };
        sp.Children.Add(Ui.Nota("Nada se ejecuta sin tu aprobación. Para aprobar escribe los 8 primeros caracteres del hash: así confirmas que es la solicitud correcta."));
        listaPend.Margin = new Thickness(0, 10, 0, 0);
        sp.Children.Add(listaPend);
        return new ScrollViewer { Content = sp, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    }

    public async Task CargarPendientes()
    {
        try
        {
            var l = await api.Get("/v1/solicitudes") as JsonArray ?? new JsonArray();
            listaPend.Children.Clear();
            tAprobar.Header = l.Count > 0 ? $"Aprobar ({l.Count})" : "Aprobar";
            if (l.Count == 0) listaPend.Children.Add(Ui.Tarjeta(Ui.Nota("No hay solicitudes pendientes.")));
            foreach (var s in l)
            {
                var sp = new StackPanel();
                var hash = s.S("payload_hash");
                sp.Children.Add(Ui.Texto($"{Etiquetas.GetValueOrDefault(s.S("accion"), s.S("accion"))} · {s.S("solicitante")}", 14, FontWeights.SemiBold));
                sp.Children.Add(Ui.Nota($"{s.S("id")}  ·  {Corto(s.S("creado_en"))}  ·  hash {hash[..Math.Min(8, hash.Length)]}"));
                var res = Ui.Nota("");
                var id = s.S("id");
                sp.Children.Add(new WrapPanel
                {
                    Margin = new Thickness(0, 8, 0, 0),
                    Children =
                    {
                        Ui.Boton("Aprobar", async () =>
                        {
                            var h = Dialogo.Pedir(this, "Aprobar solicitud", "Escribe los 8 primeros caracteres del hash para confirmar");
                            if (string.IsNullOrWhiteSpace(h)) return;
                            try { var y = await api.Post($"/v1/solicitudes/{id}/decision", new { aprobar = true, hash_prefix = h.Trim() }); res.Text = "Aprobada."; Sonidos.Tocar("ok"); await CargarPendientes(); }
                            catch (Exception ex) { res.Text = ex.Message; Sonidos.Tocar("error"); }
                        }, true, ""),
                        Ui.Boton("Rechazar", async () =>
                        {
                            var m = Dialogo.Pedir(this, "Rechazar solicitud", "Motivo del rechazo");
                            if (m == null) return;
                            try { await api.Post($"/v1/solicitudes/{id}/decision", new { aprobar = false, hash_prefix = hash[..8], motivo = m }); await CargarPendientes(); }
                            catch (Exception ex) { res.Text = ex.Message; }
                        }, false, ""),
                    },
                });
                sp.Children.Add(res);
                listaPend.Children.Add(Ui.Tarjeta(sp, 14));
            }
        }
        catch (Exception ex) { listaPend.Children.Clear(); listaPend.Children.Add(Ui.Nota(ex.Message)); }
    }

    public void IrA(string pestana, string? caso = null)
    {
        pestanas.SelectedItem = pestana == "aprobar" ? tAprobar : pestana == "casos" ? tCasos : tChat;
        if (pestana == "casos") _ = CargarCasos(caso);
    }
}
