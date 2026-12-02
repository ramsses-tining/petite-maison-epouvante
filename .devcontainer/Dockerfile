FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

RUN for source in /etc/apt/sources.list.d/*; do \
        if [ -f "$source" ] && grep -qF 'dl.yarnpkg.com' "$source"; then \
            rm "$source"; \
        fi; \
    done

# Le conteneur de développement utilise le compte non privilégié fourni par l'image.
USER vscode

# Le conteneur de développement utilise le compte non privilégié fourni par l'image.
USER vscode
