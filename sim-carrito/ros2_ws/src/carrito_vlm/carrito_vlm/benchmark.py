# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Elige el modelo con datos: fotos de casos conocidos → acierto y latencia por modelo.

  ros2 run carrito_vlm benchmark capturar           (con la simulación corriendo, piloto:=ninguno)
  ros2 run carrito_vlm benchmark medir qwen3-vl:2b-instruct gemma3:4b ...
"""
import argparse
import base64
import glob
import json
import math
import os
import statistics
import time

import rclpy
from cv_bridge import CvBridge
import cv2

from carrito_vlm import hibrido, piloto
from carrito_vlm.vlm import SIN_ECO, consultar

CARPETA = '/ros2_ws/resultados/benchmark'
# caso: (carrito x, y, yaw), (pelota x, y), acciones válidas (piloto), intenciones válidas (híbrido)
CASOS = {
    'izquierda': ((-1.8, -0.9, 0.0), (0.3, -0.3), {'IZQUIERDA'}, {'ACERCARSE'}),
    'derecha': ((-1.8, -0.9, 0.0), (0.3, -1.5), {'DERECHA'}, {'ACERCARSE'}),
    'centro_lejos': ((-1.8, -0.9, 0.0), (0.3, -0.9), {'ADELANTE'}, {'ACERCARSE'}),
    'cerca': ((-1.8, -0.9, 0.0), (-1.45, -0.9), {'ALTO'}, {'DETENERSE', 'ACERCARSE'}),
    'sin_pelota': ((-1.8, -0.9, math.pi), (0.3, -0.9), {'IZQUIERDA', 'DERECHA'}, {'BUSCAR_IZQ', 'BUSCAR_DER'}),
    'tras_mesa': ((0.0, -0.4, math.pi / 2), (0.0, 1.0), {'IZQUIERDA', 'DERECHA', 'ATRAS'},
                  {'RODEAR_IZQ', 'RODEAR_DER', 'BUSCAR_IZQ', 'BUSCAR_DER'}),
}
VARIACIONES = (-0.06, 0.06)  # dos fotos por caso con el carrito un poco girado


def capturar():
    from carrito_vlm.evaluar import RADIO_PELOTA, Evaluador, set_pose
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image, Range

    rclpy.init()
    nodo = Evaluador()
    ultimo = {}
    nodo.create_subscription(Image, 'car/image_raw', lambda m: ultimo.__setitem__('img', m), qos_profile_sensor_data)
    nodo.create_subscription(Range, 'car/distancia', lambda m: ultimo.__setitem__('dist', m.range), qos_profile_sensor_data)
    bridge = CvBridge()
    os.makedirs(CARPETA, exist_ok=True)
    for caso, (carrito, pelota, _, _) in CASOS.items():
        for i, dyaw in enumerate(VARIACIONES):
            set_pose('pelota', pelota[0], pelota[1], RADIO_PELOTA)
            set_pose('carrito', carrito[0], carrito[1], 0.0, carrito[2] + dyaw)
            ultimo.clear()
            nodo.esperar(1.5)
            for _ in range(50):  # al arrancar, los sensores tardan unos segundos
                if 'img' in ultimo and 'dist' in ultimo:
                    break
                nodo.esperar(0.2)
            cm = ultimo['dist'] * 100 if math.isfinite(ultimo.get('dist', math.inf)) else SIN_ECO
            nombre = f'{CARPETA}/{caso}_{i}'
            cv2.imwrite(nombre + '.jpg', bridge.imgmsg_to_cv2(ultimo['img'], 'bgr8'))
            with open(nombre + '.json', 'w') as f:
                json.dump({'caso': caso, 'distancia_cm': cm}, f)
            print(f'{caso}_{i}: distancia {cm:.0f} cm')
    nodo.destroy_node()
    rclpy.try_shutdown()


def medir(modelos):
    fotos = sorted(f[:-5] + '.jpg' for f in glob.glob(f'{CARPETA}/*.json'))
    mision = 'busca la pelota roja y detente frente a ella, sin chocarla'
    filas = []
    for modelo in modelos:
        print(f'== {modelo}', flush=True)
        imagenes = [(f, json.load(open(f[:-4] + '.json')),
                     base64.b64encode(open(f, 'rb').read()).decode()) for f in fotos]
        consultar(modelo, piloto.SISTEMA, 'hola', imagenes[0][2], 'accion', piloto.ACCIONES, timeout=300)  # carga el modelo
        for prompt in ('piloto', 'hibrido'):
            aciertos, latencias, invalidas = 0, [], 0
            for f, meta, img in imagenes:
                acciones, intenciones = CASOS[meta['caso']][2:]
                if prompt == 'piloto':
                    r, razon, s = consultar(modelo, piloto.SISTEMA, piloto.armar_prompt(mision, meta['distancia_cm'], []),
                                            img, 'accion', piloto.ACCIONES, timeout=60)
                    ok = r in acciones
                else:
                    r, razon, s = consultar(modelo, hibrido.SISTEMA,
                                            hibrido.armar_prompt(mision, 'revisión periódica', 'DETENERSE',
                                                                 meta['distancia_cm']),
                                            img, 'intencion', hibrido.INTENCIONES, timeout=60)
                    ok = r in intenciones
                aciertos += ok
                invalidas += r is None
                latencias.append(s)
                print(f'  [{prompt}] {os.path.basename(f)}: {r} {"✓" if ok else "✗"} ({s:.1f} s) {razon[:90]}', flush=True)
            filas.append((modelo, prompt, aciertos, len(imagenes), invalidas, statistics.median(latencias)))
    lineas = ['| Modelo | Prompt | Acierto | Inválidas | Latencia mediana (s) |', '|---|---|---|---|---|']
    lineas += [f'| `{m}` | {p} | {a}/{n} | {i} | {l:.1f} |' for m, p, a, n, i, l in filas]
    with open(f'{CARPETA}/resultados_{time.strftime("%Y%m%d_%H%M")}.md', 'w') as f:
        f.write('\n'.join(lineas) + '\n')
    print('\n'.join(lineas))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('modo', choices=['capturar', 'medir'])
    ap.add_argument('modelos', nargs='*')
    args = ap.parse_args()
    capturar() if args.modo == 'capturar' else medir(args.modelos)
