import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// En desarrollo /graphql (HTTP y WebSocket) va al AG local; en Docker lo hace nginx
export default defineConfig({
  plugins: [vue()],
  server: { proxy: { '/graphql': { target: 'http://127.0.0.1:8000', ws: true } } },
})
