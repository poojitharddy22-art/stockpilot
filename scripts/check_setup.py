"""
check_setup.py - confirms Python, packages, settings and Ollama are all ready.
Run from the project root:  python scripts/check_setup.py
"""
import sys
from pathlib import Path

# Let this script import from src/ (it lives in scripts/, one level down)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rich.console import Console

console = Console()


def check(label, func):
    """Run one check and print a green tick or a red cross."""
    try:
        detail = func()
        console.print(f"[green]✔[/green] {label} {detail or ''}")
        return True
    except Exception as e:
        console.print(f"[red]✘ {label}[/red] -> {e}")
        return False


def check_python():
    if sys.version_info < (3, 10):
        raise RuntimeError(f"Python 3.10+ needed, you have {sys.version.split()[0]}")
    return f"({sys.version.split()[0]})"


def check_packages():
    import ollama, pandas, dotenv, rich, streamlit  # noqa: F401
    return "(ollama, pandas, python-dotenv, rich, streamlit)"


def check_config():
    from src import config
    return f"(model = {config.OLLAMA_MODEL}, max steps = {config.MAX_STEPS})"


def check_ollama_running():
    import ollama
    from src import config
    client = ollama.Client(host=config.OLLAMA_HOST)
    response = client.list()  # asks the Ollama server which models are installed

    # Newer library versions return objects, older ones return dicts; handle both
    models = getattr(response, "models", None) or response.get("models", [])
    names = [getattr(m, "model", None) or m.get("name") for m in models]

    if config.OLLAMA_MODEL not in names:
        raise RuntimeError(
            f"Ollama is running but '{config.OLLAMA_MODEL}' isn't downloaded. "
            f"Run: ollama pull {config.OLLAMA_MODEL}   (installed: {names})"
        )
    return f"(found {config.OLLAMA_MODEL})"


if __name__ == "__main__":
    console.rule("[bold]StockPilot setup check")
    results = [
        check("Python version", check_python),
        check("Packages installed", check_packages),
        check(".env settings loaded", check_config),
        check("Ollama running + model downloaded", check_ollama_running),
    ]
    console.rule()
    if all(results):
        console.print("[bold green]All good! Ready for Stage 1.[/bold green]")
    else:
        console.print("[bold red]Fix the red items above, then run again.[/bold red]")