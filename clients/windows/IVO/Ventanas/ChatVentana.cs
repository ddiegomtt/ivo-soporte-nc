using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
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

/// <summary>Chat: herramienta rápida al estilo de Mensajes (iOS/macOS). Solo conversar; lo demás vive en el Panel.
/// Minimizar o cerrar = volver al orbe.</summary>
public sealed class ChatVentana : Window
{
    readonly App app;
    readonly Api api;
    readonly Orbe mini = new() { Width = 30, Height = 30, Tranquilo = true };
    readonly TextBlock estado = Ui.Texto("conectando…", 11.5, null, "Tenue", false);
    readonly StackPanel log = new() { Margin = new Thickness(14, 10, 14, 10) };
    readonly ScrollViewer desliz = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    readonly TextBox entrada = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 120, VerticalContentAlignment = VerticalAlignment.Center, FontSize = 14, Padding = new Thickness(2, 6, 2, 6) };
    readonly TextBlock pista = Ui.Texto("Mensaje", 14, null, "Tenue", false);
    readonly Border chipAdjunto = new() { CornerRadius = new CornerRadius(10), Padding = new Thickness(10, 4, 6, 4), Margin = new Thickness(14, 0, 14, 6), HorizontalAlignment = HorizontalAlignment.Left, Visibility = Visibility.Collapsed };
    readonly TextBlock adjuntoTxt = Ui.Texto("", 12, null, null, false);
    readonly Button enviar;
    readonly Popup sugerencias = new() { StaysOpen = false, AllowsTransparency = true, Placement = PlacementMode.Top, VerticalOffset = -6 };
    readonly ListBox listaSug = new() { MaxHeight = 260, MinWidth = 300, BorderThickness = new Thickness(0), Background = Brushes.Transparent };
    readonly TextBlock insignia = new() { FontSize = 10, FontWeight = FontWeights.Bold, Foreground = Brushes.White };
    readonly Border marcaInsignia = new() { CornerRadius = new CornerRadius(8), MinWidth = 16, Height = 16, Padding = new Thickness(4, 0, 4, 0), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, -2, -2, 0), IsHitTestVisible = false, Visibility = Visibility.Collapsed };
    readonly List<JsonObject> historial = new();
    List<(string cmd, string uso, string desc)> comandos = new();
    string? archivoId, adjunto;
    int esperando;
    StackPanel? bienvenida;
    DateTime ultimoUso = DateTime.Now;
    readonly DispatcherTimer inactivo = new() { Interval = TimeSpan.FromSeconds(1) };
    public int SegundosMinimizar { get; set; } = 15;
    /// <summary>Aire transparente alrededor del vidrio: sombra y borde para cambiar el tamaño.</summary>
    public const double Margen = 18;
    readonly Border marco = new() { CornerRadius = new CornerRadius(26), BorderThickness = new Thickness(1), RenderTransformOrigin = new Point(1, 1) };

    public ChatVentana(App app, Api api)
    {
        this.app = app; this.api = api;
        Title = "IVO";
        Style = new Style(typeof(Window));   // ventana propia: vidrio con esquinas bien redondeadas
        WindowStyle = WindowStyle.None; AllowsTransparency = true; ResizeMode = ResizeMode.CanResize;
        Ui.Ventana(this);
        Background = Brushes.Transparent;
        ShowInTaskbar = true; Topmost = true;   // flota sobre el orbe y las demás ventanas mientras está abierto
        Width = 372 + 2 * Margen; MinWidth = 320 + 2 * Margen;
        Height = Math.Clamp(app.Cfg.AltoChat > 0 ? app.Cfg.AltoChat : 440, 340, 760) + 2 * Margen; MinHeight = 340 + 2 * Margen; MaxHeight = 760 + 2 * Margen;
        System.Windows.Shell.WindowChrome.SetWindowChrome(this, new System.Windows.Shell.WindowChrome
        {
            CaptionHeight = 0, ResizeBorderThickness = new Thickness(Margen - 4), GlassFrameThickness = new Thickness(0),
            CornerRadius = new CornerRadius(0), UseAeroCaptionButtons = false,
        });
        SizeChanged += (_, e) =>
        {   // recuerda el alto que deja el usuario al estirar el chat
            if (!IsVisible || !e.HeightChanged) return;
            var alto = Math.Round(ActualHeight - 2 * Margen);
            if (Math.Abs(alto - app.Cfg.AltoChat) > 4) { app.Cfg.AltoChat = alto; app.Cfg.Guardar(); }
        };
        enviar = new Button { Content = "\uE74A", Width = 28, Height = 28, Style = (Style)Application.Current.Resources["BotonCirculo"], ToolTip = "Enviar (Enter)", IsEnabled = false };
        enviar.Click += async (_, _) => await Enviar();
        var raiz = new DockPanel();
        var cab = Cabecera(); DockPanel.SetDock(cab, Dock.Top); raiz.Children.Add(cab);
        var pie = Pie(); DockPanel.SetDock(pie, Dock.Bottom); raiz.Children.Add(pie);
        desliz.Content = log;
        raiz.Children.Add(desliz);
        marco.SetResourceReference(Border.BackgroundProperty, "GloboFondo");
        marco.BorderBrush = Ui.Brillo(1.3);
        marco.Child = raiz;
        marco.Clip = null;
        var sombra = Ui.SombraSuave(26, Margen - 2, .3);
        var raizV = new Grid { Margin = new Thickness(Margen) };
        raizV.Children.Add(sombra); raizV.Children.Add(marco);
        raizV.RenderTransformOrigin = new Point(1, 1);
        Content = raizV;
        Bienvenida();
        StateChanged += (_, _) => { if (WindowState == WindowState.Minimized) { WindowState = WindowState.Normal; app.VolverAlOrbe(); } };
        Closing += (_, e) => { if (!app.Saliendo) { e.Cancel = true; app.VolverAlOrbe(); } };
        PreviewKeyDown += (_, e) => { Tocar(); if (e.Key == Key.Escape && !sugerencias.IsOpen) app.VolverAlOrbe(); };
        PreviewMouseMove += (_, _) => Tocar(); PreviewMouseDown += (_, _) => Tocar(); PreviewMouseWheel += (_, _) => Tocar();
        inactivo.Tick += (_, _) => RevisarInactividad();
        IsVisibleChanged += (_, _) => { if (IsVisible) { Tocar(); inactivo.Start(); entrada.Focus(); } else inactivo.Stop(); };
        AllowDrop = true;
        Drop += (_, e) => { if (e.Data.GetData(DataFormats.FileDrop) is string[] f && f.Length > 0) Adjuntar(f[0]); };
    }

    UIElement Cabecera()
    {
        var d = new DockPanel { Margin = new Thickness(14, 10, 8, 8) };
        var der = new StackPanel { Orientation = Orientation.Horizontal };
        var panel = Ui.Icono("\uE80A", "Abrir el Panel: pendientes, agenda, equipos y aprobaciones", () => app.AbrirPanel());
        marcaInsignia.SetResourceReference(Border.BackgroundProperty, "Mal");
        marcaInsignia.Child = insignia;
        var g = new Grid(); g.Children.Add(panel); g.Children.Add(marcaInsignia);
        der.Children.Add(g);
        der.Children.Add(Ui.Icono("\uE713", "Configuración", () => app.AbrirConfig()));
        der.Children.Add(Ui.Icono("\uE921", "Volver al orbe (Ctrl+Alt+K)", () => app.VolverAlOrbe()));
        DockPanel.SetDock(der, Dock.Right); d.Children.Add(der);
        DockPanel.SetDock(mini, Dock.Left); d.Children.Add(mini);
        var txt = new StackPanel { Margin = new Thickness(9, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        txt.Children.Add(Ui.Texto("IVO", 14, FontWeights.SemiBold, null, false));
        txt.Children.Add(estado);
        d.Children.Add(txt);
        var b = new Border { Child = d, BorderThickness = new Thickness(0, 0, 0, .5), Background = Brushes.Transparent, Cursor = Cursors.SizeAll };
        b.SetResourceReference(Border.BorderBrushProperty, "Linea");
        b.MouseLeftButtonDown += (_, e) =>
        {   // la cabecera sirve para arrastrar el chat (no hay barra de título)
            if (e.OriginalSource is DependencyObject o && Arriba<Button>(o) != null) return;
            try { DragMove(); } catch { }
        };
        return b;
    }

    UIElement Pie()
    {
        var sp = new StackPanel();
        var ch = new StackPanel { Orientation = Orientation.Horizontal };
        ch.Children.Add(Ui.Glifo("\uE723", 11, "Tenue"));
        adjuntoTxt.Margin = new Thickness(6, 0, 4, 0); adjuntoTxt.MaxWidth = 240; adjuntoTxt.VerticalAlignment = VerticalAlignment.Center;
        ch.Children.Add(adjuntoTxt);
        var quitar = Ui.Icono("\uE711", "Quitar adjunto", () => { archivoId = null; Adjuntar(null); });
        quitar.Width = 20; quitar.Height = 20; quitar.FontSize = 9;
        ch.Children.Add(quitar);
        chipAdjunto.Child = ch;
        chipAdjunto.SetResourceReference(Border.BackgroundProperty, "Tarjeta");
        sp.Children.Add(chipAdjunto);
        // barra estilo Mensajes: [+]  ( Mensaje            (↑) )
        var g = new Grid { Margin = new Thickness(10, 0, 10, 12) };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        var mas = new Button { Content = "\uE710", Style = (Style)Application.Current.Resources["BotonCirculo"], ToolTip = "Adjuntar foto, Excel, CSV, PDF o Word", Margin = new Thickness(0, 0, 8, 3), VerticalAlignment = VerticalAlignment.Bottom };
        mas.SetResourceReference(Control.BackgroundProperty, "Tarjeta");
        mas.SetResourceReference(Control.ForegroundProperty, "Tenue");
        mas.Click += (_, _) => ElegirArchivo();
        g.Children.Add(mas);
        var capsula = new Border { CornerRadius = new CornerRadius(18), BorderThickness = new Thickness(1), Padding = new Thickness(12, 1, 2, 1), MinHeight = 36 };
        capsula.SetResourceReference(Border.BorderBrushProperty, "Linea");
        capsula.SetResourceReference(Border.BackgroundProperty, "Campo");
        var cg = new Grid();
        cg.ColumnDefinitions.Add(new ColumnDefinition()); cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        entrada.Style = (Style)Application.Current.Resources["CampoLimpio"];
        pista.IsHitTestVisible = false; pista.VerticalAlignment = VerticalAlignment.Center; pista.Margin = new Thickness(3, 0, 0, 0);
        cg.Children.Add(entrada); cg.Children.Add(pista);
        enviar.VerticalAlignment = VerticalAlignment.Bottom; enviar.Margin = new Thickness(6, 0, 1, 2);
        Grid.SetColumn(enviar, 1); cg.Children.Add(enviar);
        capsula.Child = cg;
        Grid.SetColumn(capsula, 1); g.Children.Add(capsula);
        sp.Children.Add(g);
        entrada.TextChanged += (_, _) =>
        {
            pista.Visibility = entrada.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            enviar.IsEnabled = entrada.Text.Trim().Length > 0 || adjunto != null;
            Sugerir();
        };
        entrada.PreviewKeyDown += async (_, e) =>
        {
            if (sugerencias.IsOpen && (e.Key is Key.Down or Key.Up))
            { listaSug.SelectedIndex = Math.Clamp(listaSug.SelectedIndex + (e.Key == Key.Down ? 1 : -1), 0, listaSug.Items.Count - 1); e.Handled = true; return; }
            if (sugerencias.IsOpen && (e.Key is Key.Tab or Key.Enter) && listaSug.SelectedItem is ListBoxItem li) { ElegirComando((string)li.Tag); e.Handled = true; return; }
            if (e.Key == Key.Enter && Keyboard.Modifiers != ModifierKeys.Shift) { e.Handled = true; await Enviar(); }
            if (e.Key == Key.V && Keyboard.Modifiers == ModifierKeys.Control && Clipboard.ContainsImage()) { e.Handled = true; PegarImagen(); }
        };
        var caja = new Border { CornerRadius = new CornerRadius(12), Padding = new Thickness(4), BorderThickness = new Thickness(.5), Effect = Ui.Sombra(18, .25), Child = listaSug, Margin = new Thickness(8) };
        caja.SetResourceReference(Border.BackgroundProperty, "Tarjeta");
        caja.SetResourceReference(Border.BorderBrushProperty, "Linea");
        sugerencias.PlacementTarget = capsula; sugerencias.Child = caja;
        listaSug.MouseUp += (_, _) => { if (listaSug.SelectedItem is ListBoxItem li) ElegirComando((string)li.Tag); };
        return sp;
    }

    /// <summary>Pantalla vacía: el orbe, un saludo y tres atajos (como las sugerencias de Siri).</summary>
    void Bienvenida()
    {
        bienvenida = new StackPanel { Margin = new Thickness(0, 60, 0, 0), HorizontalAlignment = HorizontalAlignment.Center };
        bienvenida.Children.Add(new Orbe { Width = 72, Height = 72, HorizontalAlignment = HorizontalAlignment.Center, Tranquilo = true });
        var t = Ui.Texto("¿En qué te ayudo?", 19, FontWeights.SemiBold); t.TextAlignment = TextAlignment.Center; t.Margin = new Thickness(0, 14, 0, 4);
        bienvenida.Children.Add(t);
        var n = Ui.Nota("Escribe, arrastra un archivo o usa / para comandos."); n.TextAlignment = TextAlignment.Center;
        bienvenida.Children.Add(n);
        var ops = new WrapPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 18, 0, 0), MaxWidth = 320 };
        foreach (var (txt, msg) in new[] { ("¿Qué tengo pendiente hoy?", "¿Qué tengo pendiente hoy?"), ("Buscar un equipo", "/buscar "), ("Recordarme algo", "/recordar ") })
        {
            var b = Ui.Pildora(txt, () =>
            {
                if (msg.StartsWith('/')) { entrada.Text = msg; entrada.CaretIndex = msg.Length; entrada.Focus(); }
                else _ = Enviar(msg);
            });
            b.Margin = new Thickness(3);
            ops.Children.Add(b);
        }
        bienvenida.Children.Add(ops);
        log.Children.Add(bienvenida);
    }

    static T? Arriba<T>(DependencyObject? o) where T : DependencyObject
    {
        while (o != null && o is not T) o = o is Visual or System.Windows.Media.Media3D.Visual3D ? VisualTreeHelper.GetParent(o) : LogicalTreeHelper.GetParent(o);
        return o as T;
    }

    /// <summary>Entrada tipo iOS: crece desde la esquina del orbe con un rebote suave.</summary>
    public void Aparecer(bool orbeArriba, bool orbeDerecha)
    {
        if (Content is not FrameworkElement raizV) return;
        raizV.RenderTransformOrigin = new Point(orbeDerecha ? 1 : 0, orbeArriba ? 0 : 1);
        var esc = new ScaleTransform(.86, .86);
        raizV.RenderTransform = esc;
        raizV.Opacity = 0;
        var resorte = new ElasticEase { Oscillations = 1, Springiness = 8, EasingMode = EasingMode.EaseOut };
        esc.BeginAnimation(ScaleTransform.ScaleXProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(460)) { EasingFunction = resorte });
        esc.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(460)) { EasingFunction = resorte });
        raizV.BeginAnimation(OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(180)));
    }

    public void EnLinea(bool si)
    {
        estado.Text = si ? "En línea" : "Reconectando…";
        estado.SetResourceReference(TextBlock.ForegroundProperty, si ? "Tenue" : "Mal");
    }

    public string EstadoOrbe { set => mini.Estado = value; }

    /// <summary>Insignia roja en el botón del Panel (pendientes + por aprobar), como en iOS.</summary>
    public void Insignia(int n)
    {
        marcaInsignia.Visibility = n > 0 ? Visibility.Visible : Visibility.Collapsed;
        insignia.Text = n > 99 ? "99+" : n.ToString();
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
        adjuntoTxt.Text = ruta != null ? System.IO.Path.GetFileName(ruta) : archivoId != null ? "Archivo activo para analizar" : "";
        chipAdjunto.Visibility = adjuntoTxt.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        enviar.IsEnabled = entrada.Text.Trim().Length > 0 || adjunto != null;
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
        var tb = new TextBlock { Text = texto, TextWrapping = TextWrapping.Wrap, FontSize = 14, LineHeight = 19.5 };
        if (usuario) tb.Foreground = Brushes.White; else tb.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        var menu = new ContextMenu();
        var copiar = new MenuItem { Header = "Copiar", Icon = Ui.Glifo("\uE8C8", 13) };
        copiar.Click += (_, _) => Clipboard.SetText(texto);
        menu.Items.Add(copiar);
        var b = new Border
        {
            Child = tb, Padding = new Thickness(12, 7, 12, 8), MaxWidth = 280, Margin = new Thickness(usuario ? 40 : 0, 2, usuario ? 0 : 40, 2), ContextMenu = menu,
            CornerRadius = usuario ? new CornerRadius(18, 18, 5, 18) : new CornerRadius(18, 18, 18, 5),
            HorizontalAlignment = usuario ? HorizontalAlignment.Right : HorizontalAlignment.Left,
        };
        b.SetResourceReference(Border.BackgroundProperty, usuario ? "Acento" : "BurbujaIvo");
        return b;
    }

    void Agregar(FrameworkElement e)
    {
        if (bienvenida != null) { log.Children.Remove(bienvenida); bienvenida = null; }
        log.Children.Add(e); Ui.Entrar(e, 8); desliz.ScrollToEnd();
    }

    public void Mensaje(string texto, bool usuario) => Agregar(Burbuja(texto, usuario));

    void LineaAccion(string texto)
    {
        var t = Ui.Texto(texto, 11.5, null, "Tenue");
        t.TextAlignment = TextAlignment.Center; t.Margin = new Thickness(20, 6, 20, 2);
        Agregar(t);
    }

    Border Escribiendo()
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        for (int i = 0; i < 3; i++)
        {
            var p = new Ellipse { Width = 7, Height = 7, Margin = new Thickness(2, 0, 2, 0), Opacity = .4 };
            p.SetResourceReference(Shape.FillProperty, "Tenue");
            var a = new DoubleAnimationUsingKeyFrames { RepeatBehavior = RepeatBehavior.Forever, BeginTime = TimeSpan.FromMilliseconds(180 * i), Duration = TimeSpan.FromSeconds(1.2) };
            Timeline.SetDesiredFrameRate(a, 24);
            a.KeyFrames.Add(new EasingDoubleKeyFrame(.35, KeyTime.FromPercent(0)));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(.3), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(.35, KeyTime.FromPercent(.6), new SineEase()));
            p.BeginAnimation(OpacityProperty, a);
            sp.Children.Add(p);
        }
        var b = new Border { Child = sp, Padding = new Thickness(13, 11, 13, 11), CornerRadius = new CornerRadius(18, 18, 18, 5), HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 2, 0, 2), ToolTip = "IVO está escribiendo" };
        b.SetResourceReference(Border.BackgroundProperty, "BurbujaIvo");
        return b;
    }

    static string Resumen(JsonNode? a)
    {
        var r = a?["resultado"]; var h = a.S("herramienta");
        if (r?["error"] != null) return $"{h} falló: {r.S("error")}";
        return h switch
        {
            "crear_solicitud" or "ticket_respaldo" => $"Solicitud {r.S("id")} creada, espera aprobación",
            "generar_borrador" => $"Borrador en Outlook: {r.S("asunto")}",
            "buscar_equipo" => $"Busqué en el inventario: {r.S("total")} resultado(s)",
            "listar_casos" => $"Revisé {r.S("total")} caso(s)",
            "gestionar_caso" => $"Caso {r.S("id")}: {r.S("estado")}",
            "recordar" => $"Recordatorio: {r.S("legible")}",
            "agendar" => $"Agendado {r.S("fecha")} {r.S("hora")}",
            "importar_inventario" => $"Importación lista para revisar",
            "resumen_correos" => r?["error"] != null ? "" : $"Revisé tu Outlook ({r.S("periodo")}): {r.S("total")} correo(s)",
            "buscar_correos" => r?["error"] != null ? "" : $"Busqué en tu Outlook ({r.S("periodo")}): {r.S("total")} correo(s)",
            "apps_m365" => "Revisé las apps de Microsoft 365 de tu PC",
            _ => "",
        };
    }

    public async Task Enviar(string? texto = null)
    {
        var t = (texto ?? entrada.Text).Trim();
        if (t.Length == 0 && adjunto == null) return;
        if (t.Length == 0) t = "¿Qué ves en el adjunto?";
        sugerencias.IsOpen = false;
        var adj = adjunto;
        Mensaje(t + (adj != null ? "\n" + System.IO.Path.GetFileName(adj) : ""), true);
        Sonidos.Tocar("envio");
        entrada.Clear(); Adjuntar(null);
        app.EstadoOrbe("thinking");
        var esc = Escribiendo(); Agregar(esc); esperando++;
        try
        {
            var j = await api.Chat(t, new JsonArray(historial.Select(x => (JsonNode)x.DeepClone()).ToArray()).ToJsonString(), archivoId, adj);
            log.Children.Remove(esc);
            if (!j.B("comando")) foreach (var a in j.A("acciones")) { var r = Resumen(a); if (r.Length > 0) LineaAccion(r); }
            Mensaje(j.S("respuesta", "(sin respuesta)"), false);
            Sonidos.Tocar("recibe");
            if (!IsVisible) app.GloboRespuesta(j.S("respuesta", "(sin respuesta)"));   // chat minimizado: globo junto al orbe
            foreach (var a in j.A("acciones"))
                if (a.S("herramienta") == "resumen_correos" && a?["resultado"]?["grupos"] is JsonArray gs && gs.Count > 0)
                {   // el detalle completo, agrupado por tipo, en el Panel
                    var q = a["resultado"]!["consulta"];
                    var b = Ui.Pildora("Ver los correos en el Panel", () => app.AbrirPanel("correos", $"{q.S("cuando")}|{q.S("texto")}|{q.S("carpeta")}"));
                    b.HorizontalAlignment = HorizontalAlignment.Left; b.Margin = new Thickness(0, 2, 0, 4);
                    Agregar(b);
                }
            foreach (var a in j.A("acciones"))
                if (a.S("herramienta") == "importar_inventario" && a?["resultado"]?["id"] != null) TarjetaImportacion(a!["resultado"]!);
            historial.Add(new JsonObject { ["role"] = "user", ["content"] = t });
            historial.Add(new JsonObject { ["role"] = "assistant", ["content"] = j.S("respuesta") });
            while (historial.Count > 10) historial.RemoveAt(0);
            if (!string.IsNullOrEmpty(j.S("archivo_id"))) { archivoId = j.S("archivo_id"); Adjuntar(null); }
            app.EstadoOrbe("ok");
            _ = Task.Delay(2500).ContinueWith(_ => Dispatcher.Invoke(() => app.EstadoOrbe("idle")));
            _ = app.RefrescarContadores();
        }
        catch (Exception ex)
        {
            log.Children.Remove(esc);
            Mensaje(ex is ApiError ? "Error: " + ex.Message : "Sin conexión con el servidor.", false);
            if (!IsVisible) app.GloboRespuesta(ex is ApiError ? "Error: " + ex.Message : "Sin conexión con el servidor.");
            Sonidos.Tocar("error"); app.EstadoOrbe("error");
        }
        finally { esperando--; }
    }

    void TarjetaImportacion(JsonNode r)
    {
        var sp = new StackPanel();
        var cab = new StackPanel { Orientation = Orientation.Horizontal };
        cab.Children.Add(Ui.Cuadro("\uE8F1", "Bien", 22));
        cab.Children.Add(new TextBlock { Text = "  Actualizar base de equipos", FontWeight = FontWeights.SemiBold, VerticalAlignment = VerticalAlignment.Center });
        sp.Children.Add(cab);
        var n = Ui.Nota($"{r.S("nuevos")} nuevos, {r.S("cambios")} cambios y {r.S("sin_cambios")} iguales, hoja «{r.S("hoja")}». No se escribe nada hasta que apruebes."); n.Margin = new Thickness(0, 6, 0, 0);
        sp.Children.Add(n);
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
        fila.Children.Add(Ui.Boton("Aplicar", () => _ = Decidir("aplicar"), true));
        fila.Children.Add(Ui.Boton("Descartar", () => _ = Decidir("rechazar")));
        sp.Children.Add(fila);
        var c = Ui.Tarjeta(sp, 12); c.MaxWidth = 300; c.HorizontalAlignment = HorizontalAlignment.Left; c.CornerRadius = new CornerRadius(16); c.Margin = new Thickness(0, 4, 0, 4);
        Agregar(c);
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
        var estilo = (Style)Application.Current.Resources["ItemSugerencia"];
        foreach (var c in comandos.Where(c => c.cmd.StartsWith(q)))
        {
            var sp = new StackPanel();
            sp.Children.Add(new TextBlock { Text = "/" + c.cmd, FontWeight = FontWeights.SemiBold, FontSize = 13 });
            sp.Children.Add(new TextBlock { Text = c.desc, FontSize = 12, Opacity = .7, TextTrimming = TextTrimming.CharacterEllipsis });
            listaSug.Items.Add(new ListBoxItem { Content = sp, Tag = c.cmd, Style = estilo });
        }
        listaSug.SelectedIndex = 0;
        sugerencias.IsOpen = listaSug.Items.Count > 0;
        sugerencias.Width = Math.Max(300, ((FrameworkElement)sugerencias.PlacementTarget).ActualWidth + 16);
    }

    void ElegirComando(string cmd) { entrada.Text = "/" + cmd + " "; entrada.CaretIndex = entrada.Text.Length; sugerencias.IsOpen = false; entrada.Focus(); }
}
