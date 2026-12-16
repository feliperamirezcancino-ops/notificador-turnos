"""Validación y normalización de RUT chileno (módulo 11)."""
from __future__ import annotations

import re


def calcular_dv(cuerpo: int) -> str:
    """Dígito verificador: se multiplican los dígitos de derecha a izquierda por la serie
    2,3,4,5,6,7 (cíclica), se suman, y dv = 11 - (suma mod 11); 11 -> '0', 10 -> 'K'."""
    suma, factor = 0, 2
    for digito in reversed(str(cuerpo)):
        suma += int(digito) * factor
        factor = 2 if factor == 7 else factor + 1
    resto = 11 - (suma % 11)
    return {11: "0", 10: "K"}.get(resto, str(resto))


def normalizar_rut(valor: object) -> str | None:
    """Devuelve el RUT como '12345678-K' o None si no tiene forma de RUT.
    No valida el dígito verificador (usar es_rut_valido)."""
    if valor is None:
        return None
    texto = re.sub(r"[^0-9kK]", "", str(valor).strip()).upper()
    if len(texto) < 2 or not texto[:-1].isdigit():
        return None
    cuerpo, dv = texto[:-1].lstrip("0"), texto[-1]
    if not cuerpo:
        return None
    return f"{cuerpo}-{dv}"


def es_rut_valido(valor: object) -> bool:
    rut = normalizar_rut(valor)
    if not rut:
        return False
    cuerpo, dv = rut.split("-")
    return 1_000_000 <= int(cuerpo) <= 99_999_999 and calcular_dv(int(cuerpo)) == dv
