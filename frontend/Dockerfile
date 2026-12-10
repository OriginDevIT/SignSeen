FROM node:24-slim

WORKDIR /app

COPY package.json package-lock.json* ./
RUN npm ci || npm install

COPY . .

# Build-time public values (#282). App Platform passes BUILD_TIME
# environment variables to a Dockerfile build as build arguments, and
# Railway and Fly.io pass the same names the same way - but a build
# argument only reaches a RUN step when the Dockerfile declares it
# with ARG, so these three lines are what let NEXT_PUBLIC_API_URL
# (and the two optional values) into `npm run build`. Without them
# the built site falls back to http://localhost:8000 and every API
# call fails in production.
ARG NEXT_PUBLIC_API_URL
ARG NEXT_PUBLIC_GOOGLE_CLIENT_ID
ARG NEXT_PUBLIC_GHL_CHAT_WIDGET_ID

# Build the production bundle so the image can serve it directly; the
# dev compose stack overrides the command (and mounts the source tree)
# so local development still uses `npm run dev`.
RUN npm run build

EXPOSE 3000
CMD ["npm", "run", "start"]
