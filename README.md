# Ghost Agent

> A TUI-based agentic LLM harness built for [iSH](https://ish.app/) on iOS —  
> and any Alpine Linux / musl environment.

```
┌─────────────────────────────────────────────────────────┐
│  GHOST AGENT  [ollama/gemma3:1b]                        │
├─────────────────────────────────────────────────────────┤
│                                                         │
│  ────────────────────────────────────────────────────   │
│  [09:14:22] You                                         │
│    Install ripgrep using apk                            │
│  ────────────────────────────────────────────────────   │
│  [09:14:22] Ghost                                       │
│  ⚙ shell({"command":"apk add ripgrep"}) → ...          │
│  Done! ripgrep is installed. You can use it with `rg`.  │
│                                                         │
├─────────────────────────────────────────────────────────┤
│  > _                                                    │
├─────────────────────────────────────────────────────────┤
│  ollama/gemma3:1b | tools:ON | turns:1 | F1=help        │
└─────────────────────────────────────────────────────────┘
```

## Features

- **Pure curses TUI** — no heavy dependencies; works in iSH's 32-bit Alpine environment
- **Zero external Python dependencies** — only stdlib (`curses`, `urllib`, `json`, `subprocess`)
- **Multi-provider** — OpenAI, Ollama (local), llama.cpp server, OpenRouter, LM Studio, or any OpenAI-compatible endpoint
- **Gemma support** — via Ollama (`gemma3:1b`, `gemma3:4b`) or OpenRouter (`google/gemma-3-12b-it:free`)
- **Fully offline** — point at a local Ollama or llama.cpp server, no internet needed
- **Agentic tool loop** — ReAct-style tool use: shell, file read/write, HTTP fetch, web search, notes
- **Session persistence** — save and restore conversation history
- **Slash commands** — `/provider`, `/model`, `/tools`, `/save`, `/load`, `/clear`, `/help`

---

## Quick Start — iSH on iOS

### 1. Install iSH

Get [iSH Shell](https://apps.apple.com/app/ish-shell/id1436902243) from the App Store (free).

### 2. Bootstrap Alpine

Open iSH and run:

```sh
apk update && apk upgrade
apk add python3 py3-pip git curl
```

> **Note:** Everything is slow on iSH — this is normal. Python startup takes ~3s on older devices.

### 3. Clone Ghost Agent

```sh
cd ~
git clone https://github.com/YOUR_USERNAME/ghost-agent.git
cd ghost-agent
```

Or if you transferred the files via Files app:

```sh
cd /path/to/ghost-agent
```

### 4. Install

```sh
sh install.sh
```

This runs `pip3 install -e .` — no compilation, no binary extensions.

### 5. Configure a provider

#### Option A — Ollama (local, fully offline)

You need [Ollama](https://ollama.com) running on a Mac/PC on the same WiFi network.

```sh
# On your Mac/PC:
OLLAMA_HOST=0.0.0.0:11434 ollama serve
ollama pull gemma3:1b    # small, fast

# In iSH — tell Ghost where Ollama lives:
ghost --set-key ollama ollama
ghost --set-model ollama gemma3:1b
```

Edit `~/.config/ghost-agent/config.json` and change the `ollama` base_url to your Mac's IP:

```json
"ollama": {
    "type": "openai_compatible",
    "base_url": "http://192.168.1.100:11434/v1",
    "api_key": "ollama",
    "model": "gemma3:1b"
}
```

Then launch with:

```sh
ghost --provider ollama
```

#### Option B — OpenAI

```sh
ghost --set-key openai sk-YOUR_KEY_HERE
ghost --set-model openai gpt-4o-mini
ghost
```

#### Option C — OpenRouter (free tier includes Gemma)

```sh
ghost --set-key openrouter sk-or-YOUR_KEY_HERE
# Default model is google/gemma-3-12b-it:free
ghost --provider openrouter
```

Get a free key at [openrouter.ai](https://openrouter.ai).

#### Option D — llama.cpp server (local)

Run `llama-server` on your Mac/PC:

```sh
# Mac/PC:
llama-server -m gemma-3-4b-it-q4_k_m.gguf --port 8080 --host 0.0.0.0
```

In iSH, edit `~/.config/ghost-agent/config.json`:

```json
"llamacpp": {
    "base_url": "http://192.168.1.100:8080/v1",
    "model": "local"
}
```

```sh
ghost --provider llamacpp
```

---

## Key Bindings

| Key | Action |
|-----|--------|
| `Ctrl-J` | Send message |
| `Enter` | New line in input |
| `Ctrl-C` | Cancel running generation |
| `Ctrl-L` | Clear conversation |
| `Ctrl-P` | Show provider list |
| `Ctrl-T` | Toggle tools on/off |
| `Ctrl-S` | Save session |
| `Ctrl-Q` | Quit |
| `PgUp` / `PgDn` | Scroll conversation |
| `↑` / `↓` (empty input) | Scroll conversation |
| `F1` | Help overlay |

---

## Slash Commands

Type these in the input field and press `Ctrl-J`:

| Command | Description |
|---------|-------------|
| `/help` | Toggle help overlay |
| `/clear` | Clear conversation history |
| `/provider` | List providers |
| `/provider <name>` | Switch to named provider |
| `/model <name>` | Change model for current provider |
| `/tools` | Toggle tool use on/off |
| `/save` | Save session to disk |
| `/sessions` | List saved sessions |
| `/load <n>` | Load session by number |
| `/config` | Show config file path |
| `/quit` | Quit |

---

## Built-in Tools

The agent can autonomously use these tools when tools are enabled:

| Tool | Description |
|------|-------------|
| `shell` | Run any shell command (60s timeout) |
| `read_file` | Read file contents (up to 32 KB) |
| `write_file` | Write or append to a file |
| `list_dir` | List directory contents |
| `http_get` | Fetch a URL (no API key) |
| `web_search` | DuckDuckGo search (no API key) |
| `note` | Save/get/list/delete persistent notes |

Tools run as your user — the same permissions as the shell.

---

## Configuration

Config file lives at `~/.config/ghost-agent/config.json`.

View path:
```sh
ghost config
```

Full structure:

```json
{
  "default_provider": "ollama",
  "providers": {
    "openai": {
      "type": "openai_compatible",
      "base_url": "https://api.openai.com/v1",
      "api_key": "sk-...",
      "model": "gpt-4o-mini",
      "max_tokens": 4096
    },
    "ollama": {
      "type": "openai_compatible",
      "base_url": "http://192.168.1.100:11434/v1",
      "api_key": "ollama",
      "model": "gemma3:1b",
      "max_tokens": 4096
    }
  },
  "agent": {
    "system_prompt": "You are Ghost...",
    "max_iterations": 20,
    "enable_tools": true
  },
  "tui": {
    "theme": "dark",
    "show_token_count": true,
    "wrap_width": 0
  }
}
```

### Environment variables

| Variable | Effect |
|----------|--------|
| `OPENAI_API_KEY` | Override OpenAI key |
| `OPENROUTER_API_KEY` | Override OpenRouter key |
| `GHOST_<PROVIDER>_API_KEY` | Override any provider key |

---

## Project Structure

```
ghost-agent/
├── ghost/
│   ├── __init__.py       # version
│   ├── cli.py            # argparse entry point
│   ├── tui.py            # curses TUI (main loop, input, rendering)
│   ├── agent.py          # agentic ReAct loop
│   ├── llm.py            # LLM provider (OpenAI-compatible HTTP)
│   ├── tools.py          # built-in tools (shell, file, web, notes)
│   ├── config.py         # config load/save/merge
│   └── session_store.py  # session persistence
├── tools/
│   └── __init__.py
├── install.sh            # Alpine/iSH installer
├── setup.py              # pip install
└── README.md
```

---

## Recommended Models for iSH

iSH runs on your iPhone's CPU through x86 emulation. For **local** inference the model runs on a separate machine (Mac/PC) — iSH is just the terminal client.

| Use case | Model | Provider |
|----------|-------|----------|
| Free, no GPU | gemma-3-12b-it | OpenRouter (free tier) |
| Local Mac (M-series) | gemma3:4b or llama3.2:3b | Ollama |
| Lowest latency local | gemma3:1b | Ollama |
| Best quality (paid) | gpt-4o-mini | OpenAI |
| Best quality local | llama3.1:8b | Ollama |

---

## Adding Custom Tools

Create a new function in `ghost/tools.py` using the `@tool` decorator:

```python
@tool({
    "type": "function",
    "function": {
        "name": "my_tool",
        "description": "What this tool does",
        "parameters": {
            "type": "object",
            "properties": {
                "arg": {"type": "string", "description": "..."},
            },
            "required": ["arg"],
        },
    },
})
def tool_my_tool(args: dict) -> str:
    return f"Result: {args['arg']}"
```

The tool is automatically registered and sent to the LLM on every turn.

---

## Troubleshooting

**`python3` not found**
```sh
apk add python3 py3-pip
```

**`ghost` command not found after install**
```sh
export PATH="$PATH:$HOME/.local/bin"
# Add to ~/.profile for persistence
```

**Connection refused to Ollama**
- Make sure Ollama is running with `OLLAMA_HOST=0.0.0.0:11434`
- Verify IP with `ipconfig` on Mac or `ip addr` on Linux
- Both devices must be on the same WiFi network

**TUI looks garbled**
- iSH works best with the built-in terminal font
- Try resizing the iSH window
- Set `TERM=xterm-256color` before running

**Slow startup**
- Normal on iSH — Python on emulated x86 is slow
- First run may take 10–30 seconds

**Tool calls not appearing**
- Check that tools are enabled: `Ctrl-T` or `/tools`
- Some models (small Gemma variants) may not reliably produce tool calls — try a larger model or disable tools with `/tools` for pure chat

---

## License

MIT License — see LICENSE file.

---

## Acknowledgements

Inspired by:
- [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research
- [Odysseus](https://github.com/pewdiepie-archdaemon/odysseus) by pewdiepie-archdaemon
- [Gemini CLI](https://github.com/google-gemini/gemini-cli) by Google
- [iSH](https://github.com/ish-app/ish) by tbodt
