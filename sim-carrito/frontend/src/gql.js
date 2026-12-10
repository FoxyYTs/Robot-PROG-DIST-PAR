// © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
// Cliente GraphQL: queries y mutations al API gateway (/graphql), subscriptions directo al AG (/graphql-ws)
import { createClient } from 'graphql-ws'

// Última respuesta del gateway (para el panel de microservicios): el gateway no reporta nada, se mide desde aquí
export const alResponder = { fn: null }

export async function gql(query, variables = {}) {
  const t0 = performance.now()
  const r = await fetch('/graphql', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, variables }),
  })
  const j = await r.json().catch(() => ({ errors: [{ message: `HTTP ${r.status}` }] }))
  alResponder.fn?.(performance.now() - t0, r.ok && !j.errors)
  if (j.errors) throw new Error(j.errors.map((e) => e.message).join('; '))
  return j.data
}

export const ws = createClient({
  url: `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/graphql-ws`,
  retryAttempts: Infinity, // si se reinicia el AG, la página se reconecta sola
  shouldRetry: () => true,
})

export function suscribir(query, alDato) {
  return ws.subscribe({ query }, { next: (r) => r.data && alDato(r.data), error: console.error, complete: () => {} })
}
