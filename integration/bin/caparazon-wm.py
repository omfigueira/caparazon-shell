#!/usr/bin/env python3
"""Lanzador de caparazon-wm: la lógica está en caparazon_wm.py.

Python no guarda el bytecode del script que ejecuta, sólo el de lo que importa:
con todo aquí dentro se recompilaría en cada llamada. Debe seguir siendo mínimo.
"""

import os
import sys

# Sólo se resuelve si el propio archivo es un enlace: ~/.local/bin puede ser una
# carpeta enlazada, y entonces lib/ está junto al enlace y no junto a su destino.
here = os.path.abspath(__file__)
if os.path.islink(here):
    here = os.path.realpath(here)
here = os.path.dirname(here)

# En el repositorio está al lado; instalado, en ~/.local/lib/caparazon-wm.
for folder in (here, os.path.join(os.path.dirname(here), "lib", "caparazon-wm")):
    if os.path.isfile(os.path.join(folder, "caparazon_wm.py")):
        sys.path.insert(0, folder)
        break
else:
    sys.exit(
        f"caparazon-wm: falta caparazon_wm.py (buscado desde {here}). "
        "Repite ./install.sh desde el repositorio de Caparazón."
    )

from caparazon_wm import main

sys.exit(main())
