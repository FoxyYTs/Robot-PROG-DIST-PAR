// © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// En desarrollo, como nginx en Docker: /graphql al gateway y /graphql-ws (subscriptions) al AG
export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      '/graphql-ws': { target: 'http://127.0.0.1:8000', ws: true, rewrite: () => '/graphql' },
      '/graphql': { target: 'http://127.0.0.1:4000', rewrite: () => '/' },
    },
  },
})
