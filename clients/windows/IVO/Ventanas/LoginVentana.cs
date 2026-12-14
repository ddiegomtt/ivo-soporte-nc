using System;
using System.Text.Json.Nodes;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media.Imaging;
using Ivo.Nucleo;
using QRCoder;

namespace Ivo.Ventanas;

/// <summary>Inicio de sesión nativo: correo + contraseña + código de la app autenticadora. También acepta un código
/// de vinculación (10 min) o el enlace de acceso que llegó por correo (crear contraseña).</summary>
public sealed class LoginVentana : Window
{
    readonly App app;
    readonly TextBox correo = new() { Margin = new Thickness(0, 4, 0, 12) };
    readonly PasswordBox clave = new() { Margin = new Thickness(0, 4, 0, 12) };
    readonly TextBox otp = new() { Margin = new Thickness(0, 4, 0, 12), MaxLength = 12 };
    readonly StackPanel filaOtp = new() { Visibility = Visibility.Collapsed };
    readonly TextBox servidor = new() { Margin = new Thickness(0, 4, 0, 0) };
    readonly PasswordBox acceso = new() { Margin = new Thickness(0, 4, 0, 0) };
    readonly TextBlock mensaje = Ui.Texto("", 13, null, "Mal");
    readonly Button entrar;
    readonly ContentControl cuerpo = new();
    UIElement? formulario;
    public bool Listo { get; private set; }

    static string Etiqueta => "PC " + Environment.MachineName;

    public LoginVentana(App app)
    {
        this.app = app;
        Ui.Ventana(this);
        Title = "IVO · Iniciar sesión"; Width = 400; SizeToContent = SizeToContent.Height; ResizeMode = ResizeMode.CanMinimize;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Icon = BitmapFrame.Create(new Uri("pack://application:,,,/Recursos/ivo.ico"));
        correo.Text = app.Cfg.Usuario; servidor.Text = app.Cfg.Servidor; acceso.Password = app.Cfg.Acceso;
        entrar = Ui.Boton("Entrar", () => _ = Entrar(), true);
        entrar.IsDefault = true; entrar.HorizontalAlignment = HorizontalAlignment.Stretch; entrar.Margin = new Thickness(0, 4, 0, 0);
        formulario = Formulario();
        cuerpo.Content = formulario;
        Content = new Border { Padding = new Thickness(28, 24, 28, 22), Child = cuerpo };
        Loaded += (_, _) => { if (correo.Text.Length > 0) clave.Focus(); else correo.Focus(); };
    }

    UIElement Formulario()
    {
        var sp = new StackPanel();
        var cab = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 0, 0, 18) };
        cab.Children.Add(new Orbe { Width = 54, Height = 54 });
        var t = new StackPanel { Margin = new Thickness(12, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center };
        t.Children.Add(Ui.Texto("Hola, soy IVO", 20, FontWeights.SemiBold));
        t.Children.Add(Ui.Nota("Asistente de Soporte TI. Entra con tu cuenta de IVO."));
        cab.Children.Add(t);
        sp.Children.Add(cab);
        sp.Children.Add(Ui.Texto("Correo", 13)); sp.Children.Add(correo);
        sp.Children.Add(Ui.Texto("Contraseña", 13)); sp.Children.Add(clave);
        filaOtp.Children.Add(Ui.Texto("Código de verificación (6 dígitos de tu app autenticadora)", 13));
        filaOtp.Children.Add(otp);
        sp.Children.Add(filaOtp);
        mensaje.Margin = new Thickness(0, 0, 0, 8);
        sp.Children.Add(mensaje);
        sp.Children.Add(entrar);
        var otras = new Expander { Header = "Otras formas de entrar", Margin = new Thickness(0, 16, 0, 0) };
        var op = new StackPanel { Margin = new Thickness(0, 8, 0, 0) };
        op.Children.Add(Ui.Boton("Tengo un código de vinculación", () => _ = Vincular(), false, "\uE8EA"));
        op.Children.Add(Ui.Boton("Tengo el enlace de acceso del correo", () => _ = Invitacion(), false, "\uE71B"));
        op.Children.Add(Ui.Texto("Servidor", 13)); op.Children.Add(servidor);
        op.Children.Add(Ui.Nota("Normalmente https://ivo.lan. Solo cámbialo si soporte te lo indica."));
        op.Children.Add(Ui.Texto("Token de acceso (solo fuera de la red local)", 13)); op.Children.Add(acceso);
        op.Children.Add(Ui.Nota("Si soporte te dio un token «id:secreto» de Cloudflare, pégalo aquí."));
        otras.Content = op;
        sp.Children.Add(otras);
        return sp;
    }

    public void Aviso(string t) { mensaje.Text = t; mensaje.Foreground = Ui.R("Ojo"); }

    void Error(string t) { mensaje.Text = t; mensaje.Foreground = Ui.R("Mal"); Sonidos.Tocar("error"); }

    void FijarServidor()
    {
        var s = servidor.Text.Trim().TrimEnd('/');
        if (s.Length == 0) s = "https://ivo.lan";
        if (!s.StartsWith("http")) s = "https://" + s;
        app.Cfg.Servidor = s; servidor.Text = s;
        app.Cfg.Acceso = acceso.Password.Trim();
    }

    static string Explicar(Exception ex) => ex switch
    {
        ApiError { Estado: 403, Message: "403" } => "Cloudflare bloqueó la conexión: revisa el token de acceso en «Otras formas de entrar».",
        ApiError a => a.Message,
        System.Net.Http.HttpRequestException h when h.InnerException is System.Security.Authentication.AuthenticationException =>
            "El certificado del servidor no es de confianza en este PC. Reinstala IVO o ejecuta recursos\\configurar.ps1.",
        System.Net.Http.HttpRequestException => "No pude conectar con el servidor. Revisa que estés en la red de la sede.",
        TaskCanceledException => "El servidor no respondió a tiempo.",
        _ => ex.Message,
    };

    async Task Entrar()
    {
        if (correo.Text.Trim().Length == 0 || clave.Password.Length == 0) { Error("Escribe tu correo y tu contraseña."); return; }
        FijarServidor();
        entrar.IsEnabled = false; mensaje.Text = "";
        try
        {
            var r = await app.Api.Post("/v1/login", new { usuario = correo.Text.Trim(), password = clave.Password, otp = otp.Text.Replace(" ", ""), etiqueta = Etiqueta });
            Terminar(r.S("usuario"), r.S("clave"));
        }
        catch (ApiError ex) when (ex.Message == "2fa_requerido")
        {
            if (filaOtp.Visibility == Visibility.Visible && otp.Text.Length > 0) Error("Código incorrecto o vencido.");
            else { filaOtp.Visibility = Visibility.Visible; Aviso("Escribe el código de tu app autenticadora."); }
            otp.Clear(); otp.Focus();
        }
        catch (Exception ex) { Error(Explicar(ex)); }
        finally { entrar.IsEnabled = true; }
    }

    async Task Vincular()
    {
        var cod = Dialogo.Pedir(this, "Código de vinculación", "Escribe el código que te dio el administrador o que generaste en otro dispositivo (ej. ABCD-1234).");
        if (string.IsNullOrWhiteSpace(cod)) return;
        FijarServidor();
        string o = "";
        for (int intento = 0; intento < 2; intento++)
        {
            try
            {
                var r = await app.Api.Post("/v1/vincular", new { codigo = cod.Trim(), etiqueta = Etiqueta, otp = o });
                Terminar(r.S("usuario"), r.S("clave"));
                return;
            }
            catch (ApiError ex) when (ex.Message == "2fa_requerido" && intento == 0)
            {
                o = Dialogo.Pedir(this, "Verificación en dos pasos", "Escribe los 6 dígitos de tu app autenticadora.") ?? "";
                if (o.Length == 0) return;
            }
            catch (Exception ex) { Error(Explicar(ex)); return; }
        }
    }

    async Task Invitacion()
    {
        var url = Dialogo.Pedir(this, "Enlace de acceso", "Pega el enlace que llegó a tu correo (válido 72 horas).");
        if (string.IsNullOrWhiteSpace(url)) return;
        var i = url.IndexOf("invitacion=", StringComparison.OrdinalIgnoreCase);
        var token = (i >= 0 ? url[(i + 11)..] : url).Trim().Split('&', '#')[0];
        try
        {
            var u = new Uri(url.Trim());
            if (u.Scheme == "https") { app.Cfg.Servidor = u.GetLeftPart(UriPartial.Authority); servidor.Text = app.Cfg.Servidor; app.Cfg.Acceso = acceso.Password.Trim(); }
        }
        catch { FijarServidor(); }
        try
        {
            var inv = await app.Api.Get("/v1/invitacion/" + Uri.EscapeDataString(token));
            var quien = inv.S("upn", inv.S("usuario"));
            var p1 = Dialogo.Pedir(this, "Crea tu contraseña", $"Cuenta {quien}. Mínimo 12 caracteres; una frase larga es más fácil de recordar.", "", true, "Seguir");
            if (p1 == null) return;
            var p2 = Dialogo.Pedir(this, "Repite la contraseña", "Escríbela otra vez para confirmar.", "", true, "Crear");
            if (p2 == null) return;
            if (p1 != p2) { Error("Las contraseñas no coinciden."); return; }
            var r = await app.Api.Post("/v1/invitacion/" + Uri.EscapeDataString(token), new { password = p1, etiqueta = Etiqueta });
            Terminar(r.S("usuario"), r.S("clave"));
        }
        catch (Exception ex) { Error(Explicar(ex)); }
    }

    void Terminar(string usuario, string claveDispositivo)
    {
        if (string.IsNullOrEmpty(claveDispositivo)) { Error("El servidor no entregó la clave de este PC."); return; }
        app.SesionNueva(usuario, claveDispositivo);
        Sonidos.Tocar("ok");
        Listo = true;
        Close();
    }
}

/// <summary>Activar la verificación en dos pasos: QR para Duo / Microsoft / Google / Apple, confirmar y códigos de respaldo.</summary>
public sealed class DosfaVentana : Window
{
    readonly App app;
    readonly TextBox codigo = new() { MaxLength = 7, FontSize = 18, Width = 160, HorizontalAlignment = HorizontalAlignment.Left, Margin = new Thickness(0, 6, 0, 12) };
    readonly TextBlock mensaje = Ui.Texto("", 13, null, "Mal");
    readonly Image qr = new() { Width = 200, Height = 200, Margin = new Thickness(0, 10, 0, 10), HorizontalAlignment = HorizontalAlignment.Left };
    readonly TextBlock secreto = new() { FontFamily = new System.Windows.Media.FontFamily("Cascadia Mono, Consolas"), FontSize = 14, TextWrapping = TextWrapping.Wrap };
    public bool Activado { get; private set; }

    public DosfaVentana(App app, bool obligatorio)
    {
        this.app = app;
        Ui.Ventana(this);
        Title = "IVO · Verificación en dos pasos"; Width = 460; SizeToContent = SizeToContent.Height; ResizeMode = ResizeMode.NoResize;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Icon = BitmapFrame.Create(new Uri("pack://application:,,,/Recursos/ivo.ico"));
        var sp = new StackPanel { Margin = new Thickness(26, 22, 26, 20) };
        sp.Children.Add(Ui.Texto("Protege tu cuenta", 20, FontWeights.SemiBold));
        sp.Children.Add(Ui.Nota((obligatorio ? "Es obligatorio para usar IVO. " : "") +
            "Escanea el código con Duo Mobile, Microsoft Authenticator, Google Authenticator o Contraseñas de Apple y escribe los 6 dígitos que muestra."));
        sp.Children.Add(qr);
        sp.Children.Add(Ui.Nota("¿No puedes escanear? Escribe esta clave en la app:"));
        sp.Children.Add(secreto);
        sp.Children.Add(Ui.Texto("Código de 6 dígitos", 13, null));
        sp.Children.Add(codigo);
        sp.Children.Add(mensaje);
        var b = Ui.Boton("Activar", () => _ = Confirmar(), true); b.IsDefault = true;
        var fila = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 10, 0, 0) };
        fila.Children.Add(b);
        fila.Children.Add(Ui.Boton(obligatorio ? "Ahora no (cierra sesión)" : "Cancelar", Close));
        sp.Children.Add(fila);
        Content = sp;
        Loaded += async (_, _) => await Iniciar();
    }

    async Task Iniciar()
    {
        try
        {
            var r = await app.Api.Post("/v1/yo/2fa/iniciar");
            secreto.Text = r.S("secreto");
            using var gen = new QRCodeGenerator();
            using var datos = gen.CreateQrCode(r.S("uri"), QRCodeGenerator.ECCLevel.M);
            var png = new PngByteQRCode(datos).GetGraphic(8);
            var bmp = new BitmapImage();
            bmp.BeginInit(); bmp.StreamSource = new System.IO.MemoryStream(png); bmp.CacheOption = BitmapCacheOption.OnLoad; bmp.EndInit();
            qr.Source = bmp;
            codigo.Focus();
        }
        catch (Exception ex) { mensaje.Text = ex.Message; }
    }

    async Task Confirmar()
    {
        try
        {
            var r = await app.Api.Post("/v1/yo/2fa/confirmar", new { codigo = codigo.Text.Replace(" ", "") });
            var lista = string.Join("   ", System.Linq.Enumerable.Select(r.A("respaldo"), x => x?.ToString()));
            Activado = true;
            Sonidos.Tocar("ok");
            Dialogo.Mostrar(this, "Códigos de respaldo", lista,
                "Guárdalos en un lugar seguro (no en correos ni Teams). Cada uno sirve una vez si pierdes el teléfono.");
            Close();
        }
        catch (Exception ex) { mensaje.Text = ex is ApiError ? "Código incorrecto. Revisa la hora del teléfono e inténtalo de nuevo." : ex.Message; Sonidos.Tocar("error"); }
    }
}
