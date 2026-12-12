using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;

namespace Ivo.Ventanas;

/// <summary>Atajos para construir la interfaz en código con controles nativos de WPF (tema Fluent).</summary>
public static class Ui
{
    public static Brush R(string clave) => (Brush)Application.Current.Resources[clave];
    public static FontFamily Iconos => (FontFamily)Application.Current.Resources["Iconos"];

    public static TextBlock Texto(string t, double tam = 14, FontWeight? peso = null, string? color = null, bool envolver = true) => new()
    {
        Text = t, FontSize = tam, FontWeight = peso ?? FontWeights.Normal, TextWrapping = envolver ? TextWrapping.Wrap : TextWrapping.NoWrap,
        Foreground = color == null ? null : R(color), TextTrimming = envolver ? TextTrimming.None : TextTrimming.CharacterEllipsis,
    };
    public static TextBlock Titulo(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Titulo"] };
    public static TextBlock Seccion(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Seccion"] };
    public static TextBlock Nota(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Nota"] };
    public static TextBlock Glifo(string g, double tam = 14, string? color = null) => new()
    { Text = g, FontFamily = Iconos, FontSize = tam, VerticalAlignment = VerticalAlignment.Center, Foreground = color == null ? null : R(color) };

    public static Button Boton(string t, Action alClic, bool primario = false, string? glifo = null)
    {
        var b = new Button { Margin = new Thickness(0, 0, 8, 8), Padding = new Thickness(14, 6, 14, 6) };
        if (primario) b.Style = (Style)Application.Current.Resources["BotonPrimario"];
        if (glifo == null) b.Content = t;
        else
        {
            var sp = new StackPanel { Orientation = Orientation.Horizontal };
            sp.Children.Add(Glifo(glifo, 13)); sp.Children.Add(new TextBlock { Text = t, Margin = new Thickness(7, 0, 0, 0) });
            b.Content = sp;
        }
        b.Click += (_, _) => alClic();
        return b;
    }

    public static Button Icono(string glifo, string ayuda, Action alClic)
    {
        var b = new Button { Content = glifo, ToolTip = ayuda, Style = (Style)Application.Current.Resources["BotonIcono"] };
        AutomationProperties(b, ayuda);
        b.Click += (_, _) => alClic();
        return b;
    }

    public static void AutomationProperties(UIElement e, string nombre) => System.Windows.Automation.AutomationProperties.SetName(e, nombre);

    public static WrapPanel Fila(params UIElement[] hijos) { var w = new WrapPanel(); foreach (var h in hijos) w.Children.Add(h); return w; }

    /// <summary>Tarjeta estilo Ajustes de Windows 11.</summary>
    public static Border Tarjeta(UIElement contenido, double pad = 16) => new()
    {
        Background = R("Tarjeta"), BorderBrush = R("Linea"), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(8),
        Padding = new Thickness(pad), Margin = new Thickness(0, 0, 0, 6), Child = contenido,
    };

    /// <summary>Fila de ajuste: título y descripción a la izquierda, control a la derecha.</summary>
    public static Border Ajuste(string titulo, string? descripcion, UIElement control)
    {
        var g = new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var izq = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 16, 0) };
        izq.Children.Add(Texto(titulo, 14));
        if (!string.IsNullOrEmpty(descripcion)) izq.Children.Add(Nota(descripcion));
        g.Children.Add(izq);
        if (control is FrameworkElement fe) fe.VerticalAlignment = VerticalAlignment.Center;
        Grid.SetColumn(control, 1); g.Children.Add(control);
        return Tarjeta(g);
    }

    /// <summary>Selector de opciones (botones de radio horizontales con aspecto de control segmentado).</summary>
    public static StackPanel Opciones((string valor, string texto)[] ops, string actual, Action<string> alCambiar)
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        var grupo = Guid.NewGuid().ToString();
        foreach (var (v, t) in ops)
        {
            var r = new RadioButton { Content = t, GroupName = grupo, IsChecked = v == actual, Margin = new Thickness(0, 0, 14, 0), MinWidth = 0 };
            r.Checked += (_, _) => alCambiar(v);
            sp.Children.Add(r);
        }
        return sp;
    }

    public static void Entrar(FrameworkElement e, double desde = 10)
    {
        var tt = new TranslateTransform(0, desde);
        e.RenderTransform = tt; e.Opacity = 0;
        e.BeginAnimation(UIElement.OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(220)));
        tt.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(380)) { EasingFunction = new BackEase { Amplitude = .3, EasingMode = EasingMode.EaseOut } });
    }
}

/// <summary>Cuadros de diálogo nativos pequeños (pedir un dato, mostrar algo para copiar, confirmar).</summary>
public static class Dialogo
{
    public static string? Pedir(Window? duenio, string titulo, string mensaje, string valor = "", bool secreto = false, string aceptar = "Aceptar")
    {
        var w = new Window { Title = titulo, Width = 400, SizeToContent = SizeToContent.Height, ResizeMode = ResizeMode.NoResize, WindowStartupLocation = duenio != null ? WindowStartupLocation.CenterOwner : WindowStartupLocation.CenterScreen, ShowInTaskbar = duenio == null, Topmost = duenio == null };
        if (duenio != null && duenio.IsVisible) w.Owner = duenio;
        var sp = new StackPanel { Margin = new Thickness(22) };
        sp.Children.Add(Ui.Texto(mensaje, 14));
        Control entrada = secreto ? new PasswordBox { Margin = new Thickness(0, 12, 0, 16) } : new TextBox { Text = valor, Margin = new Thickness(0, 12, 0, 16) };
        sp.Children.Add(entrada);
        string? res = null;
        var ok = Ui.Boton(aceptar, () => { res = entrada is PasswordBox pb ? pb.Password : ((TextBox)entrada).Text; w.DialogResult = true; }, true);
        ok.IsDefault = true;
        var no = Ui.Boton("Cancelar", () => w.DialogResult = false); no.IsCancel = true;
        var fila = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right };
        fila.Children.Add(ok); fila.Children.Add(no);
        sp.Children.Add(fila);
        w.Content = sp;
        w.Loaded += (_, _) => { entrada.Focus(); if (entrada is TextBox tb) tb.SelectAll(); };
        return w.ShowDialog() == true ? res : null;
    }

    public static void Mostrar(Window? duenio, string titulo, string valor, string nota)
    {
        var w = new Window { Title = titulo, Width = 460, SizeToContent = SizeToContent.Height, ResizeMode = ResizeMode.NoResize, WindowStartupLocation = duenio != null ? WindowStartupLocation.CenterOwner : WindowStartupLocation.CenterScreen };
        if (duenio != null && duenio.IsVisible) w.Owner = duenio;
        var sp = new StackPanel { Margin = new Thickness(22) };
        sp.Children.Add(Ui.Texto(titulo, 18, FontWeights.SemiBold));
        var tb = new TextBox { Text = valor, IsReadOnly = true, TextWrapping = TextWrapping.Wrap, FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 15, Margin = new Thickness(0, 12, 0, 10) };
        sp.Children.Add(tb);
        sp.Children.Add(Ui.Nota(nota));
        var copiar = Ui.Boton("Copiar", () => { Clipboard.SetText(valor); }, false, "");
        var listo = Ui.Boton("Listo", () => w.Close(), true); listo.IsDefault = true;
        var fila = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 14, 0, 0) };
        fila.Children.Add(copiar); fila.Children.Add(listo);
        sp.Children.Add(fila);
        w.Content = sp;
        w.ShowDialog();
    }

    public static bool Confirmar(Window? duenio, string mensaje, string titulo = "IVO") =>
        (duenio != null && duenio.IsVisible ? MessageBox.Show(duenio, mensaje, titulo, MessageBoxButton.YesNo, MessageBoxImage.Question)
                                            : MessageBox.Show(mensaje, titulo, MessageBoxButton.YesNo, MessageBoxImage.Question)) == MessageBoxResult.Yes;
}
