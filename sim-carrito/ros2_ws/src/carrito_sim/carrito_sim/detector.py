"""Percepción por cámara: busca el objetivo de la misión (un color) y publica dónde está en la imagen."""
import json

import cv2
import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import String

AREA_MIN = 0.0003  # fracción de la imagen; la pelota a ~3 m ocupa ~0,0015
# Rangos HSV de OpenCV (H 0-180) por objetivo. S y V altos para no confundir paredes beige, sofá azul
# grisáceo ni el mueble de madera. shortcut: calibrados en la sim; en el piso real hay que medir las hojas de color
COLORES = {
    'pelota_roja': [((0, 120, 70), (8, 255, 255)), ((172, 120, 70), (180, 255, 255))],  # el rojo está en los dos extremos
    'bano': [((100, 150, 70), (130, 255, 255))],        # azul
    'dormitorio': [((40, 150, 70), (95, 255, 255))],    # verde; hasta 95 para verdes azulados (caneca real: H 69-81)
    'sala': [((20, 150, 150), (35, 255, 255))],         # amarillo
}


def buscar_objetivo(bgr, objetivo='pelota_roja'):
    """Devuelve (x, area, contorno) de la mancha más grande del color del objetivo, o None.

    x va de -1 (borde izquierdo) a 1 (borde derecho); area es la fracción de la imagen que ocupa.
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mascara = None
    for bajo, alto in COLORES[objetivo]:
        m = cv2.inRange(hsv, bajo, alto)
        mascara = m if mascara is None else mascara | m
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
        self.pub = self.create_publisher(Point, 'car/objetivo', 10)
        self.pub_debug = self.create_publisher(Image, 'car/objetivo/debug', 10)
        self.create_subscription(String, 'ag/mision', self.mision_cbk, 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)

    def mision_cbk(self, msg):
        try:
            objetivo = json.loads(msg.data).get('objetivo')
        except (json.JSONDecodeError, AttributeError):
            return
        if objetivo in COLORES and objetivo != self.objetivo:
            self.get_logger().info(f'Buscando {objetivo}')
            self.objetivo = objetivo

    def imagen_cbk(self, msg):
        bgr = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        pelota = buscar_objetivo(bgr, self.objetivo)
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
