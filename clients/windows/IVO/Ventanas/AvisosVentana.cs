using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

public sealed record Aviso(string Tipo, string Texto, string? CasoId, string? Accion = null, Action? AlAccion = null);

/// <summary>Avisos junto al orbe con la forma de las notificaciones de iOS/macOS: ícono de color, «IVO · tipo»,
/// hora a la derecha, texto y acciones. Máx. 3, no roban el foco y se van solos (esperan si el mouse está encima).</summary>
public sealed class AvisosVentana : Window
{
    public const double Margen = 18;   // aire transparente para la sombra
    readonly StackPanel pila = new() { Margin = new Thickness(Margen) };
    public event Action<Aviso>? Revisar;
    public event Action? Vacia;
    /// <summary>Se cerró un aviso y quedan otros.</summary>
    public event Action? Quitado;
    public int Segundos { get; set; } = 15;
    public double AnchoGlobo { get; set; } = 360;
    public Action? Recolocar { get; set; }
    public bool OrbeDerecha { get; set; } = true;

    static readonly Dictionary<string, (string Etiqueta, string Color, string Glifo)> Tipos = new()
    {
        ["ticket"] = ("Ticket nuevo", "Ojo", "\uE8EC"), ["cuenta"] = ("Cuenta", "Rosa", "\uE77B"),
        ["cambio"] = ("Solicitud de cambio", "Indigo", "\uE8AB"), ["asignacion"] = ("Asignación", "Bien", "\uE7F8"),
        ["devolucion"] = ("Devolución", "Bien", "\uE7A7"), ["prestamo"] = ("Préstamo", "Celeste", "\uE823"),
        ["baja"] = ("Baja o daño", "Mal", "\uE7BA"), ["respuesta"] = ("Respuesta", "Acento", "\uE715"),
        ["asignado"] = ("Te asignaron", "Morado", "\uE716"), ["recordatorio"] = ("Recordatorio", "Ojo", "\uEA8F"),
        ["olvido"] = ("Pendiente sin cerrar", "Mal", "\uE81C"), ["actualizacion"] = ("Actualización", "Acento", "\uE896"),
        ["aprobar"] = ("Por aprobar", "Mal", "\uE8FB"), ["otro"] = ("Aviso", "Gris", "\uE946"),
    };

    public AvisosVentana()
    {
        Style = new Style(typeof(Window));   // sin estilo de ventana del sistema: solo lo que se dibuja
        WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent; ResizeMode = ResizeMode.NoResize;
        Topmost = true; ShowInTaskbar = false; ShowActivated = false; Title = "Avisos de IVO";
        FontFamily = (FontFamily)Application.Current.Resources["Letra"];
        Content = pila;
        SourceInitialized += (_, _) => Nativo.Flotante(this);
    }

    public int Cantidad => pila.Children.Count;

    public void Mostrar(Aviso a, bool arriba)
    {
        if (a.Tipo == "chat") { Poner(Globo(a), arriba); return; }
        var (et, col, gl) = Tipos.TryGetValue(a.Tipo, out var t) ? t : Tipos["otro"];
        var g = new Border
        {
            Width = AnchoGlobo, CornerRadius = new CornerRadius(22), Padding = new Thickness(13, 12, 14, 12), Margin = new Thickness(0, 5, 0, 5),
            BorderThickness = new Thickness(1), Cursor = Cursors.Hand, Tag = DateTime.Now,
        };
        g.SetResourceReference(Border.BackgroundProperty, "GloboFondo");
        g.BorderBrush = Ui.Brillo();
        var grid = new Grid();
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        grid.ColumnDefinitions.Add(new ColumnDefinition());
        var icono = Ui.Cuadro(gl, col, 36); icono.CornerRadius = new CornerRadius(9); icono.VerticalAlignment = VerticalAlignment.Top; icono.Margin = new Thickness(0, 1, 11, 0);
        grid.Children.Add(icono);
        var sp = new StackPanel();
        var cab = new DockPanel();
        var hace = Ui.Texto("ahora", 12, null, "Tenue", false);
        DockPanel.SetDock(hace, Dock.Right); cab.Children.Add(hace);
        cab.Children.Add(Ui.Texto(et, 13.5, FontWeights.SemiBold, "Tinta", false));
        sp.Children.Add(cab);
        var cuerpo = Ui.Texto(a.Texto, 13.5, null, "Tinta");
        cuerpo.MaxHeight = 58; cuerpo.TextTrimming = TextTrimming.CharacterEllipsis; cuerpo.Margin = new Thickness(0, 1, 0, 0);
        sp.Children.Add(cuerpo);
        var acc = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 9, 0, 0) };
        var revisar = Ui.Pildora(a.Accion ?? "Revisar", () => { });
        revisar.SetResourceReference(Control.ForegroundProperty, "Acento");
        var luego = Ui.Pildora("Después", () => { });
        acc.Children.Add(revisar); acc.Children.Add(luego);
        sp.Children.Add(acc);
        Grid.SetColumn(sp, 1); grid.Children.Add(sp);
        // botón de cerrar flotante, arriba a la izquierda (como en macOS al pasar el mouse)
        var cerrar = new Border { Width = 20, Height = 20, CornerRadius = new CornerRadius(10), HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(-22, -20, 0, 0), Visibility = Visibility.Hidden, BorderThickness = new Thickness(.5),
            Child = Ui.Glifo("\uE711", 8, "Tinta") };
        ((TextBlock)cerrar.Child).HorizontalAlignment = HorizontalAlignment.Center;
        cerrar.SetResourceReference(Border.BackgroundProperty, "Tarjeta");
        cerrar.SetResourceReference(Border.BorderBrushProperty, "Linea");
        grid.Children.Add(cerrar); Grid.SetColumnSpan(cerrar, 2);
        g.Child = grid;
        g.MouseEnter += (_, _) => cerrar.Visibility = Visibility.Visible;
        g.MouseLeave += (_, _) => cerrar.Visibility = Visibility.Hidden;
        void Abrir() { Quitar(g); if (a.AlAccion != null) a.AlAccion(); else Revisar?.Invoke(a); }
        revisar.Click += (_, _) => Abrir();
        luego.Click += (_, _) => Quitar(g);
        cerrar.MouseLeftButtonUp += (_, e) => { e.Handled = true; Quitar(g); };
        g.MouseLeftButtonUp += (_, e) => { if (e.OriginalSource is not Button && !(e.OriginalSource is FrameworkElement fe && fe.TemplatedParent is Button)) Abrir(); };
        Poner(g, arriba);
        var reloj = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        reloj.Tick += (_, _) => { var m = (int)(DateTime.Now - (DateTime)g.Tag).TotalMinutes; hace.Text = m < 1 ? "ahora" : $"hace {m} min"; if (!Vivo(g)) reloj.Stop(); };
        reloj.Start();
    }

    /// <summary>Respuesta del chat minimizado: burbuja gris de Mensajes con colita hacia el orbe, «IVO» arriba y la hora.</summary>
    Border Globo(Aviso a)
    {
        var derecha = OrbeDerecha ? HorizontalAlignment.Right : HorizontalAlignment.Left;
        var cont = new StackPanel();
        var cab = new DockPanel { Margin = new Thickness(14, 0, 14, 3) };
        var hora = Ui.Texto(DateTime.Now.ToString("HH:mm"), 11, null, "Tenue", false);
        DockPanel.SetDock(hora, Dock.Right); cab.Children.Add(hora);
        cab.Children.Add(Ui.Texto("IVO", 11.5, FontWeights.SemiBold, "Tenue", false));
        cont.Children.Add(cab);
        var tb = new TextBlock { Text = a.Texto, TextWrapping = TextWrapping.Wrap, FontSize = 14, LineHeight = 19.5, MaxHeight = 19.5 * 7, TextTrimming = TextTrimming.WordEllipsis };
        tb.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        var burbuja = new Border
        {
            Child = tb, Padding = new Thickness(14, 9, 14, 10), CornerRadius = OrbeDerecha ? new CornerRadius(20, 20, 6, 20) : new CornerRadius(20, 20, 20, 6), BorderThickness = new Thickness(1),
            HorizontalAlignment = derecha, BorderBrush = Ui.Brillo(),
        };
        burbuja.SetResourceReference(Border.BackgroundProperty, "GloboFondo");
        var conSombra = new Grid { HorizontalAlignment = derecha };
        conSombra.Children.Add(Ui.SombraSuave(20, 10, .2)); conSombra.Children.Add(burbuja);
        cont.Children.Add(conSombra);
        var resp = Ui.Enlace("Responder", () => { });
        resp.HorizontalAlignment = derecha; resp.Margin = new Thickness(10, 4, 10, 0); resp.FontSize = 12;
        cont.Children.Add(resp);
        var g = new Border { Width = AnchoGlobo, Child = cont, Margin = new Thickness(0, 5, 0, 5), Cursor = Cursors.Hand, Tag = DateTime.Now, Background = Brushes.Transparent };
        void Abrir() { Quitar(g); a.AlAccion?.Invoke(); }
        resp.Click += (_, _) => Abrir();
        g.MouseLeftButtonUp += (_, e) => { if (e.OriginalSource is not Button) Abrir(); };
        g.MouseRightButtonUp += (_, e) => { e.Handled = true; Quitar(g); };
        g.ToolTip = "Clic: abrir el chat · clic derecho: descartar";
        return g;
    }

    bool Vivo(Border g) => g.Parent is UIElement w && pila.Children.Contains(w);

    void Poner(Border g, bool arriba)
    {
        // envoltorio: sombra suave (sin efecto de píxel) + el globo; se anima el conjunto
        var w = new Grid { Margin = g.Margin, RenderTransform = new TranslateTransform(0, arriba ? -18 : 18), Opacity = 0 };
        g.Margin = new Thickness(0);
        if (g.Child is not StackPanel) w.Children.Add(Ui.SombraSuave(22, 12, .2));   // el globo de chat trae su propia sombra
        w.Children.Add(g);
        if (arriba) pila.Children.Add(w); else pila.Children.Insert(0, w);
        while (pila.Children.Count > 3) pila.Children.RemoveAt(arriba ? 0 : pila.Children.Count - 1);
        w.BeginAnimation(OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(220)));
        ((TranslateTransform)w.RenderTransform).BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(520))
            { EasingFunction = new ElasticEase { Oscillations = 1, Springiness = 7, EasingMode = EasingMode.EaseOut } });
        var vence = new DispatcherTimer { Interval = TimeSpan.FromSeconds(Math.Max(Segundos, g.Child is StackPanel ? 25 : 0)) };
        vence.Tick += (_, _) => { if (g.IsMouseOver) return; vence.Stop(); Quitar(g); };
        vence.Start();
        if (!IsVisible) Show();
        Dispatcher.BeginInvoke(() => Recolocar?.Invoke(), DispatcherPriority.Loaded);
    }

    /// <summary>Alto de la ventana: DesiredSize ya incluye el margen de la pila.</summary>
    public double AltoContenido() { pila.Measure(new Size(AnchoGlobo + 2 * Margen, double.PositiveInfinity)); return pila.DesiredSize.Height; }

    void Quitar(Border g)
    {
        if (!Vivo(g)) return;
        var w = (Grid)g.Parent;
        w.IsHitTestVisible = false;
        var a = new DoubleAnimation(0, TimeSpan.FromMilliseconds(180));
        ((TranslateTransform)w.RenderTransform).BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(24, TimeSpan.FromMilliseconds(200)) { EasingFunction = new CubicEase() });
        a.Completed += (_, _) =>
        {
            pila.Children.Remove(w);
            if (pila.Children.Count == 0) { Hide(); Vacia?.Invoke(); } else { Recolocar?.Invoke(); Quitado?.Invoke(); }
        };
        w.BeginAnimation(OpacityProperty, a);
    }

    public void Limpiar() { pila.Children.Clear(); Hide(); }
}
