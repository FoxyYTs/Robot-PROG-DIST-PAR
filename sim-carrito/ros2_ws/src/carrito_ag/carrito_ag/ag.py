"""Agente central (AG): único nodo que publica /car/command.

Recibe órdenes de texto (por ahora el tópico /ag/orden; en F2 también GraphQL), las interpreta con el LLM
y decide qué se publica a 5 Hz: un movimiento directo con duración, la propuesta del piloto activo
(regla, vlm o vla) durante una misión, o ALTO.
"""
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import rclpy
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Range
from std_msgs.msg import String, UInt8

from carrito_ag.llm import ACCIONES, OBJETIVOS, interpretar

ESTRATEGIAS = ['regla', 'vlm', 'vla']  # regla = seguidor.py, vlm = hibrido.py, vla = piloto.py
SILENCIO_S = 0.5  # propuesta más vieja que esto no cuenta: igual que el watchdog del firmware


def binario(codigo):
    return f'{codigo:03b}'


def orden_arbitrada(modo, ahora, hasta, accion, propuesta):
    """Código a publicar. propuesta = (código, instante) del piloto activo, o None."""
    if modo == 'MOVER':
        return ACCIONES.index(accion) if ahora < hasta else 0
    if modo == 'MISION' and propuesta and ahora - propuesta[1] < SILENCIO_S and 0 <= propuesta[0] <= 4:
        return propuesta[0]
    return 0


class Agente(Node):
    def __init__(self):
        super().__init__('ag')
        self.declare_parameter('estrategia', 'regla')
        self.lock = threading.Lock()
        self.llm = ThreadPoolExecutor(max_workers=1)  # el LLM nunca bloquea el árbitro
        self.api_key = os.environ.get('GROQ_API_KEY', '')
        self.modo = 'ALTO'
        self.accion = 'ALTO'
        self.hasta = 0.0
        self.mision = None  # {'objetivo', 'estrategia', 'mision'}
        self.propuestas = {}
        self.codigo = 0
        self.distancia_cm = None
        self.ultima_intencion = None
        self.pub_cmd = self.create_publisher(UInt8, 'car/command', 10)
        self.pub_mision = self.create_publisher(String, 'ag/mision', 10)
        self.pub_estado = self.create_publisher(String, 'ag/estado', 10)
        self.create_subscription(String, 'ag/orden', lambda m: self.ordenar(m.data), 10)
        for nombre in ESTRATEGIAS:
            self.create_subscription(UInt8, f'ag/propuesta/{nombre}',
                                     lambda m, n=nombre: self.propuesta_cbk(n, m.data), qos_profile_sensor_data)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        self.create_timer(0.2, self.arbitrar)  # 5 Hz: el watchdog del carrito frena a los 500 ms
        self.create_timer(1.0, self.anunciar_mision)  # se repite para los pilotos que arrancan tarde
        if not self.api_key:
            self.get_logger().warn('Sin GROQ_API_KEY: las órdenes de texto darán ALTO')

    # --- Acciones públicas (las usará también GraphQL) ---
    def ordenar(self, frase):
        """Interpreta la frase en otro hilo; devuelve un Future con la intención."""
        self.get_logger().info(f'Orden: {frase!r}')
        return self.llm.submit(self._ordenar, frase)

    def _ordenar(self, frase):
        i = interpretar(frase, self.api_key)
        self.get_logger().info(f'LLM → {i}')
        self.ultima_intencion = {'frase': frase, **i}
        if i['tipo'] == 'MOVER':
            self.mover(i['accion'], i['segundos'])
        elif i['tipo'] == 'MISION':
            self.iniciar_mision(i['objetivo'])
        elif i['tipo'] == 'ALTO':
            self.detener()
        # NINGUNA: no cambia lo que esté haciendo
        return i

    def mover(self, accion, segundos):
        with self.lock:
            self.modo, self.accion, self.hasta, self.mision = 'MOVER', accion, time.monotonic() + segundos, None
        self.anunciar_mision()

    def iniciar_mision(self, objetivo, estrategia=None):
        estrategia = estrategia or self.get_parameter('estrategia').value
        if objetivo not in OBJETIVOS or estrategia not in ESTRATEGIAS:
            self.get_logger().error(f'Misión inválida: {objetivo}/{estrategia}')
            return self.detener()
        with self.lock:
            self.modo = 'MISION'
            self.mision = {'objetivo': objetivo, 'estrategia': estrategia, 'mision': OBJETIVOS[objetivo]}
        self.get_logger().info(f'Misión {objetivo} con {estrategia}')
        self.anunciar_mision()

    def detener(self):
        with self.lock:
            self.modo, self.accion, self.mision = 'ALTO', 'ALTO', None
        self.anunciar_mision()

    def estado(self):
        return {'modo': self.modo, 'orden': ACCIONES[self.codigo], 'codigo': self.codigo,
                'binario': binario(self.codigo), 'distancia_cm': self.distancia_cm, 'mision': self.mision,
                'intencion': self.ultima_intencion}

    # --- ROS ---
    def propuesta_cbk(self, nombre, codigo):
        self.propuestas[nombre] = (codigo, time.monotonic())

    def distancia_cbk(self, msg):
        self.distancia_cm = round(msg.range * 100) if math.isfinite(msg.range) else None

    def anunciar_mision(self):
        # Sin misión, estrategia vacía: todos los pilotos quedan quietos y sin consultar al VLM
        self.pub_mision.publish(String(data=json.dumps(self.mision or {'estrategia': ''}, ensure_ascii=False)))

    def arbitrar(self):
        with self.lock:
            if self.modo == 'MOVER' and time.monotonic() >= self.hasta:
                self.modo, self.accion = 'ALTO', 'ALTO'
            propuesta = self.propuestas.get(self.mision['estrategia']) if self.mision else None
            codigo = orden_arbitrada(self.modo, time.monotonic(), self.hasta, self.accion, propuesta)
        if codigo != self.codigo:
            self.get_logger().info(f'{ACCIONES[codigo]} ({codigo} = {binario(codigo)})')
            self.codigo = codigo
            self.pub_estado.publish(String(data=json.dumps(self.estado(), ensure_ascii=False)))
        self.pub_cmd.publish(UInt8(data=codigo))


def main(args=None):
    rclpy.init(args=args)
    nodo = Agente()
    ejecutor = MultiThreadedExecutor()
    ejecutor.add_node(nodo)
    try:
        ejecutor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        nodo.pub_cmd.publish(UInt8(data=0))
        nodo.destroy_node()
        rclpy.try_shutdown()
