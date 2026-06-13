#!/bin/sh
# Ghost Agent installer for Alpine Linux / iSH
# Run with: sh install.sh
set -e

echo "==> Ghost Agent installer"
echo "    Alpine Linux / iSH (x86 musl)"
echo ""

# 1. Update apk and install Python if missing
if ! command -v python3 >/dev/null 2>&1; then
    echo "==> Installing python3..."
    apk add --no-cache python3 py3-pip
else
    echo "==> python3 found: $(python3 --version)"
fi

# 2. Ensure pip
if ! command -v pip3 >/dev/null 2>&1; then
    apk add --no-cache py3-pip
fi

# 3. Install setuptools (needed for setup.py on some Alpine versions)
pip3 install --quiet setuptools 2>/dev/null || true

# 4. Install ghost-agent (editable, no deps)
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
echo "==> Installing ghost-agent from $SCRIPT_DIR ..."
pip3 install -e "$SCRIPT_DIR" --quiet

echo ""
echo "==> Done!"
echo ""
echo "    Run:  ghost"
echo "    Or:   python3 -m ghost.cli"
echo ""
echo "    To connect to Ollama (local):  ghost --provider ollama"
echo "    To set an API key:             ghost --set-key openai sk-..."
echo "    To list providers:             ghost --list-providers"
echo "    For help inside TUI:           press F1"
