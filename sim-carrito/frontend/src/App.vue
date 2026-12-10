<!-- © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE. -->
<template>
  <header>
    <h1>Carrito <span>· agente</span></h1>
    <div class="chips">
      <span class="chip" :class="conectado ? 'ok' : 'mal'">{{ conectado ? 'AG conectado' : 'AG sin conexión' }}</span>
      <span class="chip">modo {{ estado?.modo ?? '—' }}</span>
      <span class="chip" v-if="estado?.mision">misión {{ estado.mision.objetivo }} · {{ estado.mision.estrategia }}</span>
      <button class="walle" :class="{ sonando }" :title="sonando ? 'Parar' : 'Put On Your Sunday Clothes'" @click="alternarMusica">
        🌹 {{ sonando ? 'Parar' : 'Wall-E' }}
      </button>
    </div>
  </header>

  <section class="servicios" aria-label="Microservicios">
    <article v-for="s in SERVICIOS" :key="s.id" :class="{ activo: ahora - servicios[s.id].t < 3000 }">
      <header><b>{{ s.nombre }}</b> <small>{{ s.tec }}</small></header>
      <p>{{ servicios[s.id].dato || '—' }}</p>
      <em v-if="servicios[s.id].ms != null">{{ formatoMs(servicios[s.id].ms) }}</em>
    </article>
  </section>

  <main>
    <section class="camara">
      <div class="marco">
        <img v-if="foto" :src="foto" alt="Cámara del carrito" />
        <p v-else class="vacio">Sin imagen</p>
        <span class="dist">{{ !estado ? '—' : estado.distanciaCm != null ? `${estado.distanciaCm} cm` : 'libre' }}</span>
      </div>
      <div class="orden">
        <div>
          <small>orden publicada en /car/command</small>
          <strong>{{ estado?.orden ?? '—' }}</strong>
        </div>
        <div class="bits" :aria-label="`código ${estado?.binario ?? ''}`">
          <i v-for="(b, k) in (estado?.binario ?? '000')" :key="k" :class="{ on: b === '1' }">{{ b }}</i>
        </div>
      </div>
    </section>

    <section class="control">
      <form @submit.prevent="ordenar">
        <label for="orden">Orden en lenguaje natural <small>(las misiones usan la estrategia de abajo)</small></label>
        <div class="fila">
          <input id="orden" v-model="texto" maxlength="300" placeholder="busca la pelota roja · gira a la derecha 2 segundos" />
          <button :disabled="pensando || !texto.trim()">{{ pensando ? 'Pensando…' : 'Enviar' }}</button>
        </div>
      </form>
      <div v-if="intencion" class="intencion" :class="intencion.tipo.toLowerCase()">
        <b>{{ intencion.tipo }}</b>
        <span v-if="intencion.accion && intencion.tipo === 'MOVER'">{{ intencion.accion }} {{ intencion.segundos }} s</span>
        <span v-if="intencion.objetivo">{{ intencion.objetivo }}</span>
        <span v-if="intencion.latencia != null">LLM {{ intencion.latencia.toFixed(1) }} s</span>
        <p>{{ intencion.razon }}</p>
        <p v-if="intencion.apariencia">El VLM lo buscará como: <i>{{ intencion.apariencia }}</i></p>
      </div>

      <button class="describir" :disabled="describiendo" @click="describir">{{ describiendo ? 'Mirando…' : '¿Qué ves?' }}</button>
      <div v-if="descripcion" class="intencion">
        <b>Veo</b> <span>{{ descripcion.latencia.toFixed(1) }} s</span>
        <p>{{ descripcion.texto }}</p>
        <p v-if="descripcion.objetos.length">Objetos: {{ descripcion.objetos.join(', ') }}</p>
      </div>

      <button class="alto" @click="detener">ALTO <small>Esc</small></button>

      <div class="manual">
        <button @click="mover('ADELANTE')" style="grid-area: a">▲</button>
        <button @click="mover('IZQUIERDA')" style="grid-area: i">◀</button>
        <button @click="mover('DERECHA')" style="grid-area: d">▶</button>
        <button @click="mover('ATRAS')" style="grid-area: t">▼</button>
      </div>

      <div class="mision">
        <label for="estrategia">Estrategia (VLA = el modelo maneja) · misión sin LLM</label>
        <div class="fila">
          <select id="estrategia" v-model="estrategia">
            <option value="regla">regla (OpenCV)</option>
            <option value="vlm">VLM (intención)</option>
            <option value="vla">VLA (acción)</option>
          </select>
          <select v-model="objetivo" aria-label="Objetivo">
            <option value="pelota_roja">pelota roja</option>
            <option value="bano">baño (azul)</option>
            <option value="dormitorio">dormitorio (verde)</option>
            <option value="sala">sala (amarillo)</option>
            <option value="objeto">otro objeto…</option>
          </select>
          <input v-if="objetivo === 'objeto'" v-model="objeto" maxlength="30" placeholder="zapato, silla…" aria-label="Objeto" />
          <button @click="mision(objetivo)">Ir</button>
        </div>
        <button class="calibrar" @click="calibrar">Calibrar el color con lo que ve la cámara</button>
        <p v-if="calibracion" class="calibracion">{{ calibracion }}</p>
      </div>
      <p v-if="error" class="error">{{ error }}</p>
    </section>

    <section class="lista">
      <h2>Decisiones de los modelos</h2>
      <p v-if="!decisiones.length" class="vacio">Aparecen cuando un piloto VLM/VLA está en misión.</p>
      <ol>
        <li v-for="d in decisiones" :key="d.n" :class="{ invalida: !d.valida }">
          <b>{{ d.accion }}</b> <em>{{ d.fuente }} · {{ d.latencia.toFixed(1) }} s</em>
          <p>{{ d.razon }}</p>
        </li>
      </ol>
    </section>

    <section class="lista">
      <h2>Historial <small>(MongoDB)</small></h2>
      <p v-if="!historial.length" class="vacio">Sin eventos o Mongo apagado.</p>
      <ol>
        <li v-for="(e, k) in historial" :key="k">
          <b>{{ e.tipo }}</b> <em>{{ hora(e.ts) }}</em>
          <p>{{ resumen(e) }}</p>
        </li>
      </ol>
    </section>
  </main>
</template>

<script setup>
import { onMounted, onUnmounted, reactive, ref } from 'vue'
import { alResponder, gql, suscribir, ws } from './gql'

const ESTADO = 'modo orden codigo binario distanciaCm estrategia mision { objetivo estrategia }'

const estado = ref(null)
const conectado = ref(false)
const foto = ref(null)
const texto = ref('')
const pensando = ref(false)
const intencion = ref(null)
const estrategia = ref('regla')
const objetivo = ref('pelota_roja')
const calibracion = ref('')
const objeto = ref('')
const descripcion = ref(null)
const describiendo = ref(false)
const decisiones = ref([])
const historial = ref([])
const error = ref('')

// Panel de microservicios: cada uno se ilumina 3 s cuando actúa, con su último dato y latencia
const SERVICIOS = [
  { id: 'gateway', nombre: 'API Gateway', tec: 'nginx + Apollo' },
  { id: 'llm', nombre: 'LLM', tec: 'Groq qwen3' },
  { id: 'vlm', nombre: 'VLM', tec: 'qwen3-vl · Ollama' },
  { id: 'vla', nombre: 'VLA', tec: 'qwen3-vl → acción' },
  { id: 'ag', nombre: 'AG · ROS 2', tec: 'Humble · /car/command' },
  { id: 'mongo', nombre: 'MongoDB', tec: 'historial' },
  { id: 'esp32', nombre: 'Robot ESP32', tec: 'micro-ROS' },
]
const servicios = reactive(Object.fromEntries(SERVICIOS.map((s) => [s.id, { dato: '', ms: null, t: 0 }])))
const ahora = ref(Date.now())
function marcar(id, dato, ms = null) {
  Object.assign(servicios[id], { dato, ms, t: Date.now() })
}
const formatoMs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`)
alResponder.fn = (ms, ok) => marcar('gateway', ok ? 'respuesta OK' : 'error', ms)
let ultimoMongo = ''
let ultimaOrden = ''

async function accion(fn) {
  error.value = ''
  try {
    return await fn()
  } catch (e) {
    error.value = e.message
  }
}

async function ordenar() {
  pensando.value = true
  const d = await accion(() => gql(
    'mutation($t: String!, $e: String) { ordenar(texto: $t, estrategia: $e) { tipo accion segundos objetivo razon apariencia latencia } }',
    { t: texto.value, e: estrategia.value }))
  pensando.value = false
  if (d) {
    intencion.value = d.ordenar
    const i = d.ordenar
    marcar('llm', `${i.tipo} ${i.objetivo ?? i.accion ?? ''}`.trim(), i.latencia != null ? i.latencia * 1000 : null)
  }
  cargarHistorial()
}

async function calibrar() {
  calibracion.value = 'Calibrando…'
  const d = await accion(() => gql('mutation($o: String!) { calibrar(objetivo: $o) }', { o: objetivo.value }))
  calibracion.value = d ? d.calibrar : ''
}
const detener = () => accion(() => gql(`mutation { detener { ${ESTADO} } }`))
// Giros cortos: 1 s girando en el piso es casi media vuelta; 0,2 s (mínimo de la API) da pasos controlables
const SEGUNDOS = { ADELANTE: 1, ATRAS: 1, IZQUIERDA: 0.2, DERECHA: 0.2 }
const mover = (a) => accion(() => gql('mutation($a: String!, $s: Float!) { mover(accion: $a, segundos: $s) { modo } }',
  { a, s: SEGUNDOS[a] }))
const mision = (o) => accion(() => gql(
  'mutation($o: String!, $e: String, $b: String) { iniciarMision(objetivo: $o, estrategia: $e, objeto: $b) { modo } }',
  { o, e: estrategia.value, b: o === 'objeto' ? objeto.value : null }))
async function describir() {
  describiendo.value = true
  const d = await accion(() => gql('mutation { describir { texto objetos latencia } }'))
  describiendo.value = false
  if (d) {
    descripcion.value = d.describir
    marcar('vlm', d.describir.texto, d.describir.latencia * 1000)
  }
}

async function cargarHistorial() {
  const d = await gql('{ historial(limite: 15) { ts tipo datos } }').catch(() => null)
  if (d) {
    historial.value = d.historial
    const e = d.historial[0]
    if (e && e.ts !== ultimoMongo) {
      if (ultimoMongo) marcar('mongo', `guardó: ${e.tipo} · ${hora(e.ts)}`)
      else servicios.mongo.dato = `último: ${e.tipo} · ${hora(e.ts)}`
      ultimoMongo = e.ts
    }
  }
}

// La foto se pide de a una: si el AG tarda, no se acumulan peticiones
let vivo = true
async function bucleFoto() {
  while (vivo) {
    const d = await gql('{ foto }').catch(() => null)
    if (d?.foto) {
      foto.value = `data:image/jpeg;base64,${d.foto}`
      const dist = estado.value?.distanciaCm
      marcar('esp32', `cámara OK · ${dist != null ? `${dist} cm` : 'libre'}`)
    }
    await new Promise((r) => setTimeout(r, 300))
  }
}

// Modo Wall-E: canción de la película al llegar al objeto (el MP3 va en public/musica, fuera de git)
const musica = new Audio('/musica/wall-e.mp3')
const sonando = ref(false)
musica.onplay = () => { sonando.value = true }
musica.onpause = musica.onended = () => { sonando.value = false }
function tocarMusica() {
  musica.currentTime = 0
  musica.play().catch(() => { error.value = 'Falta frontend/public/musica/wall-e.mp3 (o el navegador bloqueó el audio)' })
}
const alternarMusica = () => (sonando.value ? musica.pause() : tocarMusica())

const hora = (ts) => new Date(ts).toLocaleTimeString()
function resumen(e) {
  const d = e.datos ?? {}
  if (e.tipo === 'orden') return `"${d.frase}" → ${d.tipo} ${d.accion ?? ''} ${d.objetivo ?? ''}`
  if (e.tipo === 'mover') return `${d.accion} ${d.segundos} s`
  if (e.tipo === 'mision') return `${d.objetivo} con ${d.estrategia}`
  if (e.tipo === 'decision') return `${d.fuente}: ${d.accion} — ${d.razon}`
  return ''
}

function tecla(ev) {
  if (ev.key === 'Escape') detener()
}

const cancelar = []
let reloj
let relojPanel
onMounted(() => {
  cancelar.push(ws.on('connected', () => { conectado.value = true }))
  cancelar.push(ws.on('closed', () => { conectado.value = false }))
  cancelar.push(suscribir(`subscription { estado { ${ESTADO} } }`, (d) => {
    estado.value = d.estado
    const m = d.estado.mision
    const o = `${d.estado.orden} (${d.estado.binario})${m ? ` · ${m.objetivo} con ${m.estrategia}` : ''}`
    if (o !== ultimaOrden) { marcar('ag', o); ultimaOrden = o }
  }))
  cancelar.push(suscribir('subscription { decisiones { n fuente accion razon latencia valida } }',
    (d) => {
      const dec = d.decisiones
      decisiones.value = [dec, ...decisiones.value].slice(0, 15)
      if (dec.fuente === 'vlm' || dec.fuente === 'vla') marcar(dec.fuente, `${dec.accion}: ${dec.razon}`, dec.latencia * 1000)
      // el VLA no dice LLEGUE: elige ALTO cuando cree que cumplió la misión
      const llego = dec.accion === 'LLEGUE' || (dec.fuente === 'vla' && dec.accion === 'ALTO' && dec.valida)
      if (llego && !sonando.value) tocarMusica()
    }))
  cargarHistorial()
  reloj = setInterval(cargarHistorial, 5000)
  bucleFoto()
  relojPanel = setInterval(() => { ahora.value = Date.now() }, 500)
  window.addEventListener('keydown', tecla)
})
onUnmounted(() => {
  vivo = false
  clearInterval(reloj)
  clearInterval(relojPanel)
  alResponder.fn = null
  cancelar.forEach((f) => f())
  window.removeEventListener('keydown', tecla)
  musica.pause()
})
</script>

<style>
:root {
  --fondo: #11151c; --panel: #1a2029; --borde: #2a3240; --texto: #e6e9ef; --suave: #8b95a7;
  --acento: #3ddc97; --alto: #e5484d; --aviso: #f5a524;
  color-scheme: dark;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--fondo); color: var(--texto); font: 15px/1.4 system-ui, sans-serif; }
#app { max-width: 1200px; margin: 0 auto; padding: 16px; }
header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
h1 { margin: 0; font-size: 1.4rem; } h1 span { color: var(--suave); font-weight: 400; }
h2 { font-size: 1rem; margin: 0 0 8px; } h2 small { color: var(--suave); font-weight: 400; }
.chips { display: flex; gap: 6px; flex-wrap: wrap; }
.chip { border: 1px solid var(--borde); border-radius: 99px; padding: 2px 10px; font-size: .85rem; color: var(--suave); }
.chip.ok { color: var(--acento); border-color: var(--acento); } .chip.mal { color: var(--alto); border-color: var(--alto); }
main { display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px; }
section { background: var(--panel); border: 1px solid var(--borde); border-radius: 10px; padding: 14px; }
.marco { position: relative; aspect-ratio: 4 / 3; background: #000; border-radius: 6px; overflow: hidden; display: grid; place-items: center; }
.marco img { width: 100%; height: 100%; object-fit: contain; image-rendering: pixelated; }
.dist { position: absolute; right: 8px; top: 8px; background: #000a; padding: 2px 8px; border-radius: 6px; font-variant-numeric: tabular-nums; }
.orden { display: flex; justify-content: space-between; align-items: center; margin-top: 12px; }
.orden small { display: block; color: var(--suave); } .orden strong { font-size: 2rem; letter-spacing: .05em; }
.bits { display: flex; gap: 6px; }
.bits i { font: 700 1.5rem ui-monospace, monospace; font-style: normal; width: 2.2rem; text-align: center; padding: 4px 0;
  border-radius: 6px; border: 1px solid var(--borde); color: var(--suave); }
.bits i.on { background: var(--acento); color: #06281b; border-color: var(--acento); }
label { display: block; color: var(--suave); font-size: .85rem; margin-bottom: 4px; }
.fila { display: flex; gap: 8px; }
input, select { flex: 1; min-width: 0; background: var(--fondo); color: var(--texto); border: 1px solid var(--borde); border-radius: 6px; padding: 8px 10px; font: inherit; }
button { background: #2b3444; color: var(--texto); border: 1px solid var(--borde); border-radius: 6px; padding: 8px 14px; font: inherit; cursor: pointer; }
button:hover:not(:disabled) { border-color: var(--suave); } button:disabled { opacity: .5; cursor: default; }
button:focus-visible, input:focus-visible, select:focus-visible { outline: 2px solid var(--acento); outline-offset: 1px; }
.intencion { margin-top: 10px; padding: 8px 10px; border-left: 3px solid var(--suave); background: var(--fondo); border-radius: 4px; }
.intencion.mover, .intencion.mision { border-color: var(--acento); } .intencion.alto { border-color: var(--alto); }
.intencion span { margin-left: 8px; color: var(--suave); } .intencion p { margin: 4px 0 0; color: var(--suave); }
.alto { display: block; width: 100%; margin: 14px 0; padding: 18px; font-size: 1.6rem; font-weight: 800; letter-spacing: .1em;
  background: var(--alto); border-color: var(--alto); color: #fff; }
.alto small { font-size: .8rem; font-weight: 400; opacity: .8; letter-spacing: 0; }
.manual { display: grid; grid-template-columns: repeat(3, 1fr); grid-template-areas: ". a ." "i t d"; gap: 6px; max-width: 220px; margin: 0 auto 14px; }
.manual button { font-size: 1.2rem; padding: 10px; }
.calibrar { margin-top: 8px; width: 100%; }
.walle { padding: 2px 10px; border-radius: 99px; font-size: .85rem; }
.walle.sonando { border-color: #f7a8c4; color: #f7a8c4; }
.describir { margin-top: 10px; width: 100%; }
.calibracion { color: var(--suave); font-size: .85rem; margin: 6px 0 0; }
.error { color: var(--alto); margin: 10px 0 0; }
.vacio { color: var(--suave); }
.lista ol { list-style: none; margin: 0; padding: 0; max-height: 280px; overflow-y: auto; }
.lista li { padding: 6px 0; border-top: 1px solid var(--borde); }
.lista li em { color: var(--suave); font-style: normal; font-size: .85rem; margin-left: 6px; }
.lista li p { margin: 2px 0 0; color: var(--suave); font-size: .9rem; }
.lista li.invalida b { color: var(--aviso); }
.servicios { display: grid; grid-template-columns: repeat(7, 1fr); gap: 8px; margin-bottom: 16px; padding: 10px; }
.servicios article { border: 1px solid var(--borde); border-radius: 8px; padding: 8px; min-width: 0; transition: border-color .3s, box-shadow .3s; }
.servicios article.activo { border-color: var(--acento); box-shadow: 0 0 10px #3ddc9755; }
.servicios header { display: block; margin: 0; } .servicios small { display: block; color: var(--suave); font-size: .75rem; }
.servicios p { margin: 6px 0 0; font-size: .8rem; color: var(--suave); overflow: hidden; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.servicios article.activo p { color: var(--texto); }
.servicios em { display: block; margin-top: 4px; font-style: normal; font-size: .75rem; color: var(--acento); font-variant-numeric: tabular-nums; }
@media (max-width: 1000px) { .servicios { grid-template-columns: repeat(4, 1fr); } }
@media (max-width: 800px) { main { grid-template-columns: 1fr; } }
</style>
