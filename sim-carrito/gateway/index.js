// © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
// API gateway del carrito (patrón del taller 7, graphql-apollo/federation/gateway.js): compone en un solo
// supergrafo los subgrafos robot (AG), lenguaje (LLM) y visión (VLM). El front solo habla con este gateway.
// shortcut: @apollo/gateway con IntrospectAndCompose sirve para clase; en producción Apollo recomienda Apollo Router + rover.
// Las subscriptions no pasan por @apollo/gateway: el front las abre directo contra el AG (nginx /graphql-ws).
import { ApolloServer } from "@apollo/server";
import { startStandaloneServer } from "@apollo/server/standalone";
import { ApolloGateway, IntrospectAndCompose } from "@apollo/gateway";
import { GraphQLError } from "graphql";

const SUBGRAFOS = [
  { name: "robot", url: process.env.ROBOT_URL || "http://127.0.0.1:8000/graphql" },
  { name: "lenguaje", url: process.env.LENGUAJE_URL || "http://127.0.0.1:8001/graphql" },
  { name: "vision", url: process.env.VISION_URL || "http://127.0.0.1:8002/graphql" },
];
const HOSTS = new Set(["127.0.0.1", "localhost"]);
// Orígenes de navegador permitidos: el front (8081) y la sandbox del propio gateway (4000). Sin esto el CORS de
// Apollo queda abierto y una página cualquiera podría mover el carrito: el gateway llama a los subgrafos sin Origin
// y se saltaría el filtro del AG.
const ORIGENES = (process.env.GATEWAY_ORIGENES ||
  "http://localhost:8081,http://127.0.0.1:8081,http://localhost:4000,http://127.0.0.1:4000").split(",");
const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

// Los subgrafos arrancan después (ROS tarda): esperar a que los tres respondan antes de componer
async function responde(url) {
  try {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: "{ _service { sdl } }" }),
    });
    return r.ok;
  } catch {
    return false;
  }
}
for (let intento = 1; ; intento++) {
  const faltan = [];
  for (const s of SUBGRAFOS) if (!(await responde(s.url))) faltan.push(s.name);
  if (!faltan.length) break;
  if (intento % 5 === 1) console.log(`Esperando subgrafos: ${faltan.join(", ")}`);
  await esperar(2000);
}

const gateway = new ApolloGateway({ supergraphSdl: new IntrospectAndCompose({ subgraphs: SUBGRAFOS }) });
const server = new ApolloServer({ gateway });
const { url } = await startStandaloneServer(server, {
  listen: { host: "127.0.0.1", port: Number(process.env.GATEWAY_PORT || 4000) },
  // Como en los subgrafos: solo este PC (frena el DNS rebinding desde una página web abierta en el navegador)
  context: async ({ req }) => {
    if (!HOSTS.has((req.headers.host || "").split(":")[0])) {
      throw new GraphQLError("Host no permitido", { extensions: { http: { status: 400 } } });
    }
    const origen = req.headers.origin;  // sin Origin = curl o un proceso local
    if (origen && !ORIGENES.includes(origen)) {
      throw new GraphQLError("Origin no permitido", { extensions: { http: { status: 403 } } });
    }
    return {};
  },
});
console.log(`API gateway del carrito en ${url} (subgrafos: ${SUBGRAFOS.map((s) => s.name).join(", ")})`);
