FROM node:22-slim

RUN apt-get update && apt-get install -y \
    python3 python3-pip git \
    && rm -rf /var/lib/apt/lists/*

# Pin to same version as local install to avoid breaking config changes
RUN npm install -g openclaw@2026.5.27

# Python deps for scheduler + nutrition pipeline + chart generation
RUN pip3 install astral apscheduler requests matplotlib numpy pandas --break-system-packages

# lumine user — HOME=/home/lumine, all Path.home() calls in scripts resolve here
RUN useradd -m -s /bin/bash lumine

WORKDIR /app
COPY . .
RUN chmod +x /app/scripts/entrypoint.sh

# Bake in version-matched discord plugin (avoids volume-shadow problem at runtime).
# Use a separate HOME so the volume at /home/lumine doesn't shadow it.
RUN HOME=/opt/oc-plugins openclaw plugins install "@openclaw/discord@2026.5.27" 2>/dev/null \
    || HOME=/opt/oc-plugins openclaw plugins install "@openclaw/discord@2026.5.0" 2>/dev/null \
    || HOME=/opt/oc-plugins openclaw plugins install "@openclaw/discord" 2>/dev/null \
    || echo "[dockerfile] discord plugin bake failed (non-fatal)"

ENV HOME=/home/lumine

# Railway needs a port to consider the service healthy; openclaw gateway listens here
EXPOSE 18789

ENTRYPOINT ["/app/scripts/entrypoint.sh"]
