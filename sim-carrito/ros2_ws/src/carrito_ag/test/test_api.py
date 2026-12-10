# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
import asyncio
from concurrent.futures import Future

from carrito_ag.api import crear_schema


class AgFalso:
    """Lo mínimo que la API usa del nodo, sin ROS."""
    def __init__(self):
        self.llamadas = []
        self.registro = self
        self.mision = None

    def estado(self):
        return {'modo': 'ALTO', 'orden': 'ALTO', 'codigo': 0, 'binario': '000', 'distancia_cm': None,
                'estrategia': 'regla', 'mision': self.mision, 'intencion': None}

    def historial(self, limite):
        return [{'ts': '2026-11-30T00:00:00+00:00', 'tipo': 'detener', 'datos': {}}][:limite]

    def foto_b64(self):
        return None

    def ordenar(self, texto, estrategia=None):
        self.llamadas.append(('ordenar', texto, estrategia))
        f = Future()
        f.set_result({'tipo': 'MOVER', 'accion': 'ADELANTE', 'segundos': 1.0, 'objetivo': None, 'razon': 'ok',
                      'latencia': 1.5})
        return f

    def mover(self, accion, segundos):
        self.llamadas.append(('mover', accion, segundos))

    def iniciar_mision(self, objetivo, estrategia):
        self.llamadas.append(('mision', objetivo, estrategia))
        self.mision = {'objetivo': objetivo, 'estrategia': estrategia or 'regla', 'mision': 'x'}

    def describir(self, pregunta):
        return {'texto': f'veo el piso ({pregunta})', 'objetos': ['zapato'], 'latencia': 4.2}

    def calibrar(self, objetivo):
        return {'objetivo': objetivo, 'rangos': [[[40, 100, 40], [95, 255, 255]]], 'cobertura': 0.9}

    def detener(self):
        self.llamadas.append(('detener',))


def correr(schema, q):
    return asyncio.run(schema.execute(q))


def test_estado_e_historial():
    r = correr(crear_schema(AgFalso()), '{ estado { binario distanciaCm } historial(limite: 5) { tipo } foto }')
    assert r.errors is None
    assert r.data == {'estado': {'binario': '000', 'distanciaCm': None}, 'historial': [{'tipo': 'detener'}], 'foto': None}


def test_mutaciones_validan():
    ag = AgFalso()
    s = crear_schema(ag)
    assert correr(s, 'mutation { mover(accion: "DERECHA", segundos: 99) { modo } }').errors is None
    assert ag.llamadas[-1] == ('mover', 'DERECHA', 3.0)  # segundos acotados
    for malo in ['mutation { mover(accion: "ALTO") { modo } }',
                 'mutation { iniciarMision(objetivo: "cocina") { modo } }',
                 'mutation { iniciarMision(objetivo: "pelota_roja", estrategia: "magia") { modo } }',
                 'mutation { ordenar(texto: "  ") { tipo } }']:
        assert correr(s, malo).errors, malo
    r = correr(s, 'mutation { iniciarMision(objetivo: "pelota_roja", estrategia: "vla") { mision { estrategia } } }')
    assert r.data['iniciarMision']['mision']['estrategia'] == 'vla'
    assert correr(s, 'mutation { detener { binario } }').data['detener']['binario'] == '000'


def test_ordenar():
    r = correr(crear_schema(AgFalso()), 'mutation { ordenar(texto: "avanza") { frase tipo accion } }')
    assert r.data['ordenar'] == {'frase': 'avanza', 'tipo': 'MOVER', 'accion': 'ADELANTE'}


def test_origenes():
    from carrito_ag.api import SoloOrigenes
    llamadas = []

    async def app(scope, receive, send):
        llamadas.append('app')

    async def send(msg):
        llamadas.append(msg['type'])

    filtro = SoloOrigenes(app, ['http://localhost:8081'])
    for origen, esperado in [(b'http://localhost:8081', 'app'), (None, 'app'),
                             (b'http://malo.example', 'websocket.close')]:
        llamadas.clear()
        headers = [(b'origin', origen)] if origen else []
        asyncio.run(filtro({'type': 'websocket', 'headers': headers}, None, send))
        assert llamadas[0] == esperado
    llamadas.clear()
    asyncio.run(filtro({'type': 'http', 'headers': [(b'origin', b'http://malo.example')]}, None, send))
    assert llamadas[0] == 'http.response.start'


def test_calibrar():
    s = crear_schema(AgFalso())
    r = correr(s, 'mutation { calibrar(objetivo: "dormitorio") }')
    assert r.errors is None and 'H 40–95' in r.data['calibrar'] and '90%' in r.data['calibrar']
    assert correr(s, 'mutation { calibrar(objetivo: "cocina") }').errors


def test_objeto_y_describir():
    ag = AgFalso()
    s = crear_schema(ag)
    r = correr(s, 'mutation { iniciarMision(objetivo: "objeto", objeto: "Silla") { modo } }')
    assert r.errors is None and ag.llamadas[-1] == ('mision', 'objeto:silla', None)
    assert correr(s, 'mutation { iniciarMision(objetivo: "objeto", objeto: "x; drop") { modo } }').errors


def test_subgrafos_lenguaje_y_vision():
    from carrito_ag import lenguaje, vision
    r = correr(lenguaje.crear_schema(''), '{ interpretar(texto: "avanza") { tipo razon } }')
    assert r.data['interpretar'] == {'tipo': 'ALTO', 'razon': 'falta GROQ_API_KEY'}  # sin clave: nunca mueve
    assert correr(lenguaje.crear_schema(''), '{ interpretar(texto: " ") { tipo } }').errors

    class VisionFalsa:
        ultima = None

        def describir(self, pregunta):
            return vision.Descripcion(pregunta=pregunta, texto='veo el piso', objetos=['zapato'], latencia=4.2)

    s = vision.crear_schema(VisionFalsa())
    r = correr(s, 'mutation { describir { pregunta texto objetos latencia } }')
    assert r.data['describir'] == {'pregunta': '¿Qué ves?', 'texto': 'veo el piso', 'objetos': ['zapato'], 'latencia': 4.2}
    assert correr(s, '{ ultimaDescripcion { texto } }').data == {'ultimaDescripcion': None}
    # Los tres son subgrafos federados: exponen _service { sdl } para el gateway
    for esquema in (s, lenguaje.crear_schema(''), crear_schema(AgFalso())):
        assert 'type Query' in correr(esquema, '{ _service { sdl } }').data['_service']['sdl']


def test_intencion_con_apariencia():
    # validar() devuelve 'apariencia' en misiones de objeto: los tipos GraphQL tienen que aceptarla
    from carrito_ag.api import Intencion
    from carrito_ag.lenguaje import Interpretacion
    from carrito_ag.llm import validar
    i = validar('{"tipo": "MISION", "objetivo": "objeto", "objeto": "multimeter", "apariencia": "small yellow box"}')
    assert Intencion(frase='x', **i).apariencia == Interpretacion(**i).apariencia == 'small yellow box'


def test_ordenar_con_estrategia_y_latencia():
    ag = AgFalso()
    s = crear_schema(ag)
    r = correr(s, 'mutation { ordenar(texto: "ve al baño", estrategia: "vla") { tipo latencia } }')
    assert r.errors is None and r.data['ordenar'] == {'tipo': 'MOVER', 'latencia': 1.5}
    assert ag.llamadas[-1] == ('ordenar', 've al baño', 'vla')
    assert correr(s, 'mutation { ordenar(texto: "x", estrategia: "magia") { tipo } }').errors


def test_estado_con_mision_de_objeto():
    # el AG guarda 'apariencia' en la misión de objeto: el tipo Mision tiene que aceptarla (si no, muere la subscription)
    ag = AgFalso()
    ag.mision = {'objetivo': 'objeto:yellow multimeter', 'estrategia': 'vla', 'mision': 'x', 'apariencia': 'small yellow box'}
    r = correr(crear_schema(ag), '{ estado { mision { objetivo apariencia } } }')
    assert r.errors is None and r.data['estado']['mision']['apariencia'] == 'small yellow box'
