# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Percepción por cámara: busca el objetivo de la misión (un color) y publica dónde está en la imagen.

Los rangos de color se pueden calibrar en el sitio (/ag/calibrar): la luz cambia el tono del mismo objeto
(la caneca verde midió H 80 con la luz del cuarto y H 55 con una linterna).
"""
import json
import os

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

AREA_MIN = 0.0003  # fracción de la imagen; la pelota a ~3 m ocupa ~0,0015
# Rangos HSV de OpenCV (H 0-180) por objetivo, de respaldo si no hay calibración. S alta para no confundir
# paredes beige, sofá azul grisáceo ni madera; V baja en verde y azul para aguantar sombra (la caneca bajó a V 22).
# Rojo y amarillo mantienen V alta: el piso de baldosa naranja oscura queda muy cerca de esos tonos.
COLORES = {
    'pelota_roja': [((0, 120, 70), (8, 255, 255)), ((172, 120, 70), (180, 255, 255))],  # el rojo está en los dos extremos
    'bano': [((100, 150, 40), (130, 255, 255))],        # azul
    'dormitorio': [((40, 100, 40), (95, 255, 255))],    # verde; hasta 95 para verdes azulados (caneca real: H 35-81)
    'sala': [((20, 150, 150), (35, 255, 255))],         # amarillo
}


# Marcadores ArUco (DICT_4X4_50) de los lugares: no dependen del tono de la luz. Si el del objetivo se ve, manda
# sobre el color. Se imprimen de ~10 cm con borde blanco (vault: material/Marcadores-ArUco-Casa.pdf).
MARCADORES = {'bano': 1, 'dormitorio': 2, 'sala': 3}
_DICCIONARIO = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
_PARAMETROS = cv2.aruco.DetectorParameters_create()


def buscar_marcador(bgr, objetivo):
    """(x, area, contorno) del marcador ArUco del objetivo, o None. Mismo formato que buscar_objetivo."""
    if objetivo not in MARCADORES:
        return None
    esquinas, ids, _ = cv2.aruco.detectMarkers(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY), _DICCIONARIO,
                                                parameters=_PARAMETROS)
    if ids is None:
        return None
    alto, ancho = bgr.shape[:2]
    for c, i in zip(esquinas, ids.flatten()):
        if i == MARCADORES[objetivo]:
            pts = c.reshape(-1, 2)
            return pts[:, 0].mean() / ancho * 2 - 1, cv2.contourArea(pts) / (alto * ancho), pts.astype(np.int32).reshape(-1, 1, 2)
    return None


def rango_desde_muestra(hsv, margen_h=6):
    """Rangos HSV para los píxeles de una muestra (N×3). El tono es circular (0 = 180): si la muestra cruza
    el borde (rojos), se calcula corrido 90 y el resultado puede salir en dos tramos."""
    h, sat, val = hsv[:, 0].astype(int), hsv[:, 1], hsv[:, 2]
    s_min = int(max(60, np.percentile(sat, 5) - 25))
    v_min = int(max(30, np.percentile(val, 5) - 25))
    tramos = []
    for corrimiento in (0, 90):
        hc = (h + corrimiento) % 180
        lo, hi = np.percentile(hc, 5) - margen_h, np.percentile(hc, 95) + margen_h
        tramos.append((hi - lo, corrimiento, lo, hi))
    _, corrimiento, lo, hi = min(tramos)  # el corrimiento que da el rango más angosto
    lo, hi = int(lo) - corrimiento, int(hi) - corrimiento
    if lo < 0:
        return [((0, s_min, v_min), (hi, 255, 255)), ((180 + lo, s_min, v_min), (180, 255, 255))]
    if hi > 180:
        return [((lo, s_min, v_min), (180, 255, 255)), ((0, s_min, v_min), (hi - 180, 255, 255))]
    return [((lo, s_min, v_min), (hi, 255, 255))]


def mascara_de(hsv, rangos):
    mascara = None
    for bajo, alto in rangos:
        m = cv2.inRange(hsv, tuple(bajo), tuple(alto))
        mascara = m if mascara is None else mascara | m
    return mascara


def buscar_objetivo(bgr, objetivo='pelota_roja', colores=COLORES):
    """Devuelve (x, area, contorno) de la mancha más grande del color del objetivo, o None.

    x va de -1 (borde izquierdo) a 1 (borde derecho); area es la fracción de la imagen que ocupa.
    """
    mascara = mascara_de(cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV), colores[objetivo])
    contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contornos:
        return None
    c = max(contornos, key=cv2.contourArea)
    alto, ancho = mascara.shape
    area = cv2.contourArea(c) / (alto * ancho)
    if area < AREA_MIN:
        return None
    x, _, w, _ = cv2.boundingRect(c)
    return (x + w / 2) / ancho * 2 - 1, area, c


class Detector(Node):
    def __init__(self):
        super().__init__('detector_objetivo')
        self.bridge = CvBridge()
        self.objetivo = 'pelota_roja'  # sin AG (evaluaciones) siempre la pelota
        self.declare_parameter('calibracion', '/ros2_ws/calibracion_colores.json')
        self.archivo = self.get_parameter('calibracion').value
        self.colores = dict(COLORES)
        self.ultimo = None
        if os.path.exists(self.archivo):
            with open(self.archivo) as f:
                calibrados = {k: v for k, v in json.load(f).items() if k in COLORES}
            self.colores.update(calibrados)
            self.get_logger().info(f'Calibración cargada: {", ".join(calibrados) or "nada"}')
        self.pub_cal = self.create_publisher(String, 'car/calibracion', 10)
        self.create_subscription(String, 'ag/calibrar', self.calibrar_cbk, 10)
        self.pub = self.create_publisher(Point, 'car/objetivo', 10)
        self.pub_debug = self.create_publisher(Image, 'car/objetivo/debug', 10)
        self.create_subscription(String, 'ag/mision', self.mision_cbk, 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)

    def mision_cbk(self, msg):
        try:
            objetivo = json.loads(msg.data).get('objetivo')
        except (json.JSONDecodeError, AttributeError):
            return
        if isinstance(objetivo, str) and objetivo.startswith('objeto:'):
            objetivo = None  # cualquier objeto lo ubica el localizador (VLM + tracker): este detector se pausa
        if objetivo is not None and objetivo not in COLORES:
            return
        if objetivo != self.objetivo:  # None = sin misión o con objeto libre: no publica /car/objetivo
            self.get_logger().info(f'Buscando {objetivo}' if objetivo else 'En pausa')
            self.objetivo = objetivo

    def calibrar_cbk(self, msg):
        """Toma el color del centro de la imagen como el del objetivo (el objeto tiene que llenar el centro)."""
        objetivo = msg.data
        if objetivo not in COLORES or self.ultimo is None:
            return self.pub_cal.publish(String(data=json.dumps({'objetivo': objetivo, 'error': 'objetivo desconocido o sin imagen'})))
        alto, ancho = self.ultimo.shape[:2]
        centro = self.ultimo[int(alto * .3):int(alto * .7), int(ancho * .3):int(ancho * .7)]
        hsv = cv2.cvtColor(centro, cv2.COLOR_BGR2HSV)
        rangos = rango_desde_muestra(hsv.reshape(-1, 3))
        cobertura = float(mascara_de(hsv, rangos).mean() / 255)
        self.colores[objetivo] = rangos
        guardados = {}
        if os.path.exists(self.archivo):
            with open(self.archivo) as f:
                guardados = json.load(f)
        guardados[objetivo] = rangos
        with open(self.archivo, 'w') as f:
            json.dump(guardados, f, indent=1)
        self.get_logger().info(f'Calibrado {objetivo}: {rangos} (cubre {cobertura:.0%} del centro)')
        self.pub_cal.publish(String(data=json.dumps({'objetivo': objetivo, 'rangos': rangos, 'cobertura': cobertura})))

    def imagen_cbk(self, msg):
        bgr = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        self.ultimo = bgr.copy()
        if self.objetivo is None:
            return
        pelota = buscar_marcador(bgr, self.objetivo) or buscar_objetivo(bgr, self.objetivo, self.colores)
        p = Point()  # z = 1 si se ve el objetivo
        if pelota:
            p.x, p.y, contorno = pelota
            p.z = 1.0
            cv2.drawContours(bgr, [contorno], -1, (0, 255, 0), 2)
        self.pub.publish(p)
        debug = self.bridge.cv2_to_imgmsg(bgr, 'bgr8')
        debug.header = msg.header
        self.pub_debug.publish(debug)


def main(args=None):
    rclpy.init(args=args)
    nodo = Detector()
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.try_shutdown()
