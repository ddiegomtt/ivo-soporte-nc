using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace Ivo.Ventanas;

/// <summary>El orbe de IVO, dibujado con vectores de WPF. Capas: halo que respira, bola de vidrio con luz interior que
/// gira, reflejo especular que sigue la mirada, destello que cruza la bola, borde de luz y la cara (cuatro estilos).
/// Temas de color iguales a los del celular. Vida: parpadea, guiña, mira, flota, se inclina, salta, asiente, duerme.</summary>
public sealed class Orbe : Viewbox
{
    // ---- tema y cara elegidos (compartidos por todos los orbes de la app) ----
    public static string TemaGlobal { get; private set; } = "grafito";
    public static string CaraGlobal { get; private set; } = "pildora";
    static readonly List<WeakReference<Orbe>> vivos = new();

    public static void Aplicar(string tema, string cara)
    {
        TemaGlobal = Temas.ContainsKey(tema) ? tema : "grafito";
        CaraGlobal = cara is "pildora" or "anime" or "puntos" or "robot" ? cara : "pildora";
        vivos.RemoveAll(w => !w.TryGetTarget(out _));
        foreach (var w in vivos) if (w.TryGetTarget(out var o)) { o.Vestir(); o.Pintar(); }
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
    string? temaPropio, caraPropia;
    /// <summary>Tema y cara de este orbe en particular (vistas previas de Configuración); null = el elegido.</summary>
    public string? Tema { get => temaPropio; set { temaPropio = value; Vestir(); Pintar(); } }
    public string? Cara { get => caraPropia; set { caraPropia = value; Vestir(); Pintar(); } }
    string TemaUsado => temaPropio != null && Temas.ContainsKey(temaPropio) ? temaPropio : TemaGlobal;
    string CaraUsada => caraPropia ?? CaraGlobal;

    public static readonly (string Id, string Nombre)[] Caras = [("pildora", "Píldora"), ("anime", "Anime"), ("puntos", "Puntos"), ("robot", "Robot")];

    static Color C(string h) => (Color)ColorConverter.ConvertFromString(h);
    static Color A(Color c, byte a) => Color.FromArgb(a, c.R, c.G, c.B);

    readonly Ellipse sombraBola;
    /// <summary>Orbe quieto (vistas previas y el mini orbe del chat): sin animaciones continuas, solo gestos.</summary>
    public bool Tranquilo
    {
        get => tranquilo;
        set { tranquilo = value; if (value) Calmar(); else { Respirar(); Flotar(); LuzViva(); Pintar(); } }
    }
    bool tranquilo;
    DateTime gestoHasta;
    double ultimoMx = double.NaN, ultimoMy = double.NaN;

    /// <summary>Animaciones de ambiente a 30 cuadros por segundo: igual de suaves para movimientos lentos y la mitad
    /// de trabajo (el orbe vive en una ventana transparente que Windows recompone en cada cuadro).</summary>
    static T Lenta<T>(T a) where T : Timeline { Timeline.SetDesiredFrameRate(a, 30); return a; }

    void Calmar()
    {
        respira.BeginAnimation(ScaleTransform.ScaleXProperty, null); respira.BeginAnimation(ScaleTransform.ScaleYProperty, null);
        flota.BeginAnimation(TranslateTransform.YProperty, null);
        luzMov.BeginAnimation(TranslateTransform.XProperty, null); luzMov.BeginAnimation(TranslateTransform.YProperty, null);
        foreach (var e in new UIElement[] { luzA, luzB, chispa, halo }) e.BeginAnimation(OpacityProperty, null);
        giroLuz.BeginAnimation(RotateTransform.AngleProperty, null);
    }

    void Gesto(int ms) { var h = DateTime.Now.AddMilliseconds(ms); if (h > gestoHasta) gestoHasta = h; ultimoMx = ultimoMy = double.NaN; }

    readonly Canvas lienzo = new() { Width = 100, Height = 100, ClipToBounds = false };
    readonly Ellipse halo = new() { Width = 100, Height = 100 }, bola = new() { Width = 84, Height = 84 }, borde = new() { Width = 84, Height = 84, StrokeThickness = 1.2 };
    readonly Ellipse luzA = new() { Width = 46, Height = 46 }, luzB = new() { Width = 38, Height = 38 }, reflejo = new() { Width = 30, Height = 14 }, chispa = new() { Width = 5, Height = 5 };
    readonly Rectangle destello = new() { Width = 16, Height = 130 };
    // vidrio líquido: espesor del canto (lente) y luz concentrada abajo (cáustica), como el material de Apple
    readonly Ellipse grosor = new() { Width = 80, Height = 80, StrokeThickness = 3 }, caustica = new() { Width = 52, Height = 20 };
    readonly Canvas interior = new() { Width = 84, Height = 84 };
    readonly Border visor = new();
    readonly Canvas ojos = new();
    readonly Shape ojoI, ojoD;
    readonly Rectangle ojoIp = new(), ojoDp = new();
    readonly Ellipse irisI = new(), irisD = new(), brilloI = new(), brilloD = new();
    readonly Path felizI, felizD;
    readonly Canvas puntos = new();
    readonly TextBlock[] zz = new TextBlock[3];
    readonly TranslateTransform mirada = new(), salto = new(), flota = new(), luzMov = new(), reflejoMov = new(), destelloMov = new(-60, 0);
    readonly ScaleTransform escalaOjos = new(1, 1, 50, 50), respira = new(1, 1, 50, 50), aplasta = new(1, 1, 50, 92), escalaI = new(1, 1, 0, 7.5), escalaD = new(1, 1, 0, 7.5);
    readonly RotateTransform inclina = new(0, 50, 50), giroLuz = new(0, 42, 42);
    readonly DispatcherTimer parpadeo = new(), gestos = new();
    readonly Random rnd = new();
    string estado = "idle";
    bool dormido;

    public Orbe()
    {
        Stretch = Stretch.Uniform;
        Child = lienzo;
        vivos.Add(new WeakReference<Orbe>(this));
        // Sin efectos de píxel (Blur/DropShadow): en una ventana transparente se recalculan en cada cuadro y traban
        // la animación. Las luces y la sombra son degradados radiales, que la GPU dibuja gratis.
        var sombraBola = new Ellipse { Width = 92, Height = 92, IsHitTestVisible = false,
            Fill = new RadialGradientBrush(new GradientStopCollection { new(Color.FromArgb(110, 0, 0, 0), .55), new(Color.FromArgb(0, 0, 0, 0), 1) }) { Center = new Point(.5, .56), GradientOrigin = new Point(.5, .56) } };
        Canvas.SetLeft(sombraBola, 4); Canvas.SetTop(sombraBola, 7);
        this.sombraBola = sombraBola;
        Canvas.SetLeft(bola, 8); Canvas.SetTop(bola, 8);
        Canvas.SetLeft(borde, 8); Canvas.SetTop(borde, 8);
        // luz interior: dos manchas de color que giran dentro de la bola (recortadas a su forma)
        interior.Clip = new EllipseGeometry(new Point(42, 42), 41.5, 41.5);
        Canvas.SetLeft(interior, 8); Canvas.SetTop(interior, 8);
        Canvas.SetLeft(luzA, 6); Canvas.SetTop(luzA, 34); Canvas.SetLeft(luzB, 44); Canvas.SetTop(luzB, 40);
        var giro = new Canvas { Width = 84, Height = 84, RenderTransform = new TransformGroup { Children = { giroLuz, luzMov } } };
        giro.Children.Add(luzA); giro.Children.Add(luzB);
        interior.Children.Add(giro);
        Canvas.SetLeft(caustica, 16); Canvas.SetTop(caustica, 58);
        interior.Children.Add(caustica);
        Canvas.SetLeft(grosor, 10); Canvas.SetTop(grosor, 10);
        // destello diagonal que cruza la bola de vez en cuando
        destello.Fill = new LinearGradientBrush(new GradientStopCollection { new(Colors.Transparent, 0), new(Color.FromArgb(70, 255, 255, 255), .5), new(Colors.Transparent, 1) }, 0);
        destello.RenderTransform = new TransformGroup { Children = { new RotateTransform(28, 8, 65), destelloMov } };
        Canvas.SetLeft(destello, 34); Canvas.SetTop(destello, -24);
        interior.Children.Add(destello);
        // reflejo especular (se mueve al revés de la mirada, como un vidrio de verdad)
        reflejo.RenderTransform = new TransformGroup { Children = { new RotateTransform(-24, 15, 7), reflejoMov } };
        Canvas.SetLeft(reflejo, 23); Canvas.SetTop(reflejo, 17);
        chispa.Fill = new SolidColorBrush(Color.FromArgb(200, 255, 255, 255)); 
        chispa.RenderTransform = reflejoMov;
        Canvas.SetLeft(chispa, 30); Canvas.SetTop(chispa, 24);
        // cara
        Canvas.SetLeft(visor, 21); Canvas.SetTop(visor, 36);
        visor.Width = 58; visor.Height = 30;
        ojoIp = OjoRect(37.5, escalaI); ojoDp = OjoRect(53.5, escalaD);
        ojoI = ojoIp; ojoD = ojoDp;
        Iris(irisI, brilloI, 31); Iris(irisD, brilloD, 55);
        felizI = Arco(36.5); felizD = Arco(52.5);
        foreach (var e in new UIElement[] { ojoIp, ojoDp, irisI, irisD, brilloI, brilloD, felizI, felizD }) ojos.Children.Add(e);
        ojos.RenderTransform = new TransformGroup { Children = { escalaOjos, mirada } };
        for (int i = 0; i < 3; i++)
        {
            var p = new Ellipse { Width = 6, Height = 6, RenderTransform = new TranslateTransform() };
            Canvas.SetLeft(p, 38 + i * 9); Canvas.SetTop(p, 48);
            puntos.Children.Add(p);
        }
        puntos.Visibility = Visibility.Collapsed;
        for (int i = 0; i < 3; i++)
        {
            zz[i] = new TextBlock { Text = "z", FontWeight = FontWeights.Bold, FontSize = 20 - i * 5, Foreground = new SolidColorBrush(C("#D9DADC")), Opacity = 0,
                RenderTransform = new TranslateTransform() };
            Canvas.SetLeft(zz[i], 78); Canvas.SetTop(zz[i], 6);
            lienzo.Children.Add(zz[i]);
        }
        var cuerpo = new Canvas { RenderTransform = new TransformGroup { Children = { respira, aplasta, inclina, salto, flota } } };
        foreach (var e in new UIElement[] { halo, sombraBola, bola, interior, grosor, borde, visor, ojos, puntos, reflejo, chispa }) cuerpo.Children.Add(e);
        lienzo.Children.Insert(0, cuerpo);
        Vestir();
        Respirar(); Flotar(); LuzViva();
        parpadeo.Tick += (_, _) => { Parpadear(); parpadeo.Interval = TimeSpan.FromSeconds(2.5 + rnd.NextDouble() * 4); };
        parpadeo.Interval = TimeSpan.FromSeconds(3);
        gestos.Tick += (_, _) => { Destellar(); gestos.Interval = TimeSpan.FromSeconds(6 + rnd.NextDouble() * 8); };
        gestos.Interval = TimeSpan.FromSeconds(4);
        Loaded += (_, _) => { parpadeo.Start(); gestos.Start(); };
        System.Windows.Automation.AutomationProperties.SetName(this, "IVO, asistente de Soporte TI");
        // Accesibilidad: si Windows tiene apagados los efectos de animación (equivalente a «Reducir movimiento»),
        // el orbe queda quieto y solo hace los gestos que comunican estado.
        if (!SystemParameters.ClientAreaAnimation) Tranquilo = true;
        Unloaded += (_, _) => { parpadeo.Stop(); gestos.Stop(); };
    }

    static Rectangle OjoRect(double x, ScaleTransform esc)
    {
        var r = new Rectangle { Width = 9, Height = 15, RadiusX = 4.5, RadiusY = 4.5, RenderTransform = esc };
        Canvas.SetLeft(r, x); Canvas.SetTop(r, 43.5);
        return r;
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

    /// <summary>Colores y forma de la cara según el tema y la cara elegidos.</summary>
    void Vestir()
    {
        var t = Temas[TemaUsado];
        bool claro = TemaUsado == "claro";
        bola.Fill = new RadialGradientBrush(new GradientStopCollection { new(t.K1, 0), new(t.K2, .62), new(t.K3, 1) }) { GradientOrigin = new Point(.36, .3), Center = new Point(.45, .4), RadiusX = .66, RadiusY = .66 };
        borde.Stroke = new LinearGradientBrush(new GradientStopCollection { new(Color.FromArgb(claro ? (byte)60 : (byte)110, 255, 255, 255), 0), new(Color.FromArgb(10, 255, 255, 255), .5), new(A(t.A, 90), 1) }, 90);
        luzA.Fill = Luz(t.A, claro ? (byte)60 : (byte)150);
        luzB.Fill = Luz(t.B, claro ? (byte)50 : (byte)130);
        grosor.Stroke = new LinearGradientBrush(new GradientStopCollection { new(Color.FromArgb(claro ? (byte)25 : (byte)40, 255, 255, 255), 0),
            new(Color.FromArgb(claro ? (byte)18 : (byte)50, 0, 0, 0), .55), new(A(t.B, claro ? (byte)40 : (byte)70), 1) }, 90);
        caustica.Fill = new RadialGradientBrush(A(t.A, claro ? (byte)45 : (byte)95), A(t.A, 0));
        reflejo.Fill = new LinearGradientBrush(Color.FromArgb(claro ? (byte)150 : (byte)85, 255, 255, 255), Color.FromArgb(0, 255, 255, 255), 90);
        var cara = CaraUsada;
        visor.Visibility = cara == "anime" ? Visibility.Collapsed : Visibility.Visible;
        visor.CornerRadius = new CornerRadius(cara == "robot" ? 7 : 15);
        visor.Background = new SolidColorBrush(claro ? Color.FromArgb(40, 30, 31, 34) : Color.FromArgb(225, 7, 8, 11));
        visor.BorderBrush = new SolidColorBrush(Color.FromArgb(30, 255, 255, 255)); visor.BorderThickness = new Thickness(.6);
        switch (cara)
        {
            case "puntos": Forma(8, 8, 4, 39, 55, 47); break;
            case "robot": Forma(13, 6.5, 1.6, 34.5, 52.5, 47.5); break;
            default: Forma(9, 15, 4.5, 37.5, 53.5, 43.5); break;
        }
        bool anime = cara == "anime";
        ojoIp.Visibility = ojoDp.Visibility = anime ? Visibility.Collapsed : Visibility.Visible;
        foreach (var e in new UIElement[] { irisI, irisD, brilloI, brilloD }) e.Visibility = anime ? Visibility.Visible : Visibility.Collapsed;
        if (anime)
        {
            var g = new LinearGradientBrush(new GradientStopCollection { new(C("#363A5C"), 0), new(A(t.B, 255), .6), new(A(t.A, 255), 1) }, 90);
            irisI.Fill = irisD.Fill = g;
        }
        Pintar();
    }

    static RadialGradientBrush Luz(Color c, byte a)
    {
        var b = new RadialGradientBrush(new GradientStopCollection { new(A(c, a), 0), new(A(c, (byte)(a * .55)), .45), new(A(c, 0), 1) });
        b.Freeze();
        return b;
    }

    void Forma(double w, double h, double r, double xi, double xd, double y)
    {
        foreach (var (o, x) in new[] { (ojoIp, xi), (ojoDp, xd) })
        {
            o.Width = w; o.Height = h; o.RadiusX = o.RadiusY = r;
            Canvas.SetLeft(o, x); Canvas.SetTop(o, y);
        }
        escalaI.CenterY = escalaD.CenterY = h / 2;
    }

    public string Estado
    {
        get => estado;
        set
        {
            estado = value; Pintar();
            System.Windows.Automation.AutomationProperties.SetHelpText(this, value switch
            { "thinking" => "pensando", "attention" => "tiene un aviso", "ok" => "listo", "error" => "sin conexión o con error", _ => "disponible" });
        }
    }

    void Pintar()
    {
        var t = Temas[TemaUsado];
        var (ojo, color) = estado switch
        {
            "attention" => (C("#FFC46B"), C("#FFC46B")),
            "ok" => (C("#7EDDAE"), C("#4ACB8C")),
            "error" => (C("#F08B78"), C("#E5735F")),
            "thinking" => (t.Ojo, t.B),
            "respond" => (t.Ojo, t.A),
            _ => (t.Ojo, t.A),
        };
        var b = new SolidColorBrush(ojo);
        ojoIp.Fill = ojoDp.Fill = b; felizI.Stroke = felizD.Stroke = b;
        halo.Fill = new RadialGradientBrush(new GradientStopCollection { new(A(color, estado == "attention" ? (byte)170 : (byte)110), 0), new(A(color, 40), .6), new(Colors.Transparent, 1) });
        foreach (Ellipse p in puntos.Children) p.Fill = b;
        bool pensando = estado == "thinking";
        puntos.Visibility = pensando ? Visibility.Visible : Visibility.Collapsed;
        ojos.Visibility = pensando ? Visibility.Collapsed : Visibility.Visible;
        if (pensando) AnimarPuntos();
        // la luz interior gira más rápido al pensar y se agita al llamar la atención
        if (!tranquilo)
        {
            giroLuz.BeginAnimation(RotateTransform.AngleProperty, Lenta(new DoubleAnimation(giroLuz.Angle, giroLuz.Angle + 360, TimeSpan.FromSeconds(pensando ? 3.5 : estado == "attention" ? 5 : 14)) { RepeatBehavior = RepeatBehavior.Forever }));
            var pulso = Lenta(new DoubleAnimation(estado == "attention" ? .55 : .75, 1, TimeSpan.FromSeconds(estado == "attention" ? .6 : 2.6)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() });
            halo.BeginAnimation(OpacityProperty, pulso);
        }
        if (estado == "ok") { Feliz(1600); Asentir(); }
        if (estado == "attention") Saltar();
        if (estado == "error") Negar();
    }

    void AnimarPuntos()
    {
        int i = 0;
        foreach (Ellipse p in puntos.Children)
        {
            var a = Lenta(new DoubleAnimationUsingKeyFrames { RepeatBehavior = RepeatBehavior.Forever, BeginTime = TimeSpan.FromMilliseconds(150 * i++), Duration = TimeSpan.FromSeconds(1.2) });
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(0)));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(-4, KeyTime.FromPercent(.4), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(.8), new SineEase()));
            ((TranslateTransform)p.RenderTransform).BeginAnimation(TranslateTransform.YProperty, a);
        }
    }

    void Respirar()
    {
        if (tranquilo) return;
        var a = Lenta(new DoubleAnimation(1, 1.025, TimeSpan.FromSeconds(dormido ? 2.4 : 1.8)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() });
        respira.BeginAnimation(ScaleTransform.ScaleXProperty, a);
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    /// <summary>Flota suavemente arriba y abajo.</summary>
    void Flotar()
    {
        if (tranquilo) return;
        flota.BeginAnimation(TranslateTransform.YProperty, Lenta(new DoubleAnimation(-1.6, 1.6, TimeSpan.FromSeconds(dormido ? 4.5 : 3.2)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase { EasingMode = EasingMode.EaseInOut } }));
    }

    /// <summary>La luz interior respira y se desplaza (como un líquido dentro del vidrio).</summary>
    void LuzViva()
    {
        if (tranquilo) return;
        luzMov.BeginAnimation(TranslateTransform.XProperty, Lenta(new DoubleAnimation(-4, 4, TimeSpan.FromSeconds(5.3)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }));
        luzMov.BeginAnimation(TranslateTransform.YProperty, Lenta(new DoubleAnimation(3, -3, TimeSpan.FromSeconds(4.1)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }));
        luzA.BeginAnimation(OpacityProperty, Lenta(new DoubleAnimation(.65, 1, TimeSpan.FromSeconds(2.9)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }));
        luzB.BeginAnimation(OpacityProperty, Lenta(new DoubleAnimation(1, .55, TimeSpan.FromSeconds(3.7)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }));
        chispa.BeginAnimation(OpacityProperty, Lenta(new DoubleAnimation(.35, 1, TimeSpan.FromSeconds(1.9)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }));
    }

    /// <summary>Un destello de luz cruza la bola, como un reflejo en el vidrio.</summary>
    public void Destellar()
    {
        if (dormido) return;
        destelloMov.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(-70, 90, TimeSpan.FromMilliseconds(1100)) { EasingFunction = new CubicEase { EasingMode = EasingMode.EaseInOut } });
    }

    void Parpadear()
    {
        if (dormido || estado == "thinking") return;
        var a = new DoubleAnimation(1, .1, TimeSpan.FromMilliseconds(80)) { AutoReverse = true };
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, a);
        if (rnd.Next(5) == 0) // a veces parpadea dos veces
            escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(420),
                KeyFrames = { new LinearDoubleKeyFrame(.1, KeyTime.FromPercent(.2)), new LinearDoubleKeyFrame(1, KeyTime.FromPercent(.4)), new LinearDoubleKeyFrame(.1, KeyTime.FromPercent(.6)), new LinearDoubleKeyFrame(1, KeyTime.FromPercent(.8)) } });
    }

    /// <summary>Guiño con un ojo.</summary>
    public void Guinar()
    {
        if (dormido || estado == "thinking") return;
        var a = new DoubleAnimation(1, .1, TimeSpan.FromMilliseconds(140)) { AutoReverse = true, BeginTime = TimeSpan.FromMilliseconds(60) };
        (rnd.Next(2) == 0 ? escalaI : escalaD).BeginAnimation(ScaleTransform.ScaleYProperty, a);
        Feliz(700);
    }

    /// <summary>Mira hacia el cursor (dx, dy relativos al centro del orbe, en píxeles). También se inclina un poco
    /// y el reflejo se corre al lado contrario.</summary>
    public void Mirar(double dx, double dy, bool siguiendo)
    {
        double dist = Math.Max(1, Math.Sqrt(dx * dx + dy * dy)), k = siguiendo && !dormido ? 6 * Math.Min(1, dist / 260) : 0;
        Duration d;
        QuadraticEase e;
        double mx = dx / dist * k, my = dy / dist * k * .7;
        // solo si cambió lo suficiente, y nunca encima de un gesto en curso (antes se pisaban y se veía a saltos)
        if (DateTime.Now < gestoHasta || (Math.Abs(mx - ultimoMx) < .35 && Math.Abs(my - ultimoMy) < .35)) return;
        ultimoMx = mx; ultimoMy = my;
        d = new Duration(TimeSpan.FromMilliseconds(420)); e = new QuadraticEase { EasingMode = EasingMode.EaseOut };
        mirada.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(mx, d) { EasingFunction = e });
        mirada.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(my, d) { EasingFunction = e });
        reflejoMov.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(-mx * .45, d) { EasingFunction = e });
        reflejoMov.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(-my * .45, d) { EasingFunction = e });
        inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(mx * .9, new Duration(TimeSpan.FromMilliseconds(500))) { EasingFunction = new SineEase() });
    }

    /// <summary>Mira a un lado y al otro, curioso.</summary>
    public void MirarAlrededor()
    {
        Gesto(1800);
        if (dormido) return;
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromSeconds(2.2) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-6, KeyTime.FromPercent(.2), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-6, KeyTime.FromPercent(.4)));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(6, KeyTime.FromPercent(.65), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(6, KeyTime.FromPercent(.8)));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1), new SineEase()));
        mirada.BeginAnimation(TranslateTransform.XProperty, a);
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
            escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(.14, TimeSpan.FromMilliseconds(500)));
            Mirar(0, 0, false); Respirar(); Flotar();
            inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(-7, TimeSpan.FromSeconds(1.2)) { EasingFunction = new SineEase() });
            for (int i = 0; i < 3; i++)
            {
                var tr = (TranslateTransform)zz[i].RenderTransform;
                var dur = TimeSpan.FromSeconds(3.6); var ini = TimeSpan.FromSeconds(1.2 * i);
                zz[i].BeginAnimation(OpacityProperty, new DoubleAnimationUsingKeyFrames { BeginTime = ini, Duration = dur, RepeatBehavior = RepeatBehavior.Forever,
                    KeyFrames = { new LinearDoubleKeyFrame(0, KeyTime.FromPercent(0)), new LinearDoubleKeyFrame(.9, KeyTime.FromPercent(.2)), new LinearDoubleKeyFrame(0, KeyTime.FromPercent(1)) } });
                tr.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(0, 10, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
                tr.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, -18, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
            }
            luzA.BeginAnimation(OpacityProperty, new DoubleAnimation(.3, TimeSpan.FromSeconds(1.5)));
            luzB.BeginAnimation(OpacityProperty, new DoubleAnimation(.25, TimeSpan.FromSeconds(1.5)));
        };
        t.Start();
    }

    public void Despertar(bool conGesto = true)
    {
        if (!dormido) return;
        dormido = false;
        foreach (var z in zz) { z.BeginAnimation(OpacityProperty, null); z.Opacity = 0; }
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(260)) { EasingFunction = new BackEase { Amplitude = .5 } });
        inclina.BeginAnimation(RotateTransform.AngleProperty, new DoubleAnimation(0, TimeSpan.FromMilliseconds(400)) { EasingFunction = new BackEase() });
        Respirar(); Flotar(); LuzViva();
        if (conGesto) { Saltar(); Destellar(); }
    }

    public void Bostezar()
    {
        Gesto(1600);
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromSeconds(1.6) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(1.07, KeyTime.FromPercent(.35), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(.98, KeyTime.FromPercent(.7), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(1), new SineEase()));
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, a);
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(.35, TimeSpan.FromMilliseconds(400)) { AutoReverse = !dormido });
    }

    /// <summary>Salto con aplastamiento al caer (squash and stretch).</summary>
    public void Saltar()
    {
        Gesto(700);
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(760) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-13, KeyTime.FromPercent(.4), new QuadraticEase { EasingMode = EasingMode.EaseOut }));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(.72), new QuadraticEase { EasingMode = EasingMode.EaseIn }));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1)));
        salto.BeginAnimation(TranslateTransform.YProperty, a);
        var sx = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(760) };
        sx.KeyFrames.Add(new EasingDoubleKeyFrame(.92, KeyTime.FromPercent(.15)));
        sx.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(.4)));
        sx.KeyFrames.Add(new EasingDoubleKeyFrame(1.1, KeyTime.FromPercent(.78)));
        sx.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(1), new BackEase()));
        var sy = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(760) };
        sy.KeyFrames.Add(new EasingDoubleKeyFrame(1.08, KeyTime.FromPercent(.15)));
        sy.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(.4)));
        sy.KeyFrames.Add(new EasingDoubleKeyFrame(.88, KeyTime.FromPercent(.78)));
        sy.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(1), new BackEase()));
        aplasta.BeginAnimation(ScaleTransform.ScaleXProperty, sx);
        aplasta.BeginAnimation(ScaleTransform.ScaleYProperty, sy);
    }

    /// <summary>Asiente (sí).</summary>
    public void Asentir()
    {
        Gesto(900);
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(700) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(3.5, KeyTime.FromPercent(.25), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-1, KeyTime.FromPercent(.5), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(2.5, KeyTime.FromPercent(.75), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1), new SineEase()));
        mirada.BeginAnimation(TranslateTransform.YProperty, a);
    }

    /// <summary>Niega con un pequeño temblor (error).</summary>
    public void Negar()
    {
        Gesto(900);
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(520) };
        foreach (var (v, p) in new[] { (-7.0, .15), (6.0, .35), (-4.0, .55), (2.0, .75), (0.0, 1.0) }) a.KeyFrames.Add(new EasingDoubleKeyFrame(v, KeyTime.FromPercent(p), new SineEase()));
        inclina.BeginAnimation(RotateTransform.AngleProperty, a);
    }

    /// <summary>Da una vuelta coqueta sobre sí mismo (la cara pasa de un lado al otro).</summary>
    public void Girar()
    {
        Gesto(1300);
        if (dormido) return;
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(1100) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-14, KeyTime.FromPercent(.25), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(14, KeyTime.FromPercent(.6), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1), new BackEase { Amplitude = .6 }));
        mirada.BeginAnimation(TranslateTransform.XProperty, a);
        var r = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(1100) };
        r.KeyFrames.Add(new EasingDoubleKeyFrame(-8, KeyTime.FromPercent(.25), new SineEase()));
        r.KeyFrames.Add(new EasingDoubleKeyFrame(8, KeyTime.FromPercent(.6), new SineEase()));
        r.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1), new BackEase()));
        inclina.BeginAnimation(RotateTransform.AngleProperty, r);
        Destellar();
    }

    public void Feliz(int ms)
    {
        if (dormido) return;
        felizI.Visibility = felizD.Visibility = Visibility.Visible;
        ojoIp.Opacity = ojoDp.Opacity = irisI.Opacity = irisD.Opacity = brilloI.Opacity = brilloD.Opacity = 0;
        var t = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(ms) };
        t.Tick += (_, _) => { t.Stop(); felizI.Visibility = felizD.Visibility = Visibility.Collapsed; ojoIp.Opacity = ojoDp.Opacity = irisI.Opacity = irisD.Opacity = brilloI.Opacity = brilloD.Opacity = 1; };
        t.Start();
    }

    /// <summary>Imagen del orbe elegido (para el ícono de la bandeja y de las ventanas).</summary>
    public static BitmapSource Imagen(int px)
    {
        var o = new Orbe();
        o.parpadeo.Stop(); o.gestos.Stop();
        foreach (var e in new UIElement[] { o.halo, o.luzA, o.luzB, o.chispa }) e.BeginAnimation(OpacityProperty, null);
        o.halo.Opacity = .9;
        var cont = new Grid { Width = px, Height = px, Children = { o } };
        cont.Measure(new Size(px, px)); cont.Arrange(new Rect(0, 0, px, px)); cont.UpdateLayout();
        var rtb = new RenderTargetBitmap(px, px, 96, 96, PixelFormats.Pbgra32);
        rtb.Render(cont);
        rtb.Freeze();
        vivos.RemoveAll(w => !w.TryGetTarget(out var x) || x == o);
        return rtb;
    }
}
