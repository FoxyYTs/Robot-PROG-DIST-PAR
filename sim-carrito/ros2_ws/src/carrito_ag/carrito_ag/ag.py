# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Agente central (AG): único nodo que publica /car/command.

Recibe órdenes de texto (tópico /ag/orden o GraphQL en :8000/graphql), las interpreta con el LLM
y decide qué se publica a 5 Hz: un movimiento directo con duración, la propuesta del piloto activo
(regla, vlm o vla) durante una misión, o ALTO.
"""
import base64
import json
import math
import os
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import cv2
from cv_bridge import CvBridge

import rclpy
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, Range
from std_msgs.msg import String, UInt8

from carrito_ag.llm import ACCIONES, OBJETIVOS, APARIENCIA_VALIDA, OBJETO_VALIDO, alto
from carrito_ag.web import graphql, servir

# Los otros subgrafos (detrás del mismo gateway): el AG les pide la interpretación y la descripción por HTTP
LENGUAJE_URL = os.environ.get('LENGUAJE_URL', 'http://127.0.0.1:8001/graphql')
VISION_URL = os.environ.get('VISION_URL', 'http://127.0.0.1:8002/graphql')
from carrito_ag.registro import Registro

ESTRATEGIAS = ['regla', 'vlm', 'vla']  # regla = seguidor.py, vlm = hibrido.py, vla = piloto.py
CODIGOS = ACCIONES + ['CURVA_IZQ', 'CURVA_DER']  # nombre de cada código de /car/command (5 = 101, 6 = 110)
SILENCIO_S = 0.5  # propuesta más vieja que esto no cuenta: igual que el watchdog del firmware
SIN_IMAGEN_S = 1.5  # sin imagen nueva en este tiempo, una misión no se mueve: los pilotos seguirían la última foto a ciegas


def binario(codigo):
    return f'{codigo:03b}'


def orden_arbitrada(modo, ahora, hasta, accion, propuesta):
    """Código a publicar. propuesta = (código, instante) del piloto activo, o None."""
    if modo == 'MOVER':
        return ACCIONES.index(accion) if ahora < hasta else 0
    # Byte de la propuesta: 3 bits bajos = código, 5 altos = duración del pulso (×50 ms) que mide el ESP32; pasa tal cual
    if modo == 'MISION' and propuesta and ahora - propuesta[1] < SILENCIO_S and propuesta[0] & 7 < len(CODIGOS):
        return propuesta[0]
    return 0


class Agente(Node):
    def __init__(self):
        super().__init__('ag')
        self.declare_parameter('estrategia', 'regla')
        self.lock = threading.Lock()
        self.llm = ThreadPoolExecutor(max_workers=1)  # el LLM nunca bloquea el árbitro
        self.modo = 'ALTO'
        self.accion = 'ALTO'
        self.hasta = 0.0
        self.mision = None  # {'objetivo', 'estrategia', 'mision'}
        self.propuestas = {}
        self.codigo = 0
        self.distancia_cm = None
        self.ultima_intencion = None
        self.imagen = None
        self.imagen_t = -math.inf
        self.altos = 0  # cuántas veces se ha pedido ALTO: cancela la frase que el LLM esté interpretando
        self.bridge = CvBridge()
        self.decisiones = deque(maxlen=100)
        self.n_decision = 0
        self.registro = Registro(log=self.get_logger())
        self.pub_cmd = self.create_publisher(UInt8, 'car/command', 10)
        self.pub_mision = self.create_publisher(String, 'ag/mision', 10)
        self.pub_calibrar = self.create_publisher(String, 'ag/calibrar', 10)
        self.calibracion = None
        self.calibrada = threading.Event()
        self.create_subscription(String, 'car/calibracion', self.calibracion_cbk, 10)
        self.pub_estado = self.create_publisher(String, 'ag/estado', 10)
        self.create_subscription(String, 'ag/orden', lambda m: self.ordenar(m.data), 10)
        for nombre in ESTRATEGIAS:
            self.create_subscription(UInt8, f'ag/propuesta/{nombre}',
                                     lambda m, n=nombre: self.propuesta_cbk(n, m.data), qos_profile_sensor_data)
        self.create_subscription(Range, 'car/distancia', self.distancia_cbk, qos_profile_sensor_data)
        self.create_subscription(Image, 'car/image_raw', self.imagen_cbk, qos_profile_sensor_data)
        self.create_subscription(String, 'car/decision', self.decision_cbk, 10)
        self.create_timer(0.2, self.arbitrar)  # 5 Hz: el watchdog del carrito frena a los 500 ms
        self.create_timer(1.0, self.anunciar_mision)  # se repite para los pilotos que arrancan tarde

    # --- Acciones públicas (las usará también GraphQL) ---
    def ordenar(self, frase, estrategia=None):
        """Interpreta la frase en otro hilo; devuelve un Future con la intención. estrategia = la de la misión si sale una."""
        self.get_logger().info(f'Orden: {frase!r}')
        return self.llm.submit(self._ordenar, frase, estrategia, self.altos)

    def _ordenar(self, frase, estrategia, altos):
        i = self.interpretar(frase)
        if altos != self.altos:
            i = {**alto('cancelada: se pidió ALTO mientras se interpretaba'), 'latencia': i.get('latencia')}
        self.get_logger().info(f'LLM → {i}')
        self.ultima_intencion = {'frase': frase, **i}
        self.registro.guardar('orden', self.ultima_intencion)
        if i['tipo'] == 'MOVER':
            self.mover(i['accion'], i['segundos'])
        elif i['tipo'] == 'MISION':
            self.iniciar_mision(i['objetivo'], estrategia, apariencia=i.get('apariencia'))
        elif i['tipo'] == 'DESCRIBIR':
            d = self.describir(frase)
            i = {**i, 'razon': d['texto'] + (f" (veo: {', '.join(d['objetos'])})" if d['objetos'] else '')}
            self.ultima_intencion = {'frase': frase, **i}
        elif i['tipo'] == 'ALTO':
            self.detener(cancelar_frases=False)  # las frases que se enviaron después siguen en la cola
        # NINGUNA: no cambia lo que esté haciendo
        return i

    def mover(self, accion, segundos):
        with self.lock:
            self.modo, self.accion, self.hasta, self.mision = 'MOVER', accion, time.monotonic() + segundos, None
        self.registro.guardar('mover', {'accion': accion, 'segundos': segundos})
        self.anunciar_mision()
        self.arbitrar()  # sin esperar el siguiente tick de 200 ms
        threading.Timer(segundos, self.arbitrar).start()  # ALTO justo al terminar, no en el tick siguiente

    def iniciar_mision(self, objetivo, estrategia=None, apariencia=None):
        estrategia = estrategia or self.get_parameter('estrategia').value
        objeto = objetivo.split(':', 1)[1] if objetivo.startswith('objeto:') else None
        if objeto is not None:
            # 'regla': el localizador (VLM + tracker) ve el objeto y el seguidor se acerca.
            # 'vla': el modelo decide cada paso (lento, pero muestra el VLA); el localizador se pausa.
            if not (apariencia and APARIENCIA_VALIDA.match(apariencia)):
                apariencia = None
            pista = f' (se ve como {apariencia})' if apariencia else ''
            texto = f'acércate a {objeto}{pista} y detente frente a él, sin chocarlo'
            estrategia = 'vla' if estrategia == 'vla' else 'regla'
        if (objeto is None and objetivo not in OBJETIVOS) or (objeto is not None and not OBJETO_VALIDO.match(objeto)) \
                or estrategia not in ESTRATEGIAS:
            self.get_logger().error(f'Misión inválida: {objetivo}/{estrategia}')
            return self.detener()
        with self.lock:
            self.modo = 'MISION'
            self.mision = {'objetivo': objetivo, 'estrategia': estrategia,
                           'mision': texto if objeto is not None else OBJETIVOS[objetivo]}
            if objeto is not None and apariencia:
                self.mision['apariencia'] = apariencia  # el localizador la suma a la búsqueda del VLM
        self.get_logger().info(f'Misión {objetivo} con {estrategia}')
        self.registro.guardar('mision', self.mision)
        self.anunciar_mision()
        self.arbitrar()

    def detener(self, cancelar_frases=True):
        with self.lock:
            self.altos += cancelar_frases
            self.modo, self.accion, self.mision = 'ALTO', 'ALTO', None
        self.registro.guardar('detener', {})
        self.anunciar_mision()
        self.arbitrar()

    def calibrar(self, objetivo, espera=3.0):
        """Pide al detector que tome el color del centro de la imagen como el del objetivo; devuelve su respuesta."""
        self.calibrada.clear()
        self.pub_calibrar.publish(String(data=objetivo))
        if not self.calibrada.wait(espera):
            return {'objetivo': objetivo, 'error': 'el detector no respondió'}
        self.registro.guardar('calibracion', self.calibracion)
        return self.calibracion

    def calibracion_cbk(self, msg):
        self.calibracion = json.loads(msg.data)
        self.calibrada.set()

    def interpretar(self, frase):
        """Servicio de lenguaje (LLM): frase → intención validada. Si no responde, ALTO."""
        t0 = time.monotonic()
        try:
            i = graphql(LENGUAJE_URL, 'query($t: String!) { interpretar(texto: $t) '
                        '{ tipo accion segundos objetivo razon apariencia } }', {'t': frase}, timeout=20)['interpretar']
        except Exception as e:
            i = alto(f'servicio de lenguaje no disponible: {e}')
        return {**i, 'latencia': round(time.monotonic() - t0, 2)}

    def describir(self, pregunta='¿Qué ves?'):
        """Servicio de visión (VLM): describe lo que ve la cámara ahora → {texto, objetos, latencia}."""
        try:
            d = graphql(VISION_URL, 'mutation($p: String!) { describir(pregunta: $p) { texto objetos latencia } }',
                        {'p': pregunta}, timeout=40)['describir']
        except Exception as e:
            d = {'texto': f'Servicio de visión no disponible: {e}', 'objetos': [], 'latencia': 0.0}
        self.registro.guardar('descripcion', {'pregunta': pregunta, **d})
        return d

    def estado(self):
        return {'modo': self.modo, 'orden': CODIGOS[self.codigo], 'codigo': self.codigo,
                'binario': binario(self.codigo), 'distancia_cm': self.distancia_cm, 'mision': self.mision,
                'estrategia': self.get_parameter('estrategia').value,
                'intencion': self.ultima_intencion}

    def foto_b64(self):
        msg = self.imagen
        if msg is None:
            return None
        ok, jpg = cv2.imencode('.jpg', self.bridge.imgmsg_to_cv2(msg, 'bgr8'), [cv2.IMWRITE_JPEG_QUALITY, 80])
        return base64.b64encode(jpg.tobytes()).decode() if ok else None

    def ultima_decision(self):
        return self.n_decision

    def decisiones_desde(self, n):
        return [d for d in list(self.decisiones) if d['n'] > n]

    # --- ROS ---
    def imagen_cbk(self, msg):
        self.imagen = msg
        self.imagen_t = time.monotonic()

    def decision_cbk(self, msg):
        try:
            d = json.loads(msg.data)
        except json.JSONDecodeError:
            return
        mision = self.mision
        self.n_decision += 1
        dec = {'n': self.n_decision, 'ts': datetime.now(timezone.utc).isoformat(),
               'fuente': str(d.get('fuente') or (mision['estrategia'] if mision else '?')),
               'accion': str(d.get('accion', '')),
               'razon': str(d.get('razon', '')), 'latencia': float(d.get('latencia', 0)),
               'valida': bool(d.get('valida', False))}
        self.decisiones.append(dec)
        self.registro.guardar('decision', dec)

    def propuesta_cbk(self, nombre, codigo):
        antes = self.propuestas.get(nombre)
        self.propuestas[nombre] = (codigo, time.monotonic())
        if antes and antes[0] != codigo:
            self.arbitrar()  # sin esperar el tick: un giro de 0,25 s salía de 0,2 o de 0,4

    def distancia_cbk(self, msg):
        self.distancia_cm = round(msg.range * 100) if math.isfinite(msg.range) else None

    def anunciar_mision(self):
        # Sin misión, estrategia vacía: todos los pilotos quedan quietos y sin consultar al VLM
        self.pub_mision.publish(String(data=json.dumps(self.mision or {'estrategia': ''}, ensure_ascii=False)))

    def arbitrar(self):
        with self.lock:
            if self.modo == 'MOVER' and time.monotonic() >= self.hasta:
                self.modo, self.accion = 'ALTO', 'ALTO'
            con_imagen = time.monotonic() - self.imagen_t < SIN_IMAGEN_S
            propuesta = self.propuestas.get(self.mision['estrategia']) if self.mision and con_imagen else None
            codigo = orden_arbitrada(self.modo, time.monotonic(), self.hasta, self.accion, propuesta)
            if codigo & 7 != self.codigo:
                self.codigo = codigo & 7
                self.get_logger().info(f'{CODIGOS[self.codigo]} ({self.codigo} = {binario(self.codigo)})')
                self.pub_estado.publish(String(data=json.dumps(self.estado(), ensure_ascii=False)))
            self.pub_cmd.publish(UInt8(data=codigo))  # dentro del lock: el timer y la API pueden llamar a la vez


def main(args=None):
    rclpy.init(args=args)
    nodo = Agente()
    ejecutor = MultiThreadedExecutor()
    ejecutor.add_node(nodo)
    from carrito_ag.api import crear_schema  # aquí y no arriba: api.py importa de este módulo
    servir(crear_schema(nodo), 'Subgrafo robot (AG)', 'AG_PORT', 8000, nodo.get_logger().info)
    try:
        ejecutor.spin()
    except KeyboardInterrupt:
        pass
    finally:
        nodo.pub_cmd.publish(UInt8(data=0))
        nodo.destroy_node()
        rclpy.try_shutdown()
