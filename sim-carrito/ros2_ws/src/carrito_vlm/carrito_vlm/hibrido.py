# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Piloto híbrido: el VLM elige la intención y un ejecutor a 5 Hz la cumple con el detector OpenCV y el ultrasónico."""
import json
import math
import threading
import time

import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Range
from std_msgs.msg import String, UInt8

from carrito_sim.seguidor import ALTO, DERECHA, EVADIR, IZQUIERDA, MANIOBRA, decidir
from carrito_sim.mision import Mision
from carrito_vlm.vlm import SIN_ECO, consultar, jpeg_b64, texto_distancia

INTENCIONES = ['ACERCARSE', 'BUSCAR_IZQ', 'BUSCAR_DER', 'RODEAR_IZQ', 'RODEAR_DER', 'DETENERSE']
PERIODO_S = 4.0  # revisión periódica aunque no pase nada

SISTEMA = (
    'Eres el planificador de un carrito robot pequeño. La imagen es lo que ve su cámara frontal. '
    'Un controlador automático cumple tu intención usando un detector de color que busca el objetivo de la misión. Elige UNA intención:\n'
    'ACERCARSE: ir hacia el objetivo que se ve; el controlador lo centra, avanza y frena frente a él.\n'
    'BUSCAR_IZQ / BUSCAR_DER: girar en el lugar hacia ese lado buscando el objetivo.\n'
    'RODEAR_IZQ / RODEAR_DER: esquivar un mueble o pared que bloquea el camino, saliendo por ese lado. '
    'Elige el lado con más espacio libre en la imagen.\n'
    'DETENERSE: quedarse quieto; solo si el objetivo ya está justo delante y cerca.\n'
    'En "razon" describe en una frase corta qué ves y por qué eliges la intención.'
)


def armar_prompt(mision, evento, actual, distancia_cm):
    return (f'Misión: {mision}\n'
            f'Evento: {evento}.\n'
            f'Intención actual: {actual}.\n'
            f'Sensor ultrasónico frontal: {texto_distancia(distancia_cm)}.\n'
            '¿Cuál es la siguiente intención?')


def ejecutar(intencion, pelota, distancia_cm):
    """Código 0–4 para las intenciones continuas (RODEAR va por maniobra)."""
    if intencion == 'ACERCARSE':
        cmd = decidir(pelota, distancia_cm)
        return ALTO if cmd == EVADIR else cmd  # el obstáculo lo convierte en evento hay_evento
    if intencion == 'BUSCAR_IZQ':
        return IZQUIERDA
    if intencion == 'BUSCAR_DER':
        return DERECHA
    return ALTO


def maniobra(intencion):
    giro = IZQUIERDA if intencion == 'RODEAR_IZQ' else DERECHA
    return [giro if c is None else c for c in MANIOBRA]


def hay_evento(intencion, pelota_antes, pelota, distancia_cm):
    """Motivo para consultar ya al VLM, o None."""
    if pelota_antes is not None and pelota is None:
        return 'se perdió de vista el objetivo'
    if pelota_antes is None and pelota is not None:
        return 'apareció el objetivo en la imagen'
    if intencion == 'ACERCARSE' and decidir(pelota, distancia_cm) == EVADIR:
        return 'hay un obstáculo delante y el objetivo todavía está lejos'
    return None


class Hibrido(Node):
    def __init__(self):
        super().__init__('piloto_hibrido')
        self.declare_parameter('modelo', 'qwen3-vl:4b-instruct')
        self.declare_parameter('mision', 'busca la pelota roja y detente frente a ella, sin chocarla')
        self.declare_parameter('timeout', 10.0)
        self.bridge = CvBridge()
        self.imagen = None
        self.distancia = SIN_ECO
        self.pelota = None
        self.pelota_antes = None
        self.intencion = 'DETENERSE'
        self.maniobra = []
        self.consultando = False
        self.esperando = False  # tras un evento se frena hasta que el VLM responda
        self.ultima_consulta = 0.0
        self.mision = Mision(self, 'vlm')
        self.pub = self.create_publisher(UInt8, 'car/command', 10)
        self.pub_decision = self.create_publisher(String, 'car/decision', 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        self.create_subscription(Point, 'car/objetivo', self.pelota_cbk, 10)
        self.create_timer(0.2, self.paso)

    def imagen_cbk(self, msg):
        self.imagen = msg

    def distancia_cbk(self, msg):
        self.distancia = msg.range * 100 if math.isfinite(msg.range) else SIN_ECO

    def pelota_cbk(self, msg):
        self.pelota = (msg.x, msg.y) if msg.z > 0.9 else None  # 0,5 = el localizador espera al VLM

    def consultar_vlm(self, evento, detener):
        if self.consultando or self.imagen is None:
            return
        self.consultando = True
        self.esperando = detener
        self.ultima_consulta = time.monotonic()
        threading.Thread(target=self.consulta, args=(evento,), daemon=True).start()

    def consulta(self, evento):
        distancia = self.distancia
        bgr = self.bridge.imgmsg_to_cv2(self.imagen, 'bgr8')
        intencion, razon, segundos = consultar(
            self.get_parameter('modelo').value, SISTEMA,
            armar_prompt(self.mision.texto or self.get_parameter('mision').value, evento, self.intencion, distancia),
            jpeg_b64(bgr), 'intencion', INTENCIONES, self.get_parameter('timeout').value)
        self.pub_decision.publish(String(data=json.dumps(
            {'accion': intencion or 'DETENERSE', 'razon': razon, 'latencia': round(segundos, 2),
             'distancia_cm': round(distancia), 'evento': evento, 'valida': intencion is not None},
            ensure_ascii=False)))
        if intencion is None:
            self.get_logger().warn(f'Respuesta no válida ({segundos:.1f} s): {razon}. DETENERSE')
            intencion = 'DETENERSE'
        else:
            self.get_logger().info(f'[{evento}] {intencion} ({segundos:.1f} s): {razon}')
        if intencion.startswith('RODEAR'):
            self.maniobra = maniobra(intencion)
            intencion = 'ACERCARSE'  # al terminar el rodeo se vuelve a consultar
        self.intencion = intencion
        self.esperando = False
        self.consultando = False

    def paso(self):
        if not self.mision.activa:
            self.intencion, self.maniobra, self.ultima_consulta = 'DETENERSE', [], 0.0
            return
        if self.maniobra:
            cmd = self.maniobra.pop(0)
            if not self.maniobra:
                self.consultar_vlm('terminó la maniobra de rodeo', detener=True)
        else:
            evento = hay_evento(self.intencion, self.pelota_antes, self.pelota, self.distancia)
            if evento:
                self.consultar_vlm(evento, detener=True)
            elif time.monotonic() - self.ultima_consulta > PERIODO_S:
                self.consultar_vlm('revisión periódica', detener=False)
            cmd = ALTO if self.esperando else ejecutar(self.intencion, self.pelota, self.distancia)
        self.pelota_antes = self.pelota
        self.pub.publish(UInt8(data=cmd))


def main(args=None):
    rclpy.init(args=args)
    nodo = Hibrido()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.pub.publish(UInt8(data=ALTO))
        nodo.destroy_node()
        rclpy.try_shutdown()
