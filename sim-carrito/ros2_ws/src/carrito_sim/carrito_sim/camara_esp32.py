# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Cámara del carrito real: lee el stream MJPEG del ESP32 (GET :81/stream) y publica /car/image_raw,
# el mismo tópico que da Gazebo, para que detector y pilotos no noten la diferencia.
# modo:=capture vuelve al pedido de a una foto (GET /capture) a 'hz' por segundo.
import threading
import time
import urllib.request

import cv2
import numpy as np
import rclpy
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

SOI, EOI = b'\xff\xd8', b'\xff\xd9'  # inicio y fin de un JPEG
MAX_BUFFER = 512 * 1024  # si llega basura sin marcadores, no crecer sin límite


def jpeg_a_bgr(datos):
    """JPEG en bytes → imagen BGR, o None si no se pudo decodificar."""
    return cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)


_clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))


def mejorar(bgr):
    """CLAHE solo sobre la luminosidad (LAB): aclara sombras y da contraste sin cambiar el tono de los colores."""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = _clahe.apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def separar_jpegs(buffer):
    """Saca los JPEG completos del buffer del stream. Devuelve (frames, resto sin procesar).

    En los datos comprimidos de un JPEG cada 0xFF va seguido de 0x00, así que FFD9 solo aparece al final.
    """
    frames = []
    while True:
        i = buffer.find(SOI)
        if i < 0:
            return frames, buffer[-1:]  # puede ser la primera mitad de un FFD8 partido
        j = buffer.find(EOI, i + 2)
        if j < 0:
            return frames, buffer[i:]
        frames.append(buffer[i:j + 2])
        buffer = buffer[j + 2:]


class CamaraEsp32(Node):
    def __init__(self):
        super().__init__('camara_esp32')
        self.declare_parameter('url', 'http://10.67.6.252/capture')
        self.declare_parameter('modo', 'stream')
        self.declare_parameter('hz', 5.0)
        self.declare_parameter('clahe', False)  # posprocesado de contraste (~1–3 ms por frame)
        self.clahe = self.get_parameter('clahe').value
        self.url = self.get_parameter('url').value
        self.bridge = CvBridge()
        self.pub = self.create_publisher(Image, 'car/image_raw', qos_profile_sensor_data)
        self.fallando = False
        if self.get_parameter('modo').value == 'stream':
            # El stream va en el puerto 81 del mismo ESP32 (el 80 se bloquearía con él)
            base = self.url.rsplit('/', 1)[0].split('://', 1)[1].split(':')[0]
            self.url_stream = f'http://{base}:81/stream'
            threading.Thread(target=self.leer_stream, daemon=True).start()
            self.get_logger().info(f'Leyendo {self.url_stream}')
        else:
            self.create_timer(1.0 / self.get_parameter('hz').value, self.capturar)
            self.get_logger().info(f'Leyendo {self.url}')

    def publicar(self, datos):
        bgr = jpeg_a_bgr(datos)
        if bgr is None:
            return
        if self.clahe:
            bgr = mejorar(bgr)
        msg = self.bridge.cv2_to_imgmsg(bgr, 'bgr8')
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = 'camara'
        self.pub.publish(msg)

    def estado(self, ok, motivo=''):
        if not ok and not self.fallando:
            self.get_logger().warn(f'Sin imagen: {motivo}')
        if ok and self.fallando:
            self.get_logger().info('Imagen recuperada')
        self.fallando = not ok

    def leer_stream(self):
        espera = 1.0
        while rclpy.ok():
            try:
                with urllib.request.urlopen(self.url_stream, timeout=3) as r:
                    buffer = b''
                    while rclpy.ok():
                        datos = r.read1(8192)
                        if not datos:
                            raise ConnectionError('el ESP32 cerró el stream')
                        frames, buffer = separar_jpegs(buffer + datos)
                        if len(buffer) > MAX_BUFFER:
                            buffer = b''
                        if frames:
                            self.publicar(frames[-1])  # si llegaron varios juntos, solo vale el más nuevo
                            self.estado(True)
                            espera = 1.0
            except Exception as e:  # WiFi caído, ESP32 reiniciando, timeout de 3 s sin datos
                self.estado(False, e)
                time.sleep(espera)
                espera = min(espera * 2, 8.0)

    def capturar(self):
        try:
            with urllib.request.urlopen(self.url, timeout=2) as r:
                datos = r.read()
        except Exception as e:
            return self.estado(False, e)
        self.estado(True)
        self.publicar(datos)


def main():
    rclpy.init()
    rclpy.spin(CamaraEsp32())
