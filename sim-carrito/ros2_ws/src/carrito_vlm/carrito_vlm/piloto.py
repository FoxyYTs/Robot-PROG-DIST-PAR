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

QUIETO_S = 1.2  # tras cada paso, dejar que el carrito pare y llegue una foto nueva (la de mitad del giro sale movida)
MARGEN_S = 0.4  # la orden se sostiene esto de más: el paso lo corta el ESP32
LLEGADA_CM = 40  # el mismo límite que se le da al modelo en SISTEMA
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


def con_pulso(codigo, segundos):
    """Byte de /car/command: 3 bits bajos = código, 5 altos = duración × 50 ms, que mide el ESP32."""
    return codigo | min(31, round(segundos / 0.05)) << 3


def mision_cumplida(accion, distancia_cm, historial):
    """ALTO con algo cerca, o dos ALTO seguidos (los objetos bajos no los ve el ultrasónico)."""
    return accion == 'ALTO' and (distancia_cm < LLEGADA_CM or historial[-1:] == ['ALTO'])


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
        self.declare_parameter('t_giro', 0.25)
        self.declare_parameter('timeout', 10.0)
        self.bridge = CvBridge()
        self.imagen = None
        self.distancia = SIN_ECO
        self.orden = 0
        self.historial = []
        self.cumplida = None  # texto de la misión en la que ya llegó: no se vuelve a preguntar hasta que cambie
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
        anterior = None  # misión de la vuelta anterior
        while rclpy.ok():
            self.orden = 0
            time.sleep(0.4)  # que el carrito se asiente y llegue una foto sin movimiento
            if not self.mision.activa:
                anterior = None
                continue
            texto = self.mision.texto or self.p('mision')
            if texto != anterior:
                anterior, self.historial, self.cumplida = texto, [], None
            if self.imagen is None or texto == self.cumplida:
                continue
            bgr = self.bridge.imgmsg_to_cv2(self.imagen, 'bgr8')
            distancia = self.distancia
            accion, razon, segundos = consultar(
                self.p('modelo'), SISTEMA, armar_prompt(texto, distancia, self.historial),
                jpeg_b64(bgr), 'accion', ACCIONES, self.p('timeout'))
            if not self.mision.activa or texto != (self.mision.texto or self.p('mision')):
                continue  # la misión cambió o se canceló mientras preguntaba
            llego = mision_cumplida(accion, distancia, self.historial)
            if llego and self.mision.con_ag:  # sin AG (evaluaciones) sigue decidiendo: nadie le avisa de otra misión
                self.cumplida = texto
            self.pub_decision.publish(String(data=json.dumps(
                {'accion': 'LLEGUE' if llego else accion or 'ALTO', 'razon': razon, 'latencia': round(segundos, 2),
                 'distancia_cm': round(distancia), 'valida': accion is not None, 'fuente': 'vla'}, ensure_ascii=False)))
            if accion is None:
                self.get_logger().warn(f'Respuesta no válida ({segundos:.1f} s): {razon}. ALTO')
                time.sleep(1.0)
                continue
            self.get_logger().info(f'{accion} ({segundos:.1f} s): {razon}')
            self.historial = (self.historial + [accion])[-3:]
            codigo = ACCIONES.index(accion)
            if codigo:
                segundos = self.p(duracion[codigo])
                self.orden = con_pulso(codigo, segundos)
                time.sleep(segundos + MARGEN_S)
                self.orden = 0
                time.sleep(QUIETO_S)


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
