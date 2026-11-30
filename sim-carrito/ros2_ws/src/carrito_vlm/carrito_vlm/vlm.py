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
