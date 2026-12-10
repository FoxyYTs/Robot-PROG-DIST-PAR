# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
FROM node:22-alpine
WORKDIR /app
COPY package*.json ./
RUN npm install --omit=dev
COPY index.js ./
ENV NODE_ENV=production
CMD ["node", "index.js"]
