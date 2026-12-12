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
    readonly StackPanel pila = new() { Margin = new Thickness(14) };
    public event Action<Aviso>? Revisar;
    public event Action? Vacia;
    public int Segundos { get; set; } = 15;
    public double AnchoGlobo { get; set; } = 360;
    public Action? Recolocar { get; set; }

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
        var (et, col, gl) = Tipos.TryGetValue(a.Tipo, out var t) ? t : Tipos["otro"];
        var g = new Border
        {
            Width = AnchoGlobo, CornerRadius = new CornerRadius(22), Padding = new Thickness(13, 12, 14, 12), Margin = new Thickness(0, 5, 0, 5),
            BorderThickness = new Thickness(.5), Effect = Ui.Sombra(30, .3), Cursor = Cursors.Hand,
            RenderTransform = new TranslateTransform(0, arriba ? -18 : 18), Opacity = 0, Tag = DateTime.Now,
        };
        g.SetResourceReference(Border.BackgroundProperty, "GloboFondo");
        g.SetResourceReference(Border.BorderBrushProperty, "GloboBorde");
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
        var cerrar = new Border { Width = 20, Height = 20, CornerRadius = new CornerRadius(10), HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(-20, -19, 0, 0), Visibility = Visibility.Hidden, BorderThickness = new Thickness(.5), Effect = Ui.Sombra(6, .25),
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
        if (arriba) pila.Children.Add(g); else pila.Children.Insert(0, g);
        while (pila.Children.Count > 3) pila.Children.RemoveAt(arriba ? 0 : pila.Children.Count - 1);
        g.BeginAnimation(OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(220)));
        ((TranslateTransform)g.RenderTransform).BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(520))
            { EasingFunction = new ElasticEase { Oscillations = 1, Springiness = 7, EasingMode = EasingMode.EaseOut } });
        var vence = new DispatcherTimer { Interval = TimeSpan.FromSeconds(Segundos) };
        vence.Tick += (_, _) => { if (g.IsMouseOver) return; vence.Stop(); Quitar(g); };
        vence.Start();
        var reloj = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        reloj.Tick += (_, _) => { var m = (int)(DateTime.Now - (DateTime)g.Tag).TotalMinutes; hace.Text = m < 1 ? "ahora" : $"hace {m} min"; if (!pila.Children.Contains(g)) reloj.Stop(); };
        reloj.Start();
        if (!IsVisible) Show();
        Dispatcher.BeginInvoke(() => Recolocar?.Invoke(), DispatcherPriority.Loaded);
    }

    public double AltoContenido() { pila.Measure(new Size(AnchoGlobo + 28, double.PositiveInfinity)); return pila.DesiredSize.Height + 28; }

    void Quitar(Border g)
    {
        if (!pila.Children.Contains(g)) return;
        g.IsHitTestVisible = false;
        var a = new DoubleAnimation(0, TimeSpan.FromMilliseconds(180));
        ((TranslateTransform)g.RenderTransform).BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(24, TimeSpan.FromMilliseconds(200)) { EasingFunction = new CubicEase() });
        a.Completed += (_, _) =>
        {
            pila.Children.Remove(g);
            if (pila.Children.Count == 0) { Hide(); Vacia?.Invoke(); } else Recolocar?.Invoke();
        };
        g.BeginAnimation(OpacityProperty, a);
    }

    public void Limpiar() { pila.Children.Clear(); Hide(); }
}
