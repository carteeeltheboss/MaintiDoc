FROM node:22-bookworm-slim

WORKDIR /app
COPY scripts/discord/package.json scripts/discord/package-lock.json ./
RUN npm ci --omit=dev
COPY scripts/discord/bot.mjs ./bot.mjs
CMD ["node", "--use-system-ca", "bot.mjs"]
