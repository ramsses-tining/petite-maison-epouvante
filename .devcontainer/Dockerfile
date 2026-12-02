FROM mcr.microsoft.com/devcontainers/python:3.15-bookworm@sha256:b8311f1315c58c26a06e05fb44fe3f649e1df1ecceb86646d8b9f6a95c94ad07

RUN for source in /etc/apt/sources.list.d/*; do \
        if [ -f "$source" ] && grep -qF 'dl.yarnpkg.com' "$source"; then \
            rm "$source"; \
        fi; \
    done

# Le conteneur de développement utilise le compte non privilégié fourni par l'image.
USER vscode
