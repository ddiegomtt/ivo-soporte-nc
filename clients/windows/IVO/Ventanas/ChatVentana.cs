using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Chat: herramienta rápida al estilo de «Mago» (hoja clara sobre una franja dorada, mosaicos índigo, burbuja celeste
/// para el usuario, respuestas de IVO en texto plano con negritas y opciones como chips con flecha). Solo conversar; lo demás vive en el Panel.
/// Minimizar o cerrar = volver al orbe.</summary>
public sealed class ChatVentana : Window
{
    readonly App app;
    readonly Api api;
    readonly Orbe mini = new() { Width = 30, Height = 30, Tranquilo = true };
    readonly TextBlock estado = Ui.Texto("conectando…", 10.5, null, "ChatNota", false);
    readonly StackPanel log = new() { Margin = new Thickness(18, 2, 18, 10) };
    readonly ScrollViewer desliz = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    readonly TextBox entrada = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 120, VerticalContentAlignment = VerticalAlignment.Center, FontSize = 15, Padding = new Thickness(2, 9, 2, 9) };
    readonly TextBlock pista = Ui.Texto("¿Qué hago por ti?", 15, null, "ChatNota", false);
    readonly Border chipAdjunto = new() { CornerRadius = new CornerRadius(14), Padding = new Thickness(12, 5, 6, 5), Margin = new Thickness(16, 0, 16, 6), HorizontalAlignment = HorizontalAlignment.Left, Visibility = Visibility.Collapsed };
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
        enviar = new Button { Content = "\uE74A", Width = 44, Height = 44, FontSize = 16, Style = (Style)Application.Current.Resources["BotonCirculo"], ToolTip = "Enviar (Enter)", IsEnabled = false };
        enviar.SetResourceReference(Control.BackgroundProperty, "ChatBoton");
        enviar.Click += async (_, _) => await Enviar();
        var raiz = new DockPanel();
        var cab = Cabecera(); DockPanel.SetDock(cab, Dock.Top); raiz.Children.Add(cab);
        var pie = Pie(); DockPanel.SetDock(pie, Dock.Bottom); raiz.Children.Add(pie);
        desliz.Content = log;
        raiz.Children.Add(desliz);
        // hoja clara (u oscura) apoyada sobre una franja dorada, como la hoja del chat de Mago
        marco.Background = Franja();
        marco.BorderBrush = Ui.Brillo(1.3);
        var hoja = new Border { CornerRadius = new CornerRadius(22, 22, 25, 25), Margin = new Thickness(0, 14, 0, 0), Child = raiz };
        hoja.SetResourceReference(Border.BackgroundProperty, "ChatHoja");
        marco.Child = hoja;
        marco.MouseLeftButtonDown += (_, e) => { if (e.GetPosition(marco).Y < 16) try { DragMove(); } catch { } };
        marco.Clip = null;
        var sombra = Ui.SombraSuave(26, Margen - 2, .3);
        var raizV = new Grid { Margin = new Thickness(Margen) };
        raizV.Children.Add(sombra); raizV.Children.Add(marco);
        raizV.RenderTransformOrigin = new Point(1, 1);
        Content = raizV;
        AvisoIA();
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

    /// <summary>Franja dorada de arriba: amarillo vivo a la izquierda que se apaga hacia la derecha.</summary>
    static Brush Franja()
    {
        var b = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, 0) };
        b.GradientStops.Add(new GradientStop(Color.FromRgb(0xFF, 0xE6, 0x00), 0));
        b.GradientStops.Add(new GradientStop(Color.FromRgb(0xE4, 0xD0, 0x22), .6));
        b.GradientStops.Add(new GradientStop(Color.FromRgb(0xBC, 0xAE, 0x58), 1));
        b.Freeze();
        return b;
    }

    static Button Mosaico(string glifo, string ayuda, Action alClic)
    {
        var b = new Button { Content = glifo, ToolTip = ayuda, Style = (Style)Application.Current.Resources["BotonMosaico"] };
        System.Windows.Automation.AutomationProperties.SetName(b, ayuda);
        b.Click += (_, _) => alClic();
        return b;
    }

    /// <summary>Cabecera: tirador, [atrás]   orbe   [nueva] [panel] [ajustes], todo en mosaicos redondeados.</summary>
    UIElement Cabecera()
    {
        var sp = new StackPanel();
        var tirador = new Border { Width = 38, Height = 5, CornerRadius = new CornerRadius(2.5), Margin = new Thickness(0, 7, 0, 0), HorizontalAlignment = HorizontalAlignment.Center, Opacity = .35, IsHitTestVisible = false };
        tirador.SetResourceReference(Border.BackgroundProperty, "Tenue");
        sp.Children.Add(tirador);
        var d = new Grid { Margin = new Thickness(16, 8, 16, 6) };
        d.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        d.ColumnDefinitions.Add(new ColumnDefinition());
        d.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        d.Children.Add(Mosaico("\uE72B", "Volver al orbe (Ctrl+Alt+K)", () => app.VolverAlOrbe()));
        var centro = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        mini.HorizontalAlignment = HorizontalAlignment.Center;
        centro.Children.Add(mini);
        estado.HorizontalAlignment = HorizontalAlignment.Center; estado.Margin = new Thickness(0, 2, 0, 0);
        centro.Children.Add(estado);
        Grid.SetColumn(centro, 1); d.Children.Add(centro);
        var der = new StackPanel { Orientation = Orientation.Horizontal };
        var nueva = Mosaico("\uE70F", "Nueva conversación", NuevaConversacion);
        der.Children.Add(nueva);
        var panel = Mosaico("\uE8FD", "Abrir el Panel: pendientes, agenda, equipos y aprobaciones", () => app.AbrirPanel());
        marcaInsignia.SetResourceReference(Border.BackgroundProperty, "Mal");
        marcaInsignia.Child = insignia;
        marcaInsignia.Margin = new Thickness(0, -5, -5, 0);
        var g = new Grid { Margin = new Thickness(8, 0, 0, 0) }; g.Children.Add(panel); g.Children.Add(marcaInsignia);
        der.Children.Add(g);
        var ajustes = Mosaico("\uE713", "Configuración", () => app.AbrirConfig()); ajustes.Margin = new Thickness(8, 0, 0, 0);
        der.Children.Add(ajustes);
        Grid.SetColumn(der, 2); d.Children.Add(der);
        sp.Children.Add(d);
        var b = new Border { Child = sp, Background = Brushes.Transparent };
        b.MouseLeftButtonDown += (_, e) =>
        {   // la cabecera sirve para arrastrar el chat (no hay barra de título)
            if (e.OriginalSource is DependencyObject o && Arriba<Button>(o) != null) return;
            try { DragMove(); } catch { }
        };
        return b;
    }

    /// <summary>Nota gris al inicio de la conversación, como «Mago usa inteligencia artificial para responderte».</summary>
    void AvisoIA()
    {
        var t = Ui.Texto("IVO usa inteligencia artificial local para responderte.", 12.5, null, "ChatNota");
        t.Margin = new Thickness(2, 6, 0, 10);
        log.Children.Add(t);
    }

    void NuevaConversacion()
    {
        if (esperando > 0) return;
        historial.Clear(); archivoId = null;
        log.Children.Clear(); bienvenida = null;
        AvisoIA(); Bienvenida(); Adjuntar(null);
    }

    /// <summary>Opción como en Mago: píldora con borde y un círculo con flecha encima de su extremo derecho.</summary>
    static Button Chip(string texto, string glifo, Action alClic)
    {
        var pildora = new Border { CornerRadius = new CornerRadius(21), BorderThickness = new Thickness(1.5), Padding = new Thickness(18, 0, 36, 0), Height = 42, Margin = new Thickness(0, 0, 16, 0) };
        pildora.SetResourceReference(Border.BackgroundProperty, "ChatChip");
        pildora.SetResourceReference(Border.BorderBrushProperty, "ChatChipBorde");
        var tx = Ui.Texto(texto, 14, null, "Tinta", false); tx.VerticalAlignment = VerticalAlignment.Center; tx.MaxWidth = 230;
        pildora.Child = tx;
        var circ = new Border { Width = 42, Height = 42, CornerRadius = new CornerRadius(21), BorderThickness = new Thickness(1), HorizontalAlignment = HorizontalAlignment.Right };
        circ.SetResourceReference(Border.BackgroundProperty, "ChatChip");
        circ.SetResourceReference(Border.BorderBrushProperty, "ChatChipBorde");
        var gl = Ui.Glifo(glifo, 13, "Tinta"); gl.HorizontalAlignment = HorizontalAlignment.Center;
        circ.Child = gl;
        var g = new Grid(); g.Children.Add(pildora); g.Children.Add(circ);
        var b = new Button
        {
            Content = g, Cursor = Cursors.Hand, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(40, 3, 0, 3), ToolTip = texto,
            Template = new ControlTemplate(typeof(Button)) { VisualTree = new FrameworkElementFactory(typeof(ContentPresenter)) },
        };
        System.Windows.Automation.AutomationProperties.SetName(b, texto);
        b.MouseEnter += (_, _) => g.Opacity = .8; b.MouseLeave += (_, _) => g.Opacity = 1;
        b.IsEnabledChanged += (_, _) => g.Opacity = b.IsEnabled ? 1 : .45;
        b.Click += (_, _) => alClic();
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
        chipAdjunto.SetResourceReference(Border.BackgroundProperty, "ChatMosaico");
        sp.Children.Add(chipAdjunto);
        // barra estilo Mago: ( +  ¿Qué hago por ti?        [cámara] (↑) )
        var capsula = new Border { CornerRadius = new CornerRadius(28), BorderThickness = new Thickness(1), Padding = new Thickness(6, 5, 5, 5), MinHeight = 56 };
        capsula.SetResourceReference(Border.BorderBrushProperty, "ChatChipBorde");
        capsula.SetResourceReference(Border.BackgroundProperty, "ChatChip");
        var cg = new Grid();
        cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); cg.ColumnDefinitions.Add(new ColumnDefinition());
        cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var mas = new Button { Content = "\uE710", Style = (Style)Application.Current.Resources["BotonIcono"], ToolTip = "Adjuntar foto, Excel, CSV, PDF o Word", Width = 40, Height = 44, FontSize = 17, VerticalAlignment = VerticalAlignment.Bottom };
        mas.SetResourceReference(Control.ForegroundProperty, "Tinta");
        mas.Click += (_, _) => ElegirArchivo();
        cg.Children.Add(mas);
        entrada.Style = (Style)Application.Current.Resources["CampoLimpio"];
        pista.IsHitTestVisible = false; pista.VerticalAlignment = VerticalAlignment.Center; pista.Margin = new Thickness(5, 0, 0, 0);
        Grid.SetColumn(entrada, 1); Grid.SetColumn(pista, 1);
        cg.Children.Add(entrada); cg.Children.Add(pista);
        var camara = new Button { Content = "\uE722", Style = (Style)Application.Current.Resources["BotonIcono"], ToolTip = "Pegar una captura o adjuntar una foto", Width = 40, Height = 44, FontSize = 18, VerticalAlignment = VerticalAlignment.Bottom };
        camara.SetResourceReference(Control.ForegroundProperty, "Tinta");
        camara.Click += (_, _) => { if (Clipboard.ContainsImage()) PegarImagen(); else ElegirArchivo(true); };
        Grid.SetColumn(camara, 2); cg.Children.Add(camara);
        enviar.VerticalAlignment = VerticalAlignment.Bottom; enviar.Margin = new Thickness(4, 0, 0, 0);
        Grid.SetColumn(enviar, 3); cg.Children.Add(enviar);
        capsula.Child = cg;
        var g = new Grid { Margin = new Thickness(12, 2, 12, 14) };
        g.Children.Add(Ui.SombraSuave(28, 8, .14)); g.Children.Add(capsula);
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
        bienvenida = new StackPanel { Margin = new Thickness(0, 36, 0, 0), HorizontalAlignment = HorizontalAlignment.Center };
        bienvenida.Children.Add(new Orbe { Width = 72, Height = 72, HorizontalAlignment = HorizontalAlignment.Center, Tranquilo = true });
        var t = Ui.Texto("¿En qué te ayudo?", 19, FontWeights.SemiBold); t.TextAlignment = TextAlignment.Center; t.Margin = new Thickness(0, 14, 0, 4);
        bienvenida.Children.Add(t);
        var n = Ui.Nota("Escribe, arrastra un archivo o usa / para comandos."); n.TextAlignment = TextAlignment.Center;
        bienvenida.Children.Add(n);
        var ops = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 18, 0, 0) };
        foreach (var (txt, msg) in new[] { ("¿Qué tengo pendiente hoy?", "¿Qué tengo pendiente hoy?"), ("Buscar un equipo", "/buscar "), ("Recordarme algo", "/recordar ") })
        {
            var b = Chip(txt, "\uE76C", () =>
            {
                if (msg.StartsWith('/')) { entrada.Text = msg; entrada.CaretIndex = msg.Length; entrada.Focus(); }
                else _ = Enviar(msg);
            });
            b.Margin = new Thickness(0, 3, 0, 3); b.HorizontalAlignment = HorizontalAlignment.Center;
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
        estado.SetResourceReference(TextBlock.ForegroundProperty, si ? "ChatNota" : "Mal");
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

    void ElegirArchivo(bool soloFotos = false)
    {
        var d = new Microsoft.Win32.OpenFileDialog { Filter = soloFotos ? "Fotos|*.png;*.jpg;*.jpeg;*.heic;*.webp|Todos|*.*" : "Fotos y documentos|*.png;*.jpg;*.jpeg;*.heic;*.webp;*.xlsx;*.xlsm;*.csv;*.tsv;*.pdf;*.docx;*.txt|Todos|*.*" };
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

    /// <summary>Usuario: burbuja celeste muy redondeada a la derecha con la hora debajo. IVO: texto plano sin burbuja, con **negritas**.</summary>
    FrameworkElement Burbuja(string texto, bool usuario)
    {
        var menu = new ContextMenu();
        var copiar = new MenuItem { Header = "Copiar", Icon = Ui.Glifo("\uE8C8", 13) };
        copiar.Click += (_, _) => Clipboard.SetText(texto.Replace("**", ""));
        menu.Items.Add(copiar);
        if (!usuario)
        {
            var r = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 14.5, LineHeight = 21, Margin = new Thickness(2, 8, 12, 8), ContextMenu = menu, HorizontalAlignment = HorizontalAlignment.Left };
            r.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
            Negritas(r, texto);
            return r;
        }
        var tb = new TextBlock { Text = texto, TextWrapping = TextWrapping.Wrap, FontSize = 14.5, LineHeight = 20.5 };
        tb.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        var b = new Border { Child = tb, Padding = new Thickness(16, 11, 16, 12), MaxWidth = 290, CornerRadius = new CornerRadius(22, 22, 6, 22), HorizontalAlignment = HorizontalAlignment.Right, ContextMenu = menu };
        b.SetResourceReference(Border.BackgroundProperty, "ChatBurbuja");
        var hora = Ui.Texto(DateTime.Now.ToString("HH:mm"), 11, null, "ChatNota", false);
        hora.HorizontalAlignment = HorizontalAlignment.Right; hora.Margin = new Thickness(0, 4, 2, 0);
        var sp = new StackPanel { Margin = new Thickness(44, 6, 0, 4), HorizontalAlignment = HorizontalAlignment.Right };
        sp.Children.Add(b); sp.Children.Add(hora);
        return sp;
    }

    /// <summary>Pinta en negrita lo que va entre **…** (montos, nombres, series), como las respuestas de Mago.</summary>
    static void Negritas(TextBlock tb, string texto)
    {
        var partes = texto.Split("**");
        if (partes.Length % 2 == 0) { tb.Text = texto; return; }   // asteriscos sin cerrar: texto tal cual
        for (int i = 0; i < partes.Length; i++)
        {
            if (partes[i].Length == 0) continue;
            var run = new Run(partes[i]);
            if (i % 2 == 1) run.FontWeight = FontWeights.SemiBold;
            tb.Inlines.Add(run);
        }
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
        var b = new Border { Child = sp, Padding = new Thickness(0, 12, 0, 12), HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 2, 0, 2), ToolTip = "IVO está escribiendo", Background = Brushes.Transparent };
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
                    Agregar(Chip("Ver los correos en el Panel", "\uE76C", () => app.AbrirPanel("correos", $"{q.S("cuando")}|{q.S("texto")}|{q.S("carpeta")}")));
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

    /// <summary>Importación pendiente al estilo de Mago: explicación en texto plano y las opciones como chips.</summary>
    void TarjetaImportacion(JsonNode r)
    {
        var tx = new TextBlock { TextWrapping = TextWrapping.Wrap, FontSize = 14.5, LineHeight = 21, Margin = new Thickness(2, 6, 12, 6) };
        tx.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        Negritas(tx, $"**Actualizar base de equipos**: {r.S("nuevos")} nuevos, {r.S("cambios")} cambios y {r.S("sin_cambios")} iguales, hoja «{r.S("hoja")}». No se escribe nada hasta que apruebes.");
        Agregar(tx);
        var fila = new StackPanel { HorizontalAlignment = HorizontalAlignment.Right };
        async Task Decidir(string dec)
        {
            foreach (Button b in fila.Children) b.IsEnabled = false;
            try
            {
                var j = await api.Post($"/v1/importaciones/{r.S("id")}/{dec}");
                log.Children.Remove(fila);
                Mensaje(dec == "aplicar" ? $"Listo: **{j.S("insertados")} nuevos** y **{j.S("actualizados")} actualizados**." : "Importación descartada.", false);
                Sonidos.Tocar("ok");
            }
            catch (Exception ex) { foreach (Button b in fila.Children) b.IsEnabled = true; Mensaje("No se aplicó: " + ex.Message, false); }
        }
        fila.Children.Add(Chip("Aplicar los cambios", "\uE73E", () => _ = Decidir("aplicar")));
        fila.Children.Add(Chip("Descartar", "\uE711", () => _ = Decidir("rechazar")));
        Agregar(fila);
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
