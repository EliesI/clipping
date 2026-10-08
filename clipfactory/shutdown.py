"""Arrêt demandé au worker (SIGTERM du déploiement) : les boucles de fond s'arrêtent, les tâches en cours finissent.
Pendant ce temps le nouveau worker, démarré à côté, prend déjà les tâches suivantes (scripts/deploy-remote.sh)."""
import threading

STOP = threading.Event()
