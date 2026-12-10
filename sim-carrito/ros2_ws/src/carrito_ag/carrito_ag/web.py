# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
"""Servidor GraphQL común a los subgrafos (robot, lenguaje, visión): FastAPI + uvicorn en un hilo, solo en este PC."""
import os
import threading

import uvicorn
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware
from strawberry.fastapi import GraphQLRouter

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


def crear_app(schema, titulo):
    app = FastAPI(title=titulo)
    app.include_router(GraphQLRouter(schema), prefix='/graphql')
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS)
    app.add_middleware(SoloOrigenes, origenes=ORIGENES)
    return app


def servir(schema, titulo, variable_puerto, puerto, log=print):
    """Arranca el subgrafo en 127.0.0.1:<puerto> en un hilo aparte (el hilo principal queda para ROS o para esperar)."""
    # 127.0.0.1: estas APIs mueven el carrito y no tienen usuarios; el gateway y el front las exponen por su proxy
    servidor = uvicorn.Server(uvicorn.Config(crear_app(schema, titulo), host=os.environ.get('AG_HOST', '127.0.0.1'),
                                             port=int(os.environ.get(variable_puerto, puerto)), log_level='warning'))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    log(f'{titulo}: GraphQL en http://{servidor.config.host}:{servidor.config.port}/graphql')
    return hilo


def graphql(url, consulta, variables=None, timeout=10):
    """Llamada GraphQL entre servicios (sin Origin: es un proceso local). Devuelve `data` o lanza excepción."""
    import json
    import urllib.request
    cuerpo = json.dumps({'query': consulta, 'variables': variables or {}}).encode()
    peticion = urllib.request.Request(url, cuerpo, {'Content-Type': 'application/json'})
    with urllib.request.urlopen(peticion, timeout=timeout) as r:
        respuesta = json.load(r)
    if respuesta.get('errors'):
        raise RuntimeError('; '.join(e.get('message', '?') for e in respuesta['errors']))
    return respuesta['data']
