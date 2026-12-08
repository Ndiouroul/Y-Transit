# ytransit-frontend : construction de l'application Vue (Node), puis service statique (nginx).
FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
COPY . .
ARG VITE_API_BASE=""
ENV VITE_API_BASE=$VITE_API_BASE
RUN npm run build

FROM nginx:1.27-alpine
# Gabarit : YTRANSIT_API_UPSTREAM est injecté au démarrage (envsubst de l'image nginx).
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
ENV YTRANSIT_API_UPSTREAM=http://ytransit-api:8000 NGINX_ENVSUBST_FILTER="^(YTRANSIT_API_UPSTREAM)$"
EXPOSE 8080
