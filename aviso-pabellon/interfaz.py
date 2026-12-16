"""Aspecto visual de la app: estilos y piezas de presentación (no cambian lo que hace la app)."""
from __future__ import annotations

import html

import streamlit as st

ESTILOS = """<style>
.paso{display:flex;align-items:center;gap:.7rem;margin:.1rem 0 .6rem}
.paso .num{background:#0F766E;color:#fff;border-radius:50%;width:2rem;height:2rem;display:inline-flex;
  align-items:center;justify-content:center;font-weight:700}
.paso .tit{font-size:1.35rem;font-weight:700;color:#1F2A33}
.paso .ok{background:#E6F4F1;color:#0F766E;border-radius:999px;padding:.1rem .6rem;font-size:.85rem;font-weight:600}
.paso-det{color:#5B6B75;margin:-.3rem 0 .2rem 2.7rem;font-size:.9rem}
.banner{background:linear-gradient(120deg,#0F766E,#115E59);color:#fff;border-radius:.9rem;padding:1.1rem 1.4rem;
  display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap;margin-bottom:.4rem}
.banner .sub{opacity:.85;font-size:.85rem;letter-spacing:.06em;text-transform:uppercase}
.banner .tit{font-size:1.9rem;font-weight:800;line-height:1.2}
.banner .fecha{opacity:.9;font-size:.95rem}
.chip{border-radius:999px;padding:.25rem .8rem;font-weight:600;font-size:.85rem;white-space:nowrap}
.chip.prueba{background:#FEF3C7;color:#92400E}.chip.real{background:#D1FAE5;color:#065F46}
.correo{border:1px solid #D6E0E3;border-radius:.8rem;overflow:hidden;font-family:"Source Sans Pro",sans-serif;max-width:760px}
.correo .cab{background:#F2F6F7;padding:.7rem 1rem;font-size:.92rem;border-bottom:1px solid #D6E0E3}
.correo .cab div{margin:.1rem 0}.correo .cab b{display:inline-block;width:4.2rem;color:#5B6B75;font-weight:600}
.correo .asunto{font-size:1.05rem;font-weight:700;color:#1F2A33}
.correo .cuerpo{padding:1rem 1.2rem;color:#1F2A33;line-height:1.5}
.correo .cuerpo p{margin:.3rem 0}
.correo .cir{display:flex;gap:.8rem;padding:.45rem .6rem;border-radius:.5rem;background:#F7FAFA;margin:.3rem 0}
.correo .hora{background:#0F766E;color:#fff;border-radius:.4rem;padding:0 .5rem;font-weight:700;white-space:nowrap;height:fit-content}
.correo .pie{color:#5B6B75;font-size:.88rem}
.st-key-zona_envio{background:#ECFDF5;border-color:#A7E3D3 !important}
.grande{font-size:1.25rem;color:#1F2A33}.num-grande{font-size:2.6rem;font-weight:800;color:#0F766E}
.resultado{display:flex;gap:1rem;margin:.5rem 0;flex-wrap:wrap}
.resultado div{background:#fff;border:1px solid #D6E0E3;border-radius:.7rem;padding:.6rem 1.1rem;text-align:center;min-width:7rem}
.resultado b{display:block;font-size:1.5rem}.resultado span{color:#5B6B75;font-size:.9rem}
.nota-prueba{color:#92400E;font-size:.9rem}
</style>"""

# Estado de cada persona, con un color que se reconoce de un vistazo.
ETIQUETAS_COLOR = {"listo": "🟢 Listo para enviar", "actualizacion": "🔵 Actualización",
                   "ya_enviado": "⚪ Ya enviado", "sin_correo": "🟠 Falta el correo"}
# Filas "Ya enviado" en gris y "Falta el correo" en naranjo suave.
COLOR_FILA = {"ya_enviado": "color: #8A97A0", "sin_correo": "background-color: #FFF4E5"}

e = html.escape


def aplicar_estilos() -> None:
    st.html(ESTILOS)


def encabezado(nombre_servicio: str, fecha_hoy: str, modo: str) -> None:
    chip = ('<span class="chip real">● Envío real</span>' if modo == "real"
            else '<span class="chip prueba">● Modo prueba: los correos no salen</span>')
    st.html(f'<div class="banner"><div><div class="sub">{e(nombre_servicio)}</div>'
            f'<div class="tit">📋 Aviso de pabellón</div>'
            f'<div class="fecha">Hoy: {e(fecha_hoy)}</div></div>{chip}</div>')


def encabezado_paso(n: int, titulo: str, listo: bool = False, detalle: str = "") -> None:
    st.html(f'<div class="paso"><span class="num">{n}</span><span class="tit">{e(titulo)}</span>'
            + ('<span class="ok">✅ listo</span>' if listo else "") + "</div>"
            + (f'<div class="paso-det">{e(detalle)}</div>' if detalle else ""))


def tarjeta_correo(cuerpo: str, asunto: str, remitente: str, para: str, es_reenvio: bool) -> str:
    """El correo como se vería en la bandeja. Todo el texto se escapa (no se interpreta como HTML)."""
    partes = []
    for linea in cuerpo.split("\n"):
        if linea.startswith("• "):
            hora, _, resto = linea[2:].partition(" · ")
            partes.append(f'<div class="cir"><span class="hora">{e(hora)}</span><span>{e(resto)}</span></div>')
        elif linea.startswith(("Si ves", "Este es")):
            partes.append(f'<p class="pie">{e(linea)}</p>')
        elif linea.strip():
            partes.append(f"<p>{e(linea)}</p>")
    return (f'<div class="correo"><div class="cab"><div class="asunto">{e(asunto)}</div>'
            f'<div><b>De</b>{e(remitente)}</div><div><b>Para</b>{e(para)}</div>'
            + ('<div><b></b><i>Así saldría si se le reenvía.</i></div>' if es_reenvio else "")
            + f'</div><div class="cuerpo">{"".join(partes)}</div></div>')


def resumen_envio(enviados: int, con_error: int, no_marcados: int, modo: str) -> None:
    st.html(f'<div class="resultado"><div><b>✅ {enviados}</b><span>enviado{"s" if enviados != 1 else ""}</span></div>'
            f'<div><b>⚠️ {con_error}</b><span>con error</span></div>'
            f'<div><b>⏭️ {no_marcados}</b><span>no marcados</span></div></div>'
            + ('<p class="nota-prueba">Modo prueba: los correos quedaron en la pestaña «Correos de prueba».</p>'
               if modo == "prueba" else ""))
