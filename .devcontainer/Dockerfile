FROM mcr.microsoft.com/devcontainers/python:3-3.12-bookworm@sha256:5ff1ba19e3b9273b24ec101055172d0e75046bc9ec40780643c530d2df2c75e5

RUN for source in /etc/apt/sources.list.d/*; do \
        if [ -f "$source" ] && grep -qF 'dl.yarnpkg.com' "$source"; then \
            rm "$source"; \
        fi; \
    done

# Le conteneur de développement utilise le compte non privilégié fourni par l'image.
USER vscode
