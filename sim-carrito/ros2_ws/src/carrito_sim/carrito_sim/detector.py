"""Percepción por cámara: busca la pelota roja y publica dónde está en la imagen."""
import cv2
import rclpy
from cv_bridge import CvBridge
from geometry_msgs.msg import Point
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

AREA_MIN = 0.0003  # fracción de la imagen; la pelota a ~3 m ocupa ~0,0015


def buscar_pelota(bgr):
    """Devuelve (x, area, contorno) de la mancha roja más grande, o None.

    x va de -1 (borde izquierdo) a 1 (borde derecho); area es la fracción de la imagen que ocupa.
    """
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    # El rojo queda en los dos extremos del matiz de OpenCV (0-180)
    mascara = cv2.inRange(hsv, (0, 120, 70), (8, 255, 255)) | cv2.inRange(hsv, (172, 120, 70), (180, 255, 255))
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
        super().__init__('detector_pelota')
        self.bridge = CvBridge()
        self.pub = self.create_publisher(Point, 'car/pelota', 10)
        self.pub_debug = self.create_publisher(Image, 'car/pelota/debug', 10)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)

    def imagen_cbk(self, msg):
        bgr = self.bridge.imgmsg_to_cv2(msg, 'bgr8')
        pelota = buscar_pelota(bgr)
        p = Point()  # z = 1 si se ve la pelota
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
