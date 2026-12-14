using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace Ivo.Nucleo;

/// <summary>Configuración local de este PC (%APPDATA%\IVO\cliente.json). La clave del dispositivo se guarda
/// cifrada con DPAPI: solo esta cuenta de Windows puede leerla.</summary>
public sealed class Config
{
    public string Servidor { get; set; } = "https://ivo.lan";
    public string ClaveCifrada { get; set; } = "";
    public string Usuario { get; set; } = "";
    public double? AnclaX { get; set; }
    public double? AnclaY { get; set; }
    public string Pantalla { get; set; } = "";
    public bool Minimizado { get; set; }
    public double AltoChat { get; set; }
    public string AgentesHuella { get; set; } = "";

    public static string Carpeta => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "IVO");
    static string Archivo => Path.Combine(Carpeta, "cliente.json");
    static readonly JsonSerializerOptions Opc = new() { WriteIndented = true };

    public static Config Cargar()
    {
        try { return JsonSerializer.Deserialize<Config>(File.ReadAllText(Archivo)) ?? new Config(); }
        catch { return new Config(); }
    }

    public void Guardar()
    {
        Directory.CreateDirectory(Carpeta);
        var tmp = Archivo + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(this, Opc));
        File.Move(tmp, Archivo, true);
    }

    public string Clave { get => Abrir(ClaveCifrada); set => ClaveCifrada = Cerrar(value); }

    /// <summary>Token de servicio de Cloudflare Access («client_id:client_secret»), solo si IVO está publicado
    /// con Cloudflare Tunnel. Vacío en la red local (https://ivo.lan).</summary>
    public string AccesoCifrado { get; set; } = "";
    public string Acceso { get => Abrir(AccesoCifrado); set => AccesoCifrado = Cerrar(value); }

    static string Abrir(string cifrado)
    {
        if (string.IsNullOrEmpty(cifrado)) return "";
        try { return Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(cifrado), null, DataProtectionScope.CurrentUser)); }
        catch { return ""; }
    }

    static string Cerrar(string valor) => string.IsNullOrEmpty(valor) ? "" :
        Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(valor), null, DataProtectionScope.CurrentUser));
}
