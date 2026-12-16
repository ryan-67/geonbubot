#!/usr/bin/env bash
# Build the MIT poke-engine Python extension for generation 6.
# The PyPI sdist defaults to generation 4, so gen6 is a source build.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
src="${POKE_ENGINE_SRC:-/tmp/poke-engine}"
if [[ ! -d "$src/poke-engine-py" ]]; then
  git clone --depth 1 https://github.com/pmariglia/poke-engine.git "$src"
fi
if ! command -v cargo >/dev/null 2>&1; then
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --default-toolchain stable
  # shellcheck disable=SC1091
  source "$HOME/.cargo/env"
fi
uv pip install maturin
export VIRTUAL_ENV="${VIRTUAL_ENV:-$root/.venv}"
wheel_dir="$(mktemp -d)"
(
  cd "$src/poke-engine-py"
  "$VIRTUAL_ENV/bin/maturin" build --release --no-default-features --features poke-engine/gen6 -o "$wheel_dir"
)
uv pip install --reinstall "$wheel_dir"/*.whl
echo "installed gen6 poke-engine"
