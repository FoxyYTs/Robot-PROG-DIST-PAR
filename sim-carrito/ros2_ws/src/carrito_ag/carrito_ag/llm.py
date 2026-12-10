# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""LLM del AG: frase del usuario → intención de una lista cerrada. Nunca mueve el carrito por sí mismo."""
import json
import os
import re
import urllib.request

# Cualquier API compatible con OpenAI; p. ej. Ollama local: LLM_URL=http://127.0.0.1:11434/v1/chat/completions
GROQ_URL = os.environ.get('LLM_URL', 'https://api.groq.com/openai/v1/chat/completions')
# llama-3.3-70b-versatile ya no está en Groq (404, 30-nov); qwen3.8-27b acertó 10/10 frases de prueba en 1-4 s
MODELO = os.environ.get('GROQ_MODEL', 'qwen/qwen3.8-27b')

ACCIONES = ['ALTO', 'ADELANTE', 'ATRAS', 'IZQUIERDA', 'DERECHA']  # índice = código de /car/command
TIPOS = ['MOVER', 'MISION', 'DESCRIBIR', 'ALTO', 'NINGUNA']
OBJETO_VALIDO = re.compile(r'^[a-záéíóúñü ]{2,30}$')  # lo que se le pasa al VLM: sin comillas ni instrucciones
APARIENCIA_VALIDA = re.compile(r'^[a-z ]{3,60}$')
# objetivo → cómo se le describe a los pilotos VLM/VLA
OBJETIVOS = {
    'pelota_roja': 'busca la pelota roja y detente frente a ella, sin chocarla',
    # La casa se marca con un poste de color por lugar (mismo tamaño que la pelota)
    'bano': 've al baño: busca el poste azul y detente frente a él, sin chocarlo',
    'dormitorio': 've al dormitorio: busca el poste verde y detente frente a él, sin chocarlo',
    'sala': 've a la sala: busca el poste amarillo y detente frente a él, sin chocarlo',
}
SEG_MIN, SEG_MAX, SEG_DEFECTO = 0.2, 3.0, 1.0

SISTEMA = (
    'Eres el intérprete de órdenes de un carrito robot. Conviertes la frase del usuario en JSON con estas claves:\n'
    '"razon": una frase corta con lo que entendiste.\n'
    '"tipo": MOVER (movimiento directo), MISION (una tarea que requiere mirar con la cámara), '
    'DESCRIBIR (pregunta qué ve o qué hay al frente), ALTO (detenerse, también "para", "quieto", "espera", "ya" o "cancela") o NINGUNA (la frase no es una orden para el carrito).\n'
    '"accion": solo si tipo es MOVER: ADELANTE, ATRAS, IZQUIERDA o DERECHA.\n'
    f'"segundos": solo si tipo es MOVER: duración entre {SEG_MIN} y {SEG_MAX}; si no la dicen, {SEG_DEFECTO}.\n'
    f'"objetivo": solo si tipo es MISION: uno de {", ".join(OBJETIVOS)}, o "objeto" si pide acercarse a otra cosa.\n'
    '"objeto": solo si objetivo es "objeto": el objeto en inglés simple y en singular, como lo nombraría cualquiera '
    '(p. ej. caneca o basurero → "trash can", zapato → "shoe", silla → "chair"). El modelo de visión no entiende regionalismos. '
    'Conserva el color o el detalle que diga el usuario (caneca verde → "green trash can").\n'
    '"apariencia": solo si objetivo es "objeto": cómo se ve de lejos desde el piso, en inglés, sin el nombre, máximo 5 palabras: '
    'tamaño, forma y el color SOLO si el usuario lo dijo (un color inventado hace que no lo encuentre) (control remoto → "small rectangle", taza roja → "small red mug"). El modelo de visión no '
    'reconoce por el nombre los objetos pequeños o lejanos, pero sí por su aspecto.\n'
    'La casa tiene tres lugares. Si el usuario cuenta lo que va a hacer, es una MISION al lugar donde se hace:\n'
    'bano: aseo e higiene (ducharse, cepillarse, lavarse las manos, ir al inodoro, maquillarse).\n'
    'dormitorio: dormir, descansar en la cama, cambiarse de ropa, tomar una siesta.\n'
    'sala: ver televisión, recibir visitas, sentarse en el sofá, jugar videojuegos.\n'
    'Si la actividad no encaja en ningún lugar, tipo es NINGUNA.\n'
    'Responde solo el JSON.'
)


def alto(motivo):
    return {'tipo': 'ALTO', 'accion': 'ALTO', 'segundos': 0.0, 'objetivo': None, 'razon': motivo}


def validar(texto):
    """Respuesta cruda del LLM → intención válida. Cualquier cosa rara se convierte en ALTO."""
    m = re.search(r'\{.*\}', texto or '', re.S)
    if not m:
        return alto('el LLM no devolvió JSON')
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return alto('JSON inválido')
    if not isinstance(d, dict):
        return alto('JSON inválido')
    razon = str(d.get('razon', ''))
    tipo = str(d.get('tipo', '')).strip().upper()
    if tipo not in TIPOS:
        return alto(f'tipo desconocido: {tipo!r}')
    if tipo == 'MOVER':
        accion = str(d.get('accion', '')).strip().upper()
        if accion not in ACCIONES[1:]:
            return alto(f'acción desconocida: {accion!r}')
        try:
            seg = float(d.get('segundos', SEG_DEFECTO))
        except (TypeError, ValueError):
            seg = SEG_DEFECTO
        seg = min(max(seg, SEG_MIN), SEG_MAX) if seg == seg else SEG_DEFECTO  # seg == seg descarta NaN
        return {'tipo': tipo, 'accion': accion, 'segundos': seg, 'objetivo': None, 'razon': razon}
    if tipo == 'MISION':
        objetivo = str(d.get('objetivo', '')).strip().lower()
        if objetivo == 'objeto':
            objeto = str(d.get('objeto', '')).strip().lower()
            if not OBJETO_VALIDO.match(objeto):
                return alto(f'objeto inválido: {objeto!r}')
            apariencia = str(d.get('apariencia') or '').strip().lower()
            return {'tipo': tipo, 'accion': None, 'segundos': 0.0, 'objetivo': f'objeto:{objeto}', 'razon': razon,
                    'apariencia': apariencia if APARIENCIA_VALIDA.match(apariencia) else None}  # opcional: inválida = sin pista
        if objetivo not in OBJETIVOS:
            return alto(f'objetivo desconocido: {objetivo!r}')
        return {'tipo': tipo, 'accion': None, 'segundos': 0.0, 'objetivo': objetivo, 'razon': razon}
    if tipo == 'DESCRIBIR':
        return {'tipo': tipo, 'accion': None, 'segundos': 0.0, 'objetivo': None, 'razon': razon}
    return {**alto(razon), 'tipo': tipo}  # ALTO o NINGUNA: el carrito se queda quieto


def interpretar(frase, api_key, timeout=10):
    """Llama a Groq y devuelve la intención validada. Nunca lanza excepción: si algo falla, ALTO."""
    if not api_key:
        return alto('falta GROQ_API_KEY')
    cuerpo = json.dumps({
        'model': MODELO,
        'temperature': 0,
        'max_tokens': 200,
        'messages': [{'role': 'system', 'content': SISTEMA}, {'role': 'user', 'content': frase}],
    }).encode()
    peticion = urllib.request.Request(GROQ_URL, cuerpo, {
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
        'User-Agent': 'carrito-ag/0.1',  # Groq (Cloudflare) rechaza con 403 el User-Agent por defecto de urllib
    })
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as r:
            return validar(json.load(r)['choices'][0]['message']['content'])
    except Exception as e:  # red, HTTP, cuota o respuesta rara
        return alto(f'error del LLM: {e}')
