using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Threading.Tasks;

namespace Ivo.Nucleo;

public sealed class ApiError(string mensaje, int estado) : Exception(mensaje)
{
    public int Estado { get; } = estado;
}

/// <summary>Cliente de la API de IVO (misma que usa el celular). Sin páginas: solo JSON.</summary>
public sealed class Api
{
    readonly Config cfg;
    readonly HttpClient http;
    /// <summary>La app pide los 6 dígitos de la verificación en dos pasos cuando el servidor los exige.</summary>
    public Func<Task<string?>>? PedirCodigo { get; set; }
    public event Action? SesionInvalida;

    public Api(Config cfg)
    {
        this.cfg = cfg;
        http = new HttpClient(new SocketsHttpHandler { PooledConnectionLifetime = TimeSpan.FromMinutes(5) }) { Timeout = TimeSpan.FromMinutes(4) };
        http.DefaultRequestHeaders.UserAgent.ParseAdd("IVO-Windows/" + Version);
    }

    public static string Version => typeof(Api).Assembly.GetName().Version?.ToString(3) ?? "0.0.0";
    public string Base => cfg.Servidor.TrimEnd('/');
    public bool ConSesion => !string.IsNullOrEmpty(cfg.Clave);

    HttpRequestMessage Req(HttpMethod m, string ruta, HttpContent? cuerpo, string? otp)
    {
        var r = new HttpRequestMessage(m, Base + ruta) { Content = cuerpo };
        var k = cfg.Clave;
        if (!string.IsNullOrEmpty(k)) r.Headers.Add("X-API-Key", k);
        if (!string.IsNullOrEmpty(otp)) r.Headers.Add("X-IVO-2FA", otp);
        var acceso = cfg.Acceso.Split(':', 2);   // Cloudflare Access: token de servicio (la app no puede hacer el login web)
        if (acceso.Length == 2 && acceso[0].Length > 0 && acceso[1].Length > 0)
        {
            r.Headers.Add("CF-Access-Client-Id", acceso[0]);
            r.Headers.Add("CF-Access-Client-Secret", acceso[1]);
        }
        return r;
    }

    public async Task<JsonNode?> Enviar(HttpMethod m, string ruta, object? cuerpo = null, CancellationToken ct = default, string? otp = null)
    {
        HttpContent? c = cuerpo switch
        {
            null => m == HttpMethod.Get || m == HttpMethod.Delete ? null : new StringContent("{}", Encoding.UTF8, "application/json"),
            HttpContent hc => hc,
            _ => new StringContent(JsonSerializer.Serialize(cuerpo), Encoding.UTF8, "application/json"),
        };
        using var resp = await http.SendAsync(Req(m, ruta, c, otp), ct);
        var txt = await resp.Content.ReadAsStringAsync(ct);
        JsonNode? j = null;
        try { j = string.IsNullOrWhiteSpace(txt) ? null : JsonNode.Parse(txt); } catch { }
        if (resp.IsSuccessStatusCode) return j;
        var detalle = j?["detail"]?.ToString() ?? ((int)resp.StatusCode).ToString();
        if (resp.StatusCode == HttpStatusCode.Unauthorized && detalle == "2fa_requerido" && cuerpo is not HttpContent && !ruta.StartsWith("/v1/login") && !ruta.StartsWith("/v1/vincular"))
        {
            if (otp != null) throw new ApiError("Código incorrecto", 401);
            var cod = PedirCodigo == null ? null : await PedirCodigo();
            if (string.IsNullOrEmpty(cod)) throw new ApiError("Verificación cancelada", 401);
            return await Enviar(m, ruta, cuerpo, ct, cod);
        }
        if (resp.StatusCode == HttpStatusCode.Unauthorized && ConSesion && !ruta.StartsWith("/v1/login")) SesionInvalida?.Invoke();
        throw new ApiError(detalle, (int)resp.StatusCode);
    }

    public Task<JsonNode?> Get(string ruta, CancellationToken ct = default) => Enviar(HttpMethod.Get, ruta, null, ct);
    public Task<JsonNode?> Post(string ruta, object? cuerpo = null) => Enviar(HttpMethod.Post, ruta, cuerpo ?? new { });
    public Task<JsonNode?> Put(string ruta, object cuerpo) => Enviar(HttpMethod.Put, ruta, cuerpo);
    public Task<JsonNode?> Patch(string ruta, object cuerpo) => Enviar(HttpMethod.Patch, ruta, cuerpo);
    public Task<JsonNode?> Delete(string ruta) => Enviar(HttpMethod.Delete, ruta);

    /// <summary>Chat: texto + historial + adjunto opcional (multipart, como el celular).</summary>
    public async Task<JsonNode?> Chat(string mensaje, string historialJson, string? archivoId, string? rutaAdjunto, CancellationToken ct = default)
    {
        var f = new MultipartFormDataContent
        {
            { new StringContent(mensaje), "mensaje" }, { new StringContent(historialJson), "historial" }, { new StringContent("windows"), "canal" },
        };
        if (!string.IsNullOrEmpty(archivoId)) f.Add(new StringContent(archivoId), "archivo_id");
        if (!string.IsNullOrEmpty(rutaAdjunto))
        {
            var b = new ByteArrayContent(await File.ReadAllBytesAsync(rutaAdjunto, ct));
            b.Headers.ContentType = new MediaTypeHeaderValue("application/octet-stream");
            f.Add(b, "archivo", Path.GetFileName(rutaAdjunto));
        }
        return await Enviar(HttpMethod.Post, "/v1/chat", f, ct);
    }

    /// <summary>Avisos en tiempo real (Server-Sent Events). Se reconecta solo.</summary>
    public async Task Escuchar(Action<JsonNode> alAviso, Action<bool> enLinea, CancellationToken ct)
    {
        var espera = 2000; string? ultimo = null;
        while (!ct.IsCancellationRequested)
        {
            try
            {
                if (!ConSesion) { await Task.Delay(3000, ct); continue; }
                using var req = Req(HttpMethod.Get, ultimo == null ? "/v1/stream" : "/v1/stream?desde=" + ultimo, null, null);
                using var resp = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, ct);
                if (resp.StatusCode == HttpStatusCode.Unauthorized) { SesionInvalida?.Invoke(); throw new ApiError("401", 401); }
                resp.EnsureSuccessStatusCode();
                enLinea(true); espera = 2000;
                using var s = await resp.Content.ReadAsStreamAsync(ct);
                using var rd = new StreamReader(s);
                var datos = new StringBuilder(); var evento = "";
                while (!ct.IsCancellationRequested)
                {
                    var l = await rd.ReadLineAsync(ct);
                    if (l == null) break;
                    if (l.Length == 0)
                    {
                        if (datos.Length > 0 && evento == "") { try { var n = JsonNode.Parse(datos.ToString()); if (n != null) alAviso(n); } catch { } }
                        datos.Clear(); evento = ""; continue;
                    }
                    if (l.StartsWith("event:")) evento = l[6..].Trim();
                    else if (l.StartsWith("id:")) ultimo = l[3..].Trim();   // al reconectar no se pierden avisos
                    else if (l.StartsWith("data:")) datos.Append(l[5..].TrimStart());
                }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { return; }
            catch { }
            enLinea(false);
            try { await Task.Delay(espera, ct); } catch { return; }
            espera = Math.Min(espera * 2, 30000);
        }
    }

    /// <summary>Archivo del servidor con la sesión del usuario (p. ej. el inventario en Excel).</summary>
    public async Task<byte[]> Bytes(string ruta, CancellationToken ct = default)
    {
        using var resp = await http.SendAsync(Req(HttpMethod.Get, ruta, null, null), ct);
        if (!resp.IsSuccessStatusCode) throw new ApiError(((int)resp.StatusCode).ToString(), (int)resp.StatusCode);
        return await resp.Content.ReadAsByteArrayAsync(ct);
    }
}

public static class J
{
    public static string S(this JsonNode? n, string k, string def = "") => n?[k] is JsonValue v ? v.ToString() : n?[k]?.ToJsonString() ?? def;
    public static int I(this JsonNode? n, string k, int def = 0) { try { return n?[k]?.GetValue<int>() ?? def; } catch { return int.TryParse(n.S(k), out var x) ? x : def; } }
    public static double D(this JsonNode? n, string k, double def = 0) { try { return n?[k]?.GetValue<double>() ?? def; } catch { return double.TryParse(n.S(k), System.Globalization.CultureInfo.InvariantCulture, out var x) ? x : def; } }
    public static bool B(this JsonNode? n, string k, bool def = false) { try { return n?[k]?.GetValue<bool>() ?? def; } catch { return def; } }
    public static JsonArray A(this JsonNode? n, string k) => n?[k] as JsonArray ?? new JsonArray();
}
