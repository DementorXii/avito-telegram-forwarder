FROM node:24-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium xvfb x11vnc novnc websockify fonts-liberation ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
RUN npm install --omit=dev --ignore-scripts playwright-core@1.56.1 && mkdir /data && chown node:node /data && touch /data/.init && chown node:node /data/.init
COPY main.js watch.js selectors.json test.js login.sh ./
ENV DISPLAY=:99 CHROME=/usr/bin/chromium
USER node
CMD ["sh","-c","Xvfb :99 -screen 0 1360x900x24 -nolisten tcp & sleep 1; exec node main.js"]
