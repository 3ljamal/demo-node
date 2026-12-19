FROM node:20-alpine

WORKDIR /code

COPY package*.json ./
RUN npm install --omit=dev

COPY server.js ./
COPY public ./public

ENV PORT=3000
EXPOSE 3000
CMD ["node", "server.js"]
