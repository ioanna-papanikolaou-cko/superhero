#!/usr/bin/env bash
# Install the `superhero` command from this checkout, then run setup.
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "python3 not found: install Python 3.11+ first (brew install python)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Python 3.11 or newer is needed (found $(python3 --version))"; exit 1; }
mkdir -p "$HOME/.local/bin"
ln -sfn "$PWD/bin/superhero" "$HOME/.local/bin/superhero"
echo "Linked $HOME/.local/bin/superhero"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Add it to your PATH:  echo 'export PATH=\"\$PATH:\$HOME/.local/bin\"' >> ~/.zshrc  (then open a new terminal)";;
esac
exec "$PWD/bin/superhero" setup
