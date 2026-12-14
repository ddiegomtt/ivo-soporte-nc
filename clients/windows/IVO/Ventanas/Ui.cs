using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;

namespace Ivo.Ventanas;

/// <summary>Piezas de interfaz al estilo de Apple (Ajustes de macOS, listas agrupadas de iOS) hechas con controles
/// nativos de WPF. Los colores vienen de App.xaml y cambian solos entre claro y oscuro.</summary>
public static class Ui
{
    public static Brush R(string clave) => (Brush)Application.Current.Resources[clave];
    public static FontFamily Iconos => (FontFamily)Application.Current.Resources["Iconos"];

    /// <summary>Fondo, letra y colores comunes de una ventana de IVO.</summary>
    public static void Ventana(Window w)
    {
        w.SetResourceReference(Control.BackgroundProperty, "Fondo");
        w.SetResourceReference(Control.ForegroundProperty, "Tinta");
        w.FontFamily = (FontFamily)Application.Current.Resources["Letra"];
        w.FontSize = 13.5;
        w.UseLayoutRounding = true;
        TextOptions.SetTextFormattingMode(w, TextFormattingMode.Ideal);
        try { w.Icon = (Application.Current as App)?.Logo ?? BitmapFrame.Create(new Uri("pack://application:,,,/Recursos/ivo.ico")); } catch { }
        if (App.ConVidrio && w.AllowsTransparency == false)
        {   // vidrio líquido: acrílico del sistema detrás de un fondo apenas translúcido
            w.SetResourceReference(Control.BackgroundProperty, "FondoVidrio");
            w.SourceInitialized += (_, _) => Ivo.Nucleo.Nativo.Vidrio(w, (Application.Current as App)?.Claro != true);
        }
    }

    /// <summary>Borde de vidrio: luz arriba que se apaga hacia abajo (el canto iluminado del vidrio líquido).</summary>
    public static Brush Brillo(double fuerza = 1)
    {
        var claro = (Application.Current as App)?.Claro == true;
        byte a1 = (byte)Math.Clamp((claro ? 200 : 90) * fuerza, 0, 255), a2 = (byte)Math.Clamp((claro ? 40 : 18) * fuerza, 0, 255);
        var b = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(.35, 1) };
        b.GradientStops.Add(new GradientStop(System.Windows.Media.Color.FromArgb(a1, 255, 255, 255), 0));
        b.GradientStops.Add(new GradientStop(System.Windows.Media.Color.FromArgb(a2, 255, 255, 255), .45));
        b.GradientStops.Add(new GradientStop(System.Windows.Media.Color.FromArgb((byte)(a2 * 2), claro ? (byte)0 : (byte)255, claro ? (byte)0 : (byte)255, claro ? (byte)0 : (byte)255), 1));
        b.Freeze();
        return b;
    }

    static void Color(FrameworkElement e, DependencyProperty p, string? clave) { if (clave != null) e.SetResourceReference(p, clave); }

    public static TextBlock Texto(string t, double tam = 13.5, FontWeight? peso = null, string? color = null, bool envolver = true)
    {
        var tb = new TextBlock
        {
            Text = t, FontSize = tam, FontWeight = peso ?? FontWeights.Normal, TextWrapping = envolver ? TextWrapping.Wrap : TextWrapping.NoWrap,
            TextTrimming = envolver ? TextTrimming.None : TextTrimming.CharacterEllipsis,
        };
        Color(tb, TextBlock.ForegroundProperty, color);
        return tb;
    }
    public static TextBlock Titulo(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Titulo"] };
    public static TextBlock Seccion(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Seccion"] };
    public static TextBlock Nota(string t) => new() { Text = t, Style = (Style)Application.Current.Resources["Nota"] };
    public static TextBlock Glifo(string g, double tam = 14, string? color = null)
    {
        var tb = new TextBlock { Text = g, FontFamily = Iconos, FontSize = tam, VerticalAlignment = VerticalAlignment.Center };
        Color(tb, TextBlock.ForegroundProperty, color);
        return tb;
    }

    public static Button Boton(string t, Action alClic, bool primario = false, string? glifo = null)
    {
        var b = new Button { Margin = new Thickness(0, 0, 8, 8) };
        if (primario) b.Style = (Style)Application.Current.Resources["BotonPrimario"];
        if (glifo == null) b.Content = t;
        else
        {
            var sp = new StackPanel { Orientation = Orientation.Horizontal };
            sp.Children.Add(Glifo(glifo, 12)); sp.Children.Add(new TextBlock { Text = t, Margin = new Thickness(6, 0, 0, 0) });
            b.Content = sp;
        }
        b.Click += (_, _) => alClic();
        return b;
    }

    public static Button Pildora(string t, Action alClic)
    {
        var b = new Button { Content = t, Style = (Style)Application.Current.Resources["BotonPildora"], Margin = new Thickness(0, 0, 6, 0) };
        b.Click += (_, _) => alClic();
        return b;
    }

    public static Button Enlace(string t, Action alClic)
    {
        var b = new Button { Content = t, Style = (Style)Application.Current.Resources["BotonEnlace"] };
        b.Click += (_, _) => alClic();
        return b;
    }

    public static Button Icono(string glifo, string ayuda, Action alClic)
    {
        var b = new Button { Content = glifo, ToolTip = ayuda, Style = (Style)Application.Current.Resources["BotonIcono"] };
        System.Windows.Automation.AutomationProperties.SetName(b, ayuda);
        b.Click += (_, _) => alClic();
        return b;
    }

    public static WrapPanel Fila(params UIElement[] hijos) { var w = new WrapPanel(); foreach (var h in hijos) w.Children.Add(h); return w; }
    public static StackPanel Pila(params UIElement[] hijos) { var s = new StackPanel(); foreach (var h in hijos) s.Children.Add(h); return s; }

    /// <summary>Ícono de Ajustes de macOS: cuadrado redondeado de color con un glifo blanco.</summary>
    public static Border Cuadro(string glifo, string color, double lado = 24)
    {
        var b = new Border { Width = lado, Height = lado, CornerRadius = new CornerRadius(lado * .26), Child = new TextBlock
        {
            Text = glifo, FontFamily = Iconos, FontSize = lado * .55, Foreground = Brushes.White, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
        } };
        b.SetResourceReference(Border.BackgroundProperty, color);
        return b;
    }

    /// <summary>Círculo de color con glifo (listas de Recordatorios / notificaciones).</summary>
    public static Border Circulo(string glifo, string color, double lado = 28)
    {
        var b = Cuadro(glifo, color, lado);
        b.CornerRadius = new CornerRadius(lado / 2);
        return b;
    }

    /// <summary>Caja redondeada (fondo de grupo).</summary>
    public static Border Tarjeta(UIElement contenido, double pad = 14)
    {
        var b = new Border { CornerRadius = new CornerRadius(10), Padding = new Thickness(pad), Margin = new Thickness(0, 0, 0, 8), Child = contenido, BorderThickness = new Thickness(.5) };
        b.SetResourceReference(Border.BackgroundProperty, "Tarjeta");
        b.SetResourceReference(Border.BorderBrushProperty, "Linea");
        return b;
    }

    /// <summary>Lista agrupada de macOS/iOS: filas separadas por una línea fina, dentro de una caja redondeada.</summary>
    public static Border Grupo(params UIElement[] filas)
    {
        var sp = new StackPanel();
        for (int i = 0; i < filas.Length; i++)
        {
            if (i > 0)
            {
                var sep = new Border { Height = 1, Margin = new Thickness(14, 0, 0, 0), Opacity = .7 };
                sep.SetResourceReference(Border.BackgroundProperty, "Linea");
                sp.Children.Add(sep);
            }
            sp.Children.Add(filas[i]);
        }
        var b = Tarjeta(sp, 0);
        b.Margin = new Thickness(0, 0, 0, 4);
        return b;
    }

    /// <summary>Encabezado + grupo + nota al pie, como una sección de Ajustes del Sistema.</summary>
    public static StackPanel Bloque(string? cabecera, string? pie, params UIElement[] filas)
    {
        var sp = new StackPanel { Margin = new Thickness(0, 0, 0, 14) };
        if (cabecera != null) { var c = Seccion(cabecera); c.Margin = new Thickness(4, 4, 0, 7); sp.Children.Add(c); }
        sp.Children.Add(Grupo(filas));
        if (pie != null) { var p = Nota(pie); p.Margin = new Thickness(4, 2, 4, 0); sp.Children.Add(p); }
        return sp;
    }

    /// <summary>Fila de ajuste: título y descripción a la izquierda, control a la derecha.</summary>
    public static Grid Ajuste(string titulo, string? descripcion, UIElement control, string? glifo = null, string? color = null)
    {
        var g = new Grid { Margin = new Thickness(14, 9, 12, 9), MinHeight = 26 };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        if (glifo != null) { var q = Cuadro(glifo, color ?? "Gris", 22); q.Margin = new Thickness(0, 0, 10, 0); g.Children.Add(q); }
        var izq = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 16, 0) };
        izq.Children.Add(Texto(titulo, 13.5));
        if (!string.IsNullOrEmpty(descripcion)) izq.Children.Add(Nota(descripcion));
        Grid.SetColumn(izq, 1); g.Children.Add(izq);
        if (control is FrameworkElement fe) { fe.VerticalAlignment = VerticalAlignment.Center; fe.Margin = new Thickness(0); }
        Grid.SetColumn(control, 2); g.Children.Add(control);
        return g;
    }

    /// <summary>Control segmentado de macOS.</summary>
    public static Border Opciones((string valor, string texto)[] ops, string actual, Action<string> alCambiar)
    {
        var sp = new StackPanel { Orientation = Orientation.Horizontal };
        var grupo = Guid.NewGuid().ToString();
        var estilo = (Style)Application.Current.Resources["Segmento"];
        foreach (var (v, t) in ops)
        {
            var r = new RadioButton { Content = t, GroupName = grupo, IsChecked = v == actual, Style = estilo };
            r.Checked += (_, _) => alCambiar(v);
            sp.Children.Add(r);
        }
        var b = new Border { CornerRadius = new CornerRadius(8), Padding = new Thickness(2), Child = sp, HorizontalAlignment = HorizontalAlignment.Left };
        b.SetResourceReference(Border.BackgroundProperty, "Pista");
        return b;
    }

    public static Border Separador(double margenIzq = 0)
    {
        var s = new Border { Height = 1, Margin = new Thickness(margenIzq, 0, 0, 0), Opacity = .7 };
        s.SetResourceReference(Border.BackgroundProperty, "Linea");
        return s;
    }

    /// <summary>Sombra sin efecto de píxel, para ventanas transparentes (chat, avisos): anillos concéntricos muy
    /// tenues. Un DropShadowEffect ahí se recalcula entero en cada cuadro de cualquier animación y traba todo.</summary>
    public static UIElement SombraSuave(double radio, double alcance = 14, double fuerza = .22)
    {
        var g = new Grid { IsHitTestVisible = false };
        int pasos = 7;
        for (int i = pasos; i >= 1; i--)
        {
            double t = i / (double)pasos, m = alcance * t;
            byte a = (byte)Math.Round(255 * fuerza * (1 - t) * (1 - t) * 0.9 + 2);
            g.Children.Add(new Border
            {
                Margin = new Thickness(-m * .8, -m * .55, -m * .8, -m * 1.05), CornerRadius = new CornerRadius(radio + m),
                Background = new SolidColorBrush(System.Windows.Media.Color.FromArgb(a, 0, 0, 0)),
            });
        }
        return g;
    }

    public static DropShadowEffect Sombra(double blur = 24, double op = .28) => new() { BlurRadius = blur, ShadowDepth = 6, Opacity = op, Direction = 270 };

    /// <summary>Entrada con resorte, como las animaciones de iOS.</summary>
    public static void Entrar(FrameworkElement e, double desde = 10)
    {
        var tt = new TranslateTransform(0, desde);
        e.RenderTransform = tt; e.Opacity = 0;
        e.BeginAnimation(UIElement.OpacityProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(200)));
        tt.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(420)) { EasingFunction = new ElasticEase { Oscillations = 1, Springiness = 6, EasingMode = EasingMode.EaseOut } });
    }

    /// <summary>"hace 3 h", "hace 2 d": antigüedad legible a partir de horas.</summary>
    public static string Hace(double? horas) => horas switch
    {
        null => "",
        < 1 => "hace " + Math.Max(1, (int)(horas * 60)) + " min",
        < 24 => "hace " + (int)horas + " h",
        _ => "hace " + (int)(horas / 24) + " d",
    };

    /// <summary>Blanco o casi negro, el que dé ≥ 4,5:1 (WCAG AA) sobre el color de fondo dado.</summary>
    public static Brush TintaSobre(string clave)
    {
        if (R(clave) is not SolidColorBrush b) return Brushes.White;
        static double L(byte c) { var v = c / 255.0; return v <= .03928 ? v / 12.92 : Math.Pow((v + .055) / 1.055, 2.4); }
        var lum = .2126 * L(b.Color.R) + .7152 * L(b.Color.G) + .0722 * L(b.Color.B);
        return 1.05 / (lum + .05) >= 4.5 ? Brushes.White : new SolidColorBrush(System.Windows.Media.Color.FromRgb(10, 10, 12));
    }

    public static string ColorEdad(double? horas) => horas switch { null => "Gris", < 24 => "Bien", < 48 => "Ojo", _ => "Mal" };
}

/// <summary>Cuadros de diálogo pequeños al estilo de las hojas de macOS.</summary>
public static class Dialogo
{
    static Window Base(Window? duenio, string titulo, double ancho)
    {
        var w = new Window
        {
            Title = titulo, Width = ancho, SizeToContent = SizeToContent.Height, ResizeMode = ResizeMode.NoResize,
            WindowStartupLocation = duenio != null && duenio.IsVisible ? WindowStartupLocation.CenterOwner : WindowStartupLocation.CenterScreen,
            ShowInTaskbar = duenio == null || !duenio.IsVisible, Topmost = duenio == null || !duenio.IsVisible,
        };
        Ui.Ventana(w);
        if (duenio != null && duenio.IsVisible) w.Owner = duenio;
        return w;
    }

    static StackPanel Cabeza(string titulo, string mensaje)
    {
        var sp = new StackPanel { Margin = new Thickness(24, 22, 24, 18) };
        var o = new Orbe { Width = 44, Height = 44, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0, 0, 0, 10), Tranquilo = true };
        sp.Children.Add(o);
        var t = Ui.Texto(titulo, 14, FontWeights.Bold); t.TextAlignment = TextAlignment.Center; sp.Children.Add(t);
        var m = Ui.Texto(mensaje, 12.5); m.TextAlignment = TextAlignment.Center; m.Margin = new Thickness(0, 4, 0, 0); sp.Children.Add(m);
        return sp;
    }

    static Grid Botones(Button ok, Button? no)
    {
        var g = new Grid { Margin = new Thickness(0, 16, 0, 0) };
        g.ColumnDefinitions.Add(new ColumnDefinition()); if (no != null) g.ColumnDefinitions.Add(new ColumnDefinition());
        ok.Margin = new Thickness(no != null ? 4 : 0, 0, 0, 0); ok.HorizontalAlignment = HorizontalAlignment.Stretch;
        if (no != null) { no.Margin = new Thickness(0, 0, 4, 0); no.HorizontalAlignment = HorizontalAlignment.Stretch; g.Children.Add(no); Grid.SetColumn(ok, 1); }
        g.Children.Add(ok);
        return g;
    }

    public static string? Pedir(Window? duenio, string titulo, string mensaje, string valor = "", bool secreto = false, string aceptar = "Aceptar")
    {
        var w = Base(duenio, titulo, 340);
        var sp = Cabeza(titulo, mensaje);
        Control entrada = secreto ? new PasswordBox { Margin = new Thickness(0, 14, 0, 0) } : new TextBox { Text = valor, Margin = new Thickness(0, 14, 0, 0) };
        sp.Children.Add(entrada);
        string? res = null;
        var ok = Ui.Boton(aceptar, () => { res = entrada is PasswordBox pb ? pb.Password : ((TextBox)entrada).Text; w.DialogResult = true; }, true);
        ok.IsDefault = true;
        var no = Ui.Boton("Cancelar", () => w.DialogResult = false); no.IsCancel = true;
        sp.Children.Add(Botones(ok, no));
        w.Content = sp;
        w.Loaded += (_, _) => { entrada.Focus(); if (entrada is TextBox tb) tb.SelectAll(); };
        return w.ShowDialog() == true ? res : null;
    }

    public static void Mostrar(Window? duenio, string titulo, string valor, string nota)
    {
        var w = Base(duenio, titulo, 400);
        var sp = Cabeza(titulo, nota);
        var tb = new TextBox { Text = valor, IsReadOnly = true, TextWrapping = TextWrapping.Wrap, FontFamily = new FontFamily("Cascadia Mono, Consolas"), FontSize = 14, Margin = new Thickness(0, 14, 0, 0) };
        sp.Children.Add(tb);
        var copiar = Ui.Boton("Copiar", () => Clipboard.SetText(valor));
        var listo = Ui.Boton("Listo", () => w.Close(), true); listo.IsDefault = true;
        sp.Children.Add(Botones(listo, copiar));
        w.Content = sp;
        w.ShowDialog();
    }

    public static bool Confirmar(Window? duenio, string mensaje, string titulo = "IVO", string si = "Aceptar", string no = "Cancelar")
    {
        var w = Base(duenio, titulo, 320);
        var sp = Cabeza(titulo, mensaje);
        var ok = Ui.Boton(si, () => w.DialogResult = true, true); ok.IsDefault = true;
        var cancelar = Ui.Boton(no, () => w.DialogResult = false); cancelar.IsCancel = true;
        sp.Children.Add(Botones(ok, cancelar));
        w.Content = sp;
        return w.ShowDialog() == true;
    }
}
