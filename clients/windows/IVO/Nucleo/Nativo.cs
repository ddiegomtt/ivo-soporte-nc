using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;

namespace Ivo.Nucleo;

/// <summary>Llamadas a Windows: pantallas, cursor, posición en píxeles reales, atajos globales, energía.</summary>
public static class Nativo
{
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct MONITORINFOEX { public int cbSize; public RECT rcMonitor; public RECT rcWork; public uint dwFlags; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string szDevice; }

    delegate bool MonitorEnumProc(IntPtr hMon, IntPtr hdc, ref RECT r, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr hdc, IntPtr clip, MonitorEnumProc cb, IntPtr data);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr hMon, ref MONITORINFOEX mi);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(POINT pt, uint flags);
    [DllImport("shcore.dll")] static extern int GetDpiForMonitor(IntPtr hMon, int type, out uint dx, out uint dy);
    [DllImport("user32.dll")] public static extern bool GetCursorPos(out POINT p);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h, int idx);
    [DllImport("user32.dll")] static extern int SetWindowLong(IntPtr h, int idx, int val);
    [DllImport("user32.dll")] public static extern bool RegisterHotKey(IntPtr h, int id, uint mods, uint vk);
    [DllImport("user32.dll")] public static extern bool UnregisterHotKey(IntPtr h, int id);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint flags);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int attr, ref int val, int size);
    [DllImport("dwmapi.dll")] static extern int DwmExtendFrameIntoClientArea(IntPtr h, ref MARGINS m);
    [StructLayout(LayoutKind.Sequential)] struct MARGINS { public int L, R, T, B; }

    /// <summary>Vidrio del sistema (acrílico, Windows 11 22H2+) detrás de la ventana, con barra de título clara u oscura.</summary>
    public static void Vidrio(Window w, bool oscuro)
    {
        try
        {
            var h = Hwnd(w);
            if (HwndSource.FromHwnd(h) is { CompositionTarget: { } ct }) ct.BackgroundColor = System.Windows.Media.Colors.Transparent;
            int d = oscuro ? 1 : 0; DwmSetWindowAttribute(h, 20, ref d, 4);
            var m = new MARGINS { L = -1, R = -1, T = -1, B = -1 }; DwmExtendFrameIntoClientArea(h, ref m);
            int t = 3; DwmSetWindowAttribute(h, 38, ref t, 4);
            int esq = 2; DwmSetWindowAttribute(h, 33, ref esq, 4);   // esquinas redondeadas
        }
        catch { }
    }

    public sealed record Pantalla(string Nombre, RECT Area, RECT Trabajo, double Escala, bool Principal)
    {
        public bool Contiene(double x, double y) => x >= Area.Left && x < Area.Right && y >= Area.Top && y < Area.Bottom;
        public int Ancho => Area.Right - Area.Left;
        public int Alto => Area.Bottom - Area.Top;
    }

    static List<Pantalla>? pantallas;
    static long pantallasHasta;
    /// <summary>Pantallas conectadas (se consultan como mucho cada 2 s: el orbe pregunta varias veces por segundo).</summary>
    public static List<Pantalla> Pantallas()
    {
        var ahora = Environment.TickCount64;
        if (pantallas != null && ahora < pantallasHasta) return pantallas;
        pantallas = LeerPantallas(); pantallasHasta = ahora + 2000;
        return pantallas;
    }

    static List<Pantalla> LeerPantallas()
    {
        var l = new List<Pantalla>();
        EnumDisplayMonitors(IntPtr.Zero, IntPtr.Zero, (IntPtr h, IntPtr _, ref RECT __, IntPtr ___) =>
        {
            var mi = new MONITORINFOEX { cbSize = Marshal.SizeOf<MONITORINFOEX>() };
            if (GetMonitorInfo(h, ref mi))
            {
                double esc = 1;
                try { if (GetDpiForMonitor(h, 0, out var dx, out var _dy) == 0) esc = dx / 96.0; } catch { }
                l.Add(new Pantalla(mi.szDevice, mi.rcMonitor, mi.rcWork, esc, (mi.dwFlags & 1) != 0));
            }
            return true;
        }, IntPtr.Zero);
        return l;
    }

    public static Pantalla PantallaEn(double x, double y)
    {
        var l = Pantallas();
        return l.Find(p => p.Contiene(x, y)) ?? l.Find(p => p.Principal) ?? l[0];
    }

    public static (double X, double Y) Cursor() => GetCursorPos(out var p) ? (p.X, p.Y) : (0, 0);

    public static IntPtr Hwnd(Window w) => new WindowInteropHelper(w).EnsureHandle();

    const uint SWP_NOZORDER = 0x4, SWP_NOACTIVATE = 0x10;
    /// <summary>Mueve y dimensiona en píxeles físicos (no depende del DPI de la pantalla principal).</summary>
    public static void Colocar(Window w, double x, double y, double ancho, double alto) =>
        SetWindowPos(Hwnd(w), IntPtr.Zero, (int)Math.Round(x), (int)Math.Round(y), (int)Math.Round(ancho), (int)Math.Round(alto), SWP_NOZORDER | SWP_NOACTIVATE);

    public static RECT Rect(Window w) { GetWindowRect(Hwnd(w), out var r); return r; }

    const int GWL_EXSTYLE = -20, WS_EX_TOOLWINDOW = 0x80, WS_EX_NOACTIVATE = 0x08000000, WS_EX_APPWINDOW = 0x40000;
    /// <summary>Ventana flotante: no aparece en Alt+Tab ni en la barra de tareas y no roba el foco.</summary>
    public static void Flotante(Window w)
    {
        var h = Hwnd(w);
        SetWindowLong(h, GWL_EXSTYLE, (GetWindowLong(h, GWL_EXSTYLE) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) & ~WS_EX_APPWINDOW);
    }

    /// <summary>Mientras IVO corre, el PC no se suspende (la pantalla sí puede apagarse).</summary>
    public static void SinSuspension() => SetThreadExecutionState(0x80000000 | 0x00000001);
}

/// <summary>Atajos globales (Ctrl+Alt+J / Ctrl+Alt+K) con RegisterHotKey.</summary>
public sealed class Atajos : IDisposable
{
    const int WM_HOTKEY = 0x0312;
    const uint MOD_ALT = 1, MOD_CONTROL = 2, MOD_NOREPEAT = 0x4000;
    readonly HwndSource fuente;
    readonly Dictionary<int, Action> acciones = new();

    public Atajos()
    {
        fuente = new HwndSource(new HwndSourceParameters("IVO-atajos") { Width = 0, Height = 0, WindowStyle = 0 });
        fuente.AddHook(Hook);
    }

    public bool Registrar(int id, char tecla, Action a)
    {
        acciones[id] = a;
        return Nativo.RegisterHotKey(fuente.Handle, id, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, (uint)char.ToUpperInvariant(tecla));
    }

    IntPtr Hook(IntPtr h, int msg, IntPtr w, IntPtr l, ref bool handled)
    {
        if (msg == WM_HOTKEY && acciones.TryGetValue(w.ToInt32(), out var a)) { handled = true; a(); }
        return IntPtr.Zero;
    }

    public void Dispose()
    {
        foreach (var id in acciones.Keys) Nativo.UnregisterHotKey(fuente.Handle, id);
        fuente.Dispose();
    }
}
