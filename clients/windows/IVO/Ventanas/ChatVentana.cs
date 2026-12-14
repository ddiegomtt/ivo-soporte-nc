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

/// <summary>Chat: herramienta rápida al estilo de «Mago» (hoja clara, mosaicos índigo, burbuja celeste
/// para el usuario, respuestas de IVO en texto plano con negritas y opciones como chips con flecha). Solo conversar; lo demás vive en el Panel.
/// Minimizar o cerrar = volver al orbe.</summary>
public sealed class ChatVentana : Window
{
    readonly App app;
    readonly Api api;
    readonly Orbe mini = new() { Width = 30, Height = 30, Tranquilo = true };
    readonly TextBlock estado = Ui.Texto("conectando…", 10.5, null, "ChatNota", false);
    readonly StackPanel log = new() { Margin = new Thickness(16, 2, 16, 10) };
    readonly ScrollViewer desliz = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    readonly TextBox entrada = new() { AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxHeight = 120, VerticalContentAlignment = VerticalAlignment.Center, FontSize = 14, Padding = new Thickness(2, 5, 2, 5) };
    readonly TextBlock pista = Ui.Texto("¿Qué hago por ti?", 14, null, "ChatNota", false);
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
    // medidas tomadas de la captura de Mago (iPhone, 393 pt): texto 20, interlínea 24,5, 26 bajo la cabecera, margen 16
    readonly TextBlock saludo = new() { TextWrapping = TextWrapping.Wrap, FontSize = 20, FontWeight = FontWeights.SemiBold, LineHeight = 24.5, Margin = new Thickness(0, 18, 8, 12) };
    readonly ContextMenu opciones = new();
    MenuItem? itemPanel;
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
        enviar = new Button { Content = "\uE74A", Width = 30, Height = 30, FontSize = 13, Style = (Style)Application.Current.Resources["BotonCirculo"], ToolTip = "Enviar (Enter)", IsEnabled = false };
        enviar.SetResourceReference(Control.BackgroundProperty, "ChatBoton");
        enviar.Click += async (_, _) => await Enviar();
        var raiz = new DockPanel();
        var cab = Cabecera(); DockPanel.SetDock(cab, Dock.Top); raiz.Children.Add(cab);
        var pie = Pie(); DockPanel.SetDock(pie, Dock.Bottom); raiz.Children.Add(pie);
        desliz.Content = log;
        raiz.Children.Add(desliz);
        // hoja clara (u oscura) de borde a borde, sin franja arriba
        marco.SetResourceReference(Border.BackgroundProperty, "ChatHoja");
        marco.BorderBrush = Ui.Brillo(1.3);
        marco.Child = raiz;
        marco.Clip = null;
        var sombra = Ui.SombraSuave(26, Margen - 2, .3);
        var raizV = new Grid { Margin = new Thickness(Margen) };
        raizV.Children.Add(sombra); raizV.Children.Add(marco);
        raizV.RenderTransformOrigin = new Point(1, 1);
        Content = raizV;
        Saludo();
        StateChanged += (_, _) => { if (WindowState == WindowState.Minimized) { WindowState = WindowState.Normal; app.VolverAlOrbe(); } };
        Closing += (_, e) => { if (!app.Saliendo) { e.Cancel = true; app.VolverAlOrbe(); } };
        PreviewKeyDown += (_, e) => { Tocar(); if (e.Key == Key.Escape && !sugerencias.IsOpen) app.VolverAlOrbe(); };
        PreviewMouseMove += (_, _) => Tocar(); PreviewMouseDown += (_, _) => Tocar(); PreviewMouseWheel += (_, _) => Tocar();
        inactivo.Tick += (_, _) => RevisarInactividad();
        IsVisibleChanged += (_, _) => { if (IsVisible) { Tocar(); inactivo.Start(); entrada.Focus(); } else inactivo.Stop(); };
        AllowDrop = true;
        Drop += (_, e) => { if (e.Data.GetData(DataFormats.FileDrop) is string[] f && f.Length > 0) Adjuntar(f[0]); };
    }

    static Button Mosaico(string glifo, string ayuda, Action alClic)
    {
        var b = new Button { Content = glifo, ToolTip = ayuda, Style = (Style)Application.Current.Resources["BotonMosaico"] };
        System.Windows.Automation.AutomationProperties.SetName(b, ayuda);
        b.Click += (_, _) => alClic();
        return b;
    }

    /// <summary>Cabecera como en Mago: [atrás]   IVO   [menú]. El menú despliega Nueva conversación, Panel y Configuración.</summary>
    UIElement Cabecera()
    {
        var d = new Grid { Margin = new Thickness(16, 18, 16, 8) };   // mosaicos de 40, margen 16, como Mago
        d.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(40) });
        d.ColumnDefinitions.Add(new ColumnDefinition());
        d.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(40) });
        var atras = Mosaico("\uE72B", "Volver al orbe (Ctrl+Alt+K)", () => app.VolverAlOrbe()); atras.Width = 40; atras.Height = 40;
        d.Children.Add(atras);
        var centro = new StackPanel { HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
        var titulo = new TextBlock { Text = "IVO", FontSize = 17, FontWeight = FontWeights.SemiBold, HorizontalAlignment = HorizontalAlignment.Center };
        titulo.SetResourceReference(TextBlock.ForegroundProperty, "ChatIcono");
        centro.Children.Add(titulo);
        estado.HorizontalAlignment = HorizontalAlignment.Center; estado.Margin = new Thickness(0, 1, 0, 0);
        centro.Children.Add(estado);
        Grid.SetColumn(centro, 1); d.Children.Add(centro);
        MenuItem Item(string t, string g, Action a)
        {
            var m = new MenuItem { Header = t, Icon = Ui.Glifo(g, 14, "ChatIcono") };
            m.Click += (_, _) => a();
            return m;
        }
        // El menú hereda la fuente del botón que lo abre (Segoe Fluent Icons): sin esto el texto salía en cuadros
        opciones.SetResourceReference(Control.FontFamilyProperty, "Letra");
        opciones.FontSize = 14;
        opciones.Items.Add(Item("Nueva conversación", "\uE70F", NuevaConversacion));
        itemPanel = Item("Panel", "\uE8FD", () => app.AbrirPanel());
        opciones.Items.Add(itemPanel);
        opciones.Items.Add(Item("Configuración", "\uE713", () => app.AbrirConfig()));
        opciones.Placement = PlacementMode.Custom;   // alineado al borde derecho del botón, justo debajo
        opciones.CustomPopupPlacementCallback = (popup, target, _) => new[] { new CustomPopupPlacement(new Point(target.Width - popup.Width, target.Height + 6), PopupPrimaryAxis.Horizontal) };
        Button? menu = null;
        menu = Mosaico("\uE700", "Opciones: nueva conversación, Panel y configuración", () => { opciones.PlacementTarget = menu; opciones.IsOpen = true; });
        menu.Width = 40; menu.Height = 40;
        marcaInsignia.SetResourceReference(Border.BackgroundProperty, "Insignia");   // blanco sobre #D70015 = 5,4:1
        marcaInsignia.Child = insignia;
        marcaInsignia.Margin = new Thickness(0, -5, -5, 0);
        var g = new Grid(); g.Children.Add(menu); g.Children.Add(marcaInsignia);
        Grid.SetColumn(g, 2); d.Children.Add(g);
        var b = new Border { Child = d, Background = Brushes.Transparent };
        b.MouseLeftButtonDown += (_, e) =>
        {   // la cabecera sirve para arrastrar el chat (no hay barra de título)
            if (e.OriginalSource is DependencyObject o && Arriba<Button>(o) != null) return;
            try { DragMove(); } catch { }
        };
        return b;
    }

    string NombreTrato()
    {
        var p = app.Prefs; var n = p.S("nombre_cuenta").Trim();
        return p.S("trato", "nombre") switch
        {
            "apodo" when p.S("apodo").Trim().Length > 0 => p.S("apodo").Trim(),
            "completo" => n,
            _ => n.Split(' ')[0],
        };
    }

    /// <summary>Saludo al inicio de la conversación, como en Mago: «¡Hola, Diego! Soy IVO. ¿En qué puedo ayudarte?».</summary>
    public void Saludo()
    {
        var n = NombreTrato();
        saludo.Text = $"¡Hola{(n.Length > 0 ? ", " + n : "")}! Soy IVO. ¿En qué puedo ayudarte?";
        saludo.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        if (!log.Children.Contains(saludo)) log.Children.Insert(0, saludo);
    }

    void NuevaConversacion()
    {
        if (esperando > 0) return;
        historial.Clear(); archivoId = null;
        log.Children.Clear();
        Saludo(); Adjuntar(null);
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
        var capsula = new Border { CornerRadius = new CornerRadius(20), BorderThickness = new Thickness(1), Padding = new Thickness(3, 2, 3, 2), MinHeight = 38 };
        capsula.SetResourceReference(Border.BorderBrushProperty, "ChatCampoBorde");   // borde del campo ≥ 3:1
        capsula.SetResourceReference(Border.BackgroundProperty, "ChatChip");
        var cg = new Grid();
        cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); cg.ColumnDefinitions.Add(new ColumnDefinition());
        cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto }); cg.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var mas = new Button { Content = "\uE710", Style = (Style)Application.Current.Resources["BotonIcono"], ToolTip = "Adjuntar foto, Excel, CSV, PDF o Word", Width = 30, Height = 32, FontSize = 14, VerticalAlignment = VerticalAlignment.Bottom };
        mas.SetResourceReference(Control.ForegroundProperty, "Tinta");
        mas.Click += (_, _) => ElegirArchivo();
        cg.Children.Add(mas);
        entrada.Style = (Style)Application.Current.Resources["CampoLimpio"];
        pista.IsHitTestVisible = false; pista.VerticalAlignment = VerticalAlignment.Center; pista.Margin = new Thickness(5, 0, 0, 0);
        Grid.SetColumn(entrada, 1); Grid.SetColumn(pista, 1);
        cg.Children.Add(entrada); cg.Children.Add(pista);
        var camara = new Button { Content = "\uE722", Style = (Style)Application.Current.Resources["BotonIcono"], ToolTip = "Pegar una captura o adjuntar una foto", Width = 30, Height = 32, FontSize = 15, VerticalAlignment = VerticalAlignment.Bottom };
        camara.SetResourceReference(Control.ForegroundProperty, "Tinta");
        camara.Click += (_, _) => { if (Clipboard.ContainsImage()) PegarImagen(); else ElegirArchivo(true); };
        Grid.SetColumn(camara, 2); cg.Children.Add(camara);
        enviar.VerticalAlignment = VerticalAlignment.Bottom; enviar.Margin = new Thickness(2, 0, 0, 1);
        Grid.SetColumn(enviar, 3); cg.Children.Add(enviar);
        capsula.Child = cg;
        var g = new Grid { Margin = new Thickness(12, 2, 12, 14) };
        g.Children.Add(Ui.SombraSuave(20, 6, .12)); g.Children.Add(capsula);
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
        estado.Visibility = si ? Visibility.Collapsed : Visibility.Visible;   // como en Mago, el título queda solo; el estado aparece si se cae
    }

    public string EstadoOrbe { set => mini.Estado = value; }

    /// <summary>Insignia roja en el botón del Panel (pendientes + por aprobar), como en iOS.</summary>
    public void Insignia(int n)
    {
        marcaInsignia.Visibility = n > 0 ? Visibility.Visible : Visibility.Collapsed;
        insignia.Text = n > 99 ? "99+" : n.ToString();
        if (itemPanel != null) itemPanel.InputGestureText = n > 0 ? insignia.Text : "";
    }

    void Tocar() => ultimoUso = DateTime.Now;

    void RevisarInactividad()
    {
        if (SegundosMinimizar <= 0 || !IsVisible) return;
        bool ocupado = esperando > 0 || entrada.Text.Trim().Length > 0 || adjunto != null || IsMouseOver || OwnedWindows.Count > 0 || sugerencias.IsOpen || opciones.IsOpen;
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
            "listar_equipos" => $"Revisé el inventario: {r.S("total")} equipo(s)",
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
            foreach (var a in j.A("acciones"))
                if (a?["resultado"]?["borrador_id"] is JsonNode bid) _ = TarjetaCorreo(bid.ToString());
            foreach (var a in j.A("acciones"))
                if (a.S("herramienta") == "exportar_inventario" && a?["resultado"]?["ruta"] is JsonNode ruta)
                    Agregar(Chip("Descargar inventario en Excel", "\uE896", () => _ = DescargarExcel(ruta.ToString())));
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

    /// <summary>Baja el Excel a Descargas y lo abre.</summary>
    async Task DescargarExcel(string ruta)
    {
        try
        {
            var datos = await api.Bytes(ruta);
            var dir = System.IO.Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads");
            Directory.CreateDirectory(dir);
            var archivo = System.IO.Path.Combine(dir, $"Inventario_IVO_{DateTime.Now:yyyyMMdd_HHmm}.xlsx");
            await File.WriteAllBytesAsync(archivo, datos);
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(archivo) { UseShellExecute = true });
            Mensaje($"Listo: lo guardé en **Descargas** ({System.IO.Path.GetFileName(archivo)}).", false);
        }
        catch (Exception ex) { Mensaje("No pude descargar el inventario: " + ex.Message, false); }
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

    /// <summary>Correo para revisar en el chat (Diego 14/12): se envía, queda en Outlook o se descarta.</summary>
    async Task TarjetaCorreo(string id)
    {
        JsonNode? v;
        try { v = await api.Get($"/v1/borradores/{id}"); } catch { return; }
        if (v == null || v.S("estado") != "revision") return;
        string Lista(string k) => string.Join(", ", (v![k] as JsonArray ?? new JsonArray()).Select(x => x?.ToString()));
        var cc = Lista("cc");
        Mensaje($"**{v.S("asunto")}**\nPara: {Lista("para")}{(cc.Length > 0 ? "\nCC: " + cc : "")}{(v.B("hilo") ? "\n(respuesta en el hilo)" : "")}\n\n{v.S("texto")}", false);
        var fila = new StackPanel { HorizontalAlignment = HorizontalAlignment.Right };
        async Task Decidir(string acc)
        {
            foreach (Button b in fila.Children) b.IsEnabled = false;
            try
            {
                await api.Post($"/v1/borradores/{id}/{acc}");
                log.Children.Remove(fila);
                Mensaje(acc == "enviar" ? "Listo, tu Outlook lo envía ahora." : acc == "outlook" ? "Quedó como borrador en tu Outlook." : "Correo descartado.", false);
                Sonidos.Tocar("ok");
            }
            catch (Exception ex) { foreach (Button b in fila.Children) b.IsEnabled = true; Mensaje("No pude: " + ex.Message, false); }
        }
        fila.Children.Add(Chip("Enviar", "\uE724", () => _ = Decidir("enviar")));
        fila.Children.Add(Chip("Dejar en Outlook", "\uE715", () => _ = Decidir("outlook")));
        fila.Children.Add(Chip("Descartar", "\uE711", () => _ = Decidir("descartar")));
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
