using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace Ivo.Nucleo;

/// <summary>Apps de Microsoft 365 instaladas en este PC: Office (Hacer clic y ejecutar), sus apps con versión,
/// canal de actualización, Teams, OneDrive, Outlook nuevo y otras de Microsoft. Solo lee el registro y archivos.</summary>
public static class Equipo
{
    static readonly Dictionary<string, string> Canales = new(StringComparer.OrdinalIgnoreCase)
    {
        ["492350f6-3a01-4f97-b9c0-c7c6ddf67d60"] = "Actual",
        ["64256afe-f5d9-4f86-8936-8840a6a4f5be"] = "Actual (versión preliminar)",
        ["55336b82-a18d-4dd6-b5f6-9e5095c314a6"] = "Empresas mensual",
        ["7ffbc6bf-bc32-4f92-8982-f9dd17fd3114"] = "Empresas semestral",
        ["b8f9b850-328d-4355-9145-c59439a0c4cf"] = "Empresas semestral (versión preliminar)",
        ["5440fd1f-7ecb-4221-8110-145efaa6372f"] = "Beta",
    };

    static readonly (string Exe, string Nombre)[] AppsOffice =
    [
        ("OUTLOOK.EXE", "Outlook (clásico)"), ("WINWORD.EXE", "Word"), ("EXCEL.EXE", "Excel"), ("POWERPNT.EXE", "PowerPoint"),
        ("ONENOTE.EXE", "OneNote"), ("MSACCESS.EXE", "Access"), ("MSPUB.EXE", "Publisher"), ("VISIO.EXE", "Visio"),
        ("WINPROJ.EXE", "Project"), ("lync.exe", "Skype Empresarial"),
    ];

    static readonly Regex Microsoft = new(@"(?i)(microsoft 365|office|teams|onedrive|outlook|visio|project|skype|power bi|onenote|access|publisher|intune|company portal|edge)");

    static string? Reg(RegistryKey raiz, string ruta, string valor, RegistryView vista = RegistryView.Registry64)
    {
        try
        {
            using var b = RegistryKey.OpenBaseKey(raiz == Registry.CurrentUser ? RegistryHive.CurrentUser : RegistryHive.LocalMachine, vista);
            using var k = b.OpenSubKey(ruta);
            return k?.GetValue(valor)?.ToString();
        }
        catch { return null; }
    }

    public static JsonObject Revisar()
    {
        var o = new JsonObject { ["equipo"] = Environment.MachineName, ["windows"] = Environment.OSVersion.Version.ToString() };
        // Office «Hacer clic y ejecutar» (Microsoft 365 Apps)
        const string c2r = @"SOFTWARE\Microsoft\Office\ClickToRun\Configuration";
        var version = Reg(Registry.LocalMachine, c2r, "VersionToReport");
        if (version != null)
        {
            var url = Reg(Registry.LocalMachine, c2r, "UpdateChannel") ?? Reg(Registry.LocalMachine, c2r, "CDNBaseUrl") ?? "";
            var guid = url.Split('/').LastOrDefault() ?? "";
            o["office"] = new JsonObject
            {
                ["version"] = version,
                ["productos"] = Reg(Registry.LocalMachine, c2r, "ProductReleaseIds") ?? "",
                ["arquitectura"] = Reg(Registry.LocalMachine, c2r, "Platform") ?? "",
                ["canal"] = Canales.TryGetValue(guid, out var c) ? c : (guid.Length > 0 ? guid : "sin dato"),
                ["actualizaciones"] = Reg(Registry.LocalMachine, c2r, "UpdatesEnabled") ?? "sin dato",
                ["idioma"] = Reg(Registry.LocalMachine, c2r, "ClientCulture") ?? "",
            };
        }
        // apps de Office presentes (con la versión del ejecutable)
        var apps = new JsonArray();
        var raices = new[]
        {
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft Office\root\Office16"),
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Microsoft Office\root\Office16"),
        };
        foreach (var (exe, nombre) in AppsOffice)
        {
            var f = raices.Select(r => Path.Combine(r, exe)).FirstOrDefault(File.Exists);
            if (f != null) apps.Add(new JsonObject { ["nombre"] = nombre, ["version"] = Ver(f), ["tipo"] = "Office" });
        }
        // Teams, Outlook nuevo y demás apps de la Tienda (paquetes MSIX del usuario)
        foreach (var (n, v) in Paquetes()) apps.Add(new JsonObject { ["nombre"] = n, ["version"] = v, ["tipo"] = "Tienda" });
        // programas instalados de Microsoft (OneDrive, Teams clásico, Visio, Project, Power BI...)
        var vistos = new HashSet<string>(apps.Select(a => a.S("nombre")), StringComparer.OrdinalIgnoreCase);
        foreach (var (n, v) in Desinstalables())
            if (vistos.Add(n)) apps.Add(new JsonObject { ["nombre"] = n, ["version"] = v, ["tipo"] = "Programa" });
        o["apps"] = apps;
        o["revisado"] = DateTime.Now.ToString("yyyy-MM-dd HH:mm");
        return o;
    }

    static string Ver(string f) { try { return FileVersionInfo.GetVersionInfo(f).ProductVersion ?? ""; } catch { return ""; } }

    static IEnumerable<(string, string)> Paquetes()
    {
        var l = new List<(string, string)>();
        try
        {
            var pm = new Windows.Management.Deployment.PackageManager();
            foreach (var p in pm.FindPackagesForUser(string.Empty))
            {
                var id = p.Id.Name;
                string? nombre = id switch
                {
                    "MSTeams" => "Microsoft Teams",
                    "Microsoft.OutlookForWindows" => "Outlook (nuevo)",
                    "Microsoft.MicrosoftOfficeHub" => "Microsoft 365 Copilot (app)",
                    "Microsoft.Office.OneNote" => "OneNote para Windows 10",
                    "Microsoft.Todos" => "Microsoft To Do",
                    "Microsoft.CompanyPortal" => "Portal de empresa (Intune)",
                    "Microsoft.Copilot" => "Copilot",
                    _ => null,
                };
                if (nombre == null) continue;
                var v = p.Id.Version;
                l.Add((nombre, $"{v.Major}.{v.Minor}.{v.Build}.{v.Revision}"));
            }
        }
        catch { }
        return l;
    }

    static IEnumerable<(string, string)> Desinstalables()
    {
        var l = new List<(string, string)>();
        const string ruta = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall";
        foreach (var (hive, vista) in new[] { (RegistryHive.LocalMachine, RegistryView.Registry64), (RegistryHive.LocalMachine, RegistryView.Registry32), (RegistryHive.CurrentUser, RegistryView.Default) })
        {
            try
            {
                using var b = RegistryKey.OpenBaseKey(hive, vista);
                using var k = b.OpenSubKey(ruta);
                if (k == null) continue;
                foreach (var sub in k.GetSubKeyNames())
                {
                    using var s = k.OpenSubKey(sub);
                    var n = s?.GetValue("DisplayName")?.ToString();
                    if (string.IsNullOrWhiteSpace(n) || !Microsoft.IsMatch(n) || s!.GetValue("SystemComponent") is int sc && sc == 1) continue;
                    if (!(s.GetValue("Publisher")?.ToString() ?? "").Contains("Microsoft", StringComparison.OrdinalIgnoreCase)) continue;
                    if (n.Contains("Update", StringComparison.OrdinalIgnoreCase) || n.Contains("Runtime", StringComparison.OrdinalIgnoreCase)) continue;
                    l.Add((n.Trim(), s.GetValue("DisplayVersion")?.ToString() ?? ""));
                }
            }
            catch { }
        }
        return l.Distinct().OrderBy(x => x.Item1);
    }

    /// <summary>Texto para copiar o pegar en un ticket.</summary>
    public static string Informe(JsonObject o)
    {
        var t = new System.Text.StringBuilder();
        t.AppendLine($"Equipo: {o.S("equipo")} · Windows {o.S("windows")} · revisado {o.S("revisado")}");
        if (o["office"] is JsonObject of)
            t.AppendLine($"Microsoft 365 Apps {of.S("version")} ({of.S("arquitectura")}) · canal {of.S("canal")} · {of.S("productos")}");
        else t.AppendLine("Microsoft 365 Apps (Hacer clic y ejecutar): no instalado");
        foreach (var a in o["apps"]?.AsArray() ?? new JsonArray()) t.AppendLine($"- {a.S("nombre")} {a.S("version")}");
        return t.ToString();
    }
}
