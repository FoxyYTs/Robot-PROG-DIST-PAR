# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Regla temporal "buscar la pelota y acercarse". La reemplaza el VLM/LLM, que publicará en el mismo /car/command."""
import math

import rclpy
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Range
from std_msgs.msg import UInt8

from carrito_sim.mision import Mision

ALTO, ADELANTE, ATRAS, IZQUIERDA, DERECHA, CURVA_IZQ, CURVA_DER = range(7)  # 5 y 6: avanzar curvando (giros suaves)
GIRO_FUERTE = 0.6  # |x| mayor: girar en el sitio; entre CENTRADA y esto: avanzar curvando
CENTRADA = 0.3       # |x| menor que esto cuenta como pelota al frente; mayor que un paso de giro (W·0,2 s) para no zigzaguear
LLEGADA_CM = 25      # un poco antes del freno de 20 cm del puente
AREA_LLEGADA = 0.15  # la pelota a ~25 cm ocupa ~0,2 de la imagen
AREA_CERCA = 0.05    # a ~50 cm; si el ultrasónico ve algo cerca y la pelota es más chica, es otra cosa
ESPERAR = 'esperar'  # el localizador espera al VLM (z = 0,5 en /car/objetivo): quedarse quieto
EVADIR = -1          # no es un código del carrito: pide la maniobra de esquivar
# shortcut: maniobra a ciegas de 0,2 s por paso (~15 cm atrás, ~45°, ~40 cm), el VLM debería elegir por dónde rodear
MANIOBRA = [ATRAS] * 3 + [None] * 4 + [ADELANTE] * 8  # None = girar hacia el lado de turno


def decidir(pelota, distancia_cm, lado=IZQUIERDA):
    """pelota = (x, area), (x, area, True) si viene del localizador, ESPERAR o None; distancia del ultrasónico (999 = sin eco).

    lado: hacia dónde buscar si no se ve (el último lado en que se vio; sin dato, izquierda = barrido de 360°).
    """
    if pelota == ESPERAR:
        return ALTO
    if pelota is None:
        return lado  # buscar girando hacia donde se perdió
    x, area = pelota[:2]
    if x > GIRO_FUERTE:
        return DERECHA
    if x < -GIRO_FUERTE:
        return IZQUIERDA
    if abs(x) > CENTRADA:
        cerca = distancia_cm <= LLEGADA_CM or area >= AREA_LLEGADA  # pegado: corregir en el sitio, sin avanzar
        if x > 0:
            return DERECHA if cerca else CURVA_DER
        return IZQUIERDA if cerca else CURVA_IZQ
    if len(pelota) > 2:  # objeto libre (VLM + tracker): la caja no crece al acercarse, llega por el ultrasónico
        return ALTO if distancia_cm <= LLEGADA_CM else ADELANTE
    if area >= AREA_LLEGADA:
        return ALTO  # llegó
    if distancia_cm <= LLEGADA_CM:
        return ALTO if area >= AREA_CERCA else EVADIR  # un mueble entre el carrito y la pelota
    return ADELANTE


class Seguidor(Node):
    def __init__(self):
        super().__init__('seguidor_pelota')
        self.pelota = None
        self.pulso = 0  # duración del paso en unidades de 50 ms (5 bits altos de la orden); 0 = continuo
        self.distancia = 999
        self.maniobra = []
        self.mision = Mision(self, 'regla')
        self.giro = DERECHA  # se alterna en cada evasión para probar los dos lados
        self.lado = IZQUIERDA  # último lado en que se vio el objetivo
        self.pub = self.create_publisher(UInt8, 'car/command', 10)
        self.create_subscription(Point, 'car/objetivo', self.pelota_cbk, 10)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        self.create_timer(0.2, self.publicar)  # 5 Hz: el watchdog del puente frena a los 500 ms

    def pelota_cbk(self, msg):
        antes = self.pelota
        self.pelota = (msg.x, msg.y, True) if msg.z > 1.5 else (msg.x, msg.y) if msg.z > 0.9 else (ESPERAR if msg.z > 0.4 else None)
        # Visible: recordar de qué lado está. No visible (z=0): el localizador manda en x la pista de lado (±1)
        if msg.z > 0.9 or (msg.z < 0.4 and msg.x != 0):
            if abs(msg.x) > 0.1:
                self.lado = DERECHA if msg.x > 0 else IZQUIERDA
        # El localizador manda en y cuánto dura el paso (z = 2 avanzar, z = 0 girar); lo mide el ESP32
        self.pulso = min(31, round(msg.y / 0.05)) if msg.z > 1.5 or msg.z < 0.4 else 0
        tipo = lambda p: p if p in (None, ESPERAR) else 'visto'
        if tipo(antes) != tipo(self.pelota) and not self.maniobra:
            self.publicar()  # empezar o cortar el paso ya, sin esperar el tick de 200 ms

    def distancia_cbk(self, msg):
        self.distancia = msg.range * 100 if math.isfinite(msg.range) else 999

    def publicar(self):
        if not self.mision.activa:
            self.maniobra = []
            return
        if not self.maniobra:
            cmd = decidir(self.pelota, self.distancia, self.lado)
            if cmd != EVADIR:
                self.pub.publish(UInt8(data=cmd | self.pulso << 3 if cmd != ALTO else ALTO))
                return
            self.get_logger().info('Obstaculo antes de la pelota: esquivando por la ' +
                                   ('derecha' if self.giro == DERECHA else 'izquierda'))
            self.maniobra = [self.giro if c is None else c for c in MANIOBRA]
            self.giro = IZQUIERDA if self.giro == DERECHA else DERECHA
        self.pub.publish(UInt8(data=self.maniobra.pop(0)))


def main(args=None):
    rclpy.init(args=args)
    nodo = Seguidor()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.try_shutdown()
