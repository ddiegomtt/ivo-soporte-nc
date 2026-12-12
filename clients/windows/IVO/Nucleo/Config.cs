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

    public string Clave
    {
        get
        {
            if (string.IsNullOrEmpty(ClaveCifrada)) return "";
            try { return Encoding.UTF8.GetString(ProtectedData.Unprotect(Convert.FromBase64String(ClaveCifrada), null, DataProtectionScope.CurrentUser)); }
            catch { return ""; }
        }
        set => ClaveCifrada = string.IsNullOrEmpty(value) ? "" :
            Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(value), null, DataProtectionScope.CurrentUser));
    }
}
