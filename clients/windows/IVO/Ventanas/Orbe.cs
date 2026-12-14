using System;
using System.Collections.Generic;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace Ivo.Ventanas;

/// <summary>Curva de resorte única para todos los gestos del orbe (como los springs .smooth/.snappy de iOS 27):
/// llega rápido, se pasa apenas (~1 %) y se asienta. Reemplaza la mezcla de Back, Quadratic y Sine.</summary>
public sealed class Resorte : EasingFunctionBase
{
    const double Z = .82, W = 9.5;
    static readonly double Wd = W * Math.Sqrt(1 - Z * Z), Fin = X(1);
    static double X(double s) => 1 - Math.Exp(-Z * W * s) * (Math.Cos(Wd * s) + Z * W / Wd * Math.Sin(Wd * s));
    public Resorte() { EasingMode = EasingMode.EaseIn; }   // EaseIn = la curva tal cual
    protected override double EaseInCore(double t) => X(t) / Fin;
    protected override Freezable CreateInstanceCore() => new Resorte();
    public static readonly Resorte Curva = Crear();
    static Resorte Crear() { var r = new Resorte(); r.Freeze(); return r; }
}

/// <summary>El orbe de IVO (v0.16, criterios HIG de Apple 2026):
/// · cada estado tiene su FORMA (no solo color): pensando = 3 puntos que se encienden en ola, aviso = ojos abiertos +
///   insignia con número, listo = ojos sonrientes, error = ojos inclinados hacia adentro;
/// · el color del estado va en el borde de la bola (colores del sistema de Apple), el halo solo en aviso;
/// · en reposo solo respira lento y parpadea; los gestos son puntuales y usan una sola curva de resorte;
/// · respeta «Efectos de animación» de Windows (movimiento reducido) y los temas de contraste.</summary>
public sealed class Orbe : Viewbox
{
    // ---- tema y cara elegidos (compartidos por todos los orbes de la app) ----
    public static string TemaGlobal { get; private set; } = "grafito";
    public static string CaraGlobal { get; private set; } = "pildora";
    static readonly List<WeakReference<Orbe>> vivos = new();

    public static void Aplicar(string tema, string cara)
    {
        TemaGlobal = Temas.ContainsKey(tema) ? tema : "grafito";
        CaraGlobal = Array.Exists(Caras, c => c.Id == cara) ? cara : "pildora";
        foreach (var o in Vivos()) { o.Vestir(); o.Pintar(); }
    }

    static IEnumerable<Orbe> Vivos()
    {
        vivos.RemoveAll(w => !w.TryGetTarget(out _));
        foreach (var w in vivos.ToArray()) if (w.TryGetTarget(out var o)) yield return o;
    }

    /// <summary>Movimiento reducido: Configuración de Windows › Accesibilidad › Efectos visuales › Efectos de animación.</summary>
    public static bool Reducido => !SystemParameters.ClientAreaAnimation;
    /// <summary>Tema de contraste de Windows activo.</summary>
    public static bool Contraste => SystemParameters.HighContrast;

    static Orbe()
    {
        SystemParameters.StaticPropertyChanged += (_, e) =>
        {
            if (e.PropertyName is not (nameof(SystemParameters.ClientAreaAnimation) or nameof(SystemParameters.HighContrast))) return;
            Application.Current?.Dispatcher.BeginInvoke(() => { foreach (var o in Vivos()) { o.Calmar(); o.Respirar(); o.Pintar(); } });
        };
    }

    /// <summary>(luz A, luz B, bola 1, bola 2, bola 3, ojos)</summary>
    public static readonly Dictionary<string, (string Nombre, Color A, Color B, Color K1, Color K2, Color K3, Color Ojo)> Temas = new()
    {
        ["noche"] = ("Noche", C("#9B8CFF"), C("#5B8CFF"), C("#2E3166"), C("#161838"), C("#080915"), C("#EEF0FF")),
        ["oceano"] = ("Océano", C("#3DDCFF"), C("#1F9DFF"), C("#0B5E8C"), C("#06304F"), C("#041420"), C("#E8FBFF")),
        ["boreal"] = ("Boreal", C("#34D399"), C("#2DD4BF"), C("#0B5A55"), C("#063A3A"), C("#041C1C"), C("#E9FFF7")),
        ["atardecer"] = ("Atardecer", C("#FF8A6B"), C("#FF5FA2"), C("#5A1E6E"), C("#2E0F3F"), C("#12061C"), C("#FFF0EC")),
        ["grafito"] = ("Grafito", C("#C9CED8"), C("#7C8496"), C("#3A3E4A"), C("#1B1D23"), C("#0B0B0E"), C("#E4E5E8")),
        ["claro"] = ("Claro", C("#6B6E74"), C("#A3A6AC"), C("#FFFFFF"), C("#ECECEB"), C("#CBCCCF"), C("#1E1F22")),
    };

    /// <summary>Colores de estado = colores del sistema de Apple (oscuro / claro). Iguales en el celular.</summary>
    static Color Naranja(bool claro) => C(claro ? "#FF9500" : "#FF9F0A");
    static Color Verde(bool claro) => C(claro ? "#34C759" : "#30D158");
    static Color Rojo(bool claro) => C(claro ? "#FF3B30" : "#FF453A");

    string? temaPropio, caraPropia;
    /// <summary>Tema y cara de este orbe en particular (vistas previas de Configuración); null = el elegido.</summary>
    public string? Tema { get => temaPropio; set { temaPropio = value; Vestir(); Pintar(); } }
    public string? Cara { get => caraPropia; set { caraPropia = value; Vestir(); Pintar(); } }
    string TemaUsado => temaPropio != null && Temas.ContainsKey(temaPropio) ? temaPropio : TemaGlobal;
    string CaraUsada => caraPropia ?? CaraGlobal;
    bool EsClaro => TemaUsado == "claro";

    public static readonly (string Id, string Nombre)[] Caras = [("pildora", "Píldora"), ("anime", "Anime"), ("puntos", "Puntos"), ("robot", "Robot"),
        ("luz", "Luz líquida"), ("ondas", "Ondas"), ("aura", "Aura")];
    /// <summary>Caras sin ojos (estilo Siri): la luz de adentro cambia de forma según el estado.</summary>
    bool SinOjos => CaraUsada is "luz" or "ondas" or "aura";

    static Color C(string h) => (Color)ColorConverter.ConvertFromString(h);
    static Color A(Color c, byte a) => Color.FromArgb(a, c.R, c.G, c.B);
    static IEasingFunction R => Resorte.Curva;
    static Duration Ms(int ms) => new(TimeSpan.FromMilliseconds(ms));

    /// <summary>Orbe quieto (vistas previas y el mini orbe del chat): sin animaciones continuas, solo gestos.</summary>
    public bool Tranquilo
    {
        get => tranquilo;
        set { tranquilo = value; if (value) Calmar(); else { Respirar(); Pintar(); } }
    }
    bool tranquilo;
    bool Quieto => tranquilo || Reducido;
    DateTime gestoHasta;
    double ultimoMx = double.NaN, ultimoMy = double.NaN;

    /// <summary>Respirar a 30 cuadros por segundo: igual de suave y la mitad de trabajo (ventana transparente).</summary>
    static T Lenta<T>(T a) where T : Timeline { Timeline.SetDesiredFrameRate(a, 30); return a; }

    void Calmar()
    {
        if (SinOjos) PintarSinOjos();
        respira.BeginAnimation(ScaleTransform.ScaleXProperty, null); respira.BeginAnimation(ScaleTransform.ScaleYProperty, null);
        giroLuz.BeginAnimation(RotateTransform.AngleProperty, null);
    }

    void Gesto(int ms) { var h = DateTime.Now.AddMilliseconds(ms); if (h > gestoHasta) gestoHasta = h; ultimoMx = ultimoMy = double.NaN; }

    readonly Canvas lienzo = new() { Width = 100, Height = 100, ClipToBounds = false };
    readonly Ellipse halo = new() { Width = 100, Height = 100, Opacity = 0 }, bola = new() { Width = 84, Height = 84 },
        contorno = new() { Width = 85.5, Height = 85.5, StrokeThickness = 1 }, borde = new() { Width = 84, Height = 84 };
    /// <summary>Brillos y reflejos del vidrio (reflejo, canto, cáustica y filo del borde en reposo) al 50 % (Diego, v0.16.2).</summary>
    const double Brillo = .5;
    readonly Ellipse luzA = new() { Width = 46, Height = 46, Opacity = .9 }, luzB = new() { Width = 38, Height = 38, Opacity = .8 }, reflejo = new() { Width = 30, Height = 14, Opacity = Brillo };
    readonly Canvas interior = new() { Width = 84, Height = 84 };
    readonly Border visor = new();
    readonly Canvas ojos = new();
    readonly Rectangle ojoIp, ojoDp;
    readonly Ellipse irisI = new(), irisD = new(), brilloI = new(), brilloD = new();
    readonly Path felizI, felizD;
    readonly Canvas puntos = new();
    /// <summary>Capa de las caras sin ojos, recortada a la bola (mismas coordenadas que el lienzo de 100).</summary>
    readonly Canvas sinOjos = new() { Width = 100, Height = 100, IsHitTestVisible = false, Clip = new EllipseGeometry(new Point(50, 50), 41.5, 41.5) };
    readonly Border insignia = new();
    readonly TextBlock insigniaTexto = new() { Foreground = Brushes.White, FontWeight = FontWeights.SemiBold, FontSize = 11, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center };
    readonly TextBlock[] zz = new TextBlock[3];
    readonly TranslateTransform mirada = new(), salto = new(), reflejoMov = new();
    // vidrio líquido: espesor del canto (lente) y luz concentrada abajo (cáustica); capas quietas, sin animación
    readonly Ellipse grosor = new() { Width = 84, Height = 84, StrokeThickness = 3, IsHitTestVisible = false, Opacity = Brillo },
        caustica = new() { Width = 54, Height = 20, IsHitTestVisible = false, Opacity = Brillo };
    readonly ScaleTransform escalaOjos = new(1, 1, 50, 51), formaOjos = new(1, 1, 50, 51), respira = new(1, 1, 50, 50), aplasta = new(1, 1, 50, 92),
        escalaI = new(1, 1, 0, 7.5), escalaD = new(1, 1, 0, 7.5), escalaInsignia = new(0, 0, 9, 9);
    readonly RotateTransform inclina = new(0, 50, 50), giroLuz = new(0, 42, 42), rotI = new(), rotD = new();
    readonly DispatcherTimer parpadeo = new();
    readonly Random rnd = new();
    string estado = "idle";
    bool dormido, felizTemporal;
    int pendientes;

    /// <summary>Se dispara al cambiar estado, avisos pendientes o sueño (la ventana ajusta su opacidad y su nombre accesible).</summary>
    public event Action? Cambio;

    public Orbe()
    {
        Stretch = Stretch.Uniform;
        Child = lienzo;
        vivos.Add(new WeakReference<Orbe>(this));
        // Sin efectos de píxel (Blur/DropShadow): en una ventana transparente se recalculan en cada cuadro.
        var sombraBola = new Ellipse { Width = 92, Height = 92, IsHitTestVisible = false,
            Fill = new RadialGradientBrush(new GradientStopCollection { new(Color.FromArgb(110, 0, 0, 0), .55), new(Color.FromArgb(0, 0, 0, 0), 1) }) { Center = new Point(.5, .56), GradientOrigin = new Point(.5, .56) } };
        Canvas.SetLeft(sombraBola, 4); Canvas.SetTop(sombraBola, 7);
        Canvas.SetLeft(bola, 8); Canvas.SetTop(bola, 8);
        Canvas.SetLeft(borde, 8); Canvas.SetTop(borde, 8);
        Canvas.SetLeft(contorno, 7.25); Canvas.SetTop(contorno, 7.25);
        // luz interior: dos manchas de color (recortadas a la bola). Quietas; solo giran mientras piensa.
        interior.Clip = new EllipseGeometry(new Point(42, 42), 41.5, 41.5);
        Canvas.SetLeft(interior, 8); Canvas.SetTop(interior, 8);
        Canvas.SetLeft(luzA, 6); Canvas.SetTop(luzA, 34); Canvas.SetLeft(luzB, 44); Canvas.SetTop(luzB, 40);
        var giro = new Canvas { Width = 84, Height = 84, RenderTransform = giroLuz };
        giro.Children.Add(luzA); giro.Children.Add(luzB);
        interior.Children.Add(giro);
        Canvas.SetLeft(caustica, 15); Canvas.SetTop(caustica, 61);
        interior.Children.Add(caustica);
        Canvas.SetLeft(grosor, 8); Canvas.SetTop(grosor, 8);
        // un solo reflejo suave (se corre al revés de la mirada, como un vidrio)
        reflejo.RenderTransform = new TransformGroup { Children = { new RotateTransform(-24, 15, 7), reflejoMov } };
        Canvas.SetLeft(reflejo, 23); Canvas.SetTop(reflejo, 17);
        // cara
        Canvas.SetLeft(visor, 21); Canvas.SetTop(visor, 36);
        visor.Width = 58; visor.Height = 30;
        ojoIp = new Rectangle { RenderTransform = new TransformGroup { Children = { escalaI, rotI } } };
        ojoDp = new Rectangle { RenderTransform = new TransformGroup { Children = { escalaD, rotD } } };
        Iris(irisI, brilloI, 31); Iris(irisD, brilloD, 55);
        felizI = Arco(36.5); felizD = Arco(52.5);
        foreach (var e in new UIElement[] { ojoIp, ojoDp, irisI, irisD, brilloI, brilloD, felizI, felizD }) ojos.Children.Add(e);
        ojos.RenderTransform = new TransformGroup { Children = { escalaOjos, formaOjos, mirada } };
        for (int i = 0; i < 3; i++)
        {
            var p = new Ellipse { Width = 6, Height = 6 };
            Canvas.SetLeft(p, 38 + i * 9); Canvas.SetTop(p, 48);
            puntos.Children.Add(p);
        }
        puntos.Visibility = Visibility.Collapsed;
        // insignia con la cantidad de avisos (como las de iOS), arriba a la derecha de la bola
        insignia.Height = 18; insignia.MinWidth = 18; insignia.CornerRadius = new CornerRadius(9); insignia.Padding = new Thickness(5, 0, 5, 0);
        insignia.Child = insigniaTexto; insignia.RenderTransform = escalaInsignia; insignia.Visibility = Visibility.Collapsed;
        Canvas.SetLeft(insignia, 72); Canvas.SetTop(insignia, 4);
        for (int i = 0; i < 3; i++)
        {
            // gris medio: se lee sobre escritorio claro y oscuro
            zz[i] = new TextBlock { Text = "z", FontWeight = FontWeights.Bold, FontSize = 20 - i * 5, Foreground = new SolidColorBrush(C("#8E9099")), Opacity = 0,
                RenderTransform = new TranslateTransform() };
            Canvas.SetLeft(zz[i], 78); Canvas.SetTop(zz[i], 6);
            lienzo.Children.Add(zz[i]);
        }
        var cuerpo = new Canvas { RenderTransform = new TransformGroup { Children = { respira, aplasta, inclina, salto } } };
        foreach (var e in new UIElement[] { halo, sombraBola, contorno, bola, interior, sinOjos, grosor, borde, visor, ojos, puntos, reflejo, insignia }) cuerpo.Children.Add(e);
        lienzo.Children.Insert(0, cuerpo);
        Vestir();
        Respirar();
        parpadeo.Tick += (_, _) => { Parpadear(); parpadeo.Interval = TimeSpan.FromSeconds(3 + rnd.NextDouble() * 4); };
        parpadeo.Interval = TimeSpan.FromSeconds(3);
        Loaded += (_, _) => parpadeo.Start();
        Unloaded += (_, _) => parpadeo.Stop();
    }

    static void Iris(Ellipse iris, Ellipse brillo, double x)
    {
        iris.Width = 15; iris.Height = 19; iris.StrokeThickness = 1.6; iris.Stroke = new SolidColorBrush(C("#0B0B14"));
        Canvas.SetLeft(iris, x); Canvas.SetTop(iris, 39);
        brillo.Width = 4; brillo.Height = 3.4; brillo.Fill = Brushes.White;
        Canvas.SetLeft(brillo, x + 8.5); Canvas.SetTop(brillo, 42);
    }

    static Path Arco(double x)
    {
        var p = new Path { Data = Geometry.Parse("M0,7 Q5.5,-1 11,7"), StrokeThickness = 3, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round, Visibility = Visibility.Collapsed };
        Canvas.SetLeft(p, x); Canvas.SetTop(p, 46);
        return p;
    }

    /// <summary>Colores de la bola y forma del visor según el tema y la cara elegidos.</summary>
    void Vestir()
    {
        var t = Temas[TemaUsado];
        bool claro = EsClaro;
        bool aura = CaraUsada == "aura";
        // Aura es mate: bola de un solo tono, sin reflejo, canto ni filo de vidrio
        bola.Fill = aura ? new SolidColorBrush(t.K2) : new RadialGradientBrush(new GradientStopCollection { new(t.K1, 0), new(t.K2, .62), new(t.K3, 1) }) { GradientOrigin = new Point(.36, .3), Center = new Point(.45, .4), RadiusX = .66, RadiusY = .66 };
        interior.Visibility = SinOjos ? Visibility.Collapsed : Visibility.Visible;
        sinOjos.Visibility = SinOjos ? Visibility.Visible : Visibility.Collapsed;
        reflejo.Visibility = aura ? Visibility.Collapsed : Visibility.Visible;
        // contorno oscuro de 1 px: separa la bola de un escritorio claro (equivale al borde de «Aumentar contraste»)
        contorno.Stroke = new SolidColorBrush(Color.FromArgb(claro ? (byte)46 : (byte)30, 0, 0, 0));
        luzA.Fill = Luz(t.A, claro ? (byte)60 : (byte)150);
        luzB.Fill = Luz(t.B, claro ? (byte)50 : (byte)130);
        reflejo.Fill = new LinearGradientBrush(Color.FromArgb(claro ? (byte)150 : (byte)80, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 90);
        var cara = CaraUsada;
        visor.Visibility = cara == "anime" || SinOjos ? Visibility.Collapsed : Visibility.Visible;
        visor.CornerRadius = new CornerRadius(cara == "robot" ? 7 : 15);
        visor.Background = new SolidColorBrush(claro ? Color.FromArgb(40, 30, 31, 34) : Color.FromArgb(225, 7, 8, 11));
        visor.BorderBrush = new SolidColorBrush(Color.FromArgb(30, 255, 255, 255)); visor.BorderThickness = new Thickness(.6);
        // iris: en temas neutros (grafito, claro) un azul acero propio para que no queden grises y sin vida
        var (ia, ib) = TemaUsado is "grafito" or "claro" ? (C("#7FB2E5"), C("#3F6E9E")) : (t.A, t.B);
        irisI.Fill = irisD.Fill = new LinearGradientBrush(new GradientStopCollection { new(C("#363A5C"), 0), new(ib, .6), new(ia, 1) }, 90);
        Pintar();
    }

    static RadialGradientBrush Luz(Color c, byte a)
    {
        var b = new RadialGradientBrush(new GradientStopCollection { new(A(c, a), 0), new(A(c, (byte)(a * .55)), .45), new(A(c, 0), 1) });
        b.Freeze();
        return b;
    }

    void Forma(double w, double h, double r, double xi, double xd, double y, double angulo)
    {
        foreach (var (o, x, rot, esc, ang) in new[] { (ojoIp, xi, rotI, escalaI, angulo), (ojoDp, xd, rotD, escalaD, -angulo) })
        {
            o.Width = w; o.Height = h; o.RadiusX = o.RadiusY = r;
            Canvas.SetLeft(o, x); Canvas.SetTop(o, y);
            rot.CenterX = w / 2; rot.CenterY = h / 2;
            rot.BeginAnimation(RotateTransform.AngleProperty, Reducido ? null : new DoubleAnimation(ang, Ms(450)) { EasingFunction = R });
            if (Reducido) rot.Angle = ang;
            esc.CenterY = h / 2;
        }
    }

    public string Estado
    {
        get => estado;
        set
        {
            if (value == estado) return;
            estado = value;
            Pintar();
            if (estado == "ok") Asentir();
            if (estado == "attention") Saltar();
            if (estado == "error") Negar();
            Cambio?.Invoke();
        }
    }

    /// <summary>Avisos sin revisar: se muestran en una insignia roja con el número.</summary>
    public int Pendientes
    {
        get => pendientes;
        set
        {
            value = Math.Max(0, value);
            if (value == pendientes) return;
            bool antes = pendientes > 0;
            pendientes = value;
            insigniaTexto.Text = value > 9 ? "9+" : value.ToString();
            insignia.Background = new SolidColorBrush(C("#D70015"));   // blanco sobre rojo del sistema da 3,5:1; #D70015 da 5,4:1
            if (value > 0 && !antes)
            {
                insignia.Visibility = Visibility.Visible;
                Escalar(escalaInsignia, 1, 380);
            }
            else if (value == 0) { escalaInsignia.BeginAnimation(ScaleTransform.ScaleXProperty, null); escalaInsignia.BeginAnimation(ScaleTransform.ScaleYProperty, null); escalaInsignia.ScaleX = escalaInsignia.ScaleY = 0; insignia.Visibility = Visibility.Collapsed; }
            Cambio?.Invoke();
        }
    }

    /// <summary>Texto para el Narrador y el tooltip.</summary>
    public string Descripcion
    {
        get
        {
            var e = dormido ? "en reposo" : estado switch { "thinking" => "pensando", "attention" => "tiene un aviso", "ok" => "listo", "error" => "con un problema", _ => "disponible" };
            return "IVO, " + e + (pendientes > 0 ? $", {pendientes} aviso{(pendientes == 1 ? "" : "s")} sin revisar" : "");
        }
    }

    static void Escalar(ScaleTransform s, double v, int ms)
    {
        if (Reducido) { s.BeginAnimation(ScaleTransform.ScaleXProperty, null); s.BeginAnimation(ScaleTransform.ScaleYProperty, null); s.ScaleX = s.ScaleY = v; return; }
        var a = new DoubleAnimation(v, Ms(ms)) { EasingFunction = R };
        s.BeginAnimation(ScaleTransform.ScaleXProperty, a);
        s.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    void Pintar()
    {
        var t = Temas[TemaUsado];
        bool claro = EsClaro;
        grosor.Stroke = new LinearGradientBrush(new GradientStopCollection { new(Color.FromArgb(claro ? (byte)25 : (byte)40, 255, 255, 255), 0),
            new(Color.FromArgb(claro ? (byte)18 : (byte)50, 0, 0, 0), .55), new(A(t.B, claro ? (byte)40 : (byte)70), 1) }, 90);
        caustica.Fill = new RadialGradientBrush(A(t.A, claro ? (byte)45 : (byte)95), A(t.A, 0));
        grosor.Visibility = caustica.Visibility = Contraste || CaraUsada == "aura" ? Visibility.Collapsed : Visibility.Visible;
        borde.Visibility = CaraUsada == "aura" && !Contraste ? Visibility.Collapsed : Visibility.Visible;   // en Aura el color va en el anillo
        Color? acento = estado switch
        {
            "attention" => Naranja(claro),
            "ok" => Verde(claro),
            "error" => Rojo(claro),
            "thinking" => t.A,
            _ => null,
        };
        var ojo = estado is "attention" or "ok" or "error" ? acento!.Value : t.Ojo;
        var b = new SolidColorBrush(ojo);
        ojoIp.Fill = ojoDp.Fill = b; felizI.Stroke = felizD.Stroke = b;
        foreach (Ellipse p in puntos.Children) p.Fill = b;
        if (pendientes > 0) insignia.Background = new SolidColorBrush(C("#D70015"));

        // borde: el color del estado vive aquí (se ve de reojo); en reposo, el filo de vidrio de siempre
        if (Contraste) { borde.Stroke = SystemColors.WindowTextBrush; borde.StrokeThickness = 2; borde.Opacity = 1; }
        else if (acento is { } ac) { borde.Stroke = new SolidColorBrush(pensandoBorde(ac)); borde.StrokeThickness = 2.4; borde.Opacity = 1; }
        else
        {
            borde.StrokeThickness = 1.2;
            borde.Opacity = Brillo;   // filo de vidrio en reposo: brillo al 50 %; el color de estado va siempre entero
            borde.Stroke = new LinearGradientBrush(new GradientStopCollection { new(Color.FromArgb(claro ? (byte)60 : (byte)110, 255, 255, 255), 0), new(Color.FromArgb(10, 255, 255, 255), .5), new(A(t.A, 90), 1) }, 90);
        }
        Color pensandoBorde(Color c) => estado == "thinking" ? A(c, 150) : c;   // pensando: más suave que los estados que piden algo
        // halo solo para llamar la atención, fijo (sin pulsar)
        bool aviso = estado == "attention" && !Contraste;
        if (aviso) halo.Fill = new RadialGradientBrush(new GradientStopCollection { new(A(acento!.Value, 120), .55), new(A(acento.Value, 40), .78), new(Colors.Transparent, 1) });
        halo.BeginAnimation(OpacityProperty, Reducido ? null : new DoubleAnimation(aviso ? 1 : 0, Ms(400)) { EasingFunction = R });
        if (Reducido) halo.Opacity = aviso ? 1 : 0;

        // forma de la cara según el estado
        bool pensando = estado == "thinking", error = estado == "error", anime = CaraUsada == "anime";
        bool sinOjosCara = SinOjos;
        puntos.Visibility = pensando && !sinOjosCara ? Visibility.Visible : Visibility.Collapsed;
        ojos.Visibility = pensando || sinOjosCara ? Visibility.Collapsed : Visibility.Visible;
        if (sinOjosCara) PintarSinOjos(); else sinOjos.Children.Clear();
        if (error) Forma(12, 4.5, 2.25, 36, 52, 48.75, -16);   // ojos inclinados hacia adentro, en todas las caras
        else switch (CaraUsada)
        {
            case "puntos": Forma(10, 10, 5, 38, 54, 46, 0); break;
            case "robot": Forma(13, 6.5, 1.6, 34.5, 52.5, 47.5, 0); break;
            default: Forma(9, 15, 4.5, 37.5, 53.5, 43.5, 0); break;
        }
        bool sonrie = estado == "ok" || felizTemporal;
        felizI.Visibility = felizD.Visibility = sonrie ? Visibility.Visible : Visibility.Collapsed;
        bool pildoras = !sonrie && (!anime || error);
        ojoIp.Visibility = ojoDp.Visibility = pildoras ? Visibility.Visible : Visibility.Collapsed;
        foreach (var e in new UIElement[] { irisI, irisD, brilloI, brilloD }) e.Visibility = anime && !error && !sonrie ? Visibility.Visible : Visibility.Collapsed;
        // aviso: ojos más abiertos (no solo otro color)
        if (estado == "attention") { if (Reducido) { formaOjos.ScaleX = 1.08; formaOjos.ScaleY = 1.22; } else { var ax = new DoubleAnimation(1.08, Ms(450)) { EasingFunction = R }; formaOjos.BeginAnimation(ScaleTransform.ScaleXProperty, ax); formaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1.22, Ms(450)) { EasingFunction = R }); } }
        else Escalar(formaOjos, 1, 450);

        if (pensando && !sinOjosCara) AnimarPuntos(); else foreach (Ellipse p in puntos.Children) p.BeginAnimation(OpacityProperty, null);
        // la luz interior solo gira mientras piensa
        if (pensando && !Quieto && !sinOjosCara)
            giroLuz.BeginAnimation(RotateTransform.AngleProperty, Lenta(new DoubleAnimation(giroLuz.Angle, giroLuz.Angle + 360, TimeSpan.FromSeconds(6)) { RepeatBehavior = RepeatBehavior.Forever }));
        else giroLuz.BeginAnimation(RotateTransform.AngleProperty, null);
    }

    /// <summary>Pensando: los tres puntos se encienden en ola (como «Variable Color» de SF Symbols), sin saltar.</summary>
    void AnimarPuntos()
    {
        int i = 0;
        foreach (Ellipse p in puntos.Children)
        {
            if (Reducido) { p.BeginAnimation(OpacityProperty, null); p.Opacity = 1; continue; }
            var a = Lenta(new DoubleAnimationUsingKeyFrames { RepeatBehavior = RepeatBehavior.Forever, BeginTime = TimeSpan.FromMilliseconds(200 * i++), Duration = TimeSpan.FromSeconds(1.4) });
            a.KeyFrames.Add(new EasingDoubleKeyFrame(.35, KeyTime.FromPercent(0)));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(.3), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(.35, KeyTime.FromPercent(.7), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(.35, KeyTime.FromPercent(1)));
            p.BeginAnimation(OpacityProperty, a);
        }
    }

    // ---------------- caras sin ojos (Luz líquida, Ondas, Aura) ----------------
    static readonly Color S1 = C("#5B8CFF"), S2 = C("#FF5FA2"), S3 = C("#3DDCFF"), Gris = C("#7C8496");

    /// <summary>Dibuja la cara sin ojos según el estado. Cada estado cambia la FORMA de la luz, no solo el color.
    /// Con movimiento reducido o en las vistas previas queda quieta (la forma del estado se ve igual).</summary>
    void PintarSinOjos()
    {
        sinOjos.Children.Clear();
        bool claro = EsClaro;
        string e = dormido ? "sleep" : estado;
        Color nar = Naranja(claro), ver = Verde(claro), roj = Rojo(claro);
        switch (CaraUsada)
        {
            case "luz": Luz(e, nar, ver, roj); break;
            case "ondas": Ondas(e, nar, ver, roj); break;
            case "aura": Aura(e, nar, ver, roj); break;
        }
    }

    static Ellipse Mancha(double cx, double cy, double r, Color c, double sy = 1)
    {
        var b = new RadialGradientBrush(new GradientStopCollection { new(A(c, 235), 0), new(A(c, 120), .5), new(A(c, 0), 1) });
        b.Freeze();
        var m = new Ellipse { Width = 2 * r, Height = 2 * r * sy, Fill = b };
        Canvas.SetLeft(m, cx - r); Canvas.SetTop(m, cy - r * sy);
        return m;
    }

    /// <summary>Capa de 100×100 que gira sobre el centro (vuelta completa en «s» segundos; negativo = al revés).</summary>
    Canvas Giro(double s, params UIElement[] hijos)
    {
        var rot = new RotateTransform(0, 50, 50);
        var g = new Canvas { Width = 100, Height = 100, RenderTransform = rot };
        foreach (var h in hijos) g.Children.Add(h);
        if (!Quieto && s != 0)
            rot.BeginAnimation(RotateTransform.AngleProperty, Lenta(new DoubleAnimation(0, s > 0 ? 360 : -360, TimeSpan.FromSeconds(Math.Abs(s))) { RepeatBehavior = RepeatBehavior.Forever }));
        return g;
    }

    /// <summary>Luz líquida: tres manchas que giran. Pensando = se encogen y giran rápido; aviso = suben; listo = se funden
    /// en un núcleo con un pulso; error = se separan a los lados; dormido = se hunden y se apagan.</summary>
    void Luz(string e, Color nar, Color ver, Color roj)
    {
        var (c0, c1, c2) = e switch
        {
            "attention" => (nar, C("#FFC266"), nar),
            "ok" => (ver, C("#7CF0A0"), ver),
            "error" => (roj, C("#FF8A80"), roj),
            "sleep" => (Gris, S1, Gris),
            _ => (S1, S2, S3),
        };
        if (e == "error") { sinOjos.Children.Add(Mancha(32, 52, 17, c0, .6)); sinOjos.Children.Add(Mancha(68, 52, 17, c1, .6)); return; }
        if (e == "ok")
        {
            sinOjos.Children.Add(Mancha(50, 50, 24, c0)); sinOjos.Children.Add(Mancha(50, 50, 15, c1));
            var esc = new ScaleTransform(1, 1, 22, 22);
            var aro = new Ellipse { Width = 44, Height = 44, Stroke = new SolidColorBrush(ver), StrokeThickness = 2, RenderTransform = esc, Opacity = 0 };
            Canvas.SetLeft(aro, 28); Canvas.SetTop(aro, 28);
            sinOjos.Children.Add(aro);
            if (!Reducido)
            {   // un solo pulso al terminar (gesto, no bucle)
                var d = Ms(1400);
                aro.BeginAnimation(OpacityProperty, new DoubleAnimation(.9, 0, d));
                var a = new DoubleAnimation(.9, 1.7, d) { EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseOut } };
                esc.BeginAnimation(ScaleTransform.ScaleXProperty, a); esc.BeginAnimation(ScaleTransform.ScaleYProperty, a);
            }
            return;
        }
        double vuelta = e switch { "thinking" => 2.2, "attention" => 6, "sleep" => 30, _ => 14 };
        var capa = new Canvas { Width = 100, Height = 100 };
        capa.Children.Add(Giro(vuelta, Mancha(40, 46, 28, c0), Mancha(61, 55, 26, c1)));
        capa.Children.Add(Giro(-vuelta * 1.4, Mancha(50, 63, 22, c2)));
        var (k, dy) = e switch { "thinking" => (.72, 0.0), "attention" => (.85, -9.0), "sleep" => (.8, 15.0), _ => (1.0, 0.0) };
        capa.RenderTransform = new TransformGroup { Children = { new ScaleTransform(k, k, 50, 50), new TranslateTransform(0, dy) } };
        if (e == "sleep") capa.Opacity = .45;
        sinOjos.Children.Add(capa);
    }

    static Path Trazo(IList<Point> pts, Color c, double grosorTrazo, double opacidad = 1)
    {
        var g = new StreamGeometry();
        using (var ctx = g.Open()) { ctx.BeginFigure(pts[0], false, false); ctx.PolyLineTo(pts.Skip(1).ToList(), true, true); }
        g.Freeze();
        return new Path { Data = g, Stroke = new SolidColorBrush(A(c, (byte)(255 * opacidad))), StrokeThickness = grosorTrazo,
            StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round, StrokeLineJoin = PenLineJoin.Round };
    }

    /// <summary>Ondas: tres líneas de voz. Calmas en reposo, altas y rápidas al pensar; aviso = un pico; listo = un visto
    /// que se dibuja; error = línea quebrada; dormido = línea plana.</summary>
    void Ondas(string e, Color nar, Color ver, Color roj)
    {
        if (e is "idle" or "thinking")
        {
            bool p = e == "thinking";
            var ondas = new (double L, Color c, double amp, double s)[] { (40, S1, p ? 9 : 2.6, p ? 1.1 : 6), (30, S2, p ? 6.5 : 2, p ? 1.5 : 8), (50, S3, p ? 4.5 : 1.4, p ? 1.9 : 10) };
            foreach (var (L, c, amp, seg) in ondas)
            {
                var pts = new List<Point>();
                for (double x = -60; x <= 160; x += 2) pts.Add(new Point(x, 51 - amp * Math.Sin(2 * Math.PI * x / L)));
                var tr = new TranslateTransform();
                var o = Trazo(pts, c, 2.2, .9); o.RenderTransform = tr;
                if (!Quieto) tr.BeginAnimation(TranslateTransform.XProperty, Lenta(new DoubleAnimation(0, -L, TimeSpan.FromSeconds(seg)) { RepeatBehavior = RepeatBehavior.Forever }));
                sinOjos.Children.Add(o);
            }
            return;
        }
        switch (e)
        {
            case "attention":
                foreach (var (h, c) in new[] { (15.0, nar), (10.0, C("#FFC266")), (6.0, nar) })
                {
                    var pts = new List<Point>();
                    for (double x = 8; x <= 92; x += 2) pts.Add(new Point(x, 51 - h * Math.Exp(-Math.Pow((x - 50) / 7, 2))));
                    sinOjos.Children.Add(Trazo(pts, c, 2.2, .9));
                }
                break;
            case "ok":
                var visto = Trazo([new(35, 51), new(46, 62), new(66, 40)], ver, 4);
                if (!Reducido)
                {   // el visto se dibuja una vez (largo ≈ 45 px = 11,3 grosores)
                    visto.StrokeDashArray = new DoubleCollection { 11.4, 11.4 };
                    visto.BeginAnimation(Shape.StrokeDashOffsetProperty, new DoubleAnimation(11.4, 0, Ms(600)) { EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseOut } });
                }
                sinOjos.Children.Add(visto);
                break;
            case "error":
                sinOjos.Children.Add(Trazo([new(12, 51), new(24, 51), new(30, 43), new(38, 59), new(46, 43), new(54, 59), new(62, 43), new(70, 59), new(76, 51), new(88, 51)], roj, 2.4));
                break;
            default:   // dormido
                sinOjos.Children.Add(Trazo([new(12, 57), new(88, 57)], Gris, 2, .6));
                break;
        }
    }

    static Path Arco(double desde, double barrido, Color c, double grosorTrazo, double opacidad = 1)
    {
        const double R = 35;
        Point En(double g) => new(50 + R * Math.Cos(g * Math.PI / 180), 50 + R * Math.Sin(g * Math.PI / 180));
        var fig = new PathFigure { StartPoint = En(desde), IsClosed = false };
        fig.Segments.Add(new ArcSegment(En(desde + barrido), new Size(R, R), 0, barrido > 180, SweepDirection.Clockwise, true));
        var g = new PathGeometry(new[] { fig }); g.Freeze();
        return new Path { Data = g, Stroke = new SolidColorBrush(A(c, (byte)(255 * opacidad))), StrokeThickness = grosorTrazo,
            StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round };
    }

    static Ellipse Anillo(Color c, double grosorTrazo)
    {
        var a = new Ellipse { Width = 70 + grosorTrazo, Height = 70 + grosorTrazo, Stroke = new SolidColorBrush(c), StrokeThickness = grosorTrazo };
        Canvas.SetLeft(a, 15 - grosorTrazo / 2); Canvas.SetTop(a, 15 - grosorTrazo / 2);
        return a;
    }

    static Ellipse Nucleo(Color c, double opacidad)
    {
        var n = new Ellipse { Width = 6, Height = 6, Fill = new SolidColorBrush(c), Opacity = opacidad };
        Canvas.SetLeft(n, 47); Canvas.SetTop(n, 47);
        return n;
    }

    /// <summary>Aura (mate, sin vidrio): anillo de luz y punto al centro. Reposo = gira lento; pensando = dos arcos que se
    /// persiguen; aviso = anillo naranja que late; listo = el anillo se cierra; error = anillo cortado; dormido = un arco abajo.</summary>
    void Aura(string e, Color nar, Color ver, Color roj)
    {
        switch (e)
        {
            case "thinking":
                sinOjos.Children.Add(Giro(1.1, Arco(0, 60, S3, 3), Arco(180, 60, S1, 3)));
                break;
            case "attention":
                var anillo = Anillo(nar, 4);
                if (!Quieto) anillo.BeginAnimation(OpacityProperty, Lenta(new DoubleAnimation(1, .45, Ms(800)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut } }));
                sinOjos.Children.Add(anillo); sinOjos.Children.Add(Nucleo(nar, .9));
                break;
            case "ok":
                var cierra = Anillo(ver, 3.5);
                cierra.RenderTransform = new RotateTransform(-90, 36.75, 36.75);   // se cierra desde arriba
                if (!Reducido)
                {   // perímetro ≈ 232 px = 66 grosores
                    cierra.StrokeDashArray = new DoubleCollection { 66, 66 };
                    cierra.BeginAnimation(Shape.StrokeDashOffsetProperty, new DoubleAnimation(66, 0, Ms(800)) { EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseOut } });
                }
                sinOjos.Children.Add(cierra); sinOjos.Children.Add(Nucleo(ver, .9));
                break;
            case "error":
                var cortado = Anillo(roj, 3);
                cortado.StrokeDashArray = new DoubleCollection { 3.3, 2.8 };
                cortado.StrokeDashCap = PenLineCap.Round;
                sinOjos.Children.Add(cortado); sinOjos.Children.Add(Nucleo(roj, .9));
                break;
            case "sleep":
                sinOjos.Children.Add(Arco(60, 60, Gris, 3, .55));
                break;
            default:
                sinOjos.Children.Add(Giro(10, Arco(0, 120, S1, 3, .8), Arco(120, 120, S2, 3, .8), Arco(240, 120, S3, 3, .8)));
                sinOjos.Children.Add(Nucleo(Temas[TemaUsado].Ojo, .55));
                break;
        }
    }

    /// <summary>Única animación continua: respiración lenta (≈5 s por ciclo), como el efecto «breathe» de SF Symbols.</summary>
    void Respirar()
    {
        if (Quieto) return;
        var a = Lenta(new DoubleAnimation(1, 1.018, TimeSpan.FromSeconds(dormido ? 3.2 : 2.4)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut } });
        respira.BeginAnimation(ScaleTransform.ScaleXProperty, a);
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    /// <summary>Se mantiene por compatibilidad: el destello que cruzaba la bola se quitó (brillo pintado a mano).</summary>
    public void Destellar() { }

    void Parpadear()
    {
        if (dormido || estado is "thinking" or "error") return;
        var a = new DoubleAnimation(1, .1, TimeSpan.FromMilliseconds(80)) { AutoReverse = true };
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    /// <summary>Guiño con un ojo.</summary>
    public void Guinar()
    {
        if (dormido || estado == "thinking" || Reducido) return;
        var a = new DoubleAnimation(1, .1, TimeSpan.FromMilliseconds(140)) { AutoReverse = true, BeginTime = TimeSpan.FromMilliseconds(60) };
        (rnd.Next(2) == 0 ? escalaI : escalaD).BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    /// <summary>Mira hacia el cursor (dx, dy relativos al centro del orbe, en píxeles). El reflejo se corre al lado contrario.</summary>
    public void Mirar(double dx, double dy, bool siguiendo)
    {
        if (Reducido) return;
        double dist = Math.Max(1, Math.Sqrt(dx * dx + dy * dy)), k = siguiendo && !dormido ? 5 * Math.Min(1, dist / 220) : 0;
        double mx = dx / dist * k, my = dy / dist * k * .7;
        if (DateTime.Now < gestoHasta || (Math.Abs(mx - ultimoMx) < .35 && Math.Abs(my - ultimoMy) < .35)) return;
        ultimoMx = mx; ultimoMy = my;
        var d = Ms(500);
        mirada.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(mx, d) { EasingFunction = R });
        mirada.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(my, d) { EasingFunction = R });
        reflejoMov.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(-mx * .45, d) { EasingFunction = R });
        reflejoMov.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(-my * .45, d) { EasingFunction = R });
        inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(mx * .6, d) { EasingFunction = R });
    }

    /// <summary>Mira a un lado y al otro, curioso.</summary>
    public void MirarAlrededor()
    {
        Gesto(1800);
        if (dormido || Reducido) return;
        mirada.BeginAnimation(TranslateTransform.XProperty, Claves(2000, (-5, .25), (-5, .45), (5, .7), (5, .82), (0, 1)));
    }

    /// <summary>Animación por claves, todas con la curva de resorte.</summary>
    static DoubleAnimationUsingKeyFrames Claves(int ms, params (double V, double P)[] k)
    {
        var a = new DoubleAnimationUsingKeyFrames { Duration = Ms(ms) };
        foreach (var (v, p) in k) a.KeyFrames.Add(new EasingDoubleKeyFrame(v, KeyTime.FromPercent(p), R));
        return a;
    }

    public bool Dormido => dormido;

    public void Dormir()
    {
        if (dormido) return;
        Bostezar();
        var t = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1.7) };
        t.Tick += (_, _) =>
        {
            t.Stop(); dormido = true;
            escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(.14, Ms(600)) { EasingFunction = R });
            Mirar(0, 0, false); Respirar();
            if (!Reducido)
            {
                inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(-6, Ms(1200)) { EasingFunction = R });
                for (int i = 0; i < 3; i++)
                {
                    var tr = (TranslateTransform)zz[i].RenderTransform;
                    var dur = TimeSpan.FromSeconds(4.2); var ini = TimeSpan.FromSeconds(1.4 * i);
                    zz[i].BeginAnimation(OpacityProperty, new DoubleAnimationUsingKeyFrames { BeginTime = ini, Duration = dur, RepeatBehavior = RepeatBehavior.Forever,
                        KeyFrames = { new LinearDoubleKeyFrame(0, KeyTime.FromPercent(0)), new LinearDoubleKeyFrame(.9, KeyTime.FromPercent(.2)), new LinearDoubleKeyFrame(0, KeyTime.FromPercent(1)) } });
                    tr.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(0, 10, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
                    tr.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, -18, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
                }
            }
            else zz[0].Opacity = .9;
            luzA.BeginAnimation(OpacityProperty, new DoubleAnimation(.3, TimeSpan.FromSeconds(1.5)));
            luzB.BeginAnimation(OpacityProperty, new DoubleAnimation(.25, TimeSpan.FromSeconds(1.5)));
            if (SinOjos) PintarSinOjos();
            Cambio?.Invoke();
        };
        t.Start();
    }

    public void Despertar(bool conGesto = true)
    {
        if (!dormido) return;
        dormido = false;
        foreach (var z in zz) { z.BeginAnimation(OpacityProperty, null); z.Opacity = 0; }
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1, Ms(350)) { EasingFunction = R });
        inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(0, Ms(450)) { EasingFunction = R });
        luzA.BeginAnimation(OpacityProperty, new DoubleAnimation(.9, Ms(500)));
        luzB.BeginAnimation(OpacityProperty, new DoubleAnimation(.8, Ms(500)));
        Respirar();
        if (SinOjos) PintarSinOjos();
        if (conGesto) Saltar();
        Cambio?.Invoke();
    }

    public void Bostezar()
    {
        Gesto(1600);
        if (Reducido) return;
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, Claves(1600, (1.06, .35), (.99, .7), (1, 1)));
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(.35, Ms(400)) { AutoReverse = !dormido });
    }

    /// <summary>Un solo rebote (como «bounce» de SF Symbols), con aplastamiento suave al caer.</summary>
    public void Saltar()
    {
        Gesto(700);
        if (Reducido) return;
        salto.BeginAnimation(TranslateTransform.YProperty, Claves(700, (-9, .38), (0, 1)));
        aplasta.BeginAnimation(ScaleTransform.ScaleXProperty, Claves(700, (.96, .15), (1, .38), (1.05, .7), (1, 1)));
        aplasta.BeginAnimation(ScaleTransform.ScaleYProperty, Claves(700, (1.04, .15), (1, .38), (.95, .7), (1, 1)));
    }

    /// <summary>Asiente (sí).</summary>
    public void Asentir()
    {
        Gesto(900);
        if (Reducido) return;
        mirada.BeginAnimation(TranslateTransform.YProperty, Claves(750, (3, .3), (-.5, .6), (0, 1)));
    }

    /// <summary>Niega con un pequeño temblor (error), una sola vez.</summary>
    public void Negar()
    {
        Gesto(900);
        if (Reducido) return;
        inclina.BeginAnimation(RotateTransform.AngleProperty, Claves(600, (-6, .18), (5, .4), (-2.5, .65), (0, 1)));
    }

    /// <summary>Gira la cara de un lado al otro (gesto de presentación en Configuración).</summary>
    public void Girar()
    {
        Gesto(1300);
        if (dormido || Reducido) return;
        mirada.BeginAnimation(TranslateTransform.XProperty, Claves(1100, (-12, .3), (12, .65), (0, 1)));
        inclina.BeginAnimation(RotateTransform.AngleProperty, Claves(1100, (-7, .3), (7, .65), (0, 1)));
    }

    /// <summary>Ojos sonrientes por un momento.</summary>
    public void Feliz(int ms)
    {
        if (dormido) return;
        felizTemporal = true; Pintar();
        var t = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(ms) };
        t.Tick += (_, _) => { t.Stop(); felizTemporal = false; Pintar(); };
        t.Start();
    }

    /// <summary>Imagen del orbe elegido (ícono de las ventanas).</summary>
    public static BitmapSource Imagen(int px)
    {
        var o = new Orbe();
        o.parpadeo.Stop(); o.Calmar();
        var cont = new Grid { Width = px, Height = px, Children = { o } };
        cont.Measure(new Size(px, px)); cont.Arrange(new Rect(0, 0, px, px)); cont.UpdateLayout();
        var rtb = new RenderTargetBitmap(px, px, 96, 96, PixelFormats.Pbgra32);
        rtb.Render(cont);
        rtb.Freeze();
        vivos.RemoveAll(w => !w.TryGetTarget(out var x) || x == o);
        return rtb;
    }

    /// <summary>Ícono de bandeja «plantilla» (como los menu bar extras de macOS): un círculo de un solo color con los
    /// ojos calados. Blanco en la barra oscura, casi negro en la clara; con aviso, un punto naranja.</summary>
    public static BitmapSource IconoBandeja(int px, bool barraClara, bool aviso = false)
    {
        double s = px / 16.0;
        var g = new GeometryGroup { FillRule = FillRule.EvenOdd };
        g.Children.Add(new EllipseGeometry(new Point(8 * s, 8 * s), 7.25 * s, 7.25 * s));
        g.Children.Add(new RectangleGeometry(new Rect(4.9 * s, 5.2 * s, 2.2 * s, 5.2 * s), 1.1 * s, 1.1 * s));
        g.Children.Add(new RectangleGeometry(new Rect(8.9 * s, 5.2 * s, 2.2 * s, 5.2 * s), 1.1 * s, 1.1 * s));
        var dv = new DrawingVisual();
        using (var dc = dv.RenderOpen())
        {
            dc.DrawGeometry(new SolidColorBrush(barraClara ? C("#1D1D1F") : Colors.White), null, g);
            if (aviso)
            {
                dc.DrawEllipse(new SolidColorBrush(barraClara ? C("#F3F3F3") : C("#202020")), null, new Point(13 * s, 3 * s), 3.6 * s, 3.6 * s);
                dc.DrawEllipse(new SolidColorBrush(Naranja(barraClara)), null, new Point(13 * s, 3 * s), 2.7 * s, 2.7 * s);
            }
        }
        var rtb = new RenderTargetBitmap(px, px, 96, 96, PixelFormats.Pbgra32);
        rtb.Render(dv);
        rtb.Freeze();
        return rtb;
    }
}
