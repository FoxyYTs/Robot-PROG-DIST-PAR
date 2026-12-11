# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
import math

from carrito_sim.seguidor import ALTO, DERECHA, IZQUIERDA
from carrito_vlm.evaluar import hueco
from carrito_vlm.hibrido import INTENCIONES, ejecutar, hay_evento, maniobra
from carrito_vlm.piloto import ACCIONES, armar_prompt, con_pulso, mision_cumplida
from carrito_vlm.vlm import parsear


def test_parsear():
    assert parsear('{"razon": "la veo a la izquierda", "accion": "izquierda"}', 'accion', ACCIONES) == \
        ('IZQUIERDA', 'la veo a la izquierda')
    assert parsear('Claro: {"razon": "x", "accion": "ADELANTE"} listo', 'accion', ACCIONES)[0] == 'ADELANTE'
    assert parsear('{"razon": "x", "accion": "SALTAR"}', 'accion', ACCIONES)[0] is None
    assert parsear('{"razon": "x", "accion": ', 'accion', ACCIONES)[0] is None
    assert parsear('no sé', 'accion', ACCIONES)[0] is None
    assert parsear('', 'accion', ACCIONES)[0] is None
    assert parsear('{"razon": "x", "intencion": "RODEAR_IZQ"}', 'intencion', INTENCIONES)[0] == 'RODEAR_IZQ'


def test_armar_prompt():
    p = armar_prompt('busca la pelota', 999, [])
    assert 'nada a menos de 1 m' in p and 'ninguna' in p
    p = armar_prompt('busca la pelota', 34.2, ['IZQUIERDA', 'ADELANTE'])
    assert 'obstáculo a 34 cm' in p and 'IZQUIERDA, ADELANTE' in p
    assert 'gira otra vez a la IZQUIERDA' in p
    assert 'gira otra vez' not in armar_prompt('x', 999, ['ADELANTE'])


def test_vla_pulso_y_llegada():
    assert con_pulso(4, 0.25) == 4 | 5 << 3
    assert con_pulso(1, 1.0) == 1 | 20 << 3
    assert con_pulso(1, 9) == 1 | 31 << 3  # no se sale del byte
    assert mision_cumplida('ALTO', 34, ['ATRAS'])
    assert not mision_cumplida('ALTO', 999, ['ADELANTE'])  # un solo ALTO de lejos no basta
    assert mision_cumplida('ALTO', 999, ['ADELANTE', 'ALTO'])
    assert not mision_cumplida('ADELANTE', 20, ['ALTO'])
    assert not mision_cumplida(None, 20, ['ALTO'])  # respuesta inválida


def test_ejecutar():
    assert ejecutar('BUSCAR_IZQ', None, 999) == IZQUIERDA
    assert ejecutar('BUSCAR_DER', None, 999) == DERECHA
    assert ejecutar('DETENERSE', (0.0, 0.01), 999) == ALTO
    assert ejecutar('ACERCARSE', (0.8, 0.01), 999) == DERECHA
    assert ejecutar('ACERCARSE', (0.5, 0.01), 999) == 6  # CURVA_DER: se acerca curvando
    assert ejecutar('ACERCARSE', (0.0, 0.01), 24) == ALTO  # obstáculo: frena y hay_evento consulta


def test_maniobra():
    assert IZQUIERDA in maniobra('RODEAR_IZQ') and DERECHA not in maniobra('RODEAR_IZQ')
    assert None not in maniobra('RODEAR_DER')


def test_hay_evento():
    assert hay_evento('ACERCARSE', (0.0, 0.01), None, 999)
    assert hay_evento('BUSCAR_IZQ', None, (0.4, 0.01), 999)
    assert hay_evento('ACERCARSE', (0.0, 0.01), (0.0, 0.01), 24)
    assert hay_evento('ACERCARSE', (0.0, 0.01), (0.0, 0.01), 999) is None
    assert hay_evento('ACERCARSE', (0.0, 0.08), (0.0, 0.08), 24) is None  # lo cerca es la pelota


def test_hueco():
    assert math.isclose(hueco((0, 0), (0.475, 0)), 0.30)


def test_caja_valida_y_objeto():
    from carrito_vlm.localizador import objeto_de
    from carrito_vlm.vlm import caja_valida
    assert caja_valida({'found': True, 'bbox_2d': [244, 10, 806, 490]}) == (0.244, 0.01, 0.806, 0.49)
    assert caja_valida({'found': False, 'bbox_2d': [0, 0, 1000, 1000]}) is None
    assert caja_valida({'found': True, 'bbox_2d': [0, 0, 1000, 1000]}) is None  # toda la imagen = no lo vio
    assert caja_valida({'found': True, 'bbox_2d': [1, 2, 3]}) is None
    assert caja_valida('nada') is None
    assert objeto_de({'objetivo': 'objeto:silla'}) == 'silla'
    assert objeto_de({'objetivo': 'bano'}) is None and objeto_de(None) is None
    from carrito_vlm.localizador import consulta
    assert consulta("multimeter", "small yellow box") == "multimeter (it looks like a small yellow box)"
    assert consulta("shoe", None) == "shoe"
