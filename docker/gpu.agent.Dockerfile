# Image du worker GPU du PC pour l'agent : l'image gpu.prod construite en local (même code) + Claude Code, qui sert de
# cerveau (CF_BRAIN_BACKEND=claude_code, abonnement monté depuis le PC). Jamais envoyée sur RunPod.
FROM clipy-gpu-base
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
    && npm install -g @anthropic-ai/claude-code \
    && rm -rf /var/lib/apt/lists/*
