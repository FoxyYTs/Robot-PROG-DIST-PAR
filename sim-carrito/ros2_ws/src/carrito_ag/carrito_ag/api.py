"""API GraphQL del AG (Strawberry sobre FastAPI). Corre en el mismo proceso que el nodo ROS 2."""
import asyncio
from typing import AsyncGenerator, List, Optional

import strawberry
from fastapi import FastAPI
from strawberry.fastapi import GraphQLRouter
from strawberry.scalars import JSON

from carrito_ag.ag import ESTRATEGIAS
from carrito_ag.llm import ACCIONES, OBJETIVOS, SEG_MAX, SEG_MIN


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

        @strawberry.mutation(description='Misión sin LLM; estrategia: regla | vlm | vla')
        def iniciar_mision(self, objetivo: str, estrategia: Optional[str] = None) -> Estado:
            if objetivo not in OBJETIVOS:
                raise ValueError(f'objetivo inválido; usa uno de {list(OBJETIVOS)}')
            if estrategia is not None and estrategia not in ESTRATEGIAS:
                raise ValueError(f'estrategia inválida; usa una de {ESTRATEGIAS}')
            ag.iniciar_mision(objetivo, estrategia)
            return a_estado(ag.estado())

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


def crear_app(ag):
    app = FastAPI(title='Carrito AG')
    app.include_router(GraphQLRouter(crear_schema(ag)), prefix='/graphql')
    return app
