# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Subgrafo de visión (VLM): describe lo que ve la cámara del carrito a pedido. Nodo ROS (lee /car/image_raw)."""
import asyncio
from typing import List, Optional

import rclpy
import strawberry
from cv_bridge import CvBridge
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image

from carrito_ag.web import servir
from carrito_vlm.vlm import describir, jpeg_b64


@strawberry.type
class Descripcion:
    pregunta: str
    texto: str
    objetos: List[str]
    latencia: float


class Vision(Node):
    def __init__(self):
        super().__init__('vision')
        self.declare_parameter('modelo', 'qwen3-vl:4b-instruct')
        self.bridge = CvBridge()
        self.imagen = None
        self.ultima = None
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)

    def imagen_cbk(self, msg):
        self.imagen = msg

    def describir(self, pregunta):
        msg = self.imagen
        if msg is None:
            return Descripcion(pregunta=pregunta, texto='Todavía no hay imagen de la cámara.', objetos=[], latencia=0.0)
        texto, objetos, segundos = describir(self.get_parameter('modelo').value, pregunta,
                                             jpeg_b64(self.bridge.imgmsg_to_cv2(msg, 'bgr8')))
        self.ultima = Descripcion(pregunta=pregunta, texto=texto, objetos=objetos, latencia=round(segundos, 2))
        self.get_logger().info(f'{pregunta} → {texto} ({segundos:.1f} s)')
        return self.ultima


def crear_schema(vision):
    @strawberry.type
    class Query:
        @strawberry.field(description='La última descripción hecha (null si todavía no hubo)')
        def ultima_descripcion(self) -> Optional[Descripcion]:
            return vision.ultima

    @strawberry.type
    class Mutation:
        @strawberry.mutation(description='El VLM describe lo que ve la cámara ahora (~5 s)')
        async def describir(self, pregunta: str = '¿Qué ves?') -> Descripcion:
            if not pregunta.strip() or len(pregunta) > 200:
                raise ValueError('pregunta vacía o de más de 200 caracteres')
            return await asyncio.to_thread(vision.describir, pregunta)

    return strawberry.federation.Schema(Query, Mutation)


def main(args=None):
    rclpy.init(args=args)
    nodo = Vision()
    servir(crear_schema(nodo), 'Subgrafo visión (VLM)', 'VISION_PORT', 8002, nodo.get_logger().info)
    try:
        rclpy.spin(nodo)
    except KeyboardInterrupt:
        pass
    finally:
        nodo.destroy_node()
        rclpy.try_shutdown()
