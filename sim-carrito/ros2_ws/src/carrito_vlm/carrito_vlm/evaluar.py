# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Corre escenarios fijos contra el piloto que esté activo y mide si llega a la pelota.

Uso (dentro del contenedor, con la simulación corriendo):
  ros2 run carrito_vlm evaluar --piloto vlm --intentos 3
"""
import argparse
import csv
import json
import math
import os
import statistics
import subprocess
import time

import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from tf2_msgs.msg import TFMessage

# nombre: (carrito x, y, yaw), (pelota x, y)
ESCENARIOS = {
    'libre': ((-1.8, -0.9, 0.0), (0.3, -0.9)),
    'fuera_de_vista': ((-1.8, -0.9, math.pi / 2), (1.7, -0.9)),
    'tras_mueble_tv': ((0.3, -1.3, math.pi), (-1.5, -1.8)),
    'tras_mesa': ((0.0, -0.4, math.pi / 2), (0.0, 1.0)),
    'junto_pared': ((1.0, 0.0, 0.0), (2.35, 0.6)),
}
FRENTE_M = 0.10       # del centro del carrito a su frente
RADIO_PELOTA = 0.075
LLEGADA_M = 0.30      # hueco frente-pelota que cuenta como "frente a ella"
QUIETO_S = 1.5        # tiempo sin moverse para dar por terminado
EMPUJE_M = 0.30       # si la pelota se movió más que esto, la chocó


def hueco(carrito, pelota):
    return math.dist(carrito, pelota) - FRENTE_M - RADIO_PELOTA


def resumir(filas):
    """Agrupa por escenario: éxitos, tiempo mediano de los éxitos, empujes y latencia."""
    tabla = {}
    for f in filas:
        t = tabla.setdefault(f['escenario'], {'n': 0, 'exitos': 0, 'tiempos': [], 'empujes': 0, 'latencias': []})
        t['n'] += 1
        t['exitos'] += f['exito']
        t['empujes'] += f['empujo']
        if f['exito']:
            t['tiempos'].append(f['tiempo_s'])
        if f['latencia_mediana_s'] is not None:
            t['latencias'].append(f['latencia_mediana_s'])
    return tabla


def set_pose(nombre, x, y, z, yaw=0.0):
    req = (f'name: "{nombre}", position: {{x: {x}, y: {y}, z: {z}}}, '
           f'orientation: {{z: {math.sin(yaw / 2)}, w: {math.cos(yaw / 2)}}}')
    subprocess.run(['ign', 'service', '-s', '/world/sala/set_pose', '--reqtype', 'ignition.msgs.Pose',
                    '--reptype', 'ignition.msgs.Boolean', '--timeout', '2000', '--req', req],
                   check=True, capture_output=True)


class Evaluador(Node):
    def __init__(self):
        super().__init__('evaluador')
        self.poses = {}
        self.decisiones = []
        self.create_subscription(TFMessage, 'pose_info', self.pose_cbk, 10)
        self.create_subscription(String, 'car/decision', self.decision_cbk, 10)

    def pose_cbk(self, msg):
        for t in msg.transforms:
            if t.child_frame_id in ('carrito', 'pelota'):
                self.poses[t.child_frame_id] = (t.transform.translation.x, t.transform.translation.y)

    def decision_cbk(self, msg):
        self.decisiones.append(json.loads(msg.data))

    def esperar(self, segundos):
        fin = time.monotonic() + segundos
        while time.monotonic() < fin:
            rclpy.spin_once(self, timeout_sec=0.05)

    def episodio(self, carrito, pelota, maximo):
        set_pose('carrito', carrito[0], carrito[1], 0.0, carrito[2])
        set_pose('pelota', pelota[0], pelota[1], RADIO_PELOTA)
        self.esperar(1.0)
        self.decisiones = []
        inicio = time.monotonic()
        quieto_desde, ultima = None, None
        while time.monotonic() - inicio < maximo:
            self.esperar(0.1)
            c, p = self.poses.get('carrito'), self.poses.get('pelota')
            if not c or not p:
                continue
            if ultima and math.dist(c, ultima) < 0.005:
                quieto_desde = quieto_desde or time.monotonic()
            else:
                quieto_desde = None
            ultima = c
            if hueco(c, p) <= LLEGADA_M and quieto_desde and time.monotonic() - quieto_desde >= QUIETO_S:
                break
        c, p = self.poses['carrito'], self.poses['pelota']
        latencias = [d['latencia'] for d in self.decisiones]
        exito = hueco(c, p) <= LLEGADA_M
        return {
            'exito': int(exito),
            'tiempo_s': round(time.monotonic() - inicio, 1),
            'hueco_final_m': round(hueco(c, p), 2),
            'empujo': int(math.dist(p, pelota) > EMPUJE_M),
            'llamadas_vlm': len(self.decisiones),
            'invalidas': sum(not d['valida'] for d in self.decisiones),
            'latencia_mediana_s': round(statistics.median(latencias), 2) if latencias else None,
        }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--piloto', required=True, help='nombre del piloto activo, para la tabla')
    ap.add_argument('--intentos', type=int, default=3)
    ap.add_argument('--maximo', type=float, default=90.0)
    ap.add_argument('--escenarios', nargs='*', default=list(ESCENARIOS))
    ap.add_argument('--salida', default='/ros2_ws/resultados')
    args = ap.parse_args()

    rclpy.init()
    nodo = Evaluador()
    nodo.esperar(2.0)  # que lleguen las primeras poses
    filas = []
    for nombre in args.escenarios:
        carrito, pelota = ESCENARIOS[nombre]
        for intento in range(1, args.intentos + 1):
            r = nodo.episodio(carrito, pelota, args.maximo)
            filas.append({'piloto': args.piloto, 'escenario': nombre, 'intento': intento, **r})
            print(f'{args.piloto} {nombre} #{intento}: {r}', flush=True)
    set_pose('carrito', -1.8, -0.9, 0.0, math.pi / 2)  # deja la sala como al inicio
    set_pose('pelota', 1.7, -0.9, RADIO_PELOTA)
    nodo.destroy_node()
    rclpy.try_shutdown()

    os.makedirs(args.salida, exist_ok=True)
    base = os.path.join(args.salida, f'evaluacion_{args.piloto}')
    with open(base + '.csv', 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    lineas = [f'## Piloto `{args.piloto}`', '',
              '| Escenario | Éxitos | Tiempo mediano (s) | Empujó la pelota | Latencia VLM mediana (s) |',
              '|---|---|---|---|---|']
    for esc, t in resumir(filas).items():
        tiempo = f'{statistics.median(t["tiempos"]):.0f}' if t['tiempos'] else '—'
        lat = f'{statistics.median(t["latencias"]):.1f}' if t['latencias'] else '—'
        lineas.append(f'| {esc} | {t["exitos"]}/{t["n"]} | {tiempo} | {t["empujes"]}/{t["n"]} | {lat} |')
    with open(base + '.md', 'w') as f:
        f.write('\n'.join(lineas) + '\n')
    print('\n'.join(lineas))
