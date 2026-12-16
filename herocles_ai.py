import json
from datetime import datetime
from pathlib import Path
import requests
from rich.console import Console
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text
from rich import box

OLLAMA_URL = "http://localhost:11434/api/chat"
MODELO_DEFAULT = "llama3.2:3b"
BASE_DIR = Path(__file__).resolve().parent
CHATS_DIR = BASE_DIR / "chats"
CHATS_DIR.mkdir(exist_ok=True)

THEMES = {
    "cyber": {
        "border_color": "cyan",
        "title_color": "bold bright_cyan",
        "user_color": "bold green",
        "box_style": box.DOUBLE,
    },
    "ember": {
        "border_color": "red",
        "title_color": "bold bright_yellow",
        "user_color": "bold orange3",
        "box_style": box.HEAVY,
    },
    "emerald": {
        "border_color": "bright_green",
        "title_color": "bold green",
        "user_color": "bold cyan",
        "box_style": box.ROUNDED,
    },
}

SYSTEM_PROMPT = {
    "role": "system",
    "content": (
        "Eres Herocles Project AI, un asistente local rápido, directo y experto en programación. "
        "Responde claro y estructurado. Cuando escribas código, usa bloques ```lenguaje bien formateados."
    ),
}

console = Console()


def save_chat(chat_id: str, model: str, messages: list):
    chat_file = CHATS_DIR / f"{chat_id}.json"
    payload = {
        "id": chat_id,
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "model": model,
        "messages": messages,
    }
    chat_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def list_chats() -> list[Path]:
    return sorted(CHATS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)


def render_header(theme: dict, model: str, chat_id: str):
    console.clear()
    title = Text("HEROCLES PROJECT AI", style=theme["title_color"])
    meta = Text(
        f"\nChat: {chat_id}  |  Modelo: {model}  |  Modo: Streaming rápido"
        "\nComandos: /nuevo  /chats  /cargar <id>  /tema  /color  /modelo  /salir",
        style="dim",
    )
    console.print(
        Panel(
            Text.assemble(title, meta),
            border_style=theme["border_color"],
            box=theme["box_style"],
            padding=(1, 2),
        )
    )


def render_history(messages: list, theme: dict):
    for msg in messages:
        if msg["role"] == "user":
            console.print(f"[{theme['user_color']}]Tú:[/] {msg['content']}")
        elif msg["role"] == "assistant":
            console.print(
                Panel(
                    Markdown(msg["content"]),
                    title=Text("Herocles Project AI", style=theme["title_color"]),
                    border_style=theme["border_color"],
                    box=theme["box_style"],
                    padding=(1, 2),
                )
            )


def stream_ollama(messages: list, model: str, theme: dict) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {
            "temperature": 0.4,
            "num_ctx": 4096,
        },
    }
    full_reply = ""
    with requests.post(OLLAMA_URL, json=payload, stream=True, timeout=180) as response:
        response.raise_for_status()
        with Live(
            Panel(
                Text("Conectando con el motor local...", style="dim"),
                title=Text("Herocles Project AI", style=theme["title_color"]),
                border_style=theme["border_color"],
                box=theme["box_style"],
                padding=(1, 2),
            ),
            console=console,
            refresh_per_second=12,
        ) as live:
            for line in response.iter_lines(decode_unicode=True):
                if not line:
                    continue
                chunk = json.loads(line)
                piece = chunk.get("message", {}).get("content", "")
                if piece:
                    full_reply += piece
                    live.update(
                        Panel(
                            Markdown(full_reply),
                            title=Text("Herocles Project AI", style=theme["title_color"]),
                            border_style=theme["border_color"],
                            box=theme["box_style"],
                            padding=(1, 2),
                        )
                    )
    return full_reply


def main():
    theme = THEMES["cyber"].copy()
    model = MODELO_DEFAULT
    chat_id = f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    messages = [SYSTEM_PROMPT.copy()]

    render_header(theme, model, chat_id)

    while True:
        user_input = Prompt.ask(f"\n[{theme['user_color']}]Tú[/]").strip()
        if not user_input:
            continue

        cmd = user_input.lower()

        if cmd == "/salir":
            save_chat(chat_id, model, messages)
            console.print(f"[{theme['border_color']}]Chat guardado en chats/{chat_id}.json. ¡Hasta luego![/]")
            break

        if cmd == "/nuevo":
            chat_id = f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            messages = [SYSTEM_PROMPT.copy()]
            render_header(theme, model, chat_id)
            console.print("[dim]Nuevo chat iniciado.[/]")
            continue

        if cmd == "/chats":
            files = list_chats()
            if not files:
                console.print("[dim]No hay chats guardados todavía.[/]")
            else:
                console.print("[bold]Chats guardados:[/]")
                for f in files[:15]:
                    console.print(f"  - [cyan]{f.stem}[/cyan]")
                console.print("[dim]Usa /cargar <nombre> para abrir uno.[/]")
            continue

        if cmd.startswith("/cargar "):
            target = user_input.split(maxsplit=1)[1].strip()
            target_file = CHATS_DIR / f"{target}.json"
            if target_file.exists():
                data = json.loads(target_file.read_text(encoding="utf-8"))
                chat_id = data.get("id", target)
                model = data.get("model", model)
                messages = data.get("messages", [SYSTEM_PROMPT.copy()])
                render_header(theme, model, chat_id)
                render_history(messages, theme)
            else:
                console.print(f"[bold red]No se encontró el chat:[/] {target}")
            continue

        if cmd.startswith("/tema"):
            parts = user_input.split()
            if len(parts) == 2 and parts[1].lower() in THEMES:
                theme = THEMES[parts[1].lower()].copy()
                render_header(theme, model, chat_id)
                render_history(messages, theme)
            else:
                console.print(f"[dim]Temas disponibles: {', '.join(THEMES.keys())}[/]")
            continue

        if cmd.startswith("/color"):
            parts = user_input.split()
            if len(parts) == 2:
                c = parts[1]
                theme["border_color"] = c
                theme["title_color"] = f"bold {c}"
                render_header(theme, model, chat_id)
                render_history(messages, theme)
            else:
                console.print("[dim]Uso: /color magenta[/]")
            continue

        if cmd.startswith("/modelo"):
            parts = user_input.split()
            if len(parts) == 2:
                model = parts[1]
                render_header(theme, model, chat_id)
                render_history(messages, theme)
            else:
                console.print("[dim]Uso: /modelo llama3.2:3b[/]")
            continue

        messages.append({"role": "user", "content": user_input})

        try:
            reply = stream_ollama(messages, model, theme)
            messages.append({"role": "assistant", "content": reply})
            save_chat(chat_id, model, messages)
        except requests.exceptions.ConnectionError:
            console.print(
                "[bold red]Error:[/] No se pudo conectar con Ollama en localhost:11434. "
                "Abre Ollama y vuelve a intentar."
            )
            messages.pop()
        except Exception as exc:
            console.print(f"[bold red]Error:[/] {exc}")
            messages.pop()


if __name__ == "__main__":
    main()