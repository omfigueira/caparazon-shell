"""La URL de la carátula es texto ajeno: no debe ejecutar nada en el bloqueo."""

import re
import subprocess
from pathlib import Path

import pytest

LOCKSCREEN = (
    Path(__file__).resolve().parents[1]
    / "integration/lockscreen/org.caparazon.lockscreen/contents/lockscreen"
    / "LockScreen.qml"
)


def _quote_like_qml(text: str) -> str:
    """Aplica el reemplazo que declara shellQuote en el propio QML."""
    source = LOCKSCREEN.read_text(encoding="utf-8")
    match = re.search(r"""replace\(/'/g, "([^"]*)"\)""", source)
    assert match is not None
    replacement = match.group(1).replace("\\\\", "\\")
    return "'" + text.replace("'", replacement) + "'"


@pytest.mark.parametrize(
    "url",
    [
        "https://x.invalid/a';touch${IFS}PWNED;'b.jpg",
        "https://x.invalid/$(touch PWNED)`touch PWNED`",
        "https://x.invalid/a\\';touch PWNED;'",
        "https://x.invalid/a\ntouch PWNED\n",
    ],
)
def test_cover_url_stays_a_single_argument(url: str, tmp_path: Path) -> None:
    """El shell recibe la URL intacta y no ejecuta lo que lleve dentro."""
    result = subprocess.run(  # noqa: S603
        ["/bin/sh", "-c", "printf %s " + _quote_like_qml(url)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == url
    assert not (tmp_path / "PWNED").exists()


def test_cover_commands_always_quote_the_url() -> None:
    """Las dos ramas de fetchCover pasan la URL por shellQuote."""
    source = LOCKSCREEN.read_text(encoding="utf-8")
    body = source.split("function fetchCover(", 1)[1].split("onPlayerChanged", 1)[0]
    assert body.count("execSource.run(") == body.count("shellQuote(") == 2
