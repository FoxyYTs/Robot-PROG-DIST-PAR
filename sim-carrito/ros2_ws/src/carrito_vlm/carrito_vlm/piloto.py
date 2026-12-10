# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Piloto VLM puro: parar → foto → el VLM elige la acción → moverse un rato → repetir."""
import json
import math
import threading
import time

import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Range
from std_msgs.msg import String, UInt8

from carrito_sim.mision import Mision
from carrito_vlm.vlm import SIN_ECO, consultar, jpeg_b64, texto_distancia

ACCIONES = ['ALTO', 'ADELANTE', 'ATRAS', 'IZQUIERDA', 'DERECHA']  # índice = código de /car/command

SISTEMA = (
    'Eres el piloto de un carrito robot pequeño. La imagen es lo que ve su cámara frontal. '
    'Eliges UNA acción para el siguiente paso:\n'
    'ADELANTE: avanza unos 25 cm.\n'
    'ATRAS: retrocede unos 15 cm.\n'
    'IZQUIERDA: gira unos 25 grados a la izquierda sin avanzar.\n'
    'DERECHA: gira unos 25 grados a la derecha sin avanzar.\n'
    'ALTO: no se mueve. Úsala solo cuando la misión esté cumplida.\n'
    'Reglas: si el objetivo no se ve, gira para buscarlo. Si se ve hacia un lado de la imagen, gira hacia ese lado. '
    'Si está al centro y todavía lejos, avanza. Si está al frente y el sensor marca menos de 40 cm, ya llegaste: '
    'ALTO, sin retroceder. Si un mueble o pared bloquea el camino, retrocede o gira para rodearlo. '
    'En "razon" describe en una frase corta qué ves y por qué eliges la acción.'
)


def armar_prompt(mision, distancia_cm, historial):
    previas = ', '.join(historial) if historial else 'ninguna'
    # Sin esto el modelo alterna IZQUIERDA y DERECHA al buscar y el carrito oscila sin dar la vuelta
    giro = next((a for a in reversed(historial) if a in ('IZQUIERDA', 'DERECHA')), None)
    pista = (f'Si el objetivo todavía no se ve, gira otra vez a la {giro}: '
             'alternar izquierda y derecha te deja mirando lo mismo.\n') if giro else ''
    return (f'Misión: {mision}\n'
            f'Sensor ultrasónico frontal: {texto_distancia(distancia_cm)}.\n'
            f'Últimas acciones: {previas}.\n'
            f'{pista}'
            '¿Cuál es la siguiente acción?')


class Piloto(Node):
    def __init__(self):
        super().__init__('piloto_vlm')
        self.declare_parameter('modelo', 'qwen3-vl:4b-instruct')
        self.declare_parameter('mision', 'busca la pelota roja y detente frente a ella, sin chocarla')
        self.declare_parameter('t_adelante', 1.0)
        self.declare_parameter('t_atras', 0.6)
        self.declare_parameter('t_giro', 0.45)
        self.declare_parameter('timeout', 10.0)
        self.bridge = CvBridge()
        self.imagen = None
        self.distancia = SIN_ECO
        self.orden = 0
        self.historial = []
        self.mision = Mision(self, 'vla')
        self.pub = self.create_publisher(UInt8, 'car/command', 10)
        self.pub_decision = self.create_publisher(String, 'car/decision', 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        self.create_timer(0.2, self.publicar)  # 5 Hz: el watchdog del carrito frena a los 500 ms
        threading.Thread(target=self.ciclo, daemon=True).start()

    def p(self, nombre):
        return self.get_parameter(nombre).value

    def imagen_cbk(self, msg):
        self.imagen = msg

    def distancia_cbk(self, msg):
        self.distancia = msg.range * 100 if math.isfinite(msg.range) else SIN_ECO

    def publicar(self):
        if not self.mision.activa:
            return
        self.pub.publish(UInt8(data=self.orden))

    def ciclo(self):
        duracion = {1: 't_adelante', 2: 't_atras', 3: 't_giro', 4: 't_giro'}
        while rclpy.ok():
            self.orden = 0
            time.sleep(0.4)  # que el carrito se asiente y llegue una foto sin movimiento
            if not self.mision.activa:
                self.historial = []
                continue
            if self.imagen is None:
                continue
            bgr = self.bridge.imgmsg_to_cv2(self.imagen, 'bgr8')
            distancia = self.distancia
            accion, razon, segundos = consultar(
                self.p('modelo'), SISTEMA, armar_prompt(self.mision.texto or self.p('mision'), distancia, self.historial),
                jpeg_b64(bgr), 'accion', ACCIONES, self.p('timeout'))
            self.pub_decision.publish(String(data=json.dumps(
                {'accion': accion or 'ALTO', 'razon': razon, 'latencia': round(segundos, 2),
                 'distancia_cm': round(distancia), 'valida': accion is not None, 'fuente': 'vla'}, ensure_ascii=False)))
            if accion is None:
                self.get_logger().warn(f'Respuesta no válida ({segundos:.1f} s): {razon}. ALTO')
                time.sleep(1.0)
                continue
            self.get_logger().info(f'{accion} ({segundos:.1f} s): {razon}')
            self.historial = (self.historial + [accion])[-3:]
            codigo = ACCIONES.index(accion)
            if codigo:
                self.orden = codigo
                time.sleep(self.p(duracion[codigo]))


def main(args=None):
    rclpy.init(args=args)
    nodo = Piloto()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.orden = 0
        nodo.publicar()
        nodo.destroy_node()
        rclpy.try_shutdown()
