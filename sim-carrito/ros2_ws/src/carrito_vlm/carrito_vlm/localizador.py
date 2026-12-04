"""Localizador de cualquier objeto: el VLM lo ubica (caja, ~5 s) y un tracker CSRT lo sigue a la velocidad de la cámara.

Trabaja solo con misiones `objeto:<nombre>` del AG y publica /car/objetivo como el detector de color:
  z = 2   visible (x de -1 a 1, y = área)       → el seguidor se acerca y llega por el ultrasónico
          o por el ancho de la caja del VLM (objetos bajos que el ultrasónico no ve, como un multímetro)
  z = 0   no está a la vista                     → el seguidor gira un paso hacia x (−1 izq · +1 der · 0 sin pista)
  z = 0.5 esperando la respuesta del VLM         → el seguidor se queda en ALTO
"""
import json
import re
import threading
import time
from collections import deque

import cv2
import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Range
from std_msgs.msg import String

from carrito_vlm.vlm import jpeg_b64, ubicar

REVISION_S = 4.0   # con el objeto a la vista, el VLM lo vuelve a ubicar cada tanto (el tracker deriva)
PASO_GIRO_S = 0.25  # si el VLM no lo ve: girar ~40° (en el piso 1 s ≈ media vuelta) y volver a mirar; más se salta el objeto
QUIETO_S = 0.4     # tras el giro, dejar que la imagen se asiente antes de preguntar
# Al llegar el objeto llena la imagen y el VLM ya no lo reconoce (pasó con la caneca a 18 cm): si se vio hace poco
# y el ultrasónico marca cerca, la misión está cumplida y no se vuelve a buscar hasta alejarse.
LLEGADA_CM, VISTO_S, ALEJADO_CM = 30, 6.0, 45
# Objetos bajos: el ultrasónico apunta por encima. Con la caja del VLM más ancha que ANCHO_CERCA se avanza a pasos
# cortos (ALTO mientras el VLM la vuelve a medir) y con ANCHO_LLEGADA ya está enfrente (~20 cm; multímetro 3-dic: 0,13–0,17 a ~40 cm)
ANCHO_CERCA, ANCHO_LLEGADA, PASO_CERCA_S = 0.15, 0.28, 0.6
APARIENCIA_VALIDA = re.compile(r'^[a-z ]{3,60}$')


def objeto_de(mision):
    """'objeto:silla' → 'silla'; cualquier otra misión → None."""
    objetivo = (mision or {}).get('objetivo') or ''
    return objetivo.split(':', 1)[1] if objetivo.startswith('objeto:') else None


def consulta(objeto, apariencia):
    """Lo que se le pide ubicar al VLM: el 4B no reconoce por el nombre un objeto pequeño o lejano, sí por su aspecto."""
    return f'{objeto} (it looks like a {apariencia})' if apariencia else objeto


def caja_a_pixeles(caja, ancho, alto):
    x1, y1, x2, y2 = caja
    return int(x1 * ancho), int(y1 * alto), max(int((x2 - x1) * ancho), 2), max(int((y2 - y1) * alto), 2)


class Localizador(Node):
    def __init__(self):
        super().__init__('localizador')
        self.declare_parameter('modelo', 'qwen3-vl:4b-instruct')
        self.declare_parameter('timeout', 20.0)
        self.bridge = CvBridge()
        self.lock = threading.Lock()
        self.objeto = None
        self.apariencia = None
        self.cerca = False      # la caja del VLM ya es grande: avanzar a pasos cortos
        self.buffer = deque(maxlen=150)  # (n, frame): ~10 s a 15 fps, para poner al día el tracker
        self.n = 0
        self.tracker = None
        self.ultima_ubicacion = 0.0
        self.girar_hasta = 0.0
        self.visto = 0.0        # cuándo se vio por última vez (tracker o VLM)
        self.llegado = False
        self.distancia_cm = 999.0
        self.ultimo_x = None  # dónde se vio por última vez: la búsqueda gira hacia ese lado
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
                self.objeto, self.tracker, self.ultima_ubicacion = objeto, None, 0.0
                self.llegado, self.visto, self.ultimo_x, self.cerca = False, 0.0, None, False

    def distancia_cbk(self, msg):
        self.distancia_cm = msg.range * 100 if msg.range == msg.range and msg.range < 10 else 999.0  # inf/NaN = lejos
        if self.llegado == 'ultrasonico' and self.distancia_cm > ALEJADO_CM:  # si llegó por la caja, el ultrasónico no lo ve
            self.llegado = False  # se alejó (o lo movieron): volver a buscar

    def imagen_cbk(self, msg):
        frame = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        self.n += 1
        self.buffer.append((self.n, frame))
        if not self.objeto:
            return
        p = Point()
        with self.lock:
            if not self.llegado and self.distancia_cm <= LLEGADA_CM and time.monotonic() - self.visto < VISTO_S:
                self.llegado, self.tracker = 'ultrasonico', None
                self.decision('LLEGUE', f'{self.objeto} a {self.distancia_cm:.0f} cm', 0.0, True)
            if self.llegado:
                # ultrasónico: visible y centrado, el seguidor queda en ALTO por la distancia; caja: ALTO directo
                p.x, p.z = 0.0, (2.0 if self.llegado == 'ultrasonico' else 0.5)
                self.pub.publish(p)
                return
            if self.tracker is not None and self.cerca and time.monotonic() - self.ultima_ubicacion > PASO_CERCA_S:
                p.z = 0.5  # cerca: quieto hasta que el VLM mida otra vez la caja
                self.pub.publish(p)
                return
            if self.tracker is not None:
                ok, (x, y, w, h) = self.tracker.update(frame)
                if ok and w > 0 and h > 0:
                    alto, ancho = frame.shape[:2]
                    p.x = (x + w / 2) / ancho * 2 - 1
                    p.y = w * h / (ancho * alto)
                    p.z = 2.0  # la caja del tracker no crece al acercarse: la llegada la decide el ultrasónico
                    self.visto, self.ultimo_x = time.monotonic(), p.x
                else:
                    self.tracker = None  # perdido: que el VLM lo busque otra vez
                    p.z = 0.5
            else:
                p.z = 0.0 if time.monotonic() < self.girar_hasta else 0.5
                if p.z == 0.0 and self.ultimo_x is not None:
                    p.x = 1.0 if self.ultimo_x > 0 else -1.0  # buscar hacia donde se perdió
        self.pub.publish(p)

    def ciclo(self):
        while rclpy.ok():
            objeto = self.objeto
            if not objeto or self.llegado or not self.buffer or time.monotonic() < self.girar_hasta + QUIETO_S or (
                    self.tracker is not None and time.monotonic() - self.ultima_ubicacion < (PASO_CERCA_S if self.cerca else REVISION_S)):
                time.sleep(0.1)
                continue
            n0, frame = self.buffer[-1]
            caja, segundos = ubicar(self.get_parameter('modelo').value, consulta(objeto, self.apariencia), jpeg_b64(frame),
                                    self.get_parameter('timeout').value)
            if objeto != self.objeto:
                continue  # la misión cambió mientras preguntaba
            if caja is None:
                with self.lock:
                    if self.cerca:  # lo perdió de cerca: el tracker ya no es confiable, volver a buscar
                        self.tracker, self.cerca = None, False
                    if self.tracker is None and not self.llegado:  # no lo vio: girar un paso y volver a mirar
                        self.girar_hasta = time.monotonic() + PASO_GIRO_S
                self.decision('BUSCAR', f'no veo {objeto}: giro un paso', segundos, True)
                continue
            ancho = caja[2] - caja[0]
            if ancho >= ANCHO_LLEGADA:
                with self.lock:
                    self.llegado, self.tracker, self.cerca = 'caja', None, False
                self.decision('LLEGUE', f'{objeto} enfrente (caja de {ancho:.2f} del ancho)', segundos, True)
                continue
            tracker = self.nuevo_tracker(frame, caja, n0)
            with self.lock:
                self.tracker, self.ultima_ubicacion = tracker, time.monotonic()
                self.visto, self.ultimo_x = time.monotonic(), caja[0] + caja[2] - 1  # centro de la caja en −1..1
                self.cerca = tracker is not None and ancho >= ANCHO_CERCA
            self.decision('ACERCARSE' if tracker else 'BUSCAR',
                          f'{objeto} en x={caja[0]:.2f}–{caja[2]:.2f}' + ('' if tracker else ' (el tracker no lo siguió)'),
                          segundos, True)

    def nuevo_tracker(self, frame, caja, n0):
        """Inicia CSRT en el frame que vio el VLM y lo pone al día con los frames que llegaron mientras pensaba."""
        alto, ancho = frame.shape[:2]
        tracker = cv2.TrackerCSRT_create()
        tracker.init(frame, caja_a_pixeles(caja, ancho, alto))
        for n, f in list(self.buffer):
            if n > n0 and not tracker.update(f)[0]:
                return None
        return tracker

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
