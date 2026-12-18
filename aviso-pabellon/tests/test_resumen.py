"""Vista «Desplegable» y «Resumen del día» de Ingreso (18-12-2026). Todos los datos son FICTICIOS."""
import tabla_dia
from tests.test_celular import QUIEN, abrir, botones, dia  # noqa: F401  (dia es un fixture)
from tests.test_ingreso import FECHA, cirugia


def _con_detalle(carpeta):
    tabla_dia.crear(carpeta, FECHA, cirugia(pabellon=11, hora="15:00", cirujano="dra. ficticia",
                                            insumos="Caja básica - Bipolar"), QUIEN)


def test_vista_desplegable_muestra_lo_ingresado_y_sus_acciones(dia):
    _con_detalle(dia)
    at = abrir(dia, celular=False)
    at.session_state["ing_modo"] = "Desplegable"
    at.run()
    assert not at.exception
    assert len(at.expander) == 8
    textos = " ".join(m.value for m in at.markdown)
    assert "Cirujano/a: DRA. FICTICIA" in textos and "Insumos: Caja básica - Bipolar" in textos
    # Las acciones van dentro de cada fila; eliminar pide confirmación ahí mismo.
    at.button(key="ing_d_del_M-002").click().run()
    assert any("M-002" in w.value for w in at.warning)
    next(b for b in at.button if b.label == "Sí, eliminar").click().run()
    assert tabla_dia.estados_del_dia(tabla_dia.leer_dia(dia, FECHA))["M-002"] == "eliminada"
    # «Desplegar todas» abre todas las filas
    at.toggle(key="ing_desplegar_todas").set_value(True).run()
    assert not at.exception and all(e.proto.expanded for e in at.expander)


def test_resumen_del_dia(dia):
    _con_detalle(dia)
    at = abrir(dia, celular=False)
    at.session_state["ing_vista"] = "resumen"
    at.run()
    assert not at.exception
    metricas = {m.label: m.value for m in at.metric}
    assert metricas["Cirugías"] == "8"
    assert int(metricas["Personas con aviso"]) > 0
    textos = " ".join(m.value for m in at.markdown)
    assert "#### Pabellón 11" in textos and "Cirujano/a: DRA. FICTICIA" in textos
    assert "Descargar el resumen" in " ".join(b.label for b in at.get("download_button"))


def test_resumen_en_el_celular(dia):
    at = abrir(dia)
    at.session_state["ing_vista"] = "resumen"
    at.run()
    assert not at.exception and not at.metric
    assert any(m.value.startswith("**7** cirugías") for m in at.markdown)
