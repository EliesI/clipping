"""Release GPU du déploiement (scripts/deploy-remote.sh) : le point d'accès RunPod passe sur l'image GPU du même
commit que le VPS. `python -m clipfactory.gpu_release <image>` ; code 1 si la release n'a pas pris."""
import sys

from clipfactory.runpod_api import RunPodUnavailable, from_settings


def main(image: str) -> int:
    client = from_settings()
    if client is None:
        print("  RunPod non configuré : pas de release GPU")
        return 0
    try:
        now = client.release(image).get("imageName")
    except RunPodUnavailable as e:
        print(f"  ÉCHEC de la release GPU : {e}", file=sys.stderr)
        return 1
    if now != image:
        print(f"  ÉCHEC de la release GPU : le point d'accès est sur {now}", file=sys.stderr)
        return 1
    print(f"  GPU sur {image.rsplit(':', 1)[-1][:7]} (machines remplacées au fil des tâches)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
