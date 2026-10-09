FROM public.ecr.aws/docker/library/node:22-slim
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci
ENV NEXT_TELEMETRY_DISABLED=1
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]
