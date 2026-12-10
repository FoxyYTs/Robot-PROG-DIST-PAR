# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""API GraphQL del AG (Strawberry sobre FastAPI). Corre en el mismo proceso que el nodo ROS 2."""
import asyncio
import os
from typing import AsyncGenerator, List, Optional

import strawberry
from strawberry.scalars import JSON

from carrito_ag.ag import ESTRATEGIAS
from carrito_ag.web import HOSTS, ORIGENES, SoloOrigenes  # noqa: F401 (las pruebas importan SoloOrigenes de aquí)
from carrito_ag.web import crear_app as web_crear_app
from carrito_ag.llm import ACCIONES, OBJETIVOS, OBJETO_VALIDO, SEG_MAX, SEG_MIN


@strawberry.type
class Mision:
    objetivo: str
    estrategia: str
    mision: str
    apariencia: Optional[str] = None  # misiones de objeto: cómo lo busca el VLM


@strawberry.type
class Intencion:
    frase: str
    tipo: str
    accion: Optional[str]
    segundos: float
    objetivo: Optional[str]
    razon: str
    apariencia: Optional[str] = None  # solo misiones de objeto: pista visual para el VLM
    latencia: Optional[float] = None  # segundos que tardó el servicio de lenguaje (LLM)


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
        async def ordenar(self, texto: str, estrategia: Optional[str] = None) -> Intencion:
            if not texto.strip() or len(texto) > 300:
                raise ValueError('texto vacío o de más de 300 caracteres')
            if estrategia is not None and estrategia not in ESTRATEGIAS:
                raise ValueError(f'estrategia inválida; usa una de {ESTRATEGIAS}')
            i = await asyncio.wrap_future(ag.ordenar(texto, estrategia))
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

    # Subgrafo federado (Apollo Federation 2): el gateway lo compone con lenguaje y visión
    return strawberry.federation.Schema(Query, Mutation, Subscription)


def crear_app(ag):
    return web_crear_app(crear_schema(ag), 'Carrito AG')
