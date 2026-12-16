"""Where the shipped catalog, pipeline definitions and inference rules live.

:data:`DATA_ROOT` points at the ``data/`` folder that ships with this
package. It resolves to one of two places:

- ``compilers/data/`` inside an installed wheel (the build copies the
  repository's ``data/`` folder there, see ``pyproject.toml``);
- ``<repository>/data/`` when running from a clone, including an
  editable install (``pip install -e .``), so edits to the catalog are
  picked up without reinstalling.

Presets (and other packages that define their own presets, such as
``semantic-pipeline-validator``) build absolute paths from it.
"""

from pathlib import Path


def _locate_data_root() -> Path:
    package_dir = Path(__file__).resolve().parent
    packaged = package_dir / "data"
    if packaged.is_dir():
        return packaged
    # Source checkout: <repo>/src/compilers/paths.py -> <repo>/data
    return package_dir.parents[1] / "data"


#: Root of the shipped ``catalog/``, ``pipelines/`` and
#: ``inference_rules/`` folders.
DATA_ROOT: Path = _locate_data_root()
