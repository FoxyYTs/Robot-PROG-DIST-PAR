# Cámara del carrito real: pide GET /capture al ESP32 y publica /car/image_raw,
# el mismo tópico que da Gazebo, para que detector y pilotos no noten la diferencia.
import urllib.request

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image


def jpeg_a_bgr(datos):
    """JPEG en bytes → imagen BGR, o None si no se pudo decodificar."""
    return cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)


class CamaraEsp32(Node):
    def __init__(self):
        super().__init__('camara_esp32')
        self.declare_parameter('url', 'http://10.67.6.252/capture')
        self.declare_parameter('hz', 5.0)
        self.url = self.get_parameter('url').value
        self.bridge = CvBridge()
        self.pub = self.create_publisher(Image, 'car/image_raw', qos_profile_sensor_data)
        self.fallando = False
        self.create_timer(1.0 / self.get_parameter('hz').value, self.capturar)
        self.get_logger().info(f'Leyendo {self.url}')

    def capturar(self):
        try:
            with urllib.request.urlopen(self.url, timeout=2) as r:
                bgr = jpeg_a_bgr(r.read())
            if bgr is None:
                raise ValueError('JPEG inválido')
        except Exception as e:
            if not self.fallando:
                self.get_logger().warn(f'Sin imagen: {e}')
            self.fallando = True
            return
        if self.fallando:
            self.get_logger().info('Imagen recuperada')
        self.fallando = False
        msg = self.bridge.cv2_to_imgmsg(bgr, 'bgr8')
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'camara'
        self.pub.publish(msg)


def main():
    rclpy.init()
    rclpy.spin(CamaraEsp32())
