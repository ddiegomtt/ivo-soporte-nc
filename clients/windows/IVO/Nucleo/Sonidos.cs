using System;
using System.IO;
using System.Media;
using System.Threading.Tasks;

namespace Ivo.Nucleo;

/// <summary>Tonos suaves sintetizados (sin archivos): aviso, enviar, recibir, listo y error.</summary>
public static class Sonidos
{
    public static bool Activos { get; set; } = true;

    static readonly (double f, double t0, double vol)[] Aviso = [(880, 0, .22), (1318.5, .12, .18)];
    static readonly (double, double, double)[] Envio = [(740, 0, .1)];
    static readonly (double, double, double)[] Recibe = [(988, 0, .09)];
    static readonly (double, double, double)[] Ok = [(784, 0, .16), (1046.5, .09, .16)];
    static readonly (double, double, double)[] Error = [(392, 0, .15), (311, .13, .15)];

    public static void Tocar(string tipo)
    {
        if (!Activos) return;
        var notas = tipo switch { "aviso" => Aviso, "envio" => Envio, "recibe" => Recibe, "ok" => Ok, "error" => Error, _ => null };
        if (notas == null) return;
        Task.Run(() =>
        {
            try { using var ms = new MemoryStream(Wav(notas)); using var sp = new SoundPlayer(ms); sp.PlaySync(); } catch { }
        });
    }

    static byte[] Wav((double f, double t0, double vol)[] notas)
    {
        const int sr = 44100; const double dur = .42;
        int n = (int)(sr * (notas[^1].t0 + dur));
        var muestras = new double[n];
        foreach (var (f, t0, vol) in notas)
            for (int i = (int)(t0 * sr); i < n; i++)
            {
                double t = (i - t0 * sr) / sr;
                if (t > dur) break;
                double env = t < .012 ? t / .012 : Math.Exp(-(t - .012) * 11);
                muestras[i] += Math.Sin(2 * Math.PI * f * t) * env * vol;
            }
        using var ms = new MemoryStream();
        using var w = new BinaryWriter(ms);
        w.Write("RIFF"u8); w.Write(36 + n * 2); w.Write("WAVEfmt "u8); w.Write(16); w.Write((short)1); w.Write((short)1);
        w.Write(sr); w.Write(sr * 2); w.Write((short)2); w.Write((short)16); w.Write("data"u8); w.Write(n * 2);
        foreach (var m in muestras) w.Write((short)(Math.Clamp(m, -1, 1) * short.MaxValue));
        w.Flush();
        return ms.ToArray();
    }
}
