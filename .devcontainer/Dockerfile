FROM mcr.microsoft.com/devcontainers/python:3-3.12-bookworm@sha256:5ff1ba19e3b9273b24ec101055172d0e75046bc9ec40780643c530d2df2c75e5
COPY --from=ghcr.io/astral-sh/uv:0.13.12@sha256:9a080616fc96583cc7014041433121eec66b0e00d255a25b4d9ba81397716fbb /uv /uvx /usr/local/bin/

ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy


USER root

RUN for source in /etc/apt/sources.list.d/*; do \
        if [ -f "$source" ] && grep -qF 'dl.yarnpkg.com' "$source"; then \
            rm "$source"; \
        fi; \
    done

# Docker Compose n'est pas installé par la Feature Docker-in-Docker :
# le binaire 2.40.3 est fixé ici et vérifié par SHA-256 pour chaque architecture.
ARG TARGETARCH
RUN python3 - "$TARGETARCH" <<'PY'
import hashlib
import pathlib
import sys
import urllib.request

version = "2.40.3"
checksums = {
    "amd64": "dba9d98e1ba5bfe11d88c99b9bd32fc4a0624a30fafe68eea34d61a3e42fd372",
    "arm64": "d26373b19e89160546d15407516cc59f453030d9bc5b43ba7faf16f7b4980137",
}
architecture = sys.argv[1]
if architecture not in checksums:
    raise SystemExit(f"Architecture non prise en charge pour Docker Compose : {architecture}")

asset_arch = {"amd64": "x86_64", "arm64": "aarch64"}[architecture]
url = (
    f"https://github.com/docker/compose/releases/download/v{version}/"
    f"docker-compose-linux-{asset_arch}"
)
with urllib.request.urlopen(url, timeout=180) as response:
    binary = response.read()

actual = hashlib.sha256(binary).hexdigest()
expected = checksums[architecture]
if actual != expected:
    raise SystemExit(
        f"SHA-256 Docker Compose {version} invalide : "
        f"attendu {expected}, reçu {actual}"
    )

plugin = pathlib.Path("/usr/local/libexec/docker/cli-plugins/docker-compose")
plugin.parent.mkdir(parents=True, exist_ok=True)
plugin.write_bytes(binary)
plugin.chmod(0o755)
legacy_command = pathlib.Path("/usr/local/bin/docker-compose")
if legacy_command.exists() or legacy_command.is_symlink():
    legacy_command.unlink()
legacy_command.symlink_to(plugin)
print(f"Docker Compose {version} installé et vérifié : sha256:{actual}")
PY

# Le conteneur de développement utilise le compte non privilégié fourni par l'image.
USER vscode
