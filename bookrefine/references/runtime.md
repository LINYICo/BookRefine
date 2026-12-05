# Runtime setup and maintenance

Run from the installed skill directory. Obtain user approval before installing or updating tools. Use the latest stable CPython and compatible dependencies. Keep the managed interpreter in the skill directory.

Use the same commands for initial installation and authorized maintenance:

```sh
(
  set -eu
  export UV_PYTHON_INSTALL_DIR="$PWD/.uv-python"
  uv python install cpython --upgrade --no-bin
  interpreter=$(uv python find --no-project --managed-python cpython)
  uv sync --managed-python --python "$interpreter" --no-dev --upgrade
  .venv/bin/python -VV
)
epubcheck --version
```

Run task commands with `.venv/bin/python`. Native helpers compile into the private `.native/` directory on first use or when the source or toolchain changes. The directory contains no credentials. During authorized maintenance, with no BookRefine processes running, prune stale helpers with `.venv/bin/python -c 'from scripts.native import prune_native_cache; print(prune_native_cache())'`. Remove the directory only to force recompilation. EPUB native compilation failures report bounded compiler diagnostics.
