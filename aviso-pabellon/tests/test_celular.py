"""Etapa 9: vista de celular de «Ingreso de información» (tarjetas, detalle en pantalla propia, acciones).
Se dibuja la pestaña con streamlit.testing (sin navegador). Todos los datos son FICTICIOS."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import tabla_dia
from tests.test_ingreso import FECHA, cirugia
from tests.test_planilla_guardada import leer

QUIEN = "Operadora Ficticia"


def pestana(carpeta: str) -> None:
    """La pestaña tal como la llama app.py (en AppTest, el script es esta función)."""
    from datetime import date
    from pathlib import Path

    import streamlit as st

    import ingreso
    st.session_state.setdefault("ing_fecha", date(2026, 12, 17))
    ingreso.mostrar(Path(carpeta), None, [], "prueba")


@pytest.fixture
def dia(tmp_path):
    tabla_dia.importar(tmp_path, leer(), "tabla_ficticia.xlsx", QUIEN)            # 6 de la planilla (E-001…E-006)
    tabla_dia.crear(tmp_path, FECHA, cirugia(pabellon=9, hora="11:00"), QUIEN)  # 1 a mano (M-001)
    return tmp_path


def abrir(carpeta: Path, celular=True) -> AppTest:
    at = AppTest.from_function(pestana, args=(str(carpeta),), default_timeout=20)
    if celular is not None:
        at.session_state["ing_movil"] = celular
    at.session_state["ing_quien"] = QUIEN
    return at.run()


def botones(at: AppTest) -> list[str]:
    return [b.label for b in at.button]


def test_sin_encabezados_parte_en_vista_de_computador(dia):
    at = abrir(dia, celular=None)
    assert not at.exception
    assert at.session_state["ing_movil"] is False
    assert "Ver detalle ›" not in botones(at)


def test_lista_de_tarjetas(dia):
    at = abrir(dia)
    assert not at.exception
    assert botones(at).count("Ver detalle ›") == 7
    assert "＋ Nueva cirugía" in botones(at)
    # En el celular no se ofrece pegar desde Excel (sí la tabla, el resumen y la nueva cirugía).
    vistas = at.get("button_group")[0].proto.options
    assert len(vistas) == 3
    # La tarjeta de la cirugía para revisar muestra el motivo.
    assert any("⚠️ La hora «2H» se leyó como 14:00" in c.value for c in at.caption)
    # Buscar filtra las tarjetas.
    at.text_input(key="ing_buscar").input("E-002").run()
    assert botones(at).count("Ver detalle ›") == 1


def test_detalle_y_acciones(dia):
    at = abrir(dia)
    at.button(key="ing_ver_E-001").click().run()
    assert not at.exception
    assert any(m.value.startswith("#### E-001") for m in at.markdown)
    assert {"‹ Volver a la lista", "✏️ Editar", "⧉ Duplicar", "🗑️ Eliminar"} <= set(botones(at))
    # Eliminar pide confirmación en la misma pantalla.
    eliminar = next(b for b in at.button if b.label == "🗑️ Eliminar")
    eliminar.click().run()
    assert any("¿Eliminar E-001?" in w.value for w in at.warning)
    next(b for b in at.button if b.label == "Sí, eliminar").click().run()
    assert tabla_dia.estados_del_dia(tabla_dia.leer_dia(dia, FECHA))["E-001"] == "eliminada"
    assert "↩️ Recuperar" in botones(at)                                         # sigue en el detalle
    next(b for b in at.button if b.label == "↩️ Recuperar").click().run()
    assert tabla_dia.estados_del_dia(tabla_dia.leer_dia(dia, FECHA))["E-001"] != "eliminada"
    at.button(key="ing_volver").click().run()
    assert botones(at).count("Ver detalle ›") == 7


def test_editar_desde_el_detalle_vuelve_al_detalle(dia):
    at = abrir(dia)
    at.button(key="ing_ver_M-001").click().run()
    next(b for b in at.button if b.label == "✏️ Editar").click().run()
    assert any(m.value == "#### Editar M-001" for m in at.markdown)
    assert "‹ Volver" in botones(at)
    at.text_input(key="ing_proc").input("Procedimiento ficticio editado").run()
    next(b for b in at.button if b.label == "Guardar cambios").click().run()
    assert not at.exception
    assert any("Cambios guardados en M-001" in s.value for s in at.success)
    assert any(m.value.startswith("#### M-001") for m in at.markdown)            # de vuelta en su detalle
    reg = next(r for r in tabla_dia.leer_dia(dia, FECHA)["cirugias"] if r["id"] == "M-001")
    assert reg["procedimiento"] == "Procedimiento ficticio editado"


def test_boton_flotante_abre_el_formulario(dia):
    at = abrir(dia)
    at.button(key="ing_nueva_flotante").click().run()
    assert not at.exception
    assert any(m.value == "#### Nueva cirugía" for m in at.markdown)
    assert {"Guardar", "Guardar y crear otra", "Guardar borrador", "‹ Volver"} <= set(botones(at))


def test_duplicar_desde_el_detalle_muestra_la_copia(dia):
    at = abrir(dia)
    at.button(key="ing_ver_E-002").click().run()
    next(b for b in at.button if b.label == "⧉ Duplicar").click().run()
    assert not at.exception
    assert any("M-002" in s.value and "borrador" in s.value for s in at.success)
    assert botones(at).count("Ver detalle ›") == 1                               # la lista filtrada en borradores
    assert next(r for r in tabla_dia.leer_dia(dia, FECHA)["cirugias"] if r["id"] == "M-002")["duplicada_de"] == "E-002"


def test_al_subir_una_planilla_de_otro_dia_pasa_a_su_fecha(tmp_path):
    """La pestaña se dibuja antes de subir la planilla (con la fecha de hoy); al subirla pasa a la fecha de ella."""
    from datetime import date

    from tests.test_planilla_guardada import leer

    def con_planilla(carpeta: str) -> None:
        from datetime import date
        from pathlib import Path

        import streamlit as st

        import ingreso
        st.session_state.setdefault("ing_fecha", date(2026, 12, 18))  # «hoy», sin planilla todavía
        ingreso.mostrar(Path(carpeta), st.session_state.get("planilla_prueba"), [], "prueba")

    tabla_dia.importar(tmp_path, leer(), "tabla_ficticia.xlsx", QUIEN)  # planilla del 17-12
    at = AppTest.from_function(con_planilla, args=(str(tmp_path),), default_timeout=20)
    at.session_state["ing_movil"] = False
    at.run()
    assert at.session_state["ing_fecha"] == date(2026, 12, 18)
    at.session_state["planilla_prueba"] = leer()                       # se sube la planilla
    at.run()
    assert not at.exception
    assert at.session_state["ing_fecha"] == date(2026, 12, 17)
    # Si la persona vuelve a otra fecha, se respeta (la planilla ya se vio).
    at.session_state["ing_fecha"] = date(2026, 12, 18)
    at.run()
    assert at.session_state["ing_fecha"] == date(2026, 12, 18)
