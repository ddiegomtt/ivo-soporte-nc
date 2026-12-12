using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Shapes;
using System.Windows.Threading;

namespace Ivo.Ventanas;

/// <summary>El orbe de IVO dibujado con vectores de WPF (sin imágenes ni páginas): bola grafito, visor y ojos.
/// Estados: idle, thinking, attention, ok, error, respond. Vida: parpadea, mira, duerme, bosteza, salta, se alegra.</summary>
public sealed class Orbe : Viewbox
{
    readonly Canvas lienzo = new() { Width = 100, Height = 100, ClipToBounds = false };
    readonly Ellipse brillo, bola;
    readonly Canvas ojos = new();
    readonly Rectangle ojoI, ojoD;
    readonly Path felizI, felizD;
    readonly Canvas puntos = new();
    readonly TextBlock[] zz = new TextBlock[3];
    readonly TranslateTransform mirada = new(), salto = new();
    readonly ScaleTransform escalaOjos = new(1, 1, 50, 50), respira = new(1, 1, 50, 50);
    readonly DispatcherTimer parpadeo = new();
    readonly Random rnd = new();
    string estado = "idle";
    bool dormido;

    static readonly Color K1 = C("#3A3E4A"), K2 = C("#1B1D23"), K3 = C("#0B0B0E");
    static Color C(string h) => (Color)ColorConverter.ConvertFromString(h);

    public Orbe()
    {
        Stretch = Stretch.Uniform;
        Child = lienzo;
        brillo = new Ellipse { Width = 98, Height = 98, Effect = new BlurEffect { Radius = 10 } };
        Canvas.SetLeft(brillo, 1); Canvas.SetTop(brillo, 1);
        bola = new Ellipse
        {
            Width = 84, Height = 84, Stroke = new SolidColorBrush(Color.FromArgb(40, 255, 255, 255)), StrokeThickness = .8,
            Fill = new RadialGradientBrush(new GradientStopCollection { new(K1, 0), new(K2, .65), new(K3, 1) }) { GradientOrigin = new Point(.36, .3), Center = new Point(.45, .4), RadiusX = .65, RadiusY = .65 },
            Effect = new DropShadowEffect { BlurRadius = 10, ShadowDepth = 2, Opacity = .45, Direction = 270 },
        };
        Canvas.SetLeft(bola, 8); Canvas.SetTop(bola, 8);
        var visor = new Border { Width = 58, Height = 30, CornerRadius = new CornerRadius(15), Background = new SolidColorBrush(Color.FromArgb(225, 7, 8, 11)),
            BorderBrush = new SolidColorBrush(Color.FromArgb(30, 255, 255, 255)), BorderThickness = new Thickness(.6) };
        Canvas.SetLeft(visor, 21); Canvas.SetTop(visor, 36);
        ojoI = Ojo(37.5); ojoD = Ojo(53.5);
        felizI = Arco(36.5); felizD = Arco(52.5);
        ojos.Children.Add(ojoI); ojos.Children.Add(ojoD); ojos.Children.Add(felizI); ojos.Children.Add(felizD);
        ojos.RenderTransform = new TransformGroup { Children = { escalaOjos, mirada } };
        for (int i = 0; i < 3; i++)
        {
            var p = new Ellipse { Width = 6, Height = 6, Fill = Brushes.White, RenderTransform = new TranslateTransform() };
            Canvas.SetLeft(p, 38 + i * 9); Canvas.SetTop(p, 48);
            puntos.Children.Add(p);
        }
        puntos.Visibility = Visibility.Collapsed;
        var luz = new Ellipse { Width = 28, Height = 13, Fill = new SolidColorBrush(Color.FromArgb(40, 255, 255, 255)), RenderTransform = new RotateTransform(-24, 14, 6) };
        Canvas.SetLeft(luz, 24); Canvas.SetTop(luz, 18);
        for (int i = 0; i < 3; i++)
        {
            zz[i] = new TextBlock { Text = "z", FontWeight = FontWeights.Bold, FontSize = 20 - i * 5, Foreground = new SolidColorBrush(C("#D9DADC")), Opacity = 0,
                RenderTransform = new TranslateTransform(), Effect = new DropShadowEffect { BlurRadius = 4, ShadowDepth = 1, Opacity = .6 } };
            Canvas.SetLeft(zz[i], 78); Canvas.SetTop(zz[i], 6);
            lienzo.Children.Add(zz[i]);
        }
        var cuerpo = new Canvas { RenderTransform = new TransformGroup { Children = { respira, salto } } };
        foreach (var e in new UIElement[] { brillo, bola, visor, ojos, puntos, luz }) cuerpo.Children.Add(e);
        lienzo.Children.Insert(0, cuerpo);
        Pintar();
        Respirar();
        parpadeo.Tick += (_, _) => { Parpadear(); parpadeo.Interval = TimeSpan.FromSeconds(2.5 + rnd.NextDouble() * 4); };
        parpadeo.Interval = TimeSpan.FromSeconds(3);
        parpadeo.Start();
    }

    static Rectangle Ojo(double x)
    {
        var r = new Rectangle { Width = 9, Height = 15, RadiusX = 4.5, RadiusY = 4.5, Effect = new DropShadowEffect { BlurRadius = 6, ShadowDepth = 0, Opacity = .8 } };
        Canvas.SetLeft(r, x); Canvas.SetTop(r, 43.5);
        return r;
    }

    static Path Arco(double x)
    {
        var p = new Path { Data = Geometry.Parse("M0,7 Q5.5,-1 11,7"), StrokeThickness = 3, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round, Visibility = Visibility.Collapsed };
        Canvas.SetLeft(p, x); Canvas.SetTop(p, 46);
        return p;
    }

    public string Estado { get => estado; set { estado = value; Pintar(); } }

    void Pintar()
    {
        var (ojo, halo) = estado switch
        {
            "attention" => (C("#FFC46B"), C("#FFC46B")),
            "ok" => (C("#7EDDAE"), C("#4A8F6E")),
            "error" => (C("#F08B78"), C("#E5735F")),
            "thinking" => (C("#C9CBD0"), C("#6E717A")),
            "respond" => (C("#E7DCCB"), C("#7A746B")),
            _ => (C("#E4E5E8"), C("#8D9099")),
        };
        var b = new SolidColorBrush(ojo);
        ojoI.Fill = ojoD.Fill = b; felizI.Stroke = felizD.Stroke = b;
        ((DropShadowEffect)ojoI.Effect).Color = ((DropShadowEffect)ojoD.Effect).Color = ojo;
        brillo.Fill = new RadialGradientBrush(Color.FromArgb(estado == "attention" ? (byte)150 : (byte)90, halo.R, halo.G, halo.B), Colors.Transparent);
        foreach (Ellipse p in puntos.Children) p.Fill = b;
        bool pensando = estado == "thinking";
        puntos.Visibility = pensando ? Visibility.Visible : Visibility.Collapsed;
        ojos.Visibility = pensando ? Visibility.Collapsed : Visibility.Visible;
        if (pensando) AnimarPuntos();
        if (estado == "ok") Feliz(1600);
    }

    void AnimarPuntos()
    {
        int i = 0;
        foreach (Ellipse p in puntos.Children)
        {
            var a = new DoubleAnimationUsingKeyFrames { RepeatBehavior = RepeatBehavior.Forever, BeginTime = TimeSpan.FromMilliseconds(150 * i++), Duration = TimeSpan.FromSeconds(1.2) };
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(0)));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(-4, KeyTime.FromPercent(.4), new SineEase()));
            a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(.8), new SineEase()));
            ((TranslateTransform)p.RenderTransform).BeginAnimation(TranslateTransform.YProperty, a);
        }
    }

    void Respirar()
    {
        var a = new DoubleAnimation(1, 1.025, TimeSpan.FromSeconds(dormido ? 2.4 : 1.8)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() };
        respira.BeginAnimation(ScaleTransform.ScaleXProperty, a);
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    void Parpadear()
    {
        if (dormido || estado == "thinking") return;
        var a = new DoubleAnimation(1, .1, TimeSpan.FromMilliseconds(80)) { AutoReverse = true };
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, a);
    }

    /// <summary>Mira hacia el cursor (dx, dy relativos al centro del orbe, en píxeles).</summary>
    public void Mirar(double dx, double dy, bool siguiendo)
    {
        double dist = Math.Max(1, Math.Sqrt(dx * dx + dy * dy)), k = siguiendo && !dormido ? 6 * Math.Min(1, dist / 260) : 0;
        var d = new Duration(TimeSpan.FromMilliseconds(220));
        mirada.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(dx / dist * k, d) { EasingFunction = new QuadraticEase() });
        mirada.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(dy / dist * k * .7, d) { EasingFunction = new QuadraticEase() });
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
            Mirar(0, 0, false); Respirar();
            for (int i = 0; i < 3; i++)
            {
                var tr = (TranslateTransform)zz[i].RenderTransform;
                var dur = TimeSpan.FromSeconds(3.6); var ini = TimeSpan.FromSeconds(1.2 * i);
                zz[i].BeginAnimation(OpacityProperty, new DoubleAnimationUsingKeyFrames { BeginTime = ini, Duration = dur, RepeatBehavior = RepeatBehavior.Forever,
                    KeyFrames = { new LinearDoubleKeyFrame(0, KeyTime.FromPercent(0)), new LinearDoubleKeyFrame(.9, KeyTime.FromPercent(.2)), new LinearDoubleKeyFrame(0, KeyTime.FromPercent(1)) } });
                tr.BeginAnimation(TranslateTransform.XProperty, new DoubleAnimation(0, 10, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
                tr.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(0, -18, dur) { BeginTime = ini, RepeatBehavior = RepeatBehavior.Forever });
            }
        };
        t.Start();
    }

    public void Despertar(bool conGesto = true)
    {
        if (!dormido) return;
        dormido = false;
        foreach (var z in zz) { z.BeginAnimation(OpacityProperty, null); z.Opacity = 0; }
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(1, TimeSpan.FromMilliseconds(260)) { EasingFunction = new BackEase { Amplitude = .5 } });
        Respirar();
        if (conGesto) Saltar();
    }

    public void Bostezar()
    {
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromSeconds(1.6) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(1.07, KeyTime.FromPercent(.35), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(.98, KeyTime.FromPercent(.7), new SineEase()));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(1, KeyTime.FromPercent(1), new SineEase()));
        respira.BeginAnimation(ScaleTransform.ScaleYProperty, a);
        escalaOjos.BeginAnimation(ScaleTransform.ScaleYProperty, new DoubleAnimation(.35, TimeSpan.FromMilliseconds(400)) { AutoReverse = !dormido });
    }

    public void Saltar()
    {
        var a = new DoubleAnimationUsingKeyFrames { Duration = TimeSpan.FromMilliseconds(700) };
        a.KeyFrames.Add(new EasingDoubleKeyFrame(-12, KeyTime.FromPercent(.4), new QuadraticEase { EasingMode = EasingMode.EaseOut }));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(2, KeyTime.FromPercent(.75), new QuadraticEase { EasingMode = EasingMode.EaseIn }));
        a.KeyFrames.Add(new EasingDoubleKeyFrame(0, KeyTime.FromPercent(1)));
        salto.BeginAnimation(TranslateTransform.YProperty, a);
    }

    public void Feliz(int ms)
    {
        if (dormido) return;
        felizI.Visibility = felizD.Visibility = Visibility.Visible;
        ojoI.Visibility = ojoD.Visibility = Visibility.Collapsed;
        var t = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(ms) };
        t.Tick += (_, _) => { t.Stop(); felizI.Visibility = felizD.Visibility = Visibility.Collapsed; ojoI.Visibility = ojoD.Visibility = Visibility.Visible; };
        t.Start();
    }
}
