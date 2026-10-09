# Image de production du site (Next.js standalone). Le relais /backend → API est figé à la construction.
FROM public.ecr.aws/docker/library/node:22-slim AS deps
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund

FROM public.ecr.aws/docker/library/node:22-slim AS build
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1 API_URL=http://api:8000
COPY --from=deps /app/node_modules ./node_modules
COPY web/ ./
# webpack : le build Turbopack reste bloqué dans le worker PostCSS en conteneur (constaté sur Docker/WSL2)
RUN npm run build -- --webpack && mkdir -p public

FROM public.ecr.aws/docker/library/node:22-slim
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0 API_URL=http://api:8000
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
COPY --from=build --chown=node:node /app/public ./public
USER node
EXPOSE 3000
CMD ["node", "server.js"]
