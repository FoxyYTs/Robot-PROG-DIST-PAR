# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Cliente de Ollama compartido por los pilotos: imagen + texto → una opción de una lista cerrada."""
import base64
import json
import os
import re
import time
import urllib.request

import cv2

OLLAMA_URL = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434')
SIN_ECO = 999


def jpeg_b64(bgr):
    ok, jpg = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError('No se pudo codificar la imagen')
    return base64.b64encode(jpg.tobytes()).decode()


def texto_distancia(cm):
    return 'nada a menos de 1 m' if cm >= SIN_ECO else f'obstáculo a {cm:.0f} cm'


def esquema(clave, opciones):
    # "razon" va primero para que el modelo describa lo que ve antes de elegir
    return {
        'type': 'object',
        'properties': {'razon': {'type': 'string'}, clave: {'type': 'string', 'enum': opciones}},
        'required': ['razon', clave],
    }


def parsear(texto, clave, opciones):
    """Devuelve (opción, razón) o (None, motivo) si la respuesta no sirve."""
    m = re.search(r'\{.*\}', texto or '', re.S)  # tolera texto de más alrededor del JSON
    if not m:
        return None, 'sin JSON'
    try:
        datos = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None, 'JSON inválido'
    if not isinstance(datos, dict):
        return None, 'JSON inválido'
    valor = str(datos.get(clave, '')).strip().upper()
    if valor not in opciones:
        return None, f'{clave} desconocida: {valor!r}'
    return valor, str(datos.get('razon', ''))


def consultar(modelo, sistema, texto, imagen_b64, clave, opciones, timeout=10):
    """Llama a Ollama y devuelve (opción o None, razón, segundos). Nunca lanza excepción."""
    cuerpo = json.dumps({
        'model': modelo,
        'stream': False,
        'format': esquema(clave, opciones),
        'options': {'temperature': 0, 'num_predict': 150, 'num_ctx': 2048},  # contexto chico: más capas en la GPU
        'keep_alive': '30m',
        'messages': [
            {'role': 'system', 'content': sistema},
            {'role': 'user', 'content': texto, 'images': [imagen_b64]},
        ],
    }).encode()
    peticion = urllib.request.Request(f'{OLLAMA_URL}/api/chat', cuerpo, {'Content-Type': 'application/json'})
    inicio = time.monotonic()
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as r:
            contenido = json.load(r)['message']['content']
    except Exception as e:  # timeout, conexión, HTTP o respuesta rara: el piloto frena
        return None, f'error: {e}', time.monotonic() - inicio
    opcion, razon = parsear(contenido, clave, opciones)
    return opcion, razon, time.monotonic() - inicio


def pedir_json(modelo, texto, imagen_b64, timeout=20, num_predict=200):
    """Imagen + pregunta → (dict o None, motivo, segundos). Nunca lanza excepción."""
    cuerpo = json.dumps({
        'model': modelo, 'stream': False, 'format': 'json', 'keep_alive': '30m',
        'options': {'temperature': 0, 'num_predict': num_predict, 'num_ctx': 2048},
        'messages': [{'role': 'user', 'content': texto, 'images': [imagen_b64]}],
    }).encode()
    peticion = urllib.request.Request(f'{OLLAMA_URL}/api/chat', cuerpo, {'Content-Type': 'application/json'})
    inicio = time.monotonic()
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as r:
            contenido = json.load(r)['message']['content']
        m = re.search(r'\{.*\}', contenido, re.S)
        datos = json.loads(m.group(0)) if m else None
    except Exception as e:
        return None, f'error: {e}', time.monotonic() - inicio
    if not isinstance(datos, dict):
        return None, 'sin JSON', time.monotonic() - inicio
    return datos, '', time.monotonic() - inicio


def caja_valida(datos):
    """bbox_2d del VLM (0-1000) → (x1, y1, x2, y2) en fracción de la imagen, o None si no la encontró."""
    if not isinstance(datos, dict) or datos.get('found') is not True:
        return None
    caja = datos.get('bbox_2d')
    if not (isinstance(caja, list) and len(caja) == 4 and all(isinstance(v, (int, float)) for v in caja)):
        return None
    x1, y1, x2, y2 = (min(max(float(v), 0), 1000) / 1000 for v in caja)
    if x2 - x1 < 0.02 or y2 - y1 < 0.02 or (x2 - x1) * (y2 - y1) > 0.95:  # vacía, o "toda la imagen" = no lo vio
        return None
    return x1, y1, x2, y2


def ubicar(modelo, objeto, imagen_b64, timeout=20):
    """Caja del objeto en la imagen (fracciones) o None, y los segundos que tardó el VLM."""
    texto = (f'Find the {objeto} in this image from a small robot camera near the floor. Answer only JSON: '
             '{"found": true or false, "bbox_2d": [x1, y1, x2, y2], "label": "..."} with coordinates '
             'normalized 0-1000. If it is not clearly visible, found=false.')
    datos, _, segundos = pedir_json(modelo, texto, imagen_b64, timeout, num_predict=80)
    return caja_valida(datos), segundos


def describir(modelo, pregunta, imagen_b64, timeout=30):
    """Descripción en español de lo que ve la cámara: (texto, objetos, segundos)."""
    texto = (f'{pregunta}\nEres la cámara de un carrito robot pequeño, a ras del piso. Responde solo JSON: '
             '{"descripcion": "2 o 3 frases en español de lo que ves y a qué distancia aproximada", '
             '"objetos": ["objetos visibles, en español, de más cercano a más lejano"]}')
    datos, motivo, segundos = pedir_json(modelo, texto, imagen_b64, timeout, num_predict=220)
    if not datos:
        return f'No pude describir la imagen ({motivo}).', [], segundos
    objetos = [str(o) for o in datos.get('objetos', []) if isinstance(o, (str, int, float))][:12]
    return str(datos.get('descripcion', '')).strip() or 'Sin descripción.', objetos, segundos
