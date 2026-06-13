"""
Built-in tools for the Ghost Agent agentic loop.
Tools follow the OpenAI function-calling schema so they can be sent directly
to any OpenAI-compatible API.

Each tool is:
  - A JSON schema dict (for the API)
  - A Python callable that takes the parsed arguments dict and returns a string
"""
import json
import os
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------

TOOL_REGISTRY: Dict[str, Tuple[Dict, Callable]] = {}


def tool(schema: Dict):
    """Decorator to register a tool function with its JSON schema."""
    def decorator(fn: Callable):
        name = schema["function"]["name"]
        TOOL_REGISTRY[name] = (schema, fn)
        return fn
    return decorator


def get_tool_schemas() -> List[Dict]:
    return [schema for schema, _ in TOOL_REGISTRY.values()]


def call_tool(name: str, arguments: Dict) -> str:
    if name not in TOOL_REGISTRY:
        return f"Error: unknown tool '{name}'"
    _, fn = TOOL_REGISTRY[name]
    try:
        return fn(arguments)
    except Exception as exc:  # noqa: BLE001
        return f"Tool error: {exc}"


# ---------------------------------------------------------------------------
# Shell tool
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "shell",
        "description": (
            "Run a shell command on the device and return stdout+stderr. "
            "Use for file operations, package installs (apk), network checks, etc. "
            "Commands run in a subprocess with a 60-second timeout."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "description": "The shell command to execute (uses /bin/sh).",
                },
                "workdir": {
                    "type": "string",
                    "description": "Optional working directory path.",
                },
            },
            "required": ["command"],
        },
    },
})
def tool_shell(args: Dict) -> str:
    command = args["command"]
    workdir = args.get("workdir") or None
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=60,
            cwd=workdir,
        )
        out = result.stdout + result.stderr
        rc = result.returncode
        if rc != 0:
            return f"[exit {rc}]\n{out.strip()}"
        return out.strip() or "[no output]"
    except subprocess.TimeoutExpired:
        return "[Error: command timed out after 60 seconds]"


# ---------------------------------------------------------------------------
# File read tool
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "read_file",
        "description": "Read the contents of a file and return it as text.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file.",
                },
                "max_bytes": {
                    "type": "integer",
                    "description": "Maximum bytes to read (default 32768).",
                },
            },
            "required": ["path"],
        },
    },
})
def tool_read_file(args: Dict) -> str:
    path = os.path.expanduser(args["path"])
    max_bytes = int(args.get("max_bytes", 32768))
    try:
        with open(path, "rb") as f:
            raw = f.read(max_bytes)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"[binary file, {len(raw)} bytes — use shell to process]"
    except OSError as exc:
        return f"Error: {exc}"


# ---------------------------------------------------------------------------
# File write tool
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "write_file",
        "description": "Write text content to a file, creating parent directories as needed.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Absolute or relative path to the file.",
                },
                "content": {
                    "type": "string",
                    "description": "Text content to write.",
                },
                "append": {
                    "type": "boolean",
                    "description": "If true, append instead of overwrite (default false).",
                },
            },
            "required": ["path", "content"],
        },
    },
})
def tool_write_file(args: Dict) -> str:
    path = os.path.expanduser(args["path"])
    content = args["content"]
    append = bool(args.get("append", False))
    mode = "a" if append else "w"
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, mode, encoding="utf-8") as f:
            f.write(content)
        return f"OK — wrote {len(content)} chars to {path}"
    except OSError as exc:
        return f"Error: {exc}"


# ---------------------------------------------------------------------------
# List directory tool
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "list_dir",
        "description": "List files and directories at a given path.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Directory path (default: current directory).",
                },
            },
            "required": [],
        },
    },
})
def tool_list_dir(args: Dict) -> str:
    path = os.path.expanduser(args.get("path", "."))
    try:
        entries = sorted(os.listdir(path))
        lines = []
        for e in entries:
            full = os.path.join(path, e)
            stat = os.stat(full)
            kind = "d" if os.path.isdir(full) else "f"
            lines.append(f"{kind}  {stat.st_size:>10}  {e}")
        return "\n".join(lines) if lines else "[empty directory]"
    except OSError as exc:
        return f"Error: {exc}"


# ---------------------------------------------------------------------------
# HTTP fetch tool (no external deps — urllib only)
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "http_get",
        "description": (
            "Fetch a URL and return the response body as text. "
            "Useful for downloading files, checking APIs, or reading web pages."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL to fetch.",
                },
                "max_bytes": {
                    "type": "integer",
                    "description": "Max bytes to return (default 16384).",
                },
            },
            "required": ["url"],
        },
    },
})
def tool_http_get(args: Dict) -> str:
    url = args["url"]
    max_bytes = int(args.get("max_bytes", 16384))
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "ghost-agent/0.1"}
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read(max_bytes)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return f"[binary content, {len(raw)} bytes]"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}: {exc.reason}"
    except Exception as exc:
        return f"Error: {exc}"


# ---------------------------------------------------------------------------
# Search tool (uses DuckDuckGo HTML — no API key needed)
# ---------------------------------------------------------------------------

@tool({
    "type": "function",
    "function": {
        "name": "web_search",
        "description": (
            "Search the web using DuckDuckGo and return the top results "
            "(title + URL + snippet). No API key required."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Number of results to return (default 5).",
                },
            },
            "required": ["query"],
        },
    },
})
def tool_web_search(args: Dict) -> str:
    query = args["query"]
    max_results = int(args.get("max_results", 5))
    # DuckDuckGo Lite HTML endpoint — works without JS
    encoded = urllib.parse.quote_plus(query)
    url = f"https://duckduckgo.com/html/?q={encoded}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux i686) AppleWebKit/537.36 Ghost/0.1",
                "Accept": "text/html",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read(65536).decode("utf-8", errors="replace")
    except Exception as exc:
        return f"Search error: {exc}"

    # Minimal HTML extraction — no external parser needed
    import re
    results = []
    # DDG HTML: <a class="result__a" href="...">title</a>
    # and <a class="result__snippet">snippet</a>
    links = re.findall(
        r'<a[^>]+class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
        html,
        re.DOTALL,
    )
    snippets = re.findall(
        r'class="result__snippet"[^>]*>(.*?)</a>',
        html,
        re.DOTALL,
    )
    for i, (href, title_html) in enumerate(links[:max_results]):
        title = re.sub(r"<[^>]+>", "", title_html).strip()
        snippet = ""
        if i < len(snippets):
            snippet = re.sub(r"<[^>]+>", "", snippets[i]).strip()
        # DDG wraps real URL in /l/?kh=-1&uddg=<encoded>
        real_url = href
        m = re.search(r"uddg=([^&]+)", href)
        if m:
            real_url = urllib.parse.unquote(m.group(1))
        results.append(f"{i+1}. {title}\n   {real_url}\n   {snippet}")

    return "\n\n".join(results) if results else "No results found."


# ---------------------------------------------------------------------------
# Notes / memory tool (simple flat-file notes in ~/.config/ghost-agent/notes/)
# ---------------------------------------------------------------------------

NOTES_DIR = Path.home() / ".config" / "ghost-agent" / "notes"


@tool({
    "type": "function",
    "function": {
        "name": "note",
        "description": (
            "Save, retrieve, or list simple text notes. "
            "Use this to persist information across conversations."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["save", "get", "list", "delete"],
                    "description": "Action to perform.",
                },
                "name": {
                    "type": "string",
                    "description": "Note name (required for save/get/delete).",
                },
                "content": {
                    "type": "string",
                    "description": "Note content (required for save).",
                },
            },
            "required": ["action"],
        },
    },
})
def tool_note(args: Dict) -> str:
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    action = args["action"]
    name = args.get("name", "")

    if action == "list":
        notes = sorted(NOTES_DIR.glob("*.txt"))
        if not notes:
            return "No notes saved."
        return "\n".join(n.stem for n in notes)

    if not name:
        return "Error: 'name' required for this action."

    safe_name = "".join(c for c in name if c.isalnum() or c in "-_ ")
    path = NOTES_DIR / f"{safe_name}.txt"

    if action == "save":
        content = args.get("content", "")
        path.write_text(content, encoding="utf-8")
        return f"Note '{name}' saved."

    if action == "get":
        if not path.exists():
            return f"Note '{name}' not found."
        return path.read_text(encoding="utf-8")

    if action == "delete":
        if path.exists():
            path.unlink()
            return f"Note '{name}' deleted."
        return f"Note '{name}' not found."

    return f"Unknown action: {action}"
