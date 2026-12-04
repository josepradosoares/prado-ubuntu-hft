#!/usr/bin/env bash
# ==============================================================================
# PRADO INSTITUTIONAL HFT — DESINSTALADOR PARA SERVIDOR UBUNTU
# ==============================================================================
# Remove o serviço systemd (prado-hft-web), configuração do Nginx, ambiente
# virtual (.venv) e, opcionalmente, o certificado SSL e a pasta do projeto.
#
# Uso:
#   sudo ./uninstall.sh                  # Desinstala serviço, Nginx e .venv (pergunta antes de apagar a pasta)
#   sudo ./uninstall.sh --yes --purge    # Desinstala tudo sem confirmação, apagando também a pasta do projeto
#   sudo ./uninstall.sh --remove-ssl     # Remove também o certificado Let's Encrypt do domínio
# ==============================================================================

set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICE_NAME="prado-hft-web"
DOMAIN="${PRADO_DOMAIN:-paineljose.duckdns.org}"
NGINX_SITE="/etc/nginx/sites-available/prado-hft"
NGINX_LINK="/etc/nginx/sites-enabled/prado-hft"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

AUTO_YES=0
PURGE_DIR=0
REMOVE_SSL=0

for arg in "$@"; do
    case "$arg" in
        -y|--yes) AUTO_YES=1 ;;
        --purge) PURGE_DIR=1 ;;
        --remove-ssl) REMOVE_SSL=1 ;;
        *)
            echo "[ERRO] Opção desconhecida: $arg"
            echo "Uso: sudo ./uninstall.sh [--yes] [--purge] [--remove-ssl]"
            exit 1
            ;;
    esac
done

if [[ $EUID -ne 0 ]]; then
    echo "[ERRO] Execute este script com sudo: sudo ./uninstall.sh"
    exit 1
fi

echo "======================================================================"
echo "  DESINSTALADOR PRADO INSTITUTIONAL HFT — UBUNTU SERVER"
echo "======================================================================"
echo "Diretório do projeto : ${APP_DIR}"
echo "Serviço systemd      : ${SERVICE_NAME}"
echo "Config Nginx         : ${NGINX_SITE}"
echo ""

if [[ "${AUTO_YES}" -ne 1 ]]; then
    read -r -p "Deseja remover o serviço ${SERVICE_NAME}, Nginx e .venv? [s/N] " resp
    if [[ ! "${resp}" =~ ^[sSyY]$ ]]; then
        echo "Operação cancelada."
        exit 0
    fi
fi

echo "[1/4] Parando e removendo serviço systemd (${SERVICE_NAME})..."
if systemctl list-unit-files | grep -q "^${SERVICE_NAME}\.service"; then
    systemctl stop "${SERVICE_NAME}" >/dev/null 2>&1 || true
    systemctl disable "${SERVICE_NAME}" >/dev/null 2>&1 || true
fi
rm -f "${SERVICE_FILE}"
systemctl daemon-reload
systemctl reset-failed >/dev/null 2>&1 || true

echo "[2/4] Removendo configuração do Nginx..."
rm -f "${NGINX_LINK}" "${NGINX_SITE}"
if command -v nginx >/dev/null 2>&1; then
    if nginx -t >/dev/null 2>&1; then
        systemctl reload nginx >/dev/null 2>&1 || true
    fi
fi

if [[ "${REMOVE_SSL}" -eq 1 ]]; then
    echo "[3/4] Removendo certificado SSL Let's Encrypt (${DOMAIN})..."
    if command -v certbot >/dev/null 2>&1; then
        certbot delete --non-interactive --cert-name "${DOMAIN}" >/dev/null 2>&1 || true
    fi
else
    echo "[3/4] Mantendo certificado SSL Let's Encrypt (use --remove-ssl para apagar)."
fi

echo "[4/4] Removendo ambiente virtual Python (.venv)..."
rm -rf "${APP_DIR}/.venv"

if [[ "${PURGE_DIR}" -ne 1 && "${AUTO_YES}" -ne 1 ]]; then
    read -r -p "Deseja apagar também a pasta do projeto (${APP_DIR}, incluindo .env e data/)? [s/N] " resp_dir
    if [[ "${resp_dir}" =~ ^[sSyY]$ ]]; then
        PURGE_DIR=1
    fi
fi

if [[ "${PURGE_DIR}" -eq 1 ]]; then
    echo "Removendo diretório ${APP_DIR}..."
    cd /tmp
    rm -rf "${APP_DIR}"
    echo "Diretório ${APP_DIR} removido."
else
    echo "Pasta ${APP_DIR} preservada (arquivos .env e data/ mantidos)."
fi

echo ""
echo "======================================================================"
echo "  DESINSTALAÇÃO CONCLUÍDA"
echo "======================================================================"
