"""API GraphQL del AG (Strawberry sobre FastAPI). Corre en el mismo proceso que el nodo ROS 2."""
import asyncio
import os
from typing import AsyncGenerator, List, Optional

import strawberry
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from strawberry.fastapi import GraphQLRouter
from strawberry.scalars import JSON

from carrito_ag.ag import ESTRATEGIAS
from carrito_ag.llm import ACCIONES, OBJETIVOS, OBJETO_VALIDO, SEG_MAX, SEG_MIN


@strawberry.type
class Mision:
    objetivo: str
    estrategia: str
    mision: str


@strawberry.type
class Intencion:
    frase: str
    tipo: str
    accion: Optional[str]
    segundos: float
    objetivo: Optional[str]
    razon: str


@strawberry.type
class Estado:
    modo: str
    orden: str
    codigo: int
    binario: str
    distancia_cm: Optional[int]
    estrategia: str
    mision: Optional[Mision]
    intencion: Optional[Intencion]


@strawberry.type
class Decision:
    n: int
    ts: str
    fuente: str
    accion: str
    razon: str
    latencia: float
    valida: bool


@strawberry.type
class Descripcion:
    texto: str
    objetos: List[str]
    latencia: float


@strawberry.type
class Evento:
    ts: str
    tipo: str
    datos: JSON


def a_estado(d):
    return Estado(modo=d['modo'], orden=d['orden'], codigo=d['codigo'], binario=d['binario'],
                  distancia_cm=d['distancia_cm'], estrategia=d['estrategia'],
                  mision=Mision(**d['mision']) if d['mision'] else None,
                  intencion=Intencion(**d['intencion']) if d['intencion'] else None)


def crear_schema(ag):
    @strawberry.type
    class Query:
        @strawberry.field(description='Estado actual del carrito y del agente')
        def estado(self) -> Estado:
            return a_estado(ag.estado())

        @strawberry.field(description='Última imagen de la cámara en JPEG base64 (null si aún no hay)')
        def foto(self) -> Optional[str]:
            return ag.foto_b64()

        @strawberry.field(description='Eventos guardados en Mongo, del más reciente al más viejo')
        def historial(self, limite: int = 20) -> List[Evento]:
            return [Evento(**e) for e in ag.registro.historial(limite)]

    @strawberry.type
    class Mutation:
        @strawberry.mutation(description='Frase en lenguaje natural → LLM → intención validada')
        async def ordenar(self, texto: str) -> Intencion:
            if not texto.strip() or len(texto) > 300:
                raise ValueError('texto vacío o de más de 300 caracteres')
            i = await asyncio.wrap_future(ag.ordenar(texto))
            return Intencion(frase=texto, **i)

        @strawberry.mutation(description='Movimiento directo sin LLM')
        def mover(self, accion: str, segundos: float = 1.0) -> Estado:
            if accion not in ACCIONES[1:]:
                raise ValueError(f'acción inválida; usa una de {ACCIONES[1:]}')
            ag.mover(accion, min(max(segundos, SEG_MIN), SEG_MAX))
            return a_estado(ag.estado())

        @strawberry.mutation(description='Misión sin LLM; estrategia: regla | vlm | vla. objetivo "objeto" + objeto = cualquier cosa')
        def iniciar_mision(self, objetivo: str, estrategia: Optional[str] = None, objeto: Optional[str] = None) -> Estado:
            if objetivo == 'objeto':
                objeto = (objeto or '').strip().lower()
                if not OBJETO_VALIDO.match(objeto):
                    raise ValueError('objeto inválido: solo letras y espacios, 2 a 30')
                objetivo = f'objeto:{objeto}'
            elif objetivo not in OBJETIVOS:
                raise ValueError(f'objetivo inválido; usa uno de {list(OBJETIVOS)} u "objeto"')
            if estrategia is not None and estrategia not in ESTRATEGIAS:
                raise ValueError(f'estrategia inválida; usa una de {ESTRATEGIAS}')
            ag.iniciar_mision(objetivo, estrategia)
            return a_estado(ag.estado())

        @strawberry.mutation(description='El VLM describe lo que ve la cámara ahora (~5 s)')
        async def describir(self, pregunta: str = '¿Qué ves?') -> Descripcion:
            if len(pregunta) > 200:
                raise ValueError('pregunta de más de 200 caracteres')
            d = await asyncio.to_thread(ag.describir, pregunta)
            return Descripcion(**d)

        @strawberry.mutation(description='Toma el color del centro de la cámara como el del objetivo (calibración en el sitio)')
        async def calibrar(self, objetivo: str) -> str:
            if objetivo not in OBJETIVOS:
                raise ValueError(f'objetivo inválido; usa uno de {list(OBJETIVOS)}')
            r = await asyncio.to_thread(ag.calibrar, objetivo)
            if 'error' in r:
                raise ValueError(r['error'])
            tonos = ' y '.join(f"H {b[0]}–{a[0]}" for b, a in r['rangos'])
            b = r['rangos'][0][0]
            return f"{objetivo}: {tonos} · S≥{b[1]} · V≥{b[2]} · cubre {r['cobertura']:.0%} del centro"

        @strawberry.mutation(description='ALTO inmediato; cancela movimientos y misiones')
        def detener(self) -> Estado:
            ag.detener()
            return a_estado(ag.estado())

    @strawberry.type
    class Subscription:
        @strawberry.subscription(description='Estado cada vez que cambia (revisado a 5 Hz)')
        async def estado(self) -> AsyncGenerator[Estado, None]:
            antes = None
            while True:
                d = ag.estado()
                if d != antes:
                    antes = d
                    yield a_estado(d)
                await asyncio.sleep(0.2)

        @strawberry.subscription(description='Decisiones de los pilotos VLM/VLA a medida que llegan')
        async def decisiones(self) -> AsyncGenerator[Decision, None]:
            visto = ag.ultima_decision()
            while True:
                for d in ag.decisiones_desde(visto):
                    visto = d['n']
                    yield Decision(**d)
                await asyncio.sleep(0.2)

    return strawberry.Schema(Query, Mutation, Subscription)


# Una página web abierta en este mismo PC no debe poder mover el carrito: TrustedHost frena el DNS rebinding
# y SoloOrigenes los WebSocket/POST de otros sitios (el WebSocket no pasa por CORS).
HOSTS = os.environ.get('AG_HOSTS', '127.0.0.1,localhost').split(',')
ORIGENES = os.environ.get('AG_ORIGENES', 'http://localhost:8081,http://127.0.0.1:8081,'
                                         'http://localhost:8000,http://127.0.0.1:8000').split(',')


class SoloOrigenes:
    """Rechaza peticiones de navegador cuyo Origin no esté en la lista. Sin Origin (curl, scripts locales) pasan."""
    def __init__(self, app, origenes):
        self.app, self.origenes = app, set(origenes)

    async def __call__(self, scope, receive, send):
        if scope['type'] in ('http', 'websocket'):
            origen = dict(scope['headers']).get(b'origin', b'').decode()
            if origen and origen not in self.origenes:
                if scope['type'] == 'websocket':
                    await send({'type': 'websocket.close', 'code': 1008})
                else:
                    await send({'type': 'http.response.start', 'status': 403, 'headers': []})
                    await send({'type': 'http.response.body', 'body': b'Origin no permitido'})
                return
        await self.app(scope, receive, send)


def crear_app(ag):
    app = FastAPI(title='Carrito AG')
    app.include_router(GraphQLRouter(crear_schema(ag)), prefix='/graphql')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
    app.add_middleware(SoloOrigenes, origenes=ORIGENES)
    return app
