# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
import math

import numpy as np
import cv2

from carrito_sim.camara_esp32 import jpeg_a_bgr
from carrito_sim.detector import buscar_objetivo
from carrito_sim.puente import SIN_ECO, distancia_cm, orden_efectiva
from carrito_sim.seguidor import ADELANTE, ALTO, CURVA_DER, CURVA_IZQ, DERECHA, EVADIR, IZQUIERDA, decidir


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
    assert buscar_objetivo(img) is None
    cv2.circle(img, (240, 120), 20, (0, 0, 230), -1)  # BGR rojo, a la derecha
    x, area, _ = buscar_objetivo(img)
    assert abs(x - 0.5) < 0.05
    assert abs(area - math.pi * 20 ** 2 / (240 * 320)) < 0.005


def test_decidir():
    assert decidir(None, 999) == IZQUIERDA
    assert decidir(None, 999, DERECHA) == DERECHA          # busca hacia donde se perdió
    assert decidir((0.8, 0.01), 999) == DERECHA            # muy corrido: gira en el sitio
    assert decidir((0.45, 0.01), 999) == CURVA_DER         # algo corrido: avanza curvando
    assert decidir((-0.45, 0.01), 999) == CURVA_IZQ
    assert decidir((0.45, 0.01), 24) == DERECHA            # pegado: corrige sin avanzar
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


def test_colores_casa():
    """Cada marca se encuentra solo con su objetivo; la pared beige, el sofá y la madera no cuentan."""
    marcas = {'bano': (230, 50, 13), 'dormitorio': (25, 204, 13), 'sala': (13, 217, 242), 'pelota_roja': (13, 13, 230)}  # BGR
    fondo = np.full((240, 320, 3), (191, 222, 230), np.uint8)  # pared beige
    cv2.rectangle(fondo, (0, 200), (320, 240), (127, 89, 77), -1)  # sofá azul grisáceo
    cv2.rectangle(fondo, (0, 0), (60, 60), (56, 92, 128), -1)      # mueble de madera
    for objetivo in marcas:
        assert buscar_objetivo(fondo, objetivo) is None, objetivo
    for nombre, bgr in marcas.items():
        img = fondo.copy()
        cv2.circle(img, (80, 120), 20, bgr, -1)
        for objetivo in marcas:
            r = buscar_objetivo(img, objetivo)
            assert (r is not None) == (objetivo == nombre), (nombre, objetivo)


def test_separar_jpegs():
    from carrito_sim.camara_esp32 import separar_jpegs
    a = b'\xff\xd8' + b'\x01\xff\x00\x02' + b'\xff\xd9'  # FF00 dentro de los datos no corta el frame
    b = b'\xff\xd8' + b'\x03' + b'\xff\xd9'
    cabecera = b'\r\n--frame\r\nContent-Type: image/jpeg\r\n\r\n'
    flujo = cabecera + a + cabecera + b + cabecera + b'\xff\xd8\x04'
    frames, resto = separar_jpegs(flujo)
    assert frames == [a, b] and resto == b'\xff\xd8\x04'
    # El mismo flujo partido en trozos de 3 bytes da los mismos frames
    buf, todos = b'', []
    for k in range(0, len(flujo), 3):
        f, buf = separar_jpegs(buf + flujo[k:k + 3])
        todos += f
    assert todos == [a, b]
    assert separar_jpegs(b'basura sin marcadores')[0] == []


def test_mejorar_aclara_sin_cambiar_tamano():
    from carrito_sim.camara_esp32 import mejorar
    img = np.zeros((240, 320, 3), np.uint8)
    img[:, :160] = (20, 25, 30)   # sombra
    img[:, 160:] = (40, 45, 60)
    out = mejorar(img)
    assert out.shape == img.shape and out.dtype == np.uint8
    assert out.mean() >= img.mean()  # no oscurece


def test_rango_desde_muestra():
    from carrito_sim.detector import rango_desde_muestra
    verde = np.array([[h, 180, 120] for h in range(55, 81)] * 10)
    [(bajo, alto)] = rango_desde_muestra(verde)
    assert bajo[0] <= 56 and alto[0] >= 79 and bajo[1] >= 60 and bajo[2] >= 30
    # Rojo que cruza el borde 180/0: dos tramos y ninguno abarca los verdes
    rojo = np.array([[h % 180, 200, 150] for h in range(174, 187)] * 10)
    tramos = rango_desde_muestra(rojo)
    assert len(tramos) == 2 and all(a[0] - b[0] < 30 for b, a in tramos)


def test_buscar_marcador():
    from carrito_sim.detector import MARCADORES, buscar_marcador, _DICCIONARIO
    img = np.full((240, 320, 3), 255, np.uint8)
    marca = cv2.aruco.drawMarker(_DICCIONARIO, MARCADORES['dormitorio'], 60)
    img[90:150, 200:260] = cv2.cvtColor(marca, cv2.COLOR_GRAY2BGR)  # a la derecha, con borde blanco
    x, area, _ = buscar_marcador(img, 'dormitorio')
    assert 0.3 < x < 0.6 and 0.03 < area < 0.06
    assert buscar_marcador(img, 'bano') is None        # otro marcador
    assert buscar_marcador(img, 'pelota_roja') is None  # la pelota no tiene marcador


def test_esperar_al_vlm():
    from carrito_sim.seguidor import ESPERAR
    assert decidir(ESPERAR, 999) == ALTO
    assert decidir(None, 999) == IZQUIERDA


def test_objeto_libre_llega_por_ultrasonico():
    assert decidir((0.0, 0.02, True), 24) == ALTO       # cerca y centrado: llegó, aunque la caja sea chica
    assert decidir((0.0, 0.02, True), 80) == ADELANTE
    assert decidir((0.8, 0.02, True), 80) == DERECHA   # muy corrido: primero se centra en el sitio
    assert decidir((0.45, 0.02, True), 80) == CURVA_DER  # algo corrido: se acerca curvando
    assert decidir((0.0, 0.02), 24) == EVADIR           # el de color sí esquiva si el objetivo se ve chico


def test_puente_curvas():
    assert orden_efectiva(5, False) == 5 and orden_efectiva(6, False) == 6
    assert orden_efectiva(5, True) == 0 and orden_efectiva(6, True) == 0  # las curvas avanzan: freno
    assert orden_efectiva(7, False) == 0
