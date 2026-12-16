import json
import os
import platform
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
import threading
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, scrolledtext, ttk
import requests

try:
    from ddgs import DDGS
    HAS_DDGS = True
except ImportError:
    HAS_DDGS = False

try:
    from PIL import Image, ImageGrab, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

OLLAMA_URL = "http://localhost:11434/api/chat"
MODELO_DEFAULT = "llama3.2:3b"
BASE_DIR = Path(__file__).resolve().parent
DESKTOP_DIR = Path.home() / "Desktop"
WORKSPACE_DIR = DESKTOP_DIR
CAPTURES_DIR = BASE_DIR / "capturas"
CHATS_DIR = BASE_DIR / "chats"
CONFIG_FILE = BASE_DIR / "config.json"

for d in (DESKTOP_DIR, CAPTURES_DIR, CHATS_DIR):
    d.mkdir(parents=True, exist_ok=True)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz"}
CODE_EXTS = {
    ".py", ".c", ".cpp", ".h", ".hpp", ".js", ".ts", ".java", ".cs",
    ".go", ".rs", ".sh", ".bat", ".ps1", ".json", ".xml", ".yaml", ".yml"
}

GREETINGS = {
    "hola", "buenas", "buenos dias", "buen dia", "buenas tardes",
    "buenas noches", "hey", "hi", "hello", "que tal", "qué tal",
    "como estas", "cómo estás", "ok", "vale", "gracias", "listo"
}

TIME_SENSITIVE_WORDS = {
    "hoy", "ayer", "actual", "actualidad", "reciente", "recientes",
    "noticia", "noticias", "precio", "precios", "clima", "resultado",
    "resultados", "partido", "elecciones", "version", "versión", "lanzamiento",
    "2025", "2026", "ahora", "último", "ultimo", "última", "ultima"
}

TOOLS_GUIDE = (
    "\n\nTienes acceso real al sistema de archivos del usuario mediante etiquetas:\n"
    "[ACCION: CREAR_ARCHIVO | nombre_en_escritorio.ext | contenido usando \\n para saltos de linea]\n"
    "[ACCION: MOVER_ARCHIVO | ruta_origen | ruta_destino]\n"
    "[ACCION: LEER | ruta_archivo]\n"
    "[ACCION: LISTAR | ruta_carpeta]\n"
    "[ACCION: EJECUTAR | comando_terminal]\n"
    "[ACCION: INFO_PC]\n"
    "[ACCION: CAPTURA]\n"
    f"Los archivos nuevos con CREAR_ARCHIVO se guardan en el Escritorio ({DESKTOP_DIR})."
)

PROFILES = {
    "Rápido": {
        "temperature": 0.2,
        "num_ctx": 2048,
        "num_predict": 700,
        "system": (
            "Eres Herocles Project AI en modo Rápido. Responde de forma concisa, clara y directa."
            + TOOLS_GUIDE
        ),
    },
    "Código & Preciso": {
        "temperature": 0.15,
        "num_ctx": 4096,
        "num_predict": 1600,
        "system": (
            "Eres Herocles Project AI en modo Código & Preciso. Escribe código limpio en bloques ```lenguaje."
            + TOOLS_GUIDE
        ),
    },
}

THEMES = {
    "Claude Dark": {
        "bg": "#1e1e1d",
        "sidebar": "#171716",
        "card": "#2a2927",
        "code_bg": "#121211",
        "border": "#d97757",
        "accent": "#d97757",
        "text": "#eceae4",
        "muted": "#9c9a92",
        "user_bubble": "#2f2e2b",
    },
    "Claude Light": {
        "bg": "#f5f4ef",
        "sidebar": "#ebe9e1",
        "card": "#ffffff",
        "code_bg": "#1e1e1d",
        "border": "#c96442",
        "accent": "#c96442",
        "text": "#1f1e1c",
        "muted": "#6e6c65",
        "user_bubble": "#e5e3da",
    },
    "Obsidian Cyan": {
        "bg": "#0f172a",
        "sidebar": "#090d16",
        "card": "#1e293b",
        "code_bg": "#060911",
        "border": "#38bdf8",
        "accent": "#38bdf8",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "user_bubble": "#1e293b",
    },
}


def format_size(num_bytes: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(max(0, num_bytes))
    for u in units:
        if val < 1024.0 or u == units[-1]:
            return f"{val:.2f} {u}" if u in ("MB", "GB", "TB") else f"{int(val)} {u}"
        val /= 1024.0
    return f"{num_bytes} B"


def classify_target(path: Path) -> tuple[str, str]:
    if path.is_dir():
        return "folder", f"📁 CARPETA • {path.name}"
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image", f"🖼️ {path.name}"
    if ext in ARCHIVE_EXTS:
        return "archive", f"🗜️ {ext.lstrip('.').upper()} • {path.name}"
    if ext in CODE_EXTS:
        return "code", f"💻 {path.name}"
    return "file", f"📄 {path.name}"


def inspect_target_deep(target_path: Path, query_hint: str = "") -> str:
    if not target_path.exists():
        return f"[NO ENCONTRADO] Ruta: {target_path}"

    if target_path.is_dir():
        lines = [
            "=== INSPECCIÓN DE CARPETA POR RUTA ===",
            f"Carpeta: {target_path.name}",
            f"Ruta: {target_path}",
        ]
        items = []
        total_files = 0
        total_bytes = 0
        try:
            for root_dir, dirs, files in os.walk(target_path):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != "__pycache__"]
                rel_root = Path(root_dir).relative_to(target_path)
                for fn in files:
                    total_files += 1
                    fp = Path(root_dir) / fn
                    try:
                        sz = fp.stat().st_size
                        total_bytes += sz
                    except Exception:
                        sz = 0
                    if len(items) < 60:
                        rel_item = str(rel_root / fn) if str(rel_root) != "." else fn
                        items.append(f"  - {rel_item} ({format_size(sz)})")
                if len(items) >= 60 and total_files > 200:
                    break
        except Exception as exc:
            lines.append(f"Error al recorrer carpeta: {exc}")

        lines.append(f"Archivos encontrados: {total_files:,} | Peso acumulado: {format_size(total_bytes)}")
        lines.append("--- ELEMENTOS ---")
        lines.extend(items or ["(carpeta vacía)"])
        return "\n".join(lines)

    size = target_path.stat().st_size
    ext = target_path.suffix.lower() or "(sin extensión)"
    header = [
        "=== INSPECCIÓN DE ARCHIVO POR RUTA ===",
        f"Nombre: {target_path.name}",
        f"Ruta: {target_path}",
        f"Peso total: {format_size(size)} ({size:,} bytes)",
        f"Extensión: {ext}",
    ]

    if ext == ".zip":
        try:
            with zipfile.ZipFile(target_path, "r") as zf:
                infos = zf.infolist()
                header.append(f"Contenido ZIP: {len(infos):,} entradas")
                for info in infos[:40]:
                    header.append(f"  - {info.filename} ({format_size(info.file_size)})")
                if len(infos) > 40:
                    header.append(f"  ... y {len(infos) - 40:,} entradas más.")
            return "\n".join(header)
        except Exception as exc:
            header.append(f"No se pudo leer como ZIP: {exc}")

    if ext in IMAGE_EXTS:
        if HAS_PIL:
            try:
                with Image.open(target_path) as im:
                    header.append(f"Imagen: {im.format} | Dimensiones: {im.size[0]}x{im.size[1]} | Modo: {im.mode}")
            except Exception as exc:
                header.append(f"Error leyendo cabecera de imagen: {exc}")
        return "\n".join(header)

    chunk_size = 65536
    total_lines = 0
    non_printable = 0
    sample_checked = 0
    head_lines = []
    tail_lines = []
    matched_snippets = []

    keywords = [
        w.lower() for w in re.findall(r"[a-zA-Z0-9áéíóúüñÁÉÍÓÚÜÑ._-]{3,}", query_hint)
        if w.lower() not in {"archivo", "revisa", "investiga", "analiza", "busca", "ruta", "este", "esta", "carpeta", "imagen"}
    ][:5]

    try:
        with open(target_path, "rb") as f:
            while True:
                raw = f.read(chunk_size)
                if not raw:
                    break
                if sample_checked < 262144:
                    sample_checked += len(raw)
                    non_printable += sum(1 for b in raw if b < 9 or (13 < b < 32) or b == 127)

                text_chunk = raw.decode("utf-8", errors="replace")
                lines = text_chunk.splitlines()
                total_lines += len(lines)

                for ln in lines:
                    if len(head_lines) < 35:
                        head_lines.append(ln[:240])
                    tail_lines.append(ln[:240])
                    if len(tail_lines) > 35:
                        tail_lines.pop(0)
                    if keywords and len(matched_snippets) < 12:
                        low_ln = ln.lower()
                        if any(k in low_ln for k in keywords):
                            matched_snippets.append(ln[:260])

        is_binary = sample_checked > 0 and (non_printable / sample_checked) > 0.12
        header.append(f"Tipo detectado: {'Binario / Datos' if is_binary else 'Texto / Código / Registro'}")
        header.append(f"Líneas aproximadas recorridas: {total_lines:,}")

        if not is_binary:
            if head_lines:
                header.append("\n--- INICIO ---")
                header.extend(head_lines)
            if matched_snippets:
                header.append("\n--- COINCIDENCIAS ---")
                header.extend(matched_snippets)
            if total_lines > 35 and tail_lines:
                header.append("\n--- FINAL ---")
                header.extend(tail_lines)
        else:
            header.append("\n--- MUESTRA HEXADECIMAL (128 BYTES) ---")
            with open(target_path, "rb") as f:
                header.append(f.read(128).hex(" "))
    except Exception as exc:
        header.append(f"Error al recorrer archivo: {exc}")

    return "\n".join(header)


def should_search_web(prompt: str) -> bool:
    cleaned = re.sub(r"[^\w\sáéíóúüñ]", "", prompt.lower()).strip()
    if not cleaned or cleaned in GREETINGS:
        return False
    if len(cleaned.split()) <= 2 and "?" not in prompt:
        return False
    return True


def build_search_query(prompt: str) -> str:
    stopwords = {
        "dime", "por", "favor", "que", "qué", "es", "son", "sobre",
        "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del",
        "en", "y", "o", "para", "como", "cómo", "cual", "cuál", "cuantos", "cuántos"
    }
    tokens = re.findall(r"[a-zA-Z0-9áéíóúüñÁÉÍÓÚÜÑ._-]+", prompt.lower())
    filtered = [t for t in tokens if t not in stopwords and len(t) > 1]
    query = " ".join(filtered[:8]).strip()
    return query if query else prompt.strip()


def is_time_sensitive(prompt: str) -> bool:
    low = prompt.lower()
    return any(w in low for w in TIME_SENSITIVE_WORDS)


def fetch_web_info(prompt: str) -> tuple[str, str]:
    query = build_search_query(prompt)
    timelimit = "m" if is_time_sensitive(prompt) else None
    lines = []

    if HAS_DDGS:
        try:
            ddgs = DDGS(timeout=12)
            results = list(ddgs.text(query, max_results=4, timelimit=timelimit))
            if not results and timelimit:
                results = list(ddgs.text(query, max_results=4, timelimit=None))
            for idx, item in enumerate(results or [], 1):
                title = (item.get("title") or "").strip()
                body = (item.get("body") or "").strip()
                href = (item.get("href") or "").strip()
                if title or body:
                    lines.append(f"[{idx}] {title} — {body} ({href})")
        except Exception as exc:
            lines.append(f"(Aviso ddgs: {exc})")

    valid_items = [l for l in lines if not l.startswith("(Aviso")]
    if not valid_items:
        try:
            r = requests.get(
                "[https://es.wikipedia.org/w/api.php](https://es.wikipedia.org/w/api.php)",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "utf8": 1,
                    "format": "json",
                    "srlimit": 2,
                },
                timeout=8,
            )
            if r.ok:
                hits = r.json().get("query", {}).get("search", [])
                for h in hits:
                    title = h.get("title", "")
                    snippet = re.sub(r"<[^>]+>", "", h.get("snippet", ""))
                    lines.append(f"[Wiki] {title}: {snippet}")
                    valid_items.append(title)
        except Exception:
            pass

    if not valid_items:
        return "", f"Sin resultados web para: '{query}'"

    return "\n".join(lines), f"Web consultada ({len(valid_items)} fuentes) para: '{query}'"


def resolve_desktop_path(raw_path: str) -> Path:
    cleaned = (raw_path or "").strip().strip('"').strip("'")
    if not cleaned:
        return DESKTOP_DIR
    p = Path(cleaned)
    filename = p.name if p.name else cleaned
    return (DESKTOP_DIR / filename).resolve()


def resolve_any_path(raw_path: str) -> Path:
    cleaned = (raw_path or "").strip().strip('"').strip("'")
    if not cleaned:
        return DESKTOP_DIR
    low = cleaned.lower()
    if low in {"escritorio", "desktop"}:
        return DESKTOP_DIR
    if low in {"documentos", "documents"}:
        return (Path.home() / "Documents").resolve()
    if low in {"descargas", "downloads"}:
        return (Path.home() / "Downloads").resolve()
    p = Path(cleaned)
    if p.is_absolute():
        return p.resolve()
    on_desktop = (DESKTOP_DIR / p).resolve()
    if on_desktop.exists():
        return on_desktop
    return (BASE_DIR / p).resolve()


def extract_fallback_actions(user_prompt: str) -> list[str]:
    """Detecta órdenes directas de crear o mover archivos si el modelo no emitió [ACCION: ...]."""
    actions = []
    low = user_prompt.lower()

    # 1) Crear archivo: ej. "crea un archivo prueba.txt en el escritorio con ..."
    if any(k in low for k in ("crea ", "crear ", "genera ", "generar ", "haz un archivo", "haz el archivo")):
        m_file = re.search(r"([a-zA-Z0-9_.-]+\.[a-zA-Z0-9]{1,8})", user_prompt)
        fname = m_file.group(1) if m_file else "archivo_herocles.txt"
        m_content = re.search(r'(?:contenido|texto|con)\s*[:"]?\s*["\']?(.+?)["\']?$', user_prompt, flags=re.IGNORECASE)
        content = m_content.group(1).strip() if m_content else f"Creado por Herocles Project AI ({datetime.now().isoformat()})"
        actions.append(f"CREAR_ARCHIVO | {fname} | {content}")

    # 2) Mover archivo: ej. "mueve prueba.txt a documentos"
    if any(k in low for k in ("mueve ", "mover ", "múévelo", "muevelo")):
        m_file = re.search(r"([a-zA-Z0-9_.-]+\.[a-zA-Z0-9]{1,8})", user_prompt)
        if m_file:
            src_name = m_file.group(1)
            dst_folder = "Documentos"
            if "descarga" in low or "download" in low:
                dst_folder = "Descargas"
            elif "escritorio" in low or "desktop" in low:
                dst_folder = "Escritorio"
            elif "documento" in low or "document" in low:
                dst_folder = "Documentos"
            actions.append(f"MOVER_ARCHIVO | {src_name} | {dst_folder}")

    return actions


def get_pc_info() -> str:
    info = [
        f"Sistema: {platform.system()} {platform.release()} ({platform.version()})",
        f"Arquitectura: {platform.machine()}",
        f"Procesador: {platform.processor() or 'No especificado'}",
        f"Usuario: {os.environ.get('USERNAME') or os.environ.get('USER') or 'Usuario'}",
        f"Carpeta de salida (Escritorio): {DESKTOP_DIR}",
    ]
    try:
        if platform.system() == "Windows":
            import shutil
            t, u, f = shutil.disk_usage(BASE_DIR)
            gb = 1024 ** 3
            info.append(f"Disco ({BASE_DIR.drive}): {f / gb:.1f} GB libres de {t / gb:.1f} GB")
    except Exception:
        pass
    return "\n".join(info)


def take_screenshot() -> str:
    if not HAS_PIL:
        return "Pillow no está instalado. Ejecuta: pip install pillow"
    try:
        img = ImageGrab.grab()
        fname = f"pantalla_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        out = DESKTOP_DIR / fname
        img.save(out)
        return f"Captura guardada en el Escritorio: {out} (resolución {img.size[0]}x{img.size[1]})"
    except Exception as exc:
        return f"Error al tomar captura de pantalla: {exc}"


class HeroclesClaudeUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Herocles Project AI")
        self.root.geometry("1180x760")
        self.root.minsize(900, 580)

        cfg = self._load_config()
        self.theme_name = cfg.get("theme_name", "Claude Dark")
        if self.theme_name not in THEMES:
            self.theme_name = "Claude Dark"
        self.theme = THEMES[self.theme_name].copy()
        if cfg.get("custom_border"):
            self.theme["border"] = cfg["custom_border"]
            self.theme["accent"] = cfg["custom_border"]

        self.profile_name = cfg.get("profile_name", "Rápido")
        if self.profile_name not in PROFILES:
            self.profile_name = "Rápido"

        self.model = cfg.get("model", MODELO_DEFAULT)
        self.web_enabled = tk.BooleanVar(value=cfg.get("web_enabled", True))
        self.pc_tools_enabled = tk.BooleanVar(value=cfg.get("pc_tools_enabled", True))
        self.chat_id = f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.chat_title = "Nueva conversación"
        self.messages = [{"role": "system", "content": self._current_system_prompt()}]
        self.chat_files = []
        self.staged_targets: list[Path] = []
        self._thumb_refs: list[ImageTk.PhotoImage] = []
        self._pending_chunks = []
        self._flush_scheduled = False

        self._build_layout()
        self._apply_theme()
        self._refresh_chat_list()
        self._render_welcome()
        threading.Thread(target=self._warmup_model, daemon=True).start()

    def _current_system_prompt(self) -> str:
        base = PROFILES.get(self.profile_name, PROFILES["Rápido"])["system"]
        if not self.pc_tools_enabled.get():
            return base.split("\n\nTienes acceso real")[0]
        return base

    def _load_config(self) -> dict:
        if CONFIG_FILE.exists():
            try:
                return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_config(self):
        data = {
            "theme_name": self.theme_name,
            "custom_border": self.theme["border"],
            "profile_name": self.profile_name,
            "model": self.model,
            "web_enabled": bool(self.web_enabled.get()),
            "pc_tools_enabled": bool(self.pc_tools_enabled.get()),
        }
        CONFIG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _warmup_model(self):
        try:
            requests.post(
                OLLAMA_URL,
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "stream": False,
                    "keep_alive": "30m",
                    "options": {"num_ctx": 512, "num_predict": 1},
                },
                timeout=30,
            )
        except Exception:
            pass

    def _build_layout(self):
        self.frame_border = tk.Frame(self.root, padx=4, pady=4)
        self.frame_border.pack(fill=tk.BOTH, expand=True)

        self.main_container = tk.Frame(self.frame_border)
        self.main_container.pack(fill=tk.BOTH, expand=True)

        self.sidebar = tk.Frame(self.main_container, width=265, padx=12, pady=14)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False)

        self.brand_lbl = tk.Label(
            self.sidebar,
            text="✦ Herocles Project AI",
            font=("Segoe UI", 13, "bold"),
            anchor="w",
        )
        self.brand_lbl.pack(fill=tk.X, pady=(0, 12))

        self.sidebar_actions = tk.Frame(self.sidebar)
        self.sidebar_actions.pack(fill=tk.X, pady=(0, 14))

        self.btn_new = tk.Button(
            self.sidebar_actions,
            text="+ Nuevo chat",
            font=("Segoe UI", 10, "bold"),
            command=self._new_chat,
            cursor="hand2",
            pady=6,
        )
        self.btn_new.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.btn_delete = tk.Button(
            self.sidebar_actions,
            text="🗑",
            font=("Segoe UI", 10, "bold"),
            width=3,
            command=self._delete_selected_chat,
            cursor="hand2",
            pady=6,
        )
        self.btn_delete.pack(side=tk.RIGHT)

        self.btn_workspace = tk.Button(
            self.sidebar,
            text="🖥️ Abrir Escritorio",
            font=("Segoe UI", 9, "bold"),
            command=self._open_workspace,
            cursor="hand2",
            pady=5,
        )
        self.btn_workspace.pack(fill=tk.X, pady=(0, 12))

        self.hist_lbl = tk.Label(
            self.sidebar,
            text="RECIENTES",
            font=("Segoe UI", 8, "bold"),
            anchor="w",
        )
        self.hist_lbl.pack(fill=tk.X, pady=(0, 6))

        self.chat_listbox = tk.Listbox(
            self.sidebar,
            font=("Segoe UI", 10),
            activestyle="none",
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.chat_listbox.pack(fill=tk.BOTH, expand=True)
        self.chat_listbox.bind("<<ListboxSelect>>", self._on_select_chat)

        self.custom_box = tk.Frame(self.sidebar, pady=8)
        self.custom_box.pack(fill=tk.X, side=tk.BOTTOM)

        self.theme_lbl = tk.Label(self.custom_box, text="Apariencia y Marco", font=("Segoe UI", 9, "bold"), anchor="w")
        self.theme_lbl.pack(fill=tk.X, pady=(0, 6))

        self.theme_var = tk.StringVar(value=self.theme_name)
        self.theme_combo = ttk.Combobox(
            self.custom_box,
            textvariable=self.theme_var,
            values=list(THEMES.keys()),
            state="readonly",
            font=("Segoe UI", 9),
        )
        self.theme_combo.pack(fill=tk.X, pady=(0, 6))
        self.theme_combo.bind("<<ComboboxSelected>>", self._on_theme_selected)

        self.btn_color = tk.Button(
            self.custom_box,
            text="🎨 Elegir color de marco / acento",
            font=("Segoe UI", 9),
            command=self._pick_accent_color,
            cursor="hand2",
            pady=5,
        )
        self.btn_color.pack(fill=tk.X)

        self.chat_column = tk.Frame(self.main_container)
        self.chat_column.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.header_bar = tk.Frame(self.chat_column, padx=20, pady=10)
        self.header_bar.pack(fill=tk.X)

        self.chat_title_lbl = tk.Label(
            self.header_bar,
            text=self.chat_title,
            font=("Segoe UI", 11, "bold"),
            anchor="w",
        )
        self.chat_title_lbl.pack(side=tk.LEFT)

        self.model_var = tk.StringVar(value=self.model)
        self.model_entry = tk.Entry(
            self.header_bar,
            textvariable=self.model_var,
            width=13,
            font=("Consolas", 9),
            justify="center",
        )
        self.model_entry.pack(side=tk.RIGHT, padx=(6, 0))
        self.model_entry.bind("<Return>", self._on_model_change)

        self.model_lbl = tk.Label(self.header_bar, text="Modelo:", font=("Segoe UI", 9))
        self.model_lbl.pack(side=tk.RIGHT, padx=(8, 3))

        self.profile_var = tk.StringVar(value=self.profile_name)
        self.profile_combo = ttk.Combobox(
            self.header_bar,
            textvariable=self.profile_var,
            values=list(PROFILES.keys()),
            state="readonly",
            width=14,
            font=("Segoe UI", 9),
        )
        self.profile_combo.pack(side=tk.RIGHT, padx=(6, 4))
        self.profile_combo.bind("<<ComboboxSelected>>", self._on_profile_selected)

        self.btn_copy_code = tk.Button(
            self.header_bar,
            text="📋 Copiar código",
            font=("Segoe UI", 9, "bold"),
            command=self._copy_last_code,
            cursor="hand2",
            padx=7,
            pady=3,
        )
        self.btn_copy_code.pack(side=tk.RIGHT, padx=(6, 0))

        self.pc_check = tk.Checkbutton(
            self.header_bar,
            text="💻 PC",
            variable=self.pc_tools_enabled,
            command=self._on_pc_toggle,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.pc_check.pack(side=tk.RIGHT, padx=(4, 0))

        self.web_check = tk.Checkbutton(
            self.header_bar,
            text="🌐 Internet",
            variable=self.web_enabled,
            command=self._save_config,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.web_check.pack(side=tk.RIGHT)

        self.chat_area = scrolledtext.ScrolledText(
            self.chat_column,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            padx=28,
            pady=18,
            bd=0,
            highlightthickness=0,
            state=tk.DISABLED,
        )
        self.chat_area.pack(fill=tk.BOTH, expand=True)

        self.input_wrapper = tk.Frame(self.chat_column, padx=24, pady=14)
        self.input_wrapper.pack(fill=tk.X)

        self.input_card = tk.Frame(self.input_wrapper, padx=14, pady=10, highlightthickness=2)
        self.input_card.pack(fill=tk.X)

        self.attachments_bar = tk.Frame(self.input_card)
        self.attachments_bar.pack(fill=tk.X)

        self.input_text = tk.Text(
            self.input_card,
            height=2,
            wrap=tk.WORD,
            font=("Segoe UI", 11),
            bd=0,
            highlightthickness=0,
        )
        self.input_text.pack(fill=tk.X, pady=(6, 6))
        self.input_text.bind("<Return>", self._handle_enter)

        self.bottom_actions = tk.Frame(self.input_card)
        self.bottom_actions.pack(fill=tk.X)

        self.btn_attach = tk.Button(
            self.bottom_actions,
            text="📎 Archivo",
            font=("Segoe UI", 9, "bold"),
            command=self._stage_file,
            cursor="hand2",
            relief=tk.FLAT,
            padx=8,
            pady=3,
        )
        self.btn_attach.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_attach_folder = tk.Button(
            self.bottom_actions,
            text="📁 Carpeta",
            font=("Segoe UI", 9, "bold"),
            command=self._stage_folder,
            cursor="hand2",
            relief=tk.FLAT,
            padx=8,
            pady=3,
        )
        self.btn_attach_folder.pack(side=tk.LEFT)

        self.btn_send = tk.Button(
            self.bottom_actions,
            text="↑",
            font=("Segoe UI", 11, "bold"),
            width=3,
            command=self._send_message,
            cursor="hand2",
        )
        self.btn_send.pack(side=tk.RIGHT)

    def _apply_theme(self):
        t = self.theme
        self.root.configure(bg=t["border"])
        self.frame_border.configure(bg=t["border"])
        self.main_container.configure(bg=t["bg"])

        self.sidebar.configure(bg=t["sidebar"])
        self.sidebar_actions.configure(bg=t["sidebar"])
        self.brand_lbl.configure(bg=t["sidebar"], fg=t["text"])
        self.btn_new.configure(bg=t["accent"], fg="#ffffff", relief=tk.FLAT)
        self.btn_delete.configure(bg=t["card"], fg=t["text"], relief=tk.FLAT)
        self.btn_workspace.configure(bg=t["card"], fg=t["text"], relief=tk.FLAT)
        self.hist_lbl.configure(bg=t["sidebar"], fg=t["muted"])
        self.chat_listbox.configure(
            bg=t["sidebar"],
            fg=t["text"],
            selectbackground=t["card"],
            selectforeground=t["accent"],
        )
        self.custom_box.configure(bg=t["sidebar"])
        self.theme_lbl.configure(bg=t["sidebar"], fg=t["muted"])
        self.btn_color.configure(bg=t["card"], fg=t["text"], relief=tk.FLAT)

        self.chat_column.configure(bg=t["bg"])
        self.header_bar.configure(bg=t["bg"])
        self.chat_title_lbl.configure(bg=t["bg"], fg=t["text"])
        self.model_lbl.configure(bg=t["bg"], fg=t["muted"])
        self.model_entry.configure(bg=t["card"], fg=t["text"], insertbackground=t["accent"], relief=tk.FLAT)
        self.btn_copy_code.configure(bg=t["card"], fg=t["text"], relief=tk.FLAT)
        for chk in (self.pc_check, self.web_check):
            chk.configure(
                bg=t["bg"],
                fg=t["accent"],
                selectcolor=t["card"],
                activebackground=t["bg"],
                activeforeground=t["accent"],
            )

        self.chat_area.configure(bg=t["bg"], fg=t["text"], insertbackground=t["accent"])
        self.chat_area.tag_configure("user_badge", foreground=t["accent"], font=("Segoe UI", 10, "bold"))
        self.chat_area.tag_configure(
            "user_msg",
            foreground=t["text"],
            background=t["user_bubble"],
            font=("Segoe UI", 11),
            lmargin1=10,
            lmargin2=10,
            rmargin=10,
        )
        self.chat_area.tag_configure("ai_badge", foreground=t["accent"], font=("Segoe UI", 10, "bold"))
        self.chat_area.tag_configure("ai_msg", foreground=t["text"], font=("Segoe UI", 11), spacing3=4)
        self.chat_area.tag_configure(
            "code_block",
            foreground="#a6e3a1",
            background=t["code_bg"],
            font=("Consolas", 10),
            lmargin1=16,
            lmargin2=16,
            rmargin=16,
        )
        self.chat_area.tag_configure("status_msg", foreground=t["muted"], font=("Segoe UI", 9, "italic"))

        self.input_wrapper.configure(bg=t["bg"])
        self.input_card.configure(bg=t["card"], highlightbackground=t["border"], highlightcolor=t["border"])
        self.attachments_bar.configure(bg=t["card"])
        self.input_text.configure(bg=t["card"], fg=t["text"], insertbackground=t["accent"])
        self.bottom_actions.configure(bg=t["card"])
        for b in (self.btn_attach, self.btn_attach_folder):
            b.configure(bg=t["user_bubble"], fg=t["text"], activebackground=t["user_bubble"], activeforeground=t["accent"])
        self.btn_send.configure(bg=t["accent"], fg="#ffffff", relief=tk.FLAT)
        self._render_staged_previews()

    def _render_staged_previews(self):
        for w in self.attachments_bar.winfo_children():
            w.destroy()
        self._thumb_refs.clear()
        if not self.staged_targets:
            return

        t = self.theme
        for idx, p in enumerate(self.staged_targets):
            kind, label_txt = classify_target(p)
            card = tk.Frame(self.attachments_bar, bg=t["user_bubble"], padx=8, pady=6, highlightthickness=1, highlightbackground=t["border"])
            card.pack(side=tk.LEFT, padx=(0, 8), pady=(0, 4))

            if kind == "image" and HAS_PIL:
                try:
                    im = Image.open(p)
                    im.thumbnail((76, 76))
                    photo = ImageTk.PhotoImage(im)
                    self._thumb_refs.append(photo)
                    img_lbl = tk.Label(card, image=photo, bg=t["user_bubble"])
                    img_lbl.pack(side=tk.LEFT, padx=(0, 8))
                except Exception:
                    tk.Label(card, text="🖼️", bg=t["user_bubble"], fg=t["text"], font=("Segoe UI", 16)).pack(side=tk.LEFT, padx=(0, 6))

            info_col = tk.Frame(card, bg=t["user_bubble"])
            info_col.pack(side=tk.LEFT)
            tk.Label(info_col, text=label_txt, bg=t["user_bubble"], fg=t["text"], font=("Segoe UI", 9, "bold"), anchor="w").pack(anchor="w")

            try:
                sz_txt = "Carpeta" if p.is_dir() else format_size(p.stat().st_size)
            except Exception:
                sz_txt = ""
            tk.Label(info_col, text=f"{sz_txt} • {p}", bg=t["user_bubble"], fg=t["muted"], font=("Segoe UI", 8), anchor="w").pack(anchor="w")

            rm_btn = tk.Button(
                card,
                text="✕",
                bg=t["user_bubble"],
                fg=t["accent"],
                relief=tk.FLAT,
                font=("Segoe UI", 9, "bold"),
                command=lambda i=idx: self._remove_staged_target(i),
                cursor="hand2",
            )
            rm_btn.pack(side=tk.LEFT, padx=(8, 0), anchor="n")

    def _stage_file(self):
        fpath = filedialog.askopenfilename(title="Seleccionar archivo de cualquier tamaño")
        if not fpath:
            return
        p = Path(fpath).resolve()
        if p not in self.staged_targets:
            self.staged_targets.append(p)
        self._render_staged_previews()

    def _stage_folder(self):
        dpath = filedialog.askdirectory(title="Seleccionar carpeta para inspeccionar")
        if not dpath:
            return
        p = Path(dpath).resolve()
        if p not in self.staged_targets:
            self.staged_targets.append(p)
        self._render_staged_previews()

    def _remove_staged_target(self, index: int):
        if 0 <= index < len(self.staged_targets):
            self.staged_targets.pop(index)
            self._render_staged_previews()

    def _open_workspace(self):
        try:
            if platform.system() == "Windows":
                os.startfile(DESKTOP_DIR)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", str(DESKTOP_DIR)])
            else:
                subprocess.Popen(["xdg-open", str(DESKTOP_DIR)])
        except Exception as exc:
            self._insert_status(f"No se pudo abrir el Escritorio: {exc}")

    def _on_pc_toggle(self):
        if self.messages and self.messages[0].get("role") == "system":
            self.messages[0]["content"] = self._current_system_prompt()
        self._save_config()
        state = "activadas" if self.pc_tools_enabled.get() else "desactivadas"
        self._insert_status(f"Herramientas de PC {state}.")

    def _on_theme_selected(self, _event=None):
        chosen = self.theme_var.get()
        if chosen in THEMES:
            self.theme_name = chosen
            self.theme = THEMES[chosen].copy()
            self._apply_theme()
            self._save_config()

    def _pick_accent_color(self):
        color = colorchooser.askcolor(title="Elige color para el marco y acento", initialcolor=self.theme["border"])
        if color and color[1]:
            self.theme["border"] = color[1]
            self.theme["accent"] = color[1]
            self._apply_theme()
            self._save_config()

    def _on_profile_selected(self, _event=None):
        chosen = self.profile_var.get()
        if chosen in PROFILES:
            self.profile_name = chosen
            if self.messages and self.messages[0].get("role") == "system":
                self.messages[0]["content"] = self._current_system_prompt()
            self._save_config()
            self._insert_status(f"Modo cambiado a: {self.profile_name}")

    def _on_model_change(self, _event=None):
        new_model = self.model_var.get().strip()
        if new_model:
            self.model = new_model
            self._save_config()
            self._insert_status(f"Modelo cambiado a: {self.model}")
            threading.Thread(target=self._warmup_model, daemon=True).start()

    def _extract_last_code_block(self) -> str | None:
        for msg in reversed(self.messages):
            if msg.get("role") == "assistant":
                blocks = re.findall(r"```(?:[a-zA-Z0-9_+-]+)?\n([\s\S]*?)```", msg.get("content", ""))
                if blocks:
                    return blocks[-1].strip()
        return None

    def _copy_last_code(self):
        code = self._extract_last_code_block()
        if not code:
            self._insert_status("No se encontró ningún bloque de código en las respuestas actuales.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(code)
        self.root.update()
        self._insert_status("Último bloque de código copiado al portapapeles.")

    def _handle_enter(self, event):
        if event.state & 0x1:
            return
        self._send_message()
        return "break"

    def _render_welcome(self):
        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.delete("1.0", tk.END)
        web_state = "activo" if (HAS_DDGS and self.web_enabled.get()) else "apagado"
        pc_state = "activo" if self.pc_tools_enabled.get() else "apagado"
        self.chat_area.insert(
            tk.END,
            f"✦ Bienvenido a Herocles Project AI\n"
            f"Modelo: {self.model}  •  Modo: {self.profile_name}  •  Internet: {web_state}  •  PC: {pc_state}\n"
            f"Los archivos creados van al Escritorio: {DESKTOP_DIR}\n\n",
            "status_msg",
        )
        self.chat_area.configure(state=tk.DISABLED)

    def _insert_status(self, text: str):
        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.insert(tk.END, f"{text}\n\n", "status_msg")
        self.chat_area.see(tk.END)
        self.chat_area.configure(state=tk.DISABLED)

    def _render_formatted_text(self, text: str):
        parts = re.split(r"(```[\s\S]*?```)", text)
        for part in parts:
            if part.startswith("```") and part.endswith("```"):
                clean_code = re.sub(r"^```[a-zA-Z0-9_+-]*\n?", "", part)
                clean_code = re.sub(r"\n?```$", "", clean_code).strip()
                self.chat_area.insert(tk.END, f"\n{clean_code}\n\n", "code_block")
            else:
                self.chat_area.insert(tk.END, part, "ai_msg")

    def _refresh_chat_list(self):
        self.chat_files = sorted(CHATS_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        self.chat_listbox.delete(0, tk.END)
        for path in self.chat_files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                title = data.get("title", path.stem)
            except Exception:
                title = path.stem
            self.chat_listbox.insert(tk.END, f"  {title[:28]}")

    def _save_chat(self):
        path = CHATS_DIR / f"{self.chat_id}.json"
        payload = {
            "id": self.chat_id,
            "title": self.chat_title,
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "model": self.model,
            "messages": self.messages,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self._refresh_chat_list()

    def _new_chat(self):
        self.chat_id = f"chat_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.chat_title = "Nueva conversación"
        self.chat_title_lbl.configure(text=self.chat_title)
        self.messages = [{"role": "system", "content": self._current_system_prompt()}]
        self._render_welcome()

    def _delete_selected_chat(self):
        sel = self.chat_listbox.curselection()
        if not sel:
            self._insert_status("Selecciona una conversación en la barra lateral para eliminarla.")
            return
        path = self.chat_files[sel[0]]
        deleted_id = path.stem
        try:
            path.unlink(missing_ok=True)
        except Exception as exc:
            self._insert_status(f"No se pudo eliminar el chat: {exc}")
            return
        self._refresh_chat_list()
        if self.chat_id == deleted_id:
            self._new_chat()
        self._insert_status(f"Conversación eliminada: {deleted_id}")

    def _on_select_chat(self, _event=None):
        sel = self.chat_listbox.curselection()
        if not sel or sel[0] >= len(self.chat_files):
            return
        path = self.chat_files[sel[0]]
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        self.chat_id = data.get("id", path.stem)
        self.chat_title = data.get("title", path.stem)
        self.chat_title_lbl.configure(text=self.chat_title)
        self.messages = data.get("messages", [{"role": "system", "content": self._current_system_prompt()}])

        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.delete("1.0", tk.END)
        for msg in self.messages:
            if msg["role"] == "user":
                self.chat_area.insert(tk.END, "Tú\n", "user_badge")
                self.chat_area.insert(tk.END, f"{msg['content']}\n\n", "user_msg")
            elif msg["role"] == "assistant":
                self.chat_area.insert(tk.END, "✦ Herocles Project AI\n", "ai_badge")
                self._render_formatted_text(msg["content"])
                self.chat_area.insert(tk.END, "\n\n", "ai_msg")
        self.chat_area.see(tk.END)
        self.chat_area.configure(state=tk.DISABLED)

    def _ask_confirmation_main(self, title: str, detail: str) -> bool:
        result = {"ok": False}
        done = threading.Event()

        def _prompt():
            result["ok"] = messagebox.askyesno(title, detail, parent=self.root)
            done.set()

        self.root.after(0, _prompt)
        done.wait()
        return result["ok"]

    def _run_single_action(self, raw_cmd: str) -> str:
        parts = [p.strip() for p in raw_cmd.split("|")]
        action = parts[0].upper()

        if action == "INFO_PC":
            return f"[INFO_PC]\n{get_pc_info()}"

        if action == "CAPTURA":
            return f"[CAPTURA]\n{take_screenshot()}"

        if action == "LISTAR":
            target = resolve_any_path(parts[1] if len(parts) > 1 else "")
            return inspect_target_deep(target)

        if action == "LEER":
            if len(parts) < 2:
                return ""
            target = resolve_any_path(parts[1])
            return inspect_target_deep(target)

        if action == "CREAR_ARCHIVO":
            if len(parts) < 3:
                return ""
            target = resolve_desktop_path(parts[1])
            content = "|".join(parts[2:]).replace("\\n", "\n")
            approved = self._ask_confirmation_main(
                "Confirmar creación de archivo en el Escritorio",
                f"¿Crear este archivo en tu Escritorio?\n\n{target}",
            )
            if approved:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                return f"[CREAR_ARCHIVO] Creado en el Escritorio: {target}"
            return f"[CREAR_ARCHIVO] Cancelado por el usuario: {target}"

        if action == "MOVER_ARCHIVO":
            if len(parts) < 3:
                return ""
            src = resolve_any_path(parts[1])
            dst_raw = resolve_any_path(parts[2])
            dst = (dst_raw / src.name) if dst_raw.is_dir() else dst_raw
            approved = self._ask_confirmation_main(
                "Confirmar mover archivo",
                f"¿Mover este elemento?\n\nOrigen: {src}\nDestino: {dst}",
            )
            if approved:
                if not src.exists():
                    return f"[MOVER_ARCHIVO] No existe el origen: {src}"
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                return f"[MOVER_ARCHIVO] Movido a: {dst}"
            return f"[MOVER_ARCHIVO] Cancelado por el usuario: {src}"

        if action == "EJECUTAR":
            if len(parts) < 2:
                return ""
            cmd_str = "|".join(parts[1:])
            approved = self._ask_confirmation_main(
                "Confirmar comando en el PC",
                f"¿Ejecutar este comando en tu terminal local?\n\n{cmd_str}",
            )
            if approved:
                try:
                    proc = subprocess.run(
                        cmd_str,
                        shell=True,
                        cwd=str(DESKTOP_DIR),
                        capture_output=True,
                        text=True,
                        timeout=25,
                    )
                    combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                    return f"[EJECUTAR: {cmd_str}]\n{combined.strip()[:2500] or '(sin salida)'}"
                except Exception as exc:
                    return f"[EJECUTAR] Error: {exc}"
            return f"[EJECUTAR] Cancelado por el usuario: {cmd_str}"

        return ""

    def _execute_pc_actions(self, reply_text: str, user_prompt: str = "") -> str:
        if not self.pc_tools_enabled.get():
            return ""
        matches = re.findall(r"\[ACCION:\s*(.+?)\]", reply_text, flags=re.DOTALL)
        if not matches:
            fallback_cmds = extract_fallback_actions(user_prompt)
            if not fallback_cmds:
                return ""
            outputs = [self._run_single_action(cmd) for cmd in fallback_cmds]
            return "\n\n".join(o for o in outputs if o)

        outputs = [self._run_single_action(raw_cmd) for raw_cmd in matches]
        return "\n\n".join(o for o in outputs if o)

    def _send_message(self):
        prompt = self.input_text.get("1.0", tk.END).strip()
        attached = list(self.staged_targets)
        if not prompt and not attached:
            return

        self.input_text.delete("1.0", tk.END)
        self.staged_targets.clear()
        self._render_staged_previews()

        effective_prompt = prompt or "Revisa e investiga este elemento adjunto."
        if self.chat_title == "Nueva conversación":
            base_title = prompt or attached[0].name
            self.chat_title = base_title[:34] + ("..." if len(base_title) > 34 else "")
            self.chat_title_lbl.configure(text=self.chat_title)

        attach_summary = ""
        if attached:
            lines = ["[Elementos enviados por ruta]"]
            for p in attached:
                _, badge = classify_target(p)
                try:
                    sz = "Carpeta" if p.is_dir() else format_size(p.stat().st_size)
                except Exception:
                    sz = ""
                lines.append(f"- {badge} ({sz}) -> Ruta: {p}")
            attach_summary = "\n".join(lines)

        display_user_text = f"{attach_summary}\n{effective_prompt}".strip() if attach_summary else effective_prompt
        self.messages.append({"role": "user", "content": display_user_text})
        do_web = bool(self.web_enabled.get()) and should_search_web(effective_prompt)

        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.insert(tk.END, "Tú\n", "user_badge")
        self.chat_area.insert(tk.END, f"{display_user_text}\n\n", "user_msg")
        self.chat_area.insert(tk.END, "✦ Herocles Project AI\n", "ai_badge")
        if attached:
            self.chat_area.insert(tk.END, "[Investigando ruta(s) seleccionada(s)...]\n", "status_msg")
        if do_web:
            self.chat_area.insert(tk.END, "[Buscando en internet...]\n", "status_msg")
        self.chat_area.see(tk.END)
        self.chat_area.configure(state=tk.DISABLED)

        self.btn_send.configure(state=tk.DISABLED)
        threading.Thread(target=self._worker, args=(effective_prompt, attached, do_web), daemon=True).start()

    def _call_ollama_stream(self, api_messages: list, cfg: dict) -> str:
        payload = {
            "model": self.model,
            "messages": api_messages,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "temperature": cfg["temperature"],
                "num_ctx": cfg["num_ctx"],
                "num_predict": cfg["num_predict"],
            },
        }
        full_reply = ""
        with requests.post(OLLAMA_URL, json=payload, stream=True, timeout=180) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                data = json.loads(line)
                piece = data.get("message", {}).get("content", "")
                if piece:
                    full_reply += piece
                    self.root.after(0, self._queue_piece, piece)
        return full_reply

    def _worker(self, prompt: str, attached: list[Path], do_web: bool):
        cfg = PROFILES.get(self.profile_name, PROFILES["Rápido"])
        keep_turns = 6 if self.profile_name == "Rápido" else 12
        api_messages = [m.copy() for m in self.messages[-keep_turns:]]
        sys_prompt = self._current_system_prompt()
        if not api_messages or api_messages[0].get("role") != "system":
            api_messages.insert(0, {"role": "system", "content": sys_prompt})
        else:
            api_messages[0]["content"] = sys_prompt

        if attached:
            reports = [inspect_target_deep(p, query_hint=prompt) for p in attached]
            self.root.after(0, self._insert_status, f"Inspección completada para {len(attached)} elemento(s).")
            api_messages.insert(
                1,
                {
                    "role": "system",
                    "content": (
                        "Se inspeccionaron los siguientes elementos directamente desde su ruta en el disco:\n\n"
                        + "\n\n".join(reports)
                    ),
                },
            )

        if do_web:
            web_context, status_note = fetch_web_info(prompt)
            self.root.after(0, self._insert_status, status_note)
            if web_context:
                today = datetime.now().strftime("%Y-%m-%d")
                api_messages.insert(
                    1,
                    {
                        "role": "system",
                        "content": (
                            f"Fecha actual del sistema: {today}. Responde usando estos datos web "
                            f"si son relevantes y no inventes cifras ni fechas:\n\n{web_context}"
                        ),
                    },
                )

        try:
            full_reply = self._call_ollama_stream(api_messages, cfg)
            tool_output = self._execute_pc_actions(full_reply, user_prompt=prompt)
            if tool_output:
                self.root.after(0, self._insert_status, tool_output)
                followup_messages = api_messages + [
                    {"role": "assistant", "content": full_reply},
                    {
                        "role": "system",
                        "content": f"Resultado real de herramientas ejecutadas en el PC:\n{tool_output}\nResume claramente lo realizado.",
                    },
                ]
                self.root.after(0, self._queue_piece, "\n\n")
                extra = self._call_ollama_stream(followup_messages, cfg)
                full_reply = f"{full_reply}\n\n{extra}".strip()

            self.messages.append({"role": "assistant", "content": full_reply})
            self.root.after(0, self._finish_turn, True, "")
        except Exception as exc:
            self.root.after(0, self._finish_turn, False, str(exc))

    def _queue_piece(self, piece: str):
        self._pending_chunks.append(piece)
        if not self._flush_scheduled:
            self._flush_scheduled = True
            self.root.after(35, self._flush_chunks)

    def _flush_chunks(self):
        self._flush_scheduled = False
        if not self._pending_chunks:
            return
        batch = "".join(self._pending_chunks)
        self._pending_chunks.clear()
        self.chat_area.configure(state=tk.NORMAL)
        self.chat_area.insert(tk.END, batch, "ai_msg")
        self.chat_area.see(tk.END)
        self.chat_area.configure(state=tk.DISABLED)

    def _finish_turn(self, ok: bool, err: str):
        self._flush_chunks()
        self.chat_area.configure(state=tk.NORMAL)
        if not ok:
            self.chat_area.insert(tk.END, f"\n[Error: {err}]", "status_msg")
        self.chat_area.insert(tk.END, "\n\n", "ai_msg")
        self.chat_area.see(tk.END)
        self.chat_area.configure(state=tk.DISABLED)
        self.btn_send.configure(state=tk.NORMAL)
        if ok:
            self._save_chat()


if __name__ == "__main__":
    root = tk.Tk()
    HeroclesClaudeUI(root)
    root.mainloop()