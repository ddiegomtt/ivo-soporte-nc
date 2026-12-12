using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

public sealed record Aviso(string Tipo, string Texto, string? CasoId, string? Accion = null, Action? AlAccion = null);

/// <summary>Globos de aviso junto al orbe (máx. 3). No roban el foco; se cierran solos.</summary>
public sealed class AvisosVentana : Window
{
    readonly StackPanel pila = new() { Margin = new Thickness(8) };
    public event Action<Aviso>? Revisar;
    public event Action? Vacia;
    public int Segundos { get; set; } = 15;
    public double AnchoGlobo { get; set; } = 360;
    public Action? Recolocar { get; set; }

    static readonly Dictionary<string, (string Etiqueta, string Color, string Glifo)> Tipos = new()
    {
        ["ticket"] = ("Ticket nuevo", "#FFC46B", ""), ["cuenta"] = ("Cuenta", "#FF8FBF", ""),
        ["cambio"] = ("Solicitud de cambio", "#9AA6FF", ""), ["asignacion"] = ("Asignación", "#7FE3C4", ""),
        ["devolucion"] = ("Devolución", "#7FE3C4", ""), ["prestamo"] = ("Préstamo", "#7FE3C4", ""),
        ["baja"] = ("Baja o daño", "#FF9A8A", ""), ["respuesta"] = ("Respuesta", "#9AA6FF", ""),
        ["asignado"] = ("Te asignaron", "#C9B6FF", ""), ["recordatorio"] = ("Recordatorio", "#7FD4FF", ""),
        ["olvido"] = ("Pendiente sin cerrar", "#FFC46B", ""), ["actualizacion"] = ("Actualización", "#7EDDAE", ""),
        ["otro"] = ("Aviso", "#C9B6FF", ""),
    };

    public AvisosVentana()
    {
        Style = new Style(typeof(Window));   // sin el estilo Fluent de ventana (fondo Mica): solo lo que se dibuja
        WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent; ResizeMode = ResizeMode.NoResize;
        Topmost = true; ShowInTaskbar = false; ShowActivated = false; Title = "Avisos de IVO";
        Content = pila;
        SourceInitialized += (_, _) => Nativo.Flotante(this);
    }

    public int Cantidad => pila.Children.Count;

    public void Mostrar(Aviso a, bool arriba)
    {
        var (et, col, gl) = Tipos.TryGetValue(a.Tipo, out var t) ? t : Tipos["otro"];
        var color = (Color)ColorConverter.ConvertFromString(col);
        var g = new Border
        {
            Width = AnchoGlobo, CornerRadius = new CornerRadius(18), Padding = new Thickness(14, 11, 12, 11), Margin = new Thickness(0, 4, 0, 4),
            Background = (Brush)Application.Current.Resources["GloboFondo"], BorderBrush = (Brush)Application.Current.Resources["GloboBorde"],
            BorderThickness = new Thickness(1), Effect = new System.Windows.Media.Effects.DropShadowEffect { BlurRadius = 18, ShadowDepth = 4, Opacity = .35, Direction = 270 },
            RenderTransform = new TranslateTransform(0, 12), Opacity = 0, Tag = DateTime.Now,
        };
        var sp = new StackPanel();
        var cab = new StackPanel { Orientation = Orientation.Horizontal };
        cab.Children.Add(new TextBlock { Text = gl, FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), FontSize = 13, Foreground = new SolidColorBrush(color), VerticalAlignment = VerticalAlignment.Center });
        cab.Children.Add(new TextBlock { Text = et, Margin = new Thickness(7, 0, 0, 0), FontSize = 12.5, FontWeight = FontWeights.SemiBold, Foreground = new SolidColorBrush(color) });
        var hace = new TextBlock { Text = "  ahora", FontSize = 12, Opacity = .6 };
        cab.Children.Add(hace);
        sp.Children.Add(cab);
        sp.Children.Add(new TextBlock { Text = a.Texto, TextWrapping = TextWrapping.Wrap, MaxHeight = 64, TextTrimming = TextTrimming.CharacterEllipsis, Margin = new Thickness(0, 5, 0, 8), FontSize = 14.5 });
        var acc = new DockPanel { LastChildFill = false };
        var revisar = new Button { Content = a.Accion ?? "Revisar", Style = (Style)Application.Current.Resources["BotonPrimario"], Padding = new Thickness(16, 5, 16, 5) };
        var cerrar = new Button { Content = "", FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), FontSize = 11, Padding = new Thickness(9, 7, 9, 7), ToolTip = "Descartar aviso (el caso sigue pendiente)" };
        DockPanel.SetDock(cerrar, Dock.Right);
        acc.Children.Add(revisar); acc.Children.Add(cerrar);
        sp.Children.Add(acc);
        g.Child = sp;
        revisar.Click += (_, _) => { Quitar(g); if (a.AlAccion != null) a.AlAccion(); else Revisar?.Invoke(a); };
        cerrar.Click += (_, _) => Quitar(g);
        if (arriba) pila.Children.Add(g); else pila.Children.Insert(0, g);
        while (pila.Children.Count > 3) pila.Children.RemoveAt(arriba ? 0 : pila.Children.Count - 1);
        var resorte = new BackEase { Amplitude = .35, EasingMode = EasingMode.EaseOut };
        g.BeginAnimation(OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(260)));
        ((TranslateTransform)g.RenderTransform).BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(420)) { EasingFunction = resorte });
        var vence = new DispatcherTimer { Interval = TimeSpan.FromSeconds(Segundos) };
        vence.Tick += (_, _) => { if (g.IsMouseOver) return; vence.Stop(); Quitar(g); };
        vence.Start();
        var reloj = new DispatcherTimer { Interval = TimeSpan.FromSeconds(30) };
        reloj.Tick += (_, _) => { var m = (int)(DateTime.Now - (DateTime)g.Tag).TotalMinutes; hace.Text = m < 1 ? "  ahora" : $"  hace {m} min"; if (!pila.Children.Contains(g)) reloj.Stop(); };
        reloj.Start();
        if (!IsVisible) Show();
        Dispatcher.BeginInvoke(() => Recolocar?.Invoke(), DispatcherPriority.Loaded);
    }

    public double AltoContenido() { pila.Measure(new Size(AnchoGlobo + 16, double.PositiveInfinity)); return pila.DesiredSize.Height + 16; }

    void Quitar(Border g)
    {
        var a = new DoubleAnimation(0, TimeSpan.FromMilliseconds(180));
        a.Completed += (_, _) =>
        {
            pila.Children.Remove(g);
            if (pila.Children.Count == 0) { Hide(); Vacia?.Invoke(); } else Recolocar?.Invoke();
        };
        g.BeginAnimation(OpacityProperty, a);
    }

    public void Limpiar() { pila.Children.Clear(); Hide(); }
}
