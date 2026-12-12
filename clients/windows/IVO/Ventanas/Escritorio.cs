using System;
using System.Linq;
using System.Windows;
using Ivo.Nucleo;

namespace Ivo.Ventanas;

/// <summary>Dónde vive el orbe: un "ancla" (centro del orbe en píxeles físicos) que se recuerda entre sesiones,
/// en la pantalla que el usuario dejó o eligió. El chat y los avisos se ubican junto a ella.</summary>
public sealed class Escritorio(Config cfg)
{
    public double TamOrbe { get; set; } = 72;
    public double Pad => Math.Round(Math.Max(14, TamOrbe * .35));
    public string Esquina { get; set; } = "abajo-derecha";

    public Nativo.Pantalla PantallaActual()
    {
        var (x, y) = Ancla();
        return Nativo.PantallaEn(x, y);
    }

    public bool Derecha { get { var p = PantallaActual(); var (x, _) = Ancla(); return x > p.Area.Left + p.Ancho / 2.0; } }
    public bool Arriba { get { var p = PantallaActual(); var (_, y) = Ancla(); return y < p.Area.Top + p.Alto / 2.0; } }

    public (double X, double Y) Ancla()
    {
        var lista = Nativo.Pantallas();
        var fija = string.IsNullOrEmpty(cfg.Pantalla) ? null : lista.FirstOrDefault(p => p.Nombre == cfg.Pantalla);
        if (cfg.AnclaX is double x && cfg.AnclaY is double y)
        {
            var aqui = lista.FirstOrDefault(p => p.Contiene(x, y));
            if (aqui != null && (fija == null || fija == aqui)) return (x, y);
            if (aqui != null && fija != null) { Trasladar(aqui, fija); return (cfg.AnclaX!.Value, cfg.AnclaY!.Value); }
        }
        var m = fija ?? lista.FirstOrDefault(p => p.Principal) ?? lista[0];
        PonerEnEsquina(m, Esquina);
        return (cfg.AnclaX!.Value, cfg.AnclaY!.Value);
    }

    public void PonerEnEsquina(Nativo.Pantalla m, string esquina)
    {
        double r = (TamOrbe / 2 + 24) * m.Escala;
        cfg.AnclaX = esquina.EndsWith("izquierda") ? m.Trabajo.Left + r : m.Trabajo.Right - r;
        cfg.AnclaY = esquina.StartsWith("arriba") ? m.Trabajo.Top + r : m.Trabajo.Bottom - r;
        cfg.Guardar();
    }

    /// <summary>Lleva el orbe a otra pantalla conservando su posición relativa.</summary>
    public void Trasladar(Nativo.Pantalla de, Nativo.Pantalla a)
    {
        var (x, y) = (cfg.AnclaX ?? 0, cfg.AnclaY ?? 0);
        double fx = Math.Clamp((x - de.Area.Left) / de.Ancho, .02, .98), fy = Math.Clamp((y - de.Area.Top) / de.Alto, .02, .98);
        cfg.AnclaX = a.Area.Left + fx * a.Ancho; cfg.AnclaY = a.Area.Top + fy * a.Alto;
        if (!string.IsNullOrEmpty(cfg.Pantalla)) cfg.Pantalla = a.Nombre;
        cfg.Guardar();
    }

    public void ColocarOrbe(OrbeVentana w)
    {
        var (x, y) = Ancla();
        var esc = Nativo.PantallaEn(x, y).Escala;
        w.Tamano(TamOrbe, Pad);
        double lado = (TamOrbe + 2 * Pad) * esc;
        Nativo.Colocar(w, x - lado / 2, y - lado / 2, lado, lado);
    }

    /// <summary>Tras arrastrar: el nuevo centro de la ventana del orbe es el ancla.</summary>
    public void TomarAncla(OrbeVentana w)
    {
        var r = Nativo.Rect(w);
        cfg.AnclaX = (r.Left + r.Right) / 2.0; cfg.AnclaY = (r.Top + r.Bottom) / 2.0;
        cfg.Guardar();
    }

    /// <summary>Avisos a un costado del orbe, pegados a él (8 DIP de aire) y alineados con su borde inferior
    /// (o superior si el orbe está arriba). «margen» es el aire transparente que la ventana deja para la sombra.</summary>
    public void ColocarAvisos(Window w, double anchoDip, double altoDip, double margen)
    {
        var (x, y) = Ancla();
        var m = Nativo.PantallaEn(x, y);
        double e = m.Escala, ancho = anchoDip * e, alto = altoDip * e, rad = TamOrbe / 2 * e, mg = margen * e, aire = 8 * e;
        double px = Derecha ? x - rad - aire + mg - ancho : x + rad + aire - mg;
        double py = Arriba ? y - rad - mg : y + rad + mg - alto;
        Dentro(w, m, px, py, ancho, alto);
    }

    /// <summary>Chat apoyado sobre el orbe (debajo si el orbe está arriba), alineado con su costado. El orbe queda a la vista.</summary>
    public void ColocarChat(Window w, double anchoDip, double altoDip, double margen)
    {
        var (x, y) = Ancla();
        var m = Nativo.PantallaEn(x, y);
        double e = m.Escala, ancho = anchoDip * e, alto = altoDip * e, rad = TamOrbe / 2 * e, mg = margen * e, aire = 10 * e;
        double px = Derecha ? x + rad + mg - ancho : x - rad - mg;
        double py = Arriba ? y + rad + aire - mg : y - rad - aire + mg - alto;
        Dentro(w, m, px, py, ancho, alto);
    }

    static void Dentro(Window w, Nativo.Pantalla m, double px, double py, double ancho, double alto)
    {
        if (alto > m.Trabajo.Bottom - m.Trabajo.Top) alto = m.Trabajo.Bottom - m.Trabajo.Top;
        px = Math.Clamp(px, m.Trabajo.Left, Math.Max(m.Trabajo.Left, m.Trabajo.Right - ancho));
        py = Math.Clamp(py, m.Trabajo.Top, Math.Max(m.Trabajo.Top, m.Trabajo.Bottom - alto));
        Nativo.Colocar(w, px, py, ancho, alto);
    }
}
