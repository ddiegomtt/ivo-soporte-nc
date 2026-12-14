using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using H.NotifyIcon;
using Ivo.Nucleo;
using Ivo.Ventanas;
using Microsoft.Win32;

namespace Ivo;

/// <summary>Controlador del programa: bandeja, orbe flotante, avisos, atajos, sesión, agentes y actualizaciones.</summary>
public partial class App : Application
{
    const string Exclusivo = @"Local\IVO-SoporteTI";
    Mutex? unico;
    EventWaitHandle? senal;

    public Config Cfg { get; private set; } = null!;
    public Api Api { get; private set; } = null!;
    public Escritorio Esc { get; private set; } = null!;
    public JsonObject Prefs { get; private set; } = new();
    public string Usuario { get; private set; } = "";
    public bool EsAdmin { get; private set; }
    public bool Saliendo { get; private set; }

    TaskbarIcon? bandeja;
    OrbeVentana? orbe;
    AvisosVentana? avisos;
    ChatVentana? chat;
    ConfigVentana? config;
    PanelVentana? panel;
    LoginVentana? login;
    Atajos? atajos;
    CancellationTokenSource? escucha;
    readonly DispatcherTimer vida = new() { Interval = TimeSpan.FromMilliseconds(150) };
    readonly DispatcherTimer revisarVersion = new() { Interval = TimeSpan.FromHours(6) };
    readonly Random azar = new();
    (double X, double Y) ultimoCursor;
    DateTime cursorQuieto = DateTime.Now, proximoGesto = DateTime.Now.AddSeconds(40);
    bool enLinea, actualizando;
    string? versionAvisada;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        unico = new Mutex(true, Exclusivo, out var primero);
        senal = new EventWaitHandle(false, EventResetMode.AutoReset, Exclusivo + "-abrir");
        if (!primero) { senal.Set(); Shutdown(); return; }
        new Thread(() => { while (senal.WaitOne()) Dispatcher.BeginInvoke(() => AbrirChat(true)); }) { IsBackground = true }.Start();
        DispatcherUnhandledException += (_, ex) => { Registro("error: " + ex.Exception); ex.Handled = true; };

        Cfg = Config.Cargar();
        LeerServidorInstalado();
        Api = new Api(Cfg) { PedirCodigo = PedirCodigo };
        Api.SesionInvalida += () => Dispatcher.BeginInvoke(SesionVencida);
        Esc = new Escritorio(Cfg);
        AplicarTema("oscuro");
        Nativo.SinSuspension();

        bandeja = new TaskbarIcon
        {
            IconSource = new BitmapImage(new Uri("pack://application:,,,/Recursos/ivo.ico")),
            ToolTipText = "IVO · Soporte TI", ContextMenu = Menu(), NoLeftClickDelay = true,
        };
        bandeja.TrayLeftMouseUp += (_, _) => { if (chat?.IsVisible == true) VolverAlOrbe(); else AbrirChat(false); };
        bandeja.ForceCreate(false);

        revisarVersion.Tick += async (_, _) => { await BuscarVersion(); await InformarEquipo(); };
        atajos = new Atajos();
        atajos.Registrar(1, 'J', () => AbrirChat(true));
        atajos.Registrar(2, 'K', AlternarOrbe);

        if (Api.ConSesion) _ = Iniciar();
        else MostrarLogin();
    }

    /// <summary>El instalador deja recursos\servidor.json con el nombre del servidor de esta red.</summary>
    void LeerServidorInstalado()
    {
        try
        {
            var f = Path.Combine(AppContext.BaseDirectory, "recursos", "servidor.json");
            if (!File.Exists(f) || !string.IsNullOrEmpty(Cfg.Clave)) return;
            var n = JsonNode.Parse(File.ReadAllText(f)).S("nombre");
            if (!string.IsNullOrWhiteSpace(n)) Cfg.Servidor = "https://" + n.Trim();
        }
        catch { }
    }

    public static void Registro(string t)
    {
        try
        {
            var d = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "IVO");
            Directory.CreateDirectory(d);
            var f = Path.Combine(d, "ivo.log");
            if (File.Exists(f) && new FileInfo(f).Length > 512_000) File.Delete(f);
            File.AppendAllText(f, $"{DateTime.Now:s}  {t}{Environment.NewLine}");
        }
        catch { }
    }

    // ---------------- sesión ----------------
    void MostrarLogin()
    {
        orbe?.Hide(); chat?.Hide(); avisos?.Limpiar();
        if (login == null)
        {
            login = new LoginVentana(this);
            login.Closed += (_, _) => { var ok = login.Listo; login = null; if (ok) _ = Iniciar(); else if (!Api.ConSesion) Salir(); };
        }
        login.Show(); login.Activate();
    }

    void SesionVencida()
    {
        if (login != null || !Api.ConSesion) return;
        escucha?.Cancel();
        Cfg.Clave = ""; Cfg.Guardar();
        MostrarLogin();
        login?.Aviso("Tu sesión en este PC se cerró (clave revocada o vencida). Vuelve a entrar.");
    }

    public void SesionNueva(string usuario, string clave)
    {
        Cfg.Usuario = usuario; Cfg.Clave = clave; Cfg.AgentesHuella = ""; Cfg.Guardar();
    }

    async Task<string?> PedirCodigo()
    {
        return await Dispatcher.InvokeAsync(() =>
        {
            Window? duenio = config?.IsVisible == true ? config : chat?.IsVisible == true ? chat : null;
            return Dialogo.Pedir(duenio, "Verificación en dos pasos", "Escribe los 6 dígitos de tu app autenticadora (o un código de respaldo).", "", false, "Verificar")?.Replace(" ", "");
        });
    }

    async Task Iniciar()
    {
        try
        {
            var yo = await Api.Get("/v1/yo");
            Usuario = yo.S("usuario"); EsAdmin = yo.B("admin");
            if (yo.B("configurar_2fa"))
            {
                var d = new DosfaVentana(this, true);
                d.ShowDialog();
                if (!d.Activado) { Cfg.Clave = ""; Cfg.Guardar(); MostrarLogin(); return; }
            }
        }
        catch (ApiError ex) when (ex.Estado == 401) { return; }
        catch (Exception ex)
        {
            Registro("sin servidor al iniciar: " + ex.Message);
            Usuario = Cfg.Usuario;
            bandeja!.ShowNotification("IVO", "No pude conectar con el servidor. Sigo intentando.");
        }
        await CargarPrefs();
        CrearVentanas();
        MostrarOrbe();
        escucha = new CancellationTokenSource();
        _ = Api.Escuchar(n => Dispatcher.BeginInvoke(() => LlegoAviso(n)), si => Dispatcher.BeginInvoke(() => EnLinea(si)), escucha.Token);
        _ = chat!.CargarComandos();
        _ = RefrescarContadores();
        _ = Agentes();
        _ = InformarEquipo();
        revisarVersion.Start();
        _ = Task.Delay(TimeSpan.FromSeconds(20)).ContinueWith(_ => Dispatcher.BeginInvoke(async () => await BuscarVersion()));
        if (!P("presentado", false)) Presentar();
    }

    void CrearVentanas()
    {
        if (orbe != null) return;
        orbe = new OrbeVentana();
        orbe.Clic += () => { orbe.Orbe.Saltar(); if (chat?.IsVisible == true) VolverAlOrbe(); else AbrirChat(false); };
        orbe.Movido += () => { Esc.TomarAncla(orbe); Esc.ColocarOrbe(orbe); RecolocarAvisos(); if (chat?.IsVisible == true) ColocarChat(); };
        orbe.MouseRightButtonUp += (_, e) => { var m = Menu(); m.PlacementTarget = orbe; m.IsOpen = true; e.Handled = true; };
        avisos = new AvisosVentana();
        avisos.Recolocar = RecolocarAvisos;
        avisos.Revisar += a => AbrirPanel(a.Tipo == "aprobar" ? "aprobar" : "pendientes", a.CasoId);
        avisos.Vacia += () => { EstadoOrbe("idle"); PendientesOrbe(); };
        avisos.Quitado += PendientesOrbe;
        chat = new ChatVentana(this, Api);
        vida.Tick += (_, _) => Vida();
        AplicarPrefs();
    }

    void Presentar()
    {
        AbrirChat(false);
        var nombre = Prefs.S("nombre_cuenta").Split(' ').FirstOrDefault() ?? "";
        chat!.Mensaje($"Hola{(nombre.Length > 0 ? " " + nombre : "")}, soy IVO, el asistente de Soporte TI. Vivo en el orbe de la esquina: " +
            "clic para abrir este chat, arrástralo para moverlo y clic derecho para el menú. Ctrl+Alt+J me abre donde esté el cursor " +
            "y el botón de cuadrícula de arriba abre el Panel con tus pendientes, la agenda y los equipos. " +
            "y Ctrl+Alt+K me oculta. Escribe / para ver los comandos (asignar, devolución, préstamo, ticket, recordar…). " +
            "Nada se registra sin que lo apruebes.", false);
        _ = GuardarPref("presentado", true);
    }

    // ---------------- preferencias y tema ----------------
    public async Task CargarPrefs()
    {
        try { if ((await Api.Get("/v1/preferencias"))?["datos"] is JsonObject d) Prefs = (JsonObject)d.DeepClone(); } catch { }
    }

    public T P<T>(string k, T def)
    {
        try { return Prefs[k] is JsonNode n ? n.GetValue<T>() : def; } catch { return def; }
    }

    public Task GuardarPref(string k, object v) => GuardarPrefs(new System.Collections.Generic.Dictionary<string, object> { [k] = v });

    /// <summary>Guarda varias preferencias de una vez (botón «Guardar cambios» de Configuración) y las aplica.</summary>
    public async Task GuardarPrefs(System.Collections.Generic.Dictionary<string, object> cambios)
    {
        if (cambios.Count == 0) return;
        foreach (var (k, v) in cambios) Prefs[k] = JsonValue.Create(v);
        AplicarPrefs();
        try
        {
            var r = await Api.Put("/v1/preferencias", cambios);
            if (r?["datos"] is JsonObject d) { Prefs = (JsonObject)d.DeepClone(); AplicarPrefs(); }
        }
        catch (Exception ex) { Registro("prefs: " + ex.Message); throw; }
    }

    public void AplicarPrefs()
    {
        AplicarTema(Prefs.S("modo", "oscuro"));
        chat?.Saludo();   // «¡Hola, …!» con el trato elegido
        var tema = Prefs.S("tema", "grafito"); var cara = Prefs.S("cara", "pildora");
        if (tema != Orbe.TemaGlobal || cara != Orbe.CaraGlobal || logo == null) { Orbe.Aplicar(tema, cara); PonerLogo(); }
        Sonidos.Activos = P("sonidos", true);
        Esc.TamOrbe = Math.Clamp(P("orbe_tam", 72.0), 56, 112);
        Esc.Esquina = Prefs.S("posicion", "abajo-derecha");
        if (avisos != null)
        {
            avisos.Segundos = P("aviso_seg", 15);
            avisos.AnchoGlobo = Prefs.S("globo_tam", "m") switch { "s" => 300, "l" => 420, _ => 360 };
        }
        if (chat != null) chat.SegundosMinimizar = P("auto_min", 15);
        if (orbe != null)
        {
            if (orbe.IsVisible) Esc.ColocarOrbe(orbe);
            if (P("vida", true)) vida.Start(); else { vida.Stop(); orbe.Orbe.Despertar(false); orbe.Orbe.Mirar(0, 0, false); }
        }
    }

    static bool SistemaClaro()
    {
        try { return Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme", 0) is int v && v == 1; }
        catch { return false; }
    }

    string modoAplicado = "";
    public void AplicarTema(string modo)
    {
        bool claro = modo == "claro" || (modo == "sistema" && SistemaClaro());
        var clave = modo + claro;
        if (clave == modoAplicado) return;
        modoAplicado = clave;
#pragma warning disable WPF0001
        ThemeMode = claro ? ThemeMode.Light : ThemeMode.Dark;   // barra de título, menús y listas del sistema
#pragma warning restore WPF0001
        void Pon(string k, string c) => Resources[k] = new SolidColorBrush((Color)ColorConverter.ConvertFromString(c));
        // Colores del sistema de Apple (claro / oscuro)
        var paleta = claro
            ? new (string, string)[] { ("Fondo", "#F5F5F7"), ("Lateral", "#E8E8ED"), ("Tarjeta", "#FFFFFF"), ("Campo", "#FFFFFF"), ("Pista", "#E3E3E8"),
                ("SegmentoSel", "#FFFFFF"), ("Boton", "#FFFFFF"), ("BotonEncima", "#F2F2F4"), ("Encima", "#0F000000"), ("Presion", "#1F000000"),
                ("Tinta", "#1D1D1F"), ("SobreTinta", "#FFFFFF"), ("Tenue", "#636366"), ("Linea", "#D9D9DE"), ("BurbujaIvo", "#E9E9EB"),
                ("GloboFondo", "#F2FAFAFC"), ("GloboBorde", "#1A000000"), ("Apagado", "#E3E3E8"), ("Acento", "#0066CC"), ("AcentoSuave", "#400066CC"), ("SobreAcento", "#FFFFFF"), ("Insignia", "#D70015"),
                ("Bien", "#34C759"), ("Ojo", "#FF9500"), ("Mal", "#D70015"), ("Morado", "#AF52DE"), ("Indigo", "#5856D6"), ("Celeste", "#32ADE6"),
                ("Gris", "#8E8E93"), ("Rosa", "#FF2D55"), ("Amarillo", "#FFCC00"),
                ("ChatHoja", "#FFFFFF"), ("ChatMosaico", "#E9EEFC"), ("ChatIcono", "#3D4FD8"), ("ChatBurbuja", "#E9EEFC"), ("ChatNota", "#5A5F7A"),
                ("ChatChip", "#FFFFFF"), ("ChatChipBorde", "#D9DCEA"), ("ChatCampoBorde", "#8E93A8"), ("ChatBoton", "#3D4FD8") }
            : new (string, string)[] { ("Fondo", "#1E1E20"), ("Lateral", "#28282B"), ("Tarjeta", "#2C2C2F"), ("Campo", "#1C1C1E"), ("Pista", "#1A1A1C"),
                ("SegmentoSel", "#5A5A5E"), ("Boton", "#4A4A4D"), ("BotonEncima", "#56565A"), ("Encima", "#14FFFFFF"), ("Presion", "#24FFFFFF"),
                ("Tinta", "#F2F2F4"), ("SobreTinta", "#FFFFFF"), ("Tenue", "#98989F"), ("Linea", "#3A3A3D"), ("BurbujaIvo", "#3A3A3C"),
                ("GloboFondo", "#EB2C2C2F"), ("GloboBorde", "#26FFFFFF"), ("Apagado", "#3A3A3E"), ("Acento", "#409CFF"), ("AcentoSuave", "#55409CFF"), ("SobreAcento", "#0A0A0C"), ("Insignia", "#D70015"),
                ("Bien", "#30D158"), ("Ojo", "#FF9F0A"), ("Mal", "#FF453A"), ("Morado", "#BF5AF2"), ("Indigo", "#5E5CE6"), ("Celeste", "#64D2FF"),
                ("Gris", "#8E8E93"), ("Rosa", "#FF375F"), ("Amarillo", "#FFD60A"),
                ("ChatHoja", "#1C1C1E"), ("ChatMosaico", "#262A3A"), ("ChatIcono", "#8C9BFF"), ("ChatBurbuja", "#262B3D"), ("ChatNota", "#9A9FB5"),
                ("ChatChip", "#1C1C1E"), ("ChatChipBorde", "#3A3D4A"), ("ChatCampoBorde", "#6E7385"), ("ChatBoton", "#5B6BFF") };
        foreach (var (k, c) in paleta) Pon(k, c);
        // vidrio líquido con poca transparencia: fondo de ventana y barra lateral dejan ver apenas el escritorio
        var fondo = paleta.First(p => p.Item1 == "Fondo").Item2[1..]; var lat = paleta.First(p => p.Item1 == "Lateral").Item2[1..];
        Pon("FondoVidrio", "#" + (ConVidrio ? (claro ? "DE" : "D6") : "FF") + fondo);
        if (ConVidrio) Pon("Lateral", "#" + (claro ? "80" : "70") + lat);
        Claro = claro;
        if (ConVidrio) foreach (Window w in Windows) if (!w.AllowsTransparency) Nativo.Vidrio(w, !claro);
    }

    public bool Claro { get; private set; }

    /// <summary>¿Windows 11 22H2 o más nuevo? Ahí las ventanas usan el vidrio (acrílico) del sistema.</summary>
    public static bool ConVidrio { get; } = Environment.OSVersion.Version.Build >= 22621;

    BitmapSource? logo;
    /// <summary>El ícono de las ventanas y de la bandeja es el orbe elegido (cara y colores).</summary>
    void PonerLogo()
    {
        try
        {
            logo = Orbe.Imagen(64);
            foreach (Window w in Windows) if (w is not OrbeVentana and not AvisosVentana) w.Icon = logo;
            IconoBandeja();
        }
        catch (Exception ex) { Registro("logo: " + ex.Message); }
    }

    public ImageSource? Logo => logo;

    /// <summary>Ícono plantilla de la bandeja: blanco o negro según la barra de tareas, con punto naranja si hay avisos.</summary>
    void IconoBandeja()
    {
        if (bandeja == null) return;
        bool barraClara = false;
        try { barraClara = Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "SystemUsesLightTheme", 0) is int v && v == 1; } catch { }
        bandeja.Icon = IconoDe(Orbe.IconoBandeja(32, barraClara, (avisos?.Cantidad ?? 0) > 0));   // la bandeja no acepta RenderTargetBitmap
    }

    /// <summary>Insignia del orbe e ícono de bandeja con la cantidad de avisos sin revisar.</summary>
    void PendientesOrbe()
    {
        if (orbe != null) orbe.Orbe.Pendientes = avisos?.Cantidad ?? 0;
        try { IconoBandeja(); } catch (Exception ex) { Registro("bandeja: " + ex.Message); }
    }

    /// <summary>Ícono de Windows (.ico con PNG adentro) a partir de una imagen de WPF.</summary>
    static System.Drawing.Icon IconoDe(BitmapSource img)
    {
        var enc = new PngBitmapEncoder(); enc.Frames.Add(BitmapFrame.Create(img));
        using var png = new MemoryStream(); enc.Save(png);
        var datos = png.ToArray();
        using var ico = new MemoryStream();
        using (var w = new BinaryWriter(ico, Encoding.UTF8, true))
        {
            w.Write((short)0); w.Write((short)1); w.Write((short)1);                     // cabecera: 1 imagen
            w.Write((byte)img.PixelWidth); w.Write((byte)img.PixelHeight); w.Write((byte)0); w.Write((byte)0);
            w.Write((short)1); w.Write((short)32); w.Write(datos.Length); w.Write(22);   // entrada del directorio
            w.Write(datos);
        }
        ico.Position = 0;
        return new System.Drawing.Icon(ico);
    }

    // ---------------- orbe, chat y avisos ----------------
    ContextMenu Menu()
    {
        var m = new ContextMenu();
        MenuItem It(string t, string gesto, string glifo, Action a)
        {
            var i = new MenuItem { Header = t, InputGestureText = gesto, Icon = Ui.Glifo(glifo, 14) };
            i.Click += (_, _) => a();
            return i;
        }
        m.Items.Add(It("Abrir chat", "Ctrl+Alt+J", "\uE8BD", () => AbrirChat(false)));
        m.Items.Add(It("Abrir Panel", "", "\uE80A", () => AbrirPanel()));
        m.Items.Add(It("Configuración", "", "\uE713", AbrirConfig));
        m.Items.Add(It("Actualizar IVO", "", "\uE896", () => _ = ActualizarDesdeMenu()));
        m.Opened += (_, _) =>
        {
            while (m.Items.Count > 4) m.Items.RemoveAt(4);
            if (Api.ConSesion && orbe != null)
                m.Items.Add(It(Cfg.Minimizado ? "Mostrar orbe" : "Ocultar orbe", "Ctrl+Alt+K", Cfg.Minimizado ? "\uE7B3" : "\uED1A", AlternarOrbe));
            m.Items.Add(new Separator());
            m.Items.Add(It("Salir de IVO", "", "\uE7E8", Salir));
        };
        return m;
    }

    void MostrarOrbe()
    {
        if (orbe == null || Cfg.Minimizado) return;
        Esc.ColocarOrbe(orbe);
        if (!orbe.IsVisible) { orbe.Show(); Esc.ColocarOrbe(orbe); }
    }

    public void AbrirChat(bool enCursor)
    {
        if (!Api.ConSesion) { MostrarLogin(); return; }
        if (chat == null) return;
        if (enCursor)
        {   // Ctrl+Alt+J: el orbe y el chat se mudan a la pantalla donde está el cursor
            var (cx, cy) = Nativo.Cursor();
            var destino = Nativo.PantallaEn(cx, cy);
            var actual = Esc.PantallaActual();
            if (destino.Nombre != actual.Nombre) Esc.Trasladar(actual, destino);
        }
        if (Cfg.Minimizado) { Cfg.Minimizado = false; Cfg.Guardar(); }
        avisos?.Limpiar();
        MostrarOrbe();
        if (!chat.IsVisible)
        {
            chat.Show();
            ColocarChat();
            chat.Aparecer(Esc.Arriba, Esc.Derecha);
        }
        chat.Activate();
        Nativo.SetForegroundWindow(Nativo.Hwnd(chat));
        _ = RefrescarContadores();
    }

    /// <summary>El chat se apoya sobre el orbe (o bajo él si el orbe está arriba), sin taparlo.</summary>
    public void ColocarChat()
    {
        if (chat == null) return;
        Esc.ColocarChat(chat, chat.Width, chat.Height, ChatVentana.Margen);
    }

    public void VolverAlOrbe()
    {
        chat?.Hide();
        MostrarOrbe();
    }

    /// <summary>Respuesta de IVO con el chat minimizado: globo de conversación junto al orbe (como Mensajes de iOS).</summary>
    public void GloboRespuesta(string texto)
    {
        if (avisos == null || orbe == null) return;
        if (Cfg.Minimizado) { bandeja?.ShowNotification("IVO", texto); return; }
        MostrarOrbe();
        orbe.Orbe.Despertar(true);
        orbe.Orbe.Asentir();
        avisos.OrbeDerecha = Esc.Derecha;
        avisos.Mostrar(new Aviso("chat", texto, null, "Responder", () => AbrirChat(false)), Esc.Arriba);
    }

    void AlternarOrbe()
    {
        if (!Api.ConSesion || orbe == null) return;
        if (chat?.IsVisible == true) { VolverAlOrbe(); return; }
        Cfg.Minimizado = !Cfg.Minimizado; Cfg.Guardar();
        if (Cfg.Minimizado) { orbe.Hide(); avisos?.Limpiar(); bandeja?.ShowNotification("IVO", "El orbe quedó oculto. Ctrl+Alt+K o el ícono de la bandeja lo traen de vuelta."); }
        else MostrarOrbe();
    }

    /// <summary>Desde Configuración: mostrar u ocultar el orbe (queda IVO en la bandeja).</summary>
    public void OrbeVisible(bool si)
    {
        if (orbe == null || si == !Cfg.Minimizado) return;
        Cfg.Minimizado = !si; Cfg.Guardar();
        if (si) MostrarOrbe(); else { orbe.Hide(); avisos?.Limpiar(); }
    }

    /// <summary>Ventana Panel: pendientes, agenda, equipos por asignar y aprobaciones.</summary>
    public void AbrirPanel(string vista = "hoy", string? caso = null)
    {
        if (!Api.ConSesion) { MostrarLogin(); return; }
        if (panel == null)
        {
            panel = new PanelVentana(this);
            panel.Closed += (_, _) => panel = null;
            panel.Show();
        }
        if (panel.WindowState == WindowState.Minimized) panel.WindowState = WindowState.Normal;
        panel.Activate();
        panel.Ir(vista, caso);
    }

    /// <summary>Insignia del chat: casos abiertos + solicitudes por aprobar.</summary>
    public async Task RefrescarContadores()
    {
        try
        {
            var r = await Api.Get("/v1/panel");
            var n = r?["tiempos"].I("abiertos") ?? 0;
            var a = r.A("aprobar").Count;
            chat?.Insignia(n + a);
            if (bandeja != null) bandeja.ToolTipText = $"IVO · {n} pendiente(s){(a > 0 ? $", {a} por aprobar" : "")}";
        }
        catch { }
    }

    public void AbrirConfig()
    {
        if (!Api.ConSesion) { MostrarLogin(); return; }
        if (config == null)
        {
            config = new ConfigVentana(this);
            config.Closed += (_, _) => config = null;
            config.Show();
        }
        if (config.WindowState == WindowState.Minimized) config.WindowState = WindowState.Normal;
        config.Activate();
    }

    public void EstadoOrbe(string estado)
    {
        if (orbe != null) orbe.Orbe.Estado = estado;
        if (chat != null) chat.EstadoOrbe = estado;
    }

    void EnLinea(bool si)
    {
        if (si == enLinea) return;
        enLinea = si;
        chat?.EnLinea(si);
        if (bandeja != null) bandeja.ToolTipText = si ? "IVO · en línea" : "IVO · sin conexión con el servidor";
        if (orbe != null && orbe.Orbe.Estado is "idle" or "error") EstadoOrbe(si ? "idle" : "error");
    }

    void RecolocarAvisos()
    {
        if (avisos == null || avisos.Cantidad == 0) return;
        Esc.ColocarAvisos(avisos, avisos.AnchoGlobo + 2 * AvisosVentana.Margen, avisos.AltoContenido(), AvisosVentana.Margen);
    }

    void LlegoAviso(JsonNode n)
    {
        var tipo = n.S("tipo", "otro");
        var titulo = n.S("titulo"); var cuerpo = n.S("cuerpo");
        var texto = string.IsNullOrEmpty(cuerpo) ? titulo : string.IsNullOrEmpty(titulo) ? cuerpo : titulo + ": " + cuerpo;
        string? caso = n.S("caso_id"); if (caso.Length == 0) caso = null;
        Sonidos.Tocar("aviso");
        _ = RefrescarContadores();
        if (panel?.IsVisible == true) _ = panel.Cargar();
        if (chat?.IsVisible == true) return;   // con el chat abierto bastan el sonido y los contadores
        MostrarAviso(new Aviso(tipo, texto, caso));
    }

    public void MostrarAviso(Aviso a)
    {
        if (avisos == null || orbe == null) return;
        if (Cfg.Minimizado) { bandeja?.ShowNotification("IVO", a.Texto); return; }
        MostrarOrbe();
        orbe.Orbe.Despertar(true);
        cursorQuieto = DateTime.Now;
        EstadoOrbe("attention");
        avisos.Mostrar(a, Esc.Arriba);
        orbe.Activar();
        PendientesOrbe();
    }

    // ---------------- vida del orbe ----------------
    void Vida()
    {
        if (orbe == null || !orbe.IsVisible) return;
        var c = Nativo.Cursor();
        if (Math.Abs(c.X - ultimoCursor.X) + Math.Abs(c.Y - ultimoCursor.Y) > 2) { ultimoCursor = c; cursorQuieto = DateTime.Now; }
        var (ax, ay) = Esc.Ancla();
        double dx = c.X - ax, dy = c.Y - ay, dist = Math.Sqrt(dx * dx + dy * dy);
        var esc = Nativo.PantallaEn(ax, ay).Escala;
        var o = orbe.Orbe;
        if (o.Dormido)
        {
            if (dist < 180 * esc && (DateTime.Now - cursorQuieto).TotalSeconds < 1) o.Despertar(true);
            return;
        }
        o.Mirar(dx, dy, dist < 320 * esc);   // solo sigue al cursor cuando está cerca
        bool ocupado = o.Estado != "idle" || (avisos?.Cantidad ?? 0) > 0;
        if (!ocupado && (DateTime.Now - cursorQuieto).TotalSeconds > 75) { o.Dormir(); return; }
        if (!ocupado && DateTime.Now > proximoGesto)
        {
            // gestos espontáneos poco frecuentes y discretos (nada de saltos ni giros sin motivo)
            proximoGesto = DateTime.Now.AddSeconds(90 + azar.Next(90));
            switch (azar.Next(4))
            {
                case 0: o.Feliz(1400); break;
                case 1: o.Guinar(); break;
                case 2: o.MirarAlrededor(); break;
                default: o.Bostezar(); break;
            }
        }
    }

    // ---------------- agentes (Outlook) ----------------
    async Task Agentes()
    {
        try
        {
            var exe = Path.Combine(AppContext.BaseDirectory, "agentes", "ivo-agentes.exe");
            if (!File.Exists(exe)) return;   // desarrollo: sin agentes
            var clave = Cfg.Clave;
            // si después se instala RSAT, cambia la huella y se registra la tarea de AD
            var rsat = Directory.Exists(Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\Modules\ActiveDirectory"));
            var huella = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(Api.Base + "|" + clave + "|" + Cfg.Acceso + "|" + exe + "|" + Api.Version + "|" + rsat + "|" +
                File.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "IVO", "aranda.json")))));
            if (huella == Cfg.AgentesHuella)
            {
                // ya registrados: si un agente murió, la tarea no lo relanza hasta el próximo inicio de sesión.
                // /Run sobre una tarea que ya corre no abre otra instancia; si la de AD no existe, falla sin efecto.
                foreach (var t in new[] { "Outlook", "AD", "Aranda" })
                    Process.Start(new ProcessStartInfo("schtasks.exe", "/Run /TN \\IVO\\" + t) { CreateNoWindow = true, UseShellExecute = false })?.Dispose();
                return;
            }
            var dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "IVO");
            Directory.CreateDirectory(dir);
            var cfg = new JsonObject { ["JARVIS_URL"] = Api.Base, ["JARVIS_KEY"] = clave, ["JARVIS_ACCESS"] = Cfg.Acceso };
            await File.WriteAllTextAsync(Path.Combine(dir, "agentes.json"), cfg.ToJsonString());
            var ruta = exe.Replace("'", "''");
            var ps = "$ErrorActionPreference='Stop'; $exe='" + ruta + "'; Get-Process ivo-agentes -ErrorAction SilentlyContinue | Stop-Process -Force; " +
                     "$t=New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"; " +
                     // vigía: cada 5 min la tarea intenta partir; si el agente ya corre, IgnoreNew no abre otro, y si murió lo relanza
                     // (RestartCount solo actúa si la tarea falla al iniciar, no si el proceso muere después)
                     "$w=New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5); " +
                     "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -RestartCount 9999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero); " +
                     "$p=New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" -LogonType Interactive -RunLevel Limited; " +
                     // Outlook siempre; AD solo si el PC tiene RSAT (módulo ActiveDirectory) y está en un dominio
                     "$tareas=@('Outlook'); if ((Get-Module -ListAvailable ActiveDirectory) -and (Get-CimInstance Win32_ComputerSystem).PartOfDomain) { $tareas+='AD' } " +
                     "else { Unregister-ScheduledTask -TaskPath '\\IVO\\' -TaskName 'AD' -Confirm:$false -ErrorAction SilentlyContinue }; " +
                     // Aranda solo cuando el usuario dejó %APPDATA%\IVO\aranda.json (selectores del portal de clientes)
                     "if (Test-Path \"$env:APPDATA\\IVO\\aranda.json\") { $tareas+='Aranda' }; " +
                     "foreach ($n in $tareas) { $a=New-ScheduledTaskAction -Execute $exe -Argument $n.ToLower() -WorkingDirectory (Split-Path $exe); " +
                     "Register-ScheduledTask -TaskPath '\\IVO\\' -TaskName $n -Action $a -Trigger @($t,$w) -Settings $s -Principal $p -Force | Out-Null; " +
                     "Start-ScheduledTask -TaskPath '\\IVO\\' -TaskName $n }";
            var codigo = await Task.Run(() =>
            {
                var psi = new ProcessStartInfo("powershell.exe", "-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand " +
                    Convert.ToBase64String(Encoding.Unicode.GetBytes(ps))) { CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden };
                using var p = Process.Start(psi)!;
                p.WaitForExit(60000);
                return p.HasExited ? p.ExitCode : -1;
            });
            Registro("agentes (Outlook, AD si hay RSAT, Aranda si está configurado) registrados: " + codigo);
            if (codigo == 0) { Cfg.AgentesHuella = huella; Cfg.Guardar(); }
        }
        catch (Exception ex) { Registro("agentes: " + ex.Message); }
    }

    /// <summary>Envía al servidor las apps de Microsoft 365 de este PC, para que IVO pueda responder sobre ellas.</summary>
    public async Task<JsonObject?> InformarEquipo()
    {
        try
        {
            var o = await Task.Run(Equipo.Revisar);
            await Api.Post("/v1/yo/equipo", new { equipo = Environment.MachineName, datos = o });
            return o;
        }
        catch (Exception ex) { Registro("equipo: " + ex.Message); return null; }
    }

    // ---------------- actualizaciones ----------------
    public async Task<string?> BuscarVersion(bool manual = false)
    {
        try
        {
            var r = await Api.Get("/v1/app/windows");
            var v = r.S("version");
            if (string.IsNullOrEmpty(v) || !Version.TryParse(v, out var nueva) || !Version.TryParse(Api.Version, out var actual)) return null;
            if (nueva <= actual) return null;
            if (!manual && versionAvisada == v) return v;
            versionAvisada = v;
            MostrarAviso(new Aviso("actualizacion", $"Hay una versión nueva de IVO ({v}). Se instala sola en segundo plano y vuelvo enseguida.", null, "Instalar",
                () => _ = Actualizar(r!)));
            return v;
        }
        catch (Exception ex) { Registro("versión: " + ex.Message); return null; }
    }

    /// <summary>Botón «Actualizar»: si eres admin, el servidor primero trae de GitHub el último instalador; luego,
    /// si hay una versión más nueva, se descarga, se verifica y se instala sola (IVO se cierra y vuelve a abrir).</summary>
    public async Task<string> ActualizarAhora()
    {
        // Antes, si el servidor no tenía GITHUB_TOKEN o no tenía instaladores, decía «ya tienes la última versión»
        // aunque no fuera cierto. Ahora se informa qué pasó en cada caso.
        string? avisoGithub = null, avisoServidor = null;
        if (EsAdmin)
        {
            try
            {
                // Desde 0.19 el servidor también se actualiza solo desde la Release de GitHub (servicio ivo-actualizar de la VM)
                var g = await Api.Post("/v1/admin/actualizaciones/github");
                var srv = g?["servidor"];
                if (srv is not null && srv.S("programada") == "true")
                    avisoServidor = "El servidor se está actualizando a " + srv.S("disponible") + ": IVO queda sin conexión unos minutos.";
                else if (srv is not null && !string.IsNullOrEmpty(srv.S("aviso")))
                    avisoServidor = srv.S("aviso");
            }
            catch (ApiError ex) when (ex.Estado == 409)
            {
                Registro("github: " + ex.Message);
                if (!ex.Message.Contains("GITHUB_TOKEN")) throw;
                avisoGithub = "El servidor no puede buscar versiones nuevas en GitHub: falta GITHUB_TOKEN y GITHUB_REPO en su .env.";
            }
        }
        var r = await Api.Get("/v1/app/windows");
        var v = r.S("version");
        if (string.IsNullOrEmpty(v))
            return avisoGithub ?? "El servidor todavía no tiene un instalador publicado. Pídele a un administrador que use «Actualizar» o deje el instalador en el servidor.";
        if (!Version.TryParse(v, out var nueva) || !Version.TryParse(Api.Version, out var actual))
            return "No pude comparar versiones (tienes " + Api.Version + ", el servidor ofrece " + v + ").";
        if (nueva <= actual)
            return "Ya tienes la última versión que tiene el servidor (" + Api.Version + ")." + (avisoGithub is null ? "" : " " + avisoGithub)
                   + (avisoServidor is null ? "" : " " + avisoServidor);
        if (avisoServidor is not null) Registro("servidor: " + avisoServidor);
        await Actualizar(r!);
        return "Instalando " + v + "…";
    }

    async Task ActualizarDesdeMenu()
    {
        try { var t = await ActualizarAhora(); if (!actualizando) MostrarAviso(new Aviso("actualizacion", t, null)); }
        catch (Exception ex) { MostrarAviso(new Aviso("otro", "No pude actualizar: " + ex.Message, null)); }
    }

    public async Task Actualizar(JsonNode info)
    {
        if (actualizando) return;
        actualizando = true;
        try
        {
            EstadoOrbe("thinking");
            var datos = await Api.Bytes(info.S("url"));   // con las cabeceras de Access si las hay
            var hash = Convert.ToHexString(SHA256.HashData(datos)).ToLowerInvariant();
            if (hash != info.S("sha256").ToLowerInvariant()) throw new Exception("la descarga no coincide con la del servidor");
            var archivo = Path.Combine(Path.GetTempPath(), Path.GetFileName(info.S("archivo")));
            await File.WriteAllBytesAsync(archivo, datos);
            Registro("actualizando a " + info.S("version"));
            Process.Start(new ProcessStartInfo(archivo, "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART") { UseShellExecute = true });
            Salir();
        }
        catch (Exception ex)
        {
            actualizando = false;
            EstadoOrbe("error"); Sonidos.Tocar("error");
            MostrarAviso(new Aviso("otro", "No pude actualizar: " + ex.Message, null));
        }
    }

    // ---------------- salir ----------------
    public async Task CerrarSesion()
    {
        try { await Api.Post("/v1/yo/salir"); } catch { }
        escucha?.Cancel();
        Cfg.Clave = ""; Cfg.AgentesHuella = ""; Cfg.Guardar();
        config?.Close();
        MostrarLogin();
    }

    public void Salir()
    {
        Saliendo = true;
        escucha?.Cancel();
        atajos?.Dispose();
        bandeja?.Dispose();
        foreach (Window w in Windows) w.Close();
        try { unico?.ReleaseMutex(); } catch { }
        Shutdown();
    }
}
