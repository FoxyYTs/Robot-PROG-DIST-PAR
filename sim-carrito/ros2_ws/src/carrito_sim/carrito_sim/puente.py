# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""ESP32 virtual: la misma interfaz y las mismas reglas que esp32-carrito/src/main.cpp, pero mueve el carrito de Gazebo."""
import math

import rclpy
from geometry_msgs.msg import Twist
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan, Range
from std_msgs.msg import UInt8

TIMEOUT_NS = 500_000_000  # sin órdenes en este tiempo → ALTO
DIST_MIN_CM = 20          # más cerca que esto no se deja avanzar
ECO_MAX_CM = 103          # pulseIn(..., 6000) del firmware: más lejos cuenta como sin eco
SIN_ECO = 999

# shortcut: velocidades inventadas, calibrar con el carrito real
V, W = 0.25, 1.0
# Código → (lineal m/s, angular rad/s), mismo orden que TABLA del firmware
# 5 y 6: curvas (las dos ruedas adelante, la interior al ~45 %): avanza un poco menos y gira la mitad
VELOCIDADES = [(0.0, 0.0), (V, 0.0), (-V, 0.0), (0.0, W), (0.0, -W), (0.7 * V, W / 2), (0.7 * V, -W / 2)]
NOMBRES = ['ALTO', 'ADELANTE', 'ATRAS', 'IZQUIERDA', 'DERECHA', 'CURVA_IZQ', 'CURVA_DER']
AVANCE = (1, 5, 6)  # órdenes que van hacia adelante: el freno por obstáculo las corta


def distancia_cm(rangos):
    """Lo que mediría el HC-SR04: el rayo más corto, o SIN_ECO si nada está a menos de ~1 m."""
    validos = [r for r in rangos if math.isfinite(r) and r > 0]
    if not validos:
        return SIN_ECO
    d = min(validos) * 100
    return d if d <= ECO_MAX_CM else SIN_ECO


def orden_efectiva(cmd, obstaculo):
    if cmd > 6:
        return 0  # código desconocido → ALTO
    if cmd in AVANCE and obstaculo:
        return 0  # freno local: ATRÁS y giros sí se permiten para salir
    return cmd


class Puente(Node):
    def __init__(self):
        super().__init__('carrito_node')
        self.actual = 0
        self.ultima_orden = self.get_clock().now()
        self.obstaculo = False
        self.byte = 0        # última orden recibida, con su duración
        self.fin_pulso = None
        self.pub_vel = self.create_publisher(Twist, 'cmd_vel', 10)
        self.pub_dist = self.create_publisher(Range, 'car/distancia', 10)
        self.create_subscription(UInt8, 'car/command', self.cmd_cbk, qos_profile_sensor_data)
        self.create_subscription(LaserScan, 'ultrasonido/scan', self.scan_cbk, qos_profile_sensor_data)
        self.create_timer(0.02, self.loop)

    def aplicar(self, cmd):
        cmd = orden_efectiva(cmd, self.obstaculo)
        if cmd != self.actual:
            self.get_logger().info(f'{NOMBRES[cmd]} ({cmd})')
        self.actual = cmd

    def cmd_cbk(self, msg):
        self.ultima_orden = self.get_clock().now()
        pasos = msg.data >> 3  # igual que el firmware: 5 bits altos = duración × 50 ms, el mismo pulso no se repite
        if pasos and msg.data == self.byte:
            return
        self.byte = msg.data
        self.fin_pulso = self.ultima_orden.nanoseconds + pasos * 50_000_000 if pasos else None
        self.aplicar(msg.data & 7)

    def scan_cbk(self, msg):
        d = distancia_cm(msg.ranges)
        obstaculo = d < DIST_MIN_CM
        if obstaculo != self.obstaculo:
            self.get_logger().info(f'Obstaculo a {d:.0f} cm' if obstaculo else 'Camino libre')
        self.obstaculo = obstaculo

        r = Range()
        r.header = msg.header
        r.radiation_type = Range.ULTRASOUND
        r.field_of_view = 0.26
        r.min_range = 0.02
        r.max_range = ECO_MAX_CM / 100
        r.range = math.inf if d == SIN_ECO else d / 100  # REP 117: +inf = nada en rango
        self.pub_dist.publish(r)

    def loop(self):
        if self.fin_pulso and self.get_clock().now().nanoseconds >= self.fin_pulso:
            self.fin_pulso = None
            self.aplicar(0)
        if self.actual and (self.get_clock().now() - self.ultima_orden).nanoseconds > TIMEOUT_NS:
            self.aplicar(0)
        if self.obstaculo and self.actual in AVANCE:
            self.aplicar(0)
        v, w = VELOCIDADES[self.actual]
        t = Twist()
        t.linear.x = v
        t.angular.z = w
        self.pub_vel.publish(t)


def main(args=None):
    rclpy.init(args=args)
    nodo = Puente()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.pub_vel.publish(Twist())
        nodo.destroy_node()
        rclpy.try_shutdown()
