"""Les liens signés du stockage visent http://localhost:9000 (adresse vue par le navigateur de l'hôte) : dans ce
conteneur, un relais TCP les renvoie vers le service minio (même en-tête Host : la signature reste valide)."""
import os
import socket
import threading

import pytest


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (src, dst):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        src.close()


def _serve(listener: socket.socket, target: tuple[str, int]) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        try:
            upstream = socket.create_connection(target)
        except OSError:
            client.close()
            continue
        threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
        threading.Thread(target=_pipe, args=(upstream, client), daemon=True).start()


@pytest.fixture(scope="session", autouse=True)
def storage_relay():
    host, _, port = os.environ.get("E2E_S3_RELAY", "minio:9000").partition(":")
    listener = socket.create_server(("127.0.0.1", 9000))
    threading.Thread(target=_serve, args=(listener, (host, int(port))), daemon=True).start()
    yield
    listener.close()
