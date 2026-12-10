# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Localizador de cualquier objeto: mira (el VLM da la caja, ~4 s), da un paso corto y vuelve a mirar.

Trabaja solo con misiones `objeto:<nombre>` del AG y publica /car/objetivo como el detector de color:
  z = 2   al frente                  → el seguidor avanza un paso de y segundos
  z = 0   no se ve o está a un lado  → el seguidor gira y segundos hacia x (−1 izq · +1 der · 0 sin pista)
  z = 0.5 mirando (espera al VLM)    → el seguidor se queda en ALTO
No se guía por el video en movimiento: llega con retraso y el carrito se pasaba (10-dic).
"""
import json
import re
import threading
import time

import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Range
from std_msgs.msg import String

from carrito_vlm.vlm import jpeg_b64, ubicar

PASO_GIRO_S = 0.25   # si el VLM no lo ve: girar un paso y volver a mirar; más se salta el objeto
CENTRAR_X, PASO_CENTRAR_S = 0.4, 0.15  # visto a un lado (|x| mayor que esto): giro corto
PASO_LEJOS_S, PASO_CERCA_S = 0.8, 0.4  # visto al frente: avanzar
QUIETO_S = 1.2       # tras cada paso, dejar que el carrito pare y llegue imagen nueva
MARGEN_S = 0.4       # la orden se sostiene esto de más: el paso lo corta el ESP32, no un ALTO que llegue antes de tiempo
# Llegada: el ultrasónico solo cuenta si el VLM vio el objeto al frente y desde ahí no se giró (si no, mide un mueble)
LLEGADA_CM, ALEJADO_CM = 30, 45
# Objetos bajos: el ultrasónico apunta por encima; con la caja de ANCHO_LLEGADA ya está enfrente (~20 cm; multímetro
# 3-dic: 0,13–0,17 a ~40 cm). Los altos (una bolsa a 1 m ya ocupa 0,36) hay que acercarlos más.
# shortcut: alto = la caja empieza por encima de TECHO_BAJO; supone la cámara horizontal, recalibrar si se inclina
ANCHO_CERCA, ANCHO_LLEGADA, ANCHO_LLEGADA_ALTO, TECHO_BAJO = 0.15, 0.28, 0.50, 0.40
APARIENCIA_VALIDA = re.compile(r'^[a-z ]{3,60}$')


def objeto_de(mision):
    """'objeto:silla' → 'silla'; cualquier otra misión → None."""
    objetivo = (mision or {}).get('objetivo') or ''
    return objetivo.split(':', 1)[1] if objetivo.startswith('objeto:') else None


def consulta(objeto, apariencia):
    """Lo que se le pide ubicar al VLM: el 4B no reconoce por el nombre un objeto pequeño o lejano, sí por su aspecto."""
    return f'{objeto} (it looks like a {apariencia})' if apariencia else objeto


def llego_por_caja(caja):
    """La caja del VLM (fracciones) ya es tan ancha que el objeto está enfrente."""
    return caja[2] - caja[0] >= (ANCHO_LLEGADA if caja[1] > TECHO_BAJO else ANCHO_LLEGADA_ALTO)


class Localizador(Node):
    def __init__(self):
        super().__init__('localizador')
        self.declare_parameter('modelo', 'qwen3-vl:4b-instruct')
        self.declare_parameter('timeout', 20.0)
        self.bridge = CvBridge()
        self.lock = threading.Lock()
        self.objeto = None
        self.apariencia = None
        self.frame = None
        self.paso = Point(z=0.5)  # lo que se publica hasta paso_hasta
        self.paso_hasta = 0.0
        self.mirar_desde = 0.0
        self.al_frente = False   # el VLM lo vio centrado y cerca, y desde entonces no se ha girado
        self.llegado = False
        self.distancia_cm = 999.0
        self.ultimo_x = None     # de qué lado se vio por última vez: la búsqueda gira hacia ahí
        self.pub = self.create_publisher(Point, 'car/objetivo', 10)
        self.pub_decision = self.create_publisher(String, 'car/decision', 10)
        self.create_subscription(String, 'ag/mision', self.mision_cbk, 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        threading.Thread(target=self.ciclo, daemon=True).start()

    def mision_cbk(self, msg):
        try:
            mision = json.loads(msg.data)
        except json.JSONDecodeError:
            mision = None
        # Solo con 'regla': con 'vla' maneja el modelo y el localizador no le quita turnos en Ollama
        objeto = objeto_de(mision) if isinstance(mision, dict) and mision.get('estrategia') == 'regla' else None
        apariencia = mision.get('apariencia') if objeto else None
        self.apariencia = apariencia if isinstance(apariencia, str) and APARIENCIA_VALIDA.match(apariencia) else None
        if objeto != self.objeto:
            self.get_logger().info(f'Buscando objeto: {objeto}' if objeto else 'Sin objeto que buscar')
            with self.lock:
                self.objeto, self.paso_hasta, self.mirar_desde = objeto, 0.0, 0.0
                self.llegado, self.al_frente, self.ultimo_x = False, False, None

    def distancia_cbk(self, msg):
        self.distancia_cm = msg.range * 100 if msg.range == msg.range and msg.range < 10 else 999.0  # inf/NaN = lejos
        if self.llegado == 'ultrasonico' and self.distancia_cm > ALEJADO_CM:  # si llegó por la caja, el ultrasónico no lo ve
            self.llegado = False  # se alejó (o lo movieron): volver a buscar

    def imagen_cbk(self, msg):
        self.frame = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        if self.objeto:
            with self.lock:
                en_paso = not self.llegado and time.monotonic() < self.paso_hasta
                self.pub.publish(self.paso if en_paso else Point(z=0.5))

    def dar_paso(self, objeto, x, z, segundos):
        with self.lock:
            if objeto != self.objeto:
                return  # la misión cambió o se canceló
            self.paso = Point(x=x, y=segundos, z=z)
            ahora = time.monotonic()
            self.paso_hasta, self.mirar_desde = ahora + segundos + MARGEN_S, ahora + segundos + QUIETO_S
            self.pub.publish(self.paso)
        time.sleep(segundos + MARGEN_S)
        with self.lock:
            self.pub.publish(Point(z=0.5))

    def girar(self, objeto, segundos):
        x = 0.0 if self.ultimo_x is None else 1.0 if self.ultimo_x > 0 else -1.0
        self.dar_paso(objeto, x, 0.0, segundos)

    def llegar(self, objeto, como, razon, segundos):
        with self.lock:
            if objeto != self.objeto:
                return
            self.llegado = como
        self.decision('LLEGUE', razon, segundos, True)

    def ciclo(self):
        while rclpy.ok():
            objeto, frame = self.objeto, self.frame
            if not objeto or self.llegado or frame is None or time.monotonic() < self.mirar_desde:
                time.sleep(0.1)
                continue
            caja, segundos = ubicar(self.get_parameter('modelo').value, consulta(objeto, self.apariencia), jpeg_b64(frame),
                                    self.get_parameter('timeout').value)
            if objeto != self.objeto:
                continue  # la misión cambió mientras preguntaba
            cerca_cm = self.distancia_cm <= LLEGADA_CM
            if caja is None:
                if self.al_frente and cerca_cm:  # tan cerca llena la imagen y el VLM ya no lo reconoce (caneca a 18 cm)
                    self.llegar(objeto, 'ultrasonico', f'{objeto} a {self.distancia_cm:.0f} cm', segundos)
                    continue
                self.al_frente = False
                self.decision('BUSCAR', f'no veo {objeto}: giro un paso', segundos, True)
                self.girar(objeto, PASO_GIRO_S)
                continue
            ancho, x = caja[2] - caja[0], caja[0] + caja[2] - 1  # x: centro de la caja en −1..1
            donde = f'{objeto} en x={caja[0]:.2f}–{caja[2]:.2f}'
            if llego_por_caja(caja):
                self.llegar(objeto, 'caja', f'{objeto} enfrente (caja de {ancho:.2f} del ancho)', segundos)
                continue
            self.ultimo_x = x
            if abs(x) > CENTRAR_X:
                self.al_frente = False
                self.decision('DERECHA' if x > 0 else 'IZQUIERDA', f'{donde}: lo centro', segundos, True)
                self.girar(objeto, PASO_CENTRAR_S)
                self.ultimo_x = -x  # si ya no se ve es que se pasó: buscarlo hacia el otro lado
                continue
            self.al_frente = ancho >= ANCHO_CERCA
            if self.al_frente and cerca_cm:
                self.llegar(objeto, 'ultrasonico', f'{objeto} a {self.distancia_cm:.0f} cm', segundos)
                continue
            self.decision('ACERCARSE', donde, segundos, True)
            self.dar_paso(objeto, 0.0, 2.0, PASO_CERCA_S if self.al_frente else PASO_LEJOS_S)

    def decision(self, accion, razon, segundos, valida):
        self.get_logger().info(f'{accion} ({segundos:.1f} s): {razon}')
        self.pub_decision.publish(String(data=json.dumps(
            {'accion': accion, 'razon': razon, 'latencia': round(segundos, 2), 'valida': valida, 'fuente': 'vlm'},
            ensure_ascii=False)))


def main(args=None):
    rclpy.init(args=args)
    nodo = Localizador()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.try_shutdown()
