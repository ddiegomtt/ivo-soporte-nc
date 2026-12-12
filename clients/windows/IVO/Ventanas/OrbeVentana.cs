using System;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Input;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using Microsoft.Win32;
using System.Windows.Media;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Ventana del orbe: transparente, siempre encima, fuera de Alt+Tab. Clic abre el chat, arrastrar lo
/// mueve (se recuerda el lugar y la pantalla), clic derecho abre el menú. Como AssistiveTouch, baja a una opacidad de
/// reposo tras unos segundos sin uso y vuelve al 100 % al acercar el cursor, con un aviso o al cambiar de estado.</summary>
public sealed class OrbeVentana : Window
{
    public Orbe Orbe { get; } = new();
    public event Action? Clic;
    public event Action? Movido;
    Point? inicio;
    /// <summary>Opacidad de reposo (AssistiveTouch usa 40 %).</summary>
    public const double OpacidadReposo = .5;
    DateTime activo = DateTime.Now;
    readonly DispatcherTimer reposo = new() { Interval = TimeSpan.FromSeconds(1) };

    public OrbeVentana()
    {
        Style = new Style(typeof(Window));   // sin el estilo Fluent de ventana (fondo Mica): solo lo que se dibuja
        WindowStyle = WindowStyle.None; AllowsTransparency = true; Background = Brushes.Transparent;
        ResizeMode = ResizeMode.NoResize; Topmost = true; ShowInTaskbar = false; ShowActivated = false; Title = "IVO";
        Content = Orbe;
        SourceInitialized += (_, _) => Nativo.Flotante(this);
        MouseLeftButtonDown += (_, e) => { inicio = e.GetPosition(this); CaptureMouse(); };
        MouseMove += (_, e) =>
        {
            if (inicio is not { } p || e.LeftButton != MouseButtonState.Pressed) return;
            var q = e.GetPosition(this);
            if (Math.Abs(q.X - p.X) + Math.Abs(q.Y - p.Y) < 5) return;
            inicio = null; ReleaseMouseCapture();
            try { DragMove(); } catch { }
            Movido?.Invoke();
        };
        MouseLeftButtonUp += (_, _) => { ReleaseMouseCapture(); if (inicio != null) { inicio = null; Clic?.Invoke(); } };
        ToolTip = "IVO. Clic para abrir el chat, arrastra para moverlo, clic derecho para el menú.";
        AutomationProperties.SetHelpText(this, "Clic para abrir el chat. Clic derecho para el menú.");
        Nombrar();
        Orbe.Cambio += () => { Nombrar(); if (Orbe.Estado != "idle" || Orbe.Pendientes > 0) Activar(); else activo = DateTime.Now; };
        MouseEnter += (_, _) => Activar();
        MouseMove += (_, _) => activo = DateTime.Now;
        reposo.Tick += (_, _) =>
        {
            bool libre = Orbe.Estado == "idle" && Orbe.Pendientes == 0 && !IsMouseOver;
            if (libre && !SinTransparencia() && (DateTime.Now - activo).TotalSeconds > 5 && destino > OpacidadReposo) Opacar(OpacidadReposo, 700);
        };
        Loaded += (_, _) => reposo.Start();
    }

    double destino = 1;
    void Opacar(double v, int ms)
    {
        destino = v;
        if (Orbe.Reducido) { BeginAnimation(OpacityProperty, null); Opacity = v; return; }
        BeginAnimation(OpacityProperty, new DoubleAnimation(v, new Duration(TimeSpan.FromMilliseconds(ms))) { EasingFunction = Resorte.Curva });
    }

    /// <summary>Vuelve a opacidad completa (cursor encima, aviso, estado distinto de reposo).</summary>
    public void Activar() { activo = DateTime.Now; if (destino < 1) Opacar(1, 220); }

    void Nombrar() { AutomationProperties.SetName(this, Orbe.Descripcion); AutomationProperties.SetName(Orbe, Orbe.Descripcion); }

    /// <summary>«Efectos de transparencia» apagado o tema de contraste: el orbe queda siempre opaco.</summary>
    static bool SinTransparencia()
    {
        if (SystemParameters.HighContrast) return true;
        try { return Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", 1) is int v && v == 0; }
        catch { return false; }
    }

    public void Tamano(double orbe, double pad)
    {
        Orbe.Width = Orbe.Height = orbe;
        Orbe.Margin = new Thickness(pad);
        Width = Height = orbe + 2 * pad;
    }
}
