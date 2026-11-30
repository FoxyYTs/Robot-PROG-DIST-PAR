import math

import numpy as np
import cv2

from carrito_sim.camara_esp32 import jpeg_a_bgr
from carrito_sim.detector import buscar_pelota
from carrito_sim.puente import SIN_ECO, distancia_cm, orden_efectiva
from carrito_sim.seguidor import ADELANTE, ALTO, DERECHA, EVADIR, IZQUIERDA, decidir


def test_distancia_cm():
    assert distancia_cm([0.5, 0.3, math.inf]) == 30
    assert distancia_cm([math.inf, -math.inf]) == SIN_ECO
    assert distancia_cm([2.0]) == SIN_ECO  # más allá del tope de pulseIn = sin eco
    assert distancia_cm([]) == SIN_ECO


def test_orden_efectiva():
    assert orden_efectiva(1, False) == 1
    assert orden_efectiva(1, True) == 0   # freno local
    assert orden_efectiva(2, True) == 2   # puede retroceder
    assert orden_efectiva(3, True) == 3
    assert orden_efectiva(9, False) == 0  # código desconocido


def test_buscar_pelota():
    img = np.full((240, 320, 3), 200, np.uint8)
    assert buscar_pelota(img) is None
    cv2.circle(img, (240, 120), 20, (0, 0, 230), -1)  # BGR rojo, a la derecha
    x, area, _ = buscar_pelota(img)
    assert abs(x - 0.5) < 0.05
    assert abs(area - math.pi * 20 ** 2 / (240 * 320)) < 0.005


def test_decidir():
    assert decidir(None, 999) == IZQUIERDA
    assert decidir((0.5, 0.01), 999) == DERECHA
    assert decidir((-0.5, 0.01), 999) == IZQUIERDA
    assert decidir((0.0, 0.01), 999) == ADELANTE
    assert decidir((0.0, 0.01), 24) == EVADIR  # algo cerca pero la pelota lejos: un mueble
    assert decidir((0.0, 0.08), 24) == ALTO    # lo cerca es la pelota
    assert decidir((0.0, 0.2), 999) == ALTO


def test_jpeg_a_bgr():
    img = np.zeros((240, 320, 3), np.uint8)
    img[:, :160] = (0, 0, 230)  # mitad izquierda roja
    bgr = jpeg_a_bgr(cv2.imencode('.jpg', img)[1].tobytes())
    assert bgr.shape == (240, 320, 3)
    assert bgr[120, 40, 2] > 200 and bgr[120, 280, 2] < 30
    assert jpeg_a_bgr(b'no es jpeg') is None
