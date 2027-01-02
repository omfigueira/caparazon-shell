"""El bloqueo sólo da por listo un prompt de PAM que trae texto."""

from pathlib import Path

LOCKSCREEN = (
    Path(__file__).resolve().parents[1]
    / "integration/lockscreen/org.caparazon.lockscreen/contents/lockscreen"
    / "LockScreen.qml"
)


def test_empty_prompt_signal_does_not_mark_the_prompt_ready() -> None:
    """Plasma 6.8 emite la señal con el prompt vacío antes de arrancar PAM."""
    source = LOCKSCREEN.read_text(encoding="utf-8")
    handler = source.split("function onPromptForSecretChanged()", 1)[1]
    handler = handler.split("authenticator.respond(", 1)[0]

    assert "root.promptReady = !!authenticator.promptForSecret;" in handler
    assert "root.promptReady = true" not in source
    guard = handler.index("if (!root.promptReady)")
    assert guard < handler.index("root.pendingPassword")
