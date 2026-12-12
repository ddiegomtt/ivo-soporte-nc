using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Windows.Threading;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Panel: ventana de programa al estilo de las apps de macOS (Recordatorios / Calendario). Reúne los
/// pendientes con su antigüedad, la agenda, los equipos por asignar y lo que espera aprobación.</summary>
public sealed class PanelVentana : Window
{
    readonly App app;
    JsonNode? datos;
    string vista = "hoy", filtro = "todos";
    string? casoAbierto;
    DateTime? actualizado;
    readonly Dictionary<string, (Border tile, TextBlock num, TextBlock txt, string color)> tiles = new();
    readonly Dictionary<string, ListBoxItem> items = new();
    readonly ListBox listas = new() { BorderThickness = new Thickness(0), Background = Brushes.Transparent, Margin = new Thickness(0, 6, 0, 0) };
    readonly TextBlock titulo = new() { Style = (Style)Application.Current.Resources["Titulo"], Margin = new Thickness(0) };
    readonly TextBlock subtitulo = Ui.Texto("", 12.5, null, "Tenue", false);
    readonly ContentControl filtros = new();
    readonly StackPanel cuerpo = new() { Margin = new Thickness(28, 6, 28, 28), MaxWidth = 900, HorizontalAlignment = HorizontalAlignment.Stretch };
    readonly ScrollViewer desliz = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    readonly TextBlock pieLateral = Ui.Texto("", 11.5, null, "Tenue", false);
    readonly DispatcherTimer reloj = new() { Interval = TimeSpan.FromSeconds(60) };

    static readonly Dictionary<string, string> Etiquetas = new()
    {
        ["ticket"] = "Ticket", ["cuenta"] = "Cuenta", ["cambio"] = "Cambio", ["asignacion"] = "Asignación", ["devolucion"] = "Devolución",
        ["prestamo"] = "Préstamo", ["baja"] = "Baja", ["respuesta"] = "Respuesta", ["otro"] = "Otro", ["ticket_respaldo"] = "Ticket de respaldo",
    };
    static readonly Dictionary<string, string> Estados = new() { ["nuevo"] = "Nuevo", ["en_curso"] = "En curso", ["esperando"] = "Esperando" };
    static readonly CultureInfo Es = new("es-CL");

    public PanelVentana(App app)
    {
        this.app = app;
        Title = "Panel de IVO"; Width = 1080; Height = 720; MinWidth = 820; MinHeight = 520;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Ui.Ventana(this);
        var g = new Grid();
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(260) });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.Children.Add(Lateral());
        var der = new DockPanel();
        var cab = new DockPanel { Margin = new Thickness(28, 22, 24, 12) };
        var acciones = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Top };
        acciones.Children.Add(filtros);
        acciones.Children.Add(Ui.Icono("\uE72C", "Actualizar", () => _ = Cargar()));
        acciones.Children.Add(Ui.Icono("\uE8BD", "Abrir el chat", () => app.AbrirChat(false)));
        DockPanel.SetDock(acciones, Dock.Right); cab.Children.Add(acciones);
        cab.Children.Add(Ui.Pila(titulo, subtitulo));
        DockPanel.SetDock(cab, Dock.Top); der.Children.Add(cab);
        desliz.Content = cuerpo;
        der.Children.Add(desliz);
        Grid.SetColumn(der, 1); g.Children.Add(der);
        Content = g;
        reloj.Tick += async (_, _) => { if (IsVisible && WindowState != WindowState.Minimized) await Cargar(); };
        reloj.Start();
        Closed += (_, _) => reloj.Stop();
        Loaded += async (_, _) => await Cargar();
    }

    // ---------------- barra lateral (como Recordatorios de macOS) ----------------
    UIElement Lateral()
    {
        var d = new DockPanel { Margin = new Thickness(12, 16, 12, 12) };
        var grilla = new UniformGrid { Columns = 2, Margin = new Thickness(0, 0, 0, 8) };
        grilla.Children.Add(Tile("hoy", "Hoy", "\uE8D1", "Acento"));
        grilla.Children.Add(Tile("pendientes", "Pendientes", "\uE8FD", "Ojo"));
        grilla.Children.Add(Tile("aprobar", "Por aprobar", "\uE8FB", "Mal"));
        grilla.Children.Add(Tile("asignar", "Por asignar", "\uE7F8", "Bien"));
        DockPanel.SetDock(grilla, Dock.Top); d.Children.Add(grilla);
        var pie = new DockPanel { Margin = new Thickness(4, 8, 0, 0) };
        pie.Children.Add(pieLateral);
        DockPanel.SetDock(pie, Dock.Bottom); d.Children.Add(pie);
        var cab = Ui.Texto("Mis listas", 11.5, FontWeights.SemiBold, "Tenue", false); cab.Margin = new Thickness(8, 10, 0, 0);
        DockPanel.SetDock(cab, Dock.Top); d.Children.Add(cab);
        var estilo = (Style)Application.Current.Resources["ItemLateral"];
        foreach (var (id, t, gl, col) in new[] { ("correos", "Correos", "\uE715", "Acento"), ("agenda", "Agenda", "\uE787", "Mal"), ("tiempos", "Tiempos", "\uE823", "Indigo") })
        {
            var sp = new DockPanel();
            var n = new TextBlock { FontSize = 12.5, Opacity = .7, VerticalAlignment = VerticalAlignment.Center };
            DockPanel.SetDock(n, Dock.Right); sp.Children.Add(n);
            var izq = new StackPanel { Orientation = Orientation.Horizontal };
            izq.Children.Add(Ui.Circulo(gl, col, 24));
            izq.Children.Add(new TextBlock { Text = t, Margin = new Thickness(9, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center });
            sp.Children.Add(izq);
            var it = new ListBoxItem { Content = sp, Tag = id, Style = estilo };
            items[id] = it; listas.Items.Add(it);
        }
        listas.SelectionChanged += (_, _) => { if (listas.SelectedItem is ListBoxItem li) Ir((string)li.Tag); };
        d.Children.Add(listas);
        var b = new Border { Child = d, BorderThickness = new Thickness(0, 0, 1, 0) };
        b.SetResourceReference(Border.BackgroundProperty, "Lateral");
        b.SetResourceReference(Border.BorderBrushProperty, "Linea");
        return b;
    }

    Border Tile(string id, string texto, string glifo, string color)
    {
        var g = new Grid();
        g.RowDefinitions.Add(new RowDefinition()); g.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        var c = Ui.Circulo(glifo, color, 28); c.HorizontalAlignment = HorizontalAlignment.Left;
        g.Children.Add(c);
        var num = new TextBlock { FontSize = 22, FontWeight = FontWeights.Bold, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Top, Text = "–" };
        num.SetResourceReference(TextBlock.ForegroundProperty, "Tinta");
        g.Children.Add(num);
        var t = Ui.Texto(texto, 13, FontWeights.SemiBold, "Tenue", false); t.Margin = new Thickness(2, 8, 0, 0);
        Grid.SetRow(t, 1); g.Children.Add(t);
        var b = new Border { Child = g, CornerRadius = new CornerRadius(11), Padding = new Thickness(9, 8, 10, 8), Margin = new Thickness(3), Cursor = Cursors.Hand, MinHeight = 74 };
        b.SetResourceReference(Border.BackgroundProperty, "Tarjeta");
        b.MouseLeftButtonUp += (_, _) => Ir(id);
        tiles[id] = (b, num, t, color);
        return b;
    }

    void MarcarSeleccion()
    {
        foreach (var (id, (tile, num, txt, color)) in tiles)
        {
            bool sel = id == vista;
            tile.SetResourceReference(Border.BackgroundProperty, sel ? color : "Tarjeta");
            if (sel) { num.Foreground = Brushes.White; txt.Foreground = Brushes.White; }
            else { num.SetResourceReference(TextBlock.ForegroundProperty, "Tinta"); txt.SetResourceReference(TextBlock.ForegroundProperty, "Tenue"); }
        }
        listas.SelectedItem = items.GetValueOrDefault(vista);
    }

    public void Ir(string v, string? caso = null)
    {
        if (v == "casos") v = "pendientes";
        if (v == "correos" && caso != null)
        {   // desde el chat: «cuando|texto|carpeta» de la misma búsqueda
            var p = caso.Split('|');
            corCuando = p.ElementAtOrDefault(0) ?? ""; corTexto = p.ElementAtOrDefault(1) ?? ""; corCarpeta = p.ElementAtOrDefault(2) is { Length: > 0 } c ? c : "todos";
            correos = null; caso = null;
        }
        casoAbierto = caso ?? (v == vista ? casoAbierto : null);
        vista = v;
        MarcarSeleccion();
        Pintar();
    }

    public async Task Cargar()
    {
        try
        {
            datos = await app.Api.Get("/v1/panel");
            actualizado = DateTime.Now;
            pieLateral.Text = "Actualizado " + actualizado.Value.ToString("HH:mm");
        }
        catch (Exception ex) { pieLateral.Text = "Sin conexión: " + ex.Message; }
        Contadores();
        Pintar();
    }

    void Contadores()
    {
        if (datos == null) return;
        var t = datos["tiempos"];
        tiles["hoy"].num.Text = Hoy().Count.ToString();
        tiles["pendientes"].num.Text = t.I("abiertos").ToString();
        tiles["aprobar"].num.Text = datos.A("aprobar").Count.ToString();
        tiles["asignar"].num.Text = (datos["por_asignar"].A("casos").Count).ToString();
        var nAgenda = datos["agenda"].A("eventos").Count + datos["agenda"].A("recordatorios").Count;
        if (((DockPanel)items["agenda"].Content).Children[0] is TextBlock n) n.Text = nAgenda > 0 ? nAgenda.ToString() : "";
        if (((DockPanel)items["tiempos"].Content).Children[0] is TextBlock m) m.Text = t.I("mas_48h") > 0 ? t.I("mas_48h") + " atrasados" : "";
        app.Dispatcher.BeginInvoke(() => _ = app.RefrescarContadores());
    }

    // ---------------- pintado de vistas ----------------
    void Pintar()
    {
        cuerpo.Children.Clear();
        filtros.Content = null;
        if (datos == null) { titulo.Text = "Panel"; subtitulo.Text = "Cargando…"; return; }
        switch (vista)
        {
            case "pendientes": VistaPendientes(); break;
            case "aprobar": VistaAprobar(); break;
            case "asignar": VistaAsignar(); break;
            case "agenda": VistaAgenda(); break;
            case "tiempos": VistaTiempos(); break;
            case "correos": VistaCorreos(); break;
            default: VistaHoy(); break;
        }
        Ui.Entrar(cuerpo, 6);
    }

    List<(DateTime cuando, bool conHora, string texto, string detalle, string? recId)> Items()
    {
        var l = new List<(DateTime, bool, string, string, string?)>();
        if (datos == null) return l;
        foreach (var e in datos["agenda"].A("eventos"))
        {
            if (!DateTime.TryParse(e.S("fecha"), out var f)) continue;
            var h = e.S("hora"); bool conHora = TimeSpan.TryParse(h, out var ts);
            l.Add((conHora ? f + ts : f, conHora, e.S("titulo"), "Evento" + (e.S("usuario").Length > 0 ? " · " + e.S("usuario").Split('@')[0] : ""), null));
        }
        foreach (var r in datos["agenda"].A("recordatorios"))
            if (DateTimeOffset.TryParse(r.S("cuando"), out var c)) l.Add((c.LocalDateTime, true, r.S("texto"), "Recordatorio", r.S("id")));
        return l.OrderBy(x => x.Item1).ToList();
    }

    List<(DateTime cuando, bool conHora, string texto, string detalle, string? recId)> Hoy() =>
        Items().Where(x => x.cuando.Date <= DateTime.Today).ToList();

    void Encabezado(string t, string sub) { titulo.Text = t; subtitulo.Text = sub; }

    void VistaHoy()
    {
        var t = datos!["tiempos"];
        Encabezado("Hoy", DateTime.Now.ToString("dddd d 'de' MMMM", Es) is var d ? char.ToUpper(d[0]) + d[1..] : "");
        var stats = new UniformGrid { Columns = 4, Margin = new Thickness(-4, 0, -4, 10) };
        stats.Children.Add(Stat(t.I("abiertos"), "Abiertos", "Acento", () => Ir("pendientes")));
        stats.Children.Add(Stat(t.I("urgentes"), "Urgentes", "Mal", () => { filtro = "urgentes"; Ir("pendientes"); }));
        stats.Children.Add(Stat(t.I("mas_48h"), "Más de 48 h", "Ojo", () => Ir("tiempos")));
        stats.Children.Add(Stat(t.I("hechos_hoy"), "Hechos hoy", "Bien", () => Ir("tiempos")));
        cuerpo.Children.Add(stats);
        var proximos = Items().Where(x => x.cuando.Date <= DateTime.Today.AddDays(1)).ToList();
        cuerpo.Children.Add(Ui.Bloque("Agenda de hoy y mañana", null, proximos.Count == 0 ? [Vacio("Nada agendado.")] : proximos.Select(FilaAgenda).ToArray()));
        var aprobar = datos.A("aprobar");
        if (aprobar.Count > 0)
            cuerpo.Children.Add(Ui.Bloque("Esperan tu aprobación", null, aprobar.Take(3).Select(s => FilaSolicitud(s!)).ToArray()));
        var viejos = datos.A("pendientes").OrderByDescending(c => c.D("horas")).Take(5).ToList();
        cuerpo.Children.Add(Ui.Bloque("Lo más antiguo", viejos.Count > 0 ? "Ordenado por tiempo abierto." : null,
            viejos.Count == 0 ? [Vacio("No hay pendientes. Buen trabajo.")] : viejos.Select(c => FilaCaso(c!)).ToArray()));
    }

    Border Stat(int n, string texto, string color, Action alClic)
    {
        var sp = new StackPanel();
        var num = new TextBlock { Text = n.ToString(), FontSize = 30, FontWeight = FontWeights.Bold, FontFamily = (FontFamily)Application.Current.Resources["LetraTitulo"] };
        num.SetResourceReference(TextBlock.ForegroundProperty, color);
        sp.Children.Add(num);
        sp.Children.Add(Ui.Texto(texto, 12.5, FontWeights.SemiBold, "Tenue", false));
        var b = Ui.Tarjeta(sp, 14); b.Margin = new Thickness(4); b.Cursor = Cursors.Hand; b.CornerRadius = new CornerRadius(12);
        b.MouseLeftButtonUp += (_, _) => alClic();
        return b;
    }

    static UIElement Vacio(string t) { var n = Ui.Nota(t); n.Margin = new Thickness(14, 11, 14, 11); return n; }

    void VistaPendientes()
    {
        var todos = datos!.A("pendientes").Select(c => c!).ToList();
        var lista = filtro switch
        {
            "mios" => todos.Where(c => string.Equals(c.S("asignado_a"), app.Usuario, StringComparison.OrdinalIgnoreCase)).ToList(),
            "sin" => todos.Where(c => c.S("asignado_a").Length == 0).ToList(),
            "urgentes" => todos.Where(c => c.S("prioridad") is "urgente" or "alta").ToList(),
            _ => todos,
        };
        Encabezado("Pendientes", $"{todos.Count} abiertos · {datos!["tiempos"].I("mas_48h")} con más de 48 h");
        var seg = Ui.Opciones([("todos", "Todos"), ("mios", "Míos"), ("sin", "Sin asignar"), ("urgentes", "Urgentes")], filtro, v => { filtro = v; Pintar(); });
        seg.Margin = new Thickness(0, 2, 8, 0);
        filtros.Content = seg;
        if (lista.Count == 0) { cuerpo.Children.Add(Ui.Grupo(Vacio("Nada por aquí."))); return; }
        foreach (var grupo in lista.GroupBy(c => c.S("estado")).OrderBy(g => Array.IndexOf(new[] { "nuevo", "en_curso", "esperando" }, g.Key)))
            cuerpo.Children.Add(Ui.Bloque(Estados.GetValueOrDefault(grupo.Key, grupo.Key) + $"  ({grupo.Count()})", null, grupo.Select(FilaCaso).ToArray()));
    }

    /// <summary>Fila de pendiente: círculo para completar (como Recordatorios), título, detalle, prioridad y antigüedad.</summary>
    UIElement FilaCaso(JsonNode c)
    {
        string id = c.S("id");
        var sp = new StackPanel();
        var g = new Grid { Margin = new Thickness(12, 9, 14, 9), Background = Brushes.Transparent, Cursor = Cursors.Hand };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var anillo = new Ellipse { Width = 19, Height = 19, StrokeThickness = 1.5, Fill = Brushes.Transparent, Cursor = Cursors.Hand, VerticalAlignment = VerticalAlignment.Top, Margin = new Thickness(0, 1, 12, 0), ToolTip = "Marcar como hecho" };
        anillo.SetResourceReference(Shape.StrokeProperty, "Tenue");
        anillo.MouseEnter += (_, _) => anillo.SetResourceReference(Shape.StrokeProperty, "Acento");
        anillo.MouseLeave += (_, _) => anillo.SetResourceReference(Shape.StrokeProperty, "Tenue");
        anillo.MouseLeftButtonUp += async (_, e) =>
        {
            e.Handled = true;
            anillo.SetResourceReference(Shape.FillProperty, "Acento");
            await Accion(() => app.Api.Patch("/v1/casos/" + id, new { estado = "hecho" }), "ok");
        };
        g.Children.Add(anillo);
        var txt = new StackPanel();
        txt.Children.Add(Ui.Texto(c.S("titulo"), 13.5, FontWeights.Medium));
        var partes = new List<string> { Etiquetas.GetValueOrDefault(c.S("tipo"), c.S("tipo")) };
        if (c.S("solicitante").Length > 0) partes.Add(c.S("solicitante"));
        partes.Add(c.S("asignado_a").Length > 0 ? c.S("asignado_a").Split('@')[0] : "sin asignar");
        if (c.S("ticket_ref").Length > 0) partes.Add("Aranda " + c.S("ticket_ref"));
        txt.Children.Add(Ui.Nota(string.Join(" · ", partes)));
        Grid.SetColumn(txt, 1); g.Children.Add(txt);
        var der = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Top };
        if (c.S("prioridad") is "urgente" or "alta") { var f = Ui.Glifo("\uE7C1", 12, c.S("prioridad") == "urgente" ? "Mal" : "Ojo"); f.Margin = new Thickness(0, 2, 8, 0); f.ToolTip = "Prioridad " + c.S("prioridad"); der.Children.Add(f); }
        der.Children.Add(Edad(c.D("horas", -1) < 0 ? null : c.D("horas")));
        Grid.SetColumn(der, 2); g.Children.Add(der);
        sp.Children.Add(g);
        var detalle = new StackPanel { Margin = new Thickness(43, 0, 14, 12), Visibility = Visibility.Collapsed };
        sp.Children.Add(detalle);
        g.MouseLeftButtonUp += async (_, _) =>
        {
            bool abrir = detalle.Visibility != Visibility.Visible;
            detalle.Visibility = abrir ? Visibility.Visible : Visibility.Collapsed;
            casoAbierto = abrir ? id : null;
            if (abrir) await Detalle(detalle, id);
        };
        if (casoAbierto == id) { detalle.Visibility = Visibility.Visible; _ = Detalle(detalle, id); Dispatcher.BeginInvoke(() => sp.BringIntoView(), DispatcherPriority.Loaded); }
        return sp;
    }

    static Border Edad(double? horas)
    {
        var col = Ui.ColorEdad(horas);
        var t = Ui.Texto(Ui.Hace(horas), 11.5, FontWeights.SemiBold, col, false);
        return new Border { Child = t, CornerRadius = new CornerRadius(7), Padding = new Thickness(7, 1, 7, 2), Background = new SolidColorBrush(Color.FromArgb(0x22, 0x80, 0x80, 0x80)), ToolTip = "Tiempo abierto" };
    }

    async Task Detalle(StackPanel d, string id)
    {
        d.Children.Clear();
        Task P(object b) => app.Api.Patch("/v1/casos/" + id, b);
        var fila = new WrapPanel();
        foreach (var b in new[]
        {
            Ui.Pildora("Lo tomo", () => _ = Accion(() => P(new { estado = "en_curso", asignado_a = app.Usuario }))),
            Ui.Pildora("En espera", () => _ = Accion(() => P(new { estado = "esperando" }))),
            Ui.Pildora("Hecho", () => _ = Accion(() => P(new { estado = "hecho" }), "ok")),
            Ui.Pildora("Ticket de respaldo", () => _ = Accion(async () =>
            {
                var r = await app.Api.Post($"/v1/casos/{id}/ticket-respaldo");
                var h = r.S("payload_hash");
                Dialogo.Mostrar(this, "Ticket de respaldo", $"{r.S("id")}  ·  hash {h[..Math.Min(8, h.Length)]}", "Queda en «Por aprobar». Nada se ejecuta sin tu aprobación.");
            })),
            Ui.Pildora("Nota", () => { var n = Dialogo.Pedir(this, "Nota", "Nota para el registro del caso"); if (!string.IsNullOrWhiteSpace(n)) _ = Accion(() => P(new { nota = n })); }),
            Ui.Pildora("Descartar", () => { if (Dialogo.Confirmar(this, "¿Descartar este caso? Sale de pendientes.", "Descartar", "Descartar")) _ = Accion(() => P(new { estado = "descartado" })); }),
        }) { b.Margin = new Thickness(0, 0, 6, 6); fila.Children.Add(b); }
        d.Children.Add(fila);
        try
        {
            var c = await app.Api.Get("/v1/casos/" + id);
            if (c.S("detalle").Length > 0) { var x = Ui.Texto(c.S("detalle"), 12.5, null, "Tinta"); x.Margin = new Thickness(0, 6, 0, 6); x.MaxHeight = 120; x.TextTrimming = TextTrimming.CharacterEllipsis; d.Children.Add(x); }
            foreach (var e in c.A("eventos").TakeLast(6).Reverse())
                d.Children.Add(Ui.Nota($"{Corto(e.S("ts"))} · {e.S("usuario").Split('@')[0]} · {e.S("tipo")} {e.S("detalle")}".Trim()));
        }
        catch (Exception ex) { d.Children.Add(Ui.Nota(ex.Message)); }
    }

    static string Corto(string ts) => DateTime.TryParse(ts, out var d) ? (d.Kind == DateTimeKind.Unspecified ? DateTime.SpecifyKind(d, DateTimeKind.Utc).ToLocalTime() : d).ToString("dd-MM HH:mm") : ts;

    async Task Accion(Func<Task> f, string? sonido = null)
    {
        try { await f(); if (sonido != null) Sonidos.Tocar(sonido); await Cargar(); }
        catch (Exception ex) { Sonidos.Tocar("error"); subtitulo.Text = ex.Message; }
    }

    // ---------------- por aprobar ----------------
    void VistaAprobar()
    {
        var l = datos!.A("aprobar");
        Encabezado("Por aprobar", "Nada se ejecuta sin tu aprobación. Para aprobar confirmas los 8 primeros caracteres del hash.");
        cuerpo.Children.Add(l.Count == 0 ? Ui.Grupo(Vacio("No hay solicitudes pendientes.")) : Ui.Grupo(l.Select(s => FilaSolicitud(s!)).ToArray()));
    }

    UIElement FilaSolicitud(JsonNode s)
    {
        var id = s.S("id"); var hash = s.S("payload_hash"); var h8 = hash[..Math.Min(8, hash.Length)];
        var g = new Grid { Margin = new Thickness(12, 10, 14, 10) };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var ic = Ui.Circulo("\uE8FB", "Mal", 26); ic.Margin = new Thickness(0, 0, 12, 0); ic.VerticalAlignment = VerticalAlignment.Top;
        g.Children.Add(ic);
        var t = Ui.Pila(Ui.Texto($"{Etiquetas.GetValueOrDefault(s.S("accion"), s.S("accion"))} · {s.S("solicitante")}", 13.5, FontWeights.Medium),
                        Ui.Nota($"{id} · {Ui.Hace(s.D("horas"))} · hash {h8}"));
        Grid.SetColumn(t, 1); g.Children.Add(t);
        var b = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        var rechazar = Ui.Boton("Rechazar", () =>
        {
            var m = Dialogo.Pedir(this, "Rechazar solicitud", "Motivo del rechazo");
            if (m != null) _ = Accion(() => app.Api.Post($"/v1/solicitudes/{id}/decision", new { aprobar = false, hash_prefix = h8, motivo = m }));
        });
        var aprobar = Ui.Boton("Aprobar", () =>
        {
            var x = Dialogo.Pedir(this, "Aprobar solicitud", $"Escribe los 8 primeros caracteres del hash para confirmar ({h8}).", "", false, "Aprobar");
            if (!string.IsNullOrWhiteSpace(x)) _ = Accion(() => app.Api.Post($"/v1/solicitudes/{id}/decision", new { aprobar = true, hash_prefix = x.Trim() }), "ok");
        }, true);
        rechazar.Margin = aprobar.Margin = new Thickness(6, 0, 0, 0);
        b.Children.Add(rechazar); b.Children.Add(aprobar);
        Grid.SetColumn(b, 2); g.Children.Add(b);
        return g;
    }

    // ---------------- por asignar ----------------
    void VistaAsignar()
    {
        var pa = datos!["por_asignar"];
        var casos = pa.A("casos");
        Encabezado("Por asignar", $"{casos.Count} entregas pendientes · {pa.I("equipos_total")} equipos disponibles en inventario");
        cuerpo.Children.Add(Ui.Bloque("Entregas, préstamos y cambios", null, casos.Count == 0 ? [Vacio("Nada por entregar.")] : casos.Select(c => FilaCaso(c!)).ToArray()));
        var eq = pa.A("equipos");
        var filas = eq.Select(e =>
        {
            var af = e.S("af");
            var copiar = Ui.Pildora("Copiar", () => { Clipboard.SetText(af.Length > 0 ? af : e.S("serie")); subtitulo.Text = "Copiado " + (af.Length > 0 ? af : e.S("serie")); });
            var sub = string.Join(" · ", new[] { e.S("serie"), e.S("estado"), e.S("ubicacion"), e.S("sede") }.Where(x => x.Length > 0));
            return (UIElement)Ui.Ajuste($"{(af.Length > 0 ? af : "sin código")}  {e.S("marca")} {e.S("modelo")}".Trim(), sub, copiar, "\uE7F8", "Gris");
        }).ToArray();
        cuerpo.Children.Add(Ui.Bloque($"Equipos disponibles ({pa.I("equipos_total")})",
            "Según el inventario: estado Disponible, Bodega, Stock o Sin asignar. Se actualiza al importar el Excel desde el chat.",
            filas.Length == 0 ? [Vacio("El inventario no tiene equipos marcados como disponibles.")] : filas));
    }

    // ---------------- correos (Outlook del usuario, agrupados por tipo) ----------------
    JsonNode? correos;
    string corCuando = "esta semana", corTexto = "", corCarpeta = "todos";
    bool buscandoCorreos;

    async Task BuscarCorreos()
    {
        if (buscandoCorreos) return;
        buscandoCorreos = true; correos = null; Pintar();
        try
        {
            correos = await app.Api.Get($"/v1/correos/resumen?cuando={Uri.EscapeDataString(corCuando)}&texto={Uri.EscapeDataString(corTexto)}&carpeta={corCarpeta}");
        }
        catch (Exception ex) { correos = new JsonObject { ["error"] = ex.Message }; }
        finally { buscandoCorreos = false; }
        if (vista == "correos") Pintar();
    }

    static readonly Dictionary<string, (string Glifo, string Color)> TiposCorreo = new()
    {
        ["asignacion"] = ("\uE7F8", "Bien"), ["devolucion"] = ("\uE7A7", "Bien"), ["cambio"] = ("\uE8AB", "Indigo"),
        ["prestamo"] = ("\uE823", "Celeste"), ["cuenta"] = ("\uE77B", "Rosa"), ["baja"] = ("\uE7BA", "Mal"),
        ["ticket"] = ("\uE8EC", "Ojo"), ["otro"] = ("\uE715", "Gris"),
    };

    void VistaCorreos()
    {
        Encabezado("Correos", buscandoCorreos ? "Buscando en tu Outlook…" : correos == null ? "Tu Outlook, agrupado por tipo de solicitud"
            : correos.S("error").Length > 0 ? correos.S("error") : $"{correos.I("total")} correo(s) · {correos.S("periodo")}" + (correos.I("urgentes") > 0 ? $" · {correos.I("urgentes")} urgente(s)" : "") + (correos.S("clasifico") == "pc" ? " · clasificados en tu PC" : ""));
        // periodo (segmentado) + búsqueda, como la barra de Mail
        var periodo = Ui.Opciones([("hoy", "Hoy"), ("ayer", "Ayer"), ("esta semana", "Semana"), ("últimos 30 días", "30 días")], corCuando,
            v => { corCuando = v; _ = BuscarCorreos(); });
        filtros.Content = periodo;
        var caja = new TextBox { Text = corTexto, Width = 280, Padding = new Thickness(8, 5, 8, 5) };
        caja.KeyDown += (_, e) => { if (e.Key == Key.Enter) { corTexto = caja.Text.Trim(); _ = BuscarCorreos(); } };
        var carpeta = Ui.Opciones([("todos", "Todo"), ("entrada", "Recibidos"), ("enviados", "Enviados")], corCarpeta, v => { corCarpeta = v; _ = BuscarCorreos(); });
        var barra = Ui.Fila(caja, Ui.Boton("Buscar", () => { corTexto = caja.Text.Trim(); _ = BuscarCorreos(); }, true, "\uE721"), carpeta);
        barra.Margin = new Thickness(0, 0, 0, 8);
        cuerpo.Children.Add(barra);
        cuerpo.Children.Add(Ui.Nota("Busca en tu Bandeja (con subcarpetas) y Enviados mediante el agente de Outlook de tu PC; nada queda guardado en el servidor. Palabras: COM, serie, nombre, «devolución»…"));
        if (correos == null && !buscandoCorreos) { _ = BuscarCorreos(); return; }
        if (buscandoCorreos || correos == null || correos.S("error").Length > 0) return;
        var grupos = correos.A("grupos");
        if (grupos.Count == 0) { cuerpo.Children.Add(Ui.Grupo(Vacio("No hay correos para ese periodo o búsqueda."))); return; }
        // resumen en tarjetas (como Hoy), un toque lleva al grupo
        var stats = new UniformGrid { Columns = Math.Min(4, grupos.Count), Margin = new Thickness(-4, 12, -4, 4) };
        foreach (var g in grupos)
        {
            var (_, col) = TiposCorreo.GetValueOrDefault(g.S("tipo"), TiposCorreo["otro"]);
            stats.Children.Add(Stat(g.I("total"), g.S("nombre"), col, () => { }));
        }
        cuerpo.Children.Add(stats);
        foreach (var g in grupos)
        {
            var (gl, col) = TiposCorreo.GetValueOrDefault(g.S("tipo"), TiposCorreo["otro"]);
            var filas = g.A("correos").Select(c =>
            {
                var de = c.S("de").Split('<')[0].Trim();
                var sub = $"{c.S("fecha")} · {de}" + (c.S("prioridad") == "urgente" ? " · urgente" : "") + (c.S("ticket").Length > 0 ? " · caso " + c.S("ticket") : "")
                          + (c.S("extracto").Length > 0 ? "\n" + (c.S("extracto").Length > 160 ? c.S("extracto")[..160] + "…" : c.S("extracto")) : "");
                var copiar = Ui.Pildora("Copiar", () => { Clipboard.SetText($"{c.S("fecha")} · {c.S("de")}\n{c.S("asunto")}\n\n{c.S("extracto")}"); subtitulo.Text = "Copiado: " + c.S("asunto"); });
                return (UIElement)Ui.Ajuste(c.S("asunto").Length > 0 ? c.S("asunto") : "(sin asunto)", sub, copiar, gl, col);
            }).ToArray();
            cuerpo.Children.Add(Ui.Bloque($"{g.S("nombre")} ({g.I("total")})", null, filas));
        }
    }

    // ---------------- agenda ----------------
    void VistaAgenda()
    {
        Encabezado("Agenda", "Próximos 14 días: eventos del equipo y tus recordatorios.");
        var nuevo = new TextBox { MinWidth = 300 };
        var ayuda = Ui.Nota("Ej.: «mañana 9:00 llamar a Jean» o «15/12 cambio sala 204».");
        async Task Agregar()
        {
            if (nuevo.Text.Trim().Length == 0) return;
            try { var r = await app.Api.Post("/v1/recordatorios", new { cuando = nuevo.Text.Trim() }); Sonidos.Tocar("ok"); subtitulo.Text = "Te aviso " + r.S("legible") + "."; await Cargar(); }
            catch (Exception ex) { ayuda.Text = ex.Message; Sonidos.Tocar("error"); }
        }
        nuevo.KeyDown += async (_, e) => { if (e.Key == Key.Enter) await Agregar(); };
        var g = new Grid { Margin = new Thickness(14, 10, 12, 10) };
        g.ColumnDefinitions.Add(new ColumnDefinition()); g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        g.Children.Add(Ui.Pila(nuevo, ayuda)); ayuda.Margin = new Thickness(2, 5, 0, 0);
        var b = Ui.Boton("Agregar", () => _ = Agregar(), true); b.Margin = new Thickness(10, 0, 0, 0); b.VerticalAlignment = VerticalAlignment.Top;
        Grid.SetColumn(b, 1); g.Children.Add(b);
        cuerpo.Children.Add(Ui.Bloque("Nuevo recordatorio", null, g));
        var items = Items();
        if (items.Count == 0) { cuerpo.Children.Add(Ui.Grupo(Vacio("Nada agendado en los próximos 14 días."))); return; }
        foreach (var dia in items.GroupBy(x => x.cuando.Date))
            cuerpo.Children.Add(Ui.Bloque(Dia(dia.Key), null, dia.Select(FilaAgenda).ToArray()));
    }

    static string Dia(DateTime d)
    {
        if (d == DateTime.Today) return "Hoy";
        if (d == DateTime.Today.AddDays(1)) return "Mañana";
        if (d < DateTime.Today) return "Atrasado";
        var s = d.ToString("dddd d 'de' MMMM", Es);
        return char.ToUpper(s[0]) + s[1..];
    }

    UIElement FilaAgenda((DateTime cuando, bool conHora, string texto, string detalle, string? recId) x)
    {
        var g = new Grid { Margin = new Thickness(14, 9, 10, 9) };
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(64) });
        g.ColumnDefinitions.Add(new ColumnDefinition());
        g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var hora = Ui.Texto(x.conHora ? x.cuando.ToString("HH:mm") : "Todo el día", 12.5, FontWeights.SemiBold, x.recId != null ? "Ojo" : "Acento", false);
        hora.VerticalAlignment = VerticalAlignment.Top; hora.Margin = new Thickness(0, 1, 0, 0);
        g.Children.Add(hora);
        var t = Ui.Pila(Ui.Texto(x.texto, 13.5), Ui.Nota((x.cuando.Date != DateTime.Today && vista == "hoy" ? Dia(x.cuando.Date) + " · " : "") + x.detalle));
        Grid.SetColumn(t, 1); g.Children.Add(t);
        if (x.recId != null)
        {
            var q = Ui.Icono("\uE711", "Cancelar recordatorio", () => _ = Accion(() => app.Api.Delete("/v1/recordatorios/" + x.recId)));
            q.FontSize = 10; q.Width = 26; q.Height = 26;
            Grid.SetColumn(q, 2); g.Children.Add(q);
        }
        return g;
    }

    // ---------------- tiempos ----------------
    void VistaTiempos()
    {
        var t = datos!["tiempos"];
        Encabezado("Tiempos", "Cuánto llevan abiertos los pendientes y cuánto tarda el equipo en cerrarlos.");
        var med = t?["mediana_cierre_h"] == null ? "sin datos" : Ui.Hace(t.D("mediana_cierre_h")).Replace("hace ", "");
        var stats = new UniformGrid { Columns = 3, Margin = new Thickness(-4, 0, -4, 10) };
        stats.Children.Add(Stat(t.I("hechos_semana"), "Cerrados en 7 días", "Bien", () => { }));
        stats.Children.Add(Stat(t.I("sin_asignar"), "Sin asignar", "Ojo", () => { filtro = "sin"; Ir("pendientes"); }));
        stats.Children.Add(Stat(t.I("mios"), "Asignados a mí", "Acento", () => { filtro = "mios"; Ir("pendientes"); }));
        cuerpo.Children.Add(stats);
        cuerpo.Children.Add(Ui.Bloque(null, null, Ui.Ajuste("Tiempo típico de cierre", "Mediana de los casos cerrados en los últimos 30 días.", Ui.Texto(med, 15, FontWeights.Bold), "\uE823", "Indigo")));
        // barras por antigüedad (menos de 1 día, 1-2 días, 2-7 días, más de 7)
        var p = datos.A("pendientes").Select(c => c.D("horas")).ToList();
        var tramos = new[] { ("Menos de 24 h", p.Count(h => h < 24), "Bien"), ("1 a 2 días", p.Count(h => h >= 24 && h < 48), "Ojo"),
                             ("2 a 7 días", p.Count(h => h >= 48 && h < 168), "Mal"), ("Más de 7 días", p.Count(h => h >= 168), "Mal") };
        int max = Math.Max(1, tramos.Max(x => x.Item2));
        var filas = tramos.Select(x =>
        {
            var g = new Grid { Margin = new Thickness(14, 9, 14, 9) };
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(120) });
            g.ColumnDefinitions.Add(new ColumnDefinition());
            g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(36) });
            g.Children.Add(Ui.Texto(x.Item1, 13));
            var pista = new Border { Height = 8, CornerRadius = new CornerRadius(4), VerticalAlignment = VerticalAlignment.Center };
            pista.SetResourceReference(Border.BackgroundProperty, "Pista");
            var barra = new Border { Height = 8, CornerRadius = new CornerRadius(4), HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Center };
            barra.SetResourceReference(Border.BackgroundProperty, x.Item3);
            var cont = new Grid(); cont.Children.Add(pista); cont.Children.Add(barra);
            cont.SizeChanged += (_, e) => barra.Width = e.NewSize.Width * x.Item2 / max;
            Grid.SetColumn(cont, 1); g.Children.Add(cont);
            var n = Ui.Texto(x.Item2.ToString(), 13, FontWeights.SemiBold); n.TextAlignment = TextAlignment.Right;
            Grid.SetColumn(n, 2); g.Children.Add(n);
            return (UIElement)g;
        }).ToArray();
        cuerpo.Children.Add(Ui.Bloque("Pendientes por antigüedad", null, filas));
    }
}
