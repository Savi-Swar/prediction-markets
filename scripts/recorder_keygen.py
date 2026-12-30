"""Make the recorder's key pair, once.

    uv run python scripts/recorder_keygen.py --private <a path outside every git repository>

The private key is the only way to read a recording. It is written with mode 600, never
inside a git work tree, and never overwritten. The public key goes to
data_static/recorder_public_key.txt, which is committed.
"""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from prediction_markets import recorder


def inside_git(path: Path) -> bool:
    r = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True
    )
    return r.returncode == 0 and r.stdout.strip() == "true"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--private", required=True)
    ap.add_argument("--public", default=str(recorder.PUBLIC_KEY_PATH))
    args = ap.parse_args()
    priv_path = Path(args.private).expanduser().resolve()
    if priv_path.exists():
        raise SystemExit(f"refused: {priv_path} exists; a key is never overwritten")
    priv_path.parent.mkdir(parents=True, exist_ok=True)
    if inside_git(priv_path.parent):
        raise SystemExit(f"refused: {priv_path.parent} is inside a git work tree")
    key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    fd = os.open(priv_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    Path(args.public).write_bytes(pub)
    print(f"private key: {priv_path} (mode 600, back it up)\npublic key:  {args.public}")


if __name__ == "__main__":
    main()
