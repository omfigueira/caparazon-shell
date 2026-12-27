"""Contrato de la lógica del espectro del modo compacto de Música.

El mapeo de bytes a niveles, el suavizado y el degradado viven en
``modules/music/SpectrumMath.js``; aquí se ejecuta con node y se comprueba
también el cableado del panel.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
HARNESS = REPOSITORY_ROOT / "tests" / "support" / "spectrum_math_harness.js"
SPECTRUM_MATH = REPOSITORY_ROOT / "modules" / "music" / "SpectrumMath.js"


SPECTRUM = REPOSITORY_ROOT / "modules" / "music" / "Spectrum.qml"
SPECTRUM_SHADER = REPOSITORY_ROOT / "modules" / "music" / "spectrum.frag"
PALETTE = REPOSITORY_ROOT / "modules" / "music" / "VisualizerPalette.qml"


@dataclass(frozen=True, slots=True)
class SpectrumCase:
    """Resultado de un escenario del espectro."""

    ok: bool
    detail: str


def run_cases() -> dict[str, SpectrumCase]:
    """Ejecuta los escenarios del espectro y devuelve sus resultados."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node no disponible")
    runner = node or "node"
    result = subprocess.run(  # noqa: S603
        [runner, str(HARNESS)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    cases: dict[str, SpectrumCase] = {}
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        case_id, verdict, detail = parts
        cases[case_id] = SpectrumCase(ok=verdict == "PASS", detail=detail)
    return cases


CASES = run_cases()


def contents(path: Path) -> str:
    """Devuelve el contenido de un archivo del repositorio."""
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_the_spectrum_math_contract(case_id: str) -> None:
    """Cada escenario del espectro debe cumplirse."""
    case = CASES[case_id]

    assert case.ok, case.detail


def test_the_spectrum_math_module_exists() -> None:
    """La lógica del espectro vive en un módulo propio."""
    assert SPECTRUM_MATH.is_file()


def test_the_spectrum_can_draw_waves_instead_of_bars() -> None:
    """El modo onda dibuja una curva suave y esconde las barras.

    Lo pinta `spectrum.frag`: el QML elige el modo y el shader dibuja sólo ése.
    """
    spectrum = SPECTRUM.read_text(encoding="utf-8")
    shader = SPECTRUM_SHADER.read_text(encoding="utf-8")
    waves = shader.split("vec4 drawWaves(vec2 pc) {", 1)[1].split("\n}\n", 1)[0]
    curve = shader.split("float smoothData(float t) {", 1)[1].split("\n}\n", 1)[0]
    main = shader.split("void main() {", 1)[1]

    assert "property bool waveStyle: false" in spectrum
    assert 'fragmentShader: "spectrum.frag.qsb"' in spectrum
    # Las barras se esconden en el modo onda: cada modo es excluyente.
    assert ": root.waveStyle ? 1\n" in spectrum
    assert "else if (uMode == 1)\n        acc = drawWaves(pc);" in main
    assert "else\n        acc = drawBars(pc);" in main
    # La onda va a todo el ancho y se oculta si no hay actividad.
    assert "float t = pc.x / max(1.0, uW);" in waves
    assert "uInset" not in waves
    assert "readonly property bool hasActivity" in spectrum
    assert "property int uHasActivity: root.hasActivity ? 1 : 0" in spectrum
    assert "if (uHasActivity == 0)\n        return vec4(0.0);" in waves
    # El relleno cuelga debajo de la curva, translúcido.
    assert "float yc = uH - level * uH * uWaveAmp;" in waves
    assert "clamp(pc.y - yc + 0.5, 0.0, 1.0)" in waves
    assert "vec4(uPrimary.rgb * 0.34, 0.34)" in waves
    # El trazo se compone encima: el relleno llegó a taparlo.
    stroke = "acc = vec4(uPrimary.rgb * cov, cov) + acc * (1.0 - cov);"
    assert waves.index("vec4 acc = vec4(fill.rgb") < waves.index(stroke)
    # Y los dos usan el color de acento del tema, salvo color propio.
    assert "property color uPrimary: palette.primary" in spectrum
    assert "Theme.m3Primary" in contents(PALETTE)
    # La curva se suaviza con Catmull-Rom (cuatro puntos): unidos en línea
    # recta, la onda no salía redondeada.
    assert "float level = smoothData(t);" in waves
    assert "(2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * f2" in curve
    assert "(-p0 + 3.0 * p1 - 3.0 * p2 + p3) * f3" in curve
