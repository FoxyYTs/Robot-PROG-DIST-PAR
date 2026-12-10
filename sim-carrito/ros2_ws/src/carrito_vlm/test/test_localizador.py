# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
from carrito_vlm.localizador import llego_por_caja


def test_llegada_por_caja():
    assert not llego_por_caja((0.02, 0.10, 0.38, 0.69))  # bolsa a ~1 m (10-dic): todavía lejos
    assert llego_por_caja((0.10, 0.05, 0.62, 0.80))      # bolsa a ~40 cm
    assert llego_por_caja((0.35, 0.60, 0.64, 0.80))      # objeto bajo: conserva el umbral de 0,28
