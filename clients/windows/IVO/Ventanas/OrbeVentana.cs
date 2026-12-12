using System;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Ventana del orbe: transparente, siempre encima, fuera de Alt+Tab. Clic abre el chat, arrastrar lo
/// mueve (se recuerda el lugar y la pantalla), clic derecho abre el menú.</summary>
public sealed class OrbeVentana : Window
{
    public Orbe Orbe { get; } = new();
    public event Action? Clic;
    public event Action? Movido;
    Point? inicio;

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
        ToolTip = "IVO · clic: abrir chat · arrastrar: mover · clic derecho: menú";
    }

    public void Tamano(double orbe, double pad)
    {
        Orbe.Width = Orbe.Height = orbe;
        Orbe.Margin = new Thickness(pad);
        Width = Height = orbe + 2 * pad;
    }
}
