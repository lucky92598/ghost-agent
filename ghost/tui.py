"""
Ghost Agent TUI — curses-based terminal user interface.

Layout:
┌──────────────────────────────────────────┐
│  GHOST AGENT  [provider/model]  [tools]  │  ← header bar
├──────────────────────────────────────────┤
│                                          │
│            conversation log             │  ← scrollable
│                                          │
├──────────────────────────────────────────┤
│  > user input line                       │  ← multi-line input
│    (Ctrl-J to send, Enter for newline)   │
├──────────────────────────────────────────┤
│  status bar                              │  ← bottom
└──────────────────────────────────────────┘

Key bindings:
  Ctrl-J / Ctrl-Enter  Send message
  Ctrl-C               Cancel running generation
  Ctrl-L               Clear conversation
  Ctrl-P               Switch provider
  Ctrl-T               Toggle tools on/off
  Ctrl-S               Save session
  Ctrl-Q               Quit
  PgUp/PgDn            Scroll conversation
  Up/Down (empty input) Scroll conversation
  F1                   Show help
"""

import curses
import curses.ascii
import json
import os
import signal
import textwrap
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

from ghost.agent import AgentSession
from ghost.config import (
    CONFIG_FILE,
    SESSIONS_DIR,
    get_provider_config,
    load_config,
    save_config,
)
from ghost.llm import LLMError, build_provider


# ---------------------------------------------------------------------------
# Colour pairs
# ---------------------------------------------------------------------------
PAIR_HEADER = 1      # header bar
PAIR_STATUS = 2      # status bar
PAIR_USER = 3        # user messages
PAIR_ASSISTANT = 4   # assistant messages
PAIR_TOOL = 5        # tool call output
PAIR_ERROR = 6       # error messages
PAIR_MUTED = 7       # timestamps / labels
PAIR_INPUT = 8       # input area
PAIR_SEPARATOR = 9   # separator lines


def _init_colors() -> None:
    curses.start_color()
    curses.use_default_colors()
    bg = -1  # transparent background

    if curses.COLORS >= 8:
        curses.init_pair(PAIR_HEADER,    curses.COLOR_BLACK,  curses.COLOR_CYAN)
        curses.init_pair(PAIR_STATUS,    curses.COLOR_BLACK,  curses.COLOR_GREEN)
        curses.init_pair(PAIR_USER,      curses.COLOR_CYAN,   bg)
        curses.init_pair(PAIR_ASSISTANT, curses.COLOR_WHITE,  bg)
        curses.init_pair(PAIR_TOOL,      curses.COLOR_YELLOW, bg)
        curses.init_pair(PAIR_ERROR,     curses.COLOR_RED,    bg)
        curses.init_pair(PAIR_MUTED,     curses.COLOR_GREEN,  bg)
        curses.init_pair(PAIR_INPUT,     curses.COLOR_WHITE,  bg)
        curses.init_pair(PAIR_SEPARATOR, curses.COLOR_GREEN,  bg)
    else:
        for i in range(1, 10):
            curses.init_pair(i, curses.COLOR_WHITE, bg)


# ---------------------------------------------------------------------------
# ChatLine — single rendered line in the conversation pane
# ---------------------------------------------------------------------------

class ChatLine:
    __slots__ = ("text", "pair", "bold")

    def __init__(self, text: str, pair: int = PAIR_ASSISTANT, bold: bool = False):
        self.text = text
        self.pair = pair
        self.bold = bold


# ---------------------------------------------------------------------------
# InputBox — multi-line editable input
# ---------------------------------------------------------------------------

class InputBox:
    def __init__(self, max_lines: int = 6):
        self.lines: List[str] = [""]
        self.cursor_row = 0
        self.cursor_col = 0
        self.max_lines = max_lines

    def insert_char(self, ch: str) -> None:
        row = self.cursor_row
        col = self.cursor_col
        line = self.lines[row]
        self.lines[row] = line[:col] + ch + line[col:]
        self.cursor_col += 1

    def backspace(self) -> None:
        row, col = self.cursor_row, self.cursor_col
        if col > 0:
            self.lines[row] = self.lines[row][:col-1] + self.lines[row][col:]
            self.cursor_col -= 1
        elif row > 0:
            prev = self.lines[row - 1]
            curr = self.lines[row]
            self.cursor_col = len(prev)
            self.lines[row - 1] = prev + curr
            del self.lines[row]
            self.cursor_row -= 1

    def newline(self) -> None:
        if len(self.lines) >= self.max_lines:
            return
        row, col = self.cursor_row, self.cursor_col
        current = self.lines[row]
        self.lines[row] = current[:col]
        self.lines.insert(row + 1, current[col:])
        self.cursor_row += 1
        self.cursor_col = 0

    def move_left(self) -> None:
        if self.cursor_col > 0:
            self.cursor_col -= 1
        elif self.cursor_row > 0:
            self.cursor_row -= 1
            self.cursor_col = len(self.lines[self.cursor_row])

    def move_right(self) -> None:
        line = self.lines[self.cursor_row]
        if self.cursor_col < len(line):
            self.cursor_col += 1
        elif self.cursor_row < len(self.lines) - 1:
            self.cursor_row += 1
            self.cursor_col = 0

    def move_up(self) -> None:
        if self.cursor_row > 0:
            self.cursor_row -= 1
            self.cursor_col = min(self.cursor_col, len(self.lines[self.cursor_row]))

    def move_down(self) -> None:
        if self.cursor_row < len(self.lines) - 1:
            self.cursor_row += 1
            self.cursor_col = min(self.cursor_col, len(self.lines[self.cursor_row]))

    def get_text(self) -> str:
        return "\n".join(self.lines).strip()

    def clear(self) -> None:
        self.lines = [""]
        self.cursor_row = 0
        self.cursor_col = 0

    def is_empty(self) -> bool:
        return self.get_text() == ""


# ---------------------------------------------------------------------------
# Main TUI application
# ---------------------------------------------------------------------------

HELP_TEXT = """\
GHOST AGENT — Key Bindings
══════════════════════════
Ctrl-J       Send message
Ctrl-C       Cancel generation
Ctrl-L       Clear conversation
Ctrl-P       Switch provider
Ctrl-T       Toggle tools on/off
Ctrl-S       Save session
Ctrl-Q       Quit
PgUp/PgDn    Scroll conversation
F1           This help

Slash commands (type in input):
  /clear      Clear conversation
  /provider   Switch provider interactively
  /model      Change model for current provider
  /tools      Toggle tools on/off
  /save       Save session to disk
  /sessions   List saved sessions
  /load <n>   Load saved session by number
  /config     Show config file path
  /help       Show this help
  /quit       Quit
"""

HELP_LINES = HELP_TEXT.splitlines()


class GhostTUI:
    def __init__(self, stdscr, config: dict, initial_provider: Optional[str] = None):
        self.stdscr = stdscr
        self.config = config
        self.provider_name = initial_provider or config.get("default_provider", "openai")
        self._build_session()

        self.chat_lines: List[ChatLine] = []
        self.chat_scroll: int = 0   # lines scrolled from bottom
        self.input_box = InputBox()
        self.status_msg: str = ""
        self.status_expire: float = 0.0
        self.generating: bool = False
        self._stop_event = threading.Event()
        self._dirty = threading.Event()
        self._dirty.set()
        self.show_help = False

    # ------------------------------------------------------------------
    # Session / provider management
    # ------------------------------------------------------------------

    def _build_session(self) -> None:
        pc = get_provider_config(self.config, self.provider_name)
        provider = build_provider(pc)
        agent_cfg = self.config.get("agent", {})
        self.session = AgentSession(
            provider=provider,
            system_prompt=agent_cfg.get("system_prompt", "You are Ghost, a helpful AI."),
            max_iterations=int(agent_cfg.get("max_iterations", 20)),
            enable_tools=bool(agent_cfg.get("enable_tools", True)),
        )
        self.model_name = pc.get("model", "?")

    def _switch_provider(self, name: str) -> None:
        old_messages = self.session.messages.copy()
        self.provider_name = name
        self.config["default_provider"] = name
        try:
            self._build_session()
            # Restore conversation history
            self.session.messages = old_messages
            self._set_status(f"Switched to provider: {name} / {self.model_name}")
        except Exception as exc:
            self._set_status(f"Error: {exc}")

    # ------------------------------------------------------------------
    # Chat lines helpers
    # ------------------------------------------------------------------

    def _push_lines(self, text: str, pair: int, prefix: str = "", bold: bool = False) -> None:
        max_w = self._chat_width() - 2
        if max_w < 10:
            max_w = 40
        for raw_line in text.splitlines():
            if not raw_line and not prefix:
                self.chat_lines.append(ChatLine("", pair))
                continue
            wrapped = textwrap.wrap(raw_line, width=max_w, initial_indent=prefix,
                                    subsequent_indent=" " * len(prefix)) or [prefix]
            for wl in wrapped:
                self.chat_lines.append(ChatLine(wl, pair, bold))

    def _push_separator(self) -> None:
        w = self._chat_width() - 2
        self.chat_lines.append(ChatLine("─" * max(w, 4), PAIR_SEPARATOR))

    def _push_timestamp(self, label: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.chat_lines.append(ChatLine(f"  [{ts}] {label}", PAIR_MUTED))

    # ------------------------------------------------------------------
    # Status bar
    # ------------------------------------------------------------------

    def _set_status(self, msg: str, duration: float = 3.0) -> None:
        self.status_msg = msg
        self.status_expire = time.monotonic() + duration
        self._dirty.set()

    def _get_status(self) -> str:
        if self.generating:
            return "  ⟳ Generating... (Ctrl-C to cancel)"
        if time.monotonic() < self.status_expire:
            return f"  {self.status_msg}"
        tools_indicator = "tools:ON" if self.session.enable_tools else "tools:OFF"
        turns = sum(1 for m in self.session.messages if m.role == "user")
        return f"  {self.provider_name}/{self.model_name} | {tools_indicator} | turns:{turns} | F1=help | Ctrl-Q=quit"

    # ------------------------------------------------------------------
    # Layout helpers
    # ------------------------------------------------------------------

    def _dims(self) -> Tuple[int, int]:
        h, w = self.stdscr.getmaxyx()
        return h, w

    def _chat_height(self) -> int:
        h, _ = self._dims()
        return max(h - 6, 3)  # header(1) + input(up to 6) + status(1)

    def _chat_width(self) -> int:
        _, w = self._dims()
        return w

    def _input_start_row(self) -> int:
        return 1 + self._chat_height() + 1  # header + chat + separator

    # ------------------------------------------------------------------
    # Drawing
    # ------------------------------------------------------------------

    def _draw(self) -> None:
        h, w = self._dims()
        self.stdscr.erase()

        # --- Header ---
        header = f" GHOST AGENT  [{self.provider_name}/{self.model_name}]"
        if not self.session.enable_tools:
            header += "  [tools OFF]"
        header_pad = header.ljust(w)[:w]
        try:
            self.stdscr.addstr(0, 0, header_pad, curses.color_pair(PAIR_HEADER) | curses.A_BOLD)
        except curses.error:
            pass

        # --- Chat pane ---
        chat_h = self._chat_height()
        visible_lines = self._visible_chat_lines(chat_h)
        for i, line in enumerate(visible_lines):
            row = 1 + i
            if row >= h - 1:
                break
            attr = curses.color_pair(line.pair)
            if line.bold:
                attr |= curses.A_BOLD
            text = line.text[:w - 1] if w > 1 else ""
            try:
                self.stdscr.addstr(row, 0, text, attr)
            except curses.error:
                pass

        # --- Separator ---
        sep_row = 1 + chat_h
        if sep_row < h - 1:
            try:
                self.stdscr.addstr(sep_row, 0, "─" * (w - 1), curses.color_pair(PAIR_SEPARATOR))
            except curses.error:
                pass

        # --- Input area ---
        input_start = self._input_start_row()
        lines_to_show = self.input_box.lines
        for i, iline in enumerate(lines_to_show):
            irow = input_start + i
            if irow >= h - 1:
                break
            prompt = "> " if i == 0 else "  "
            display = (prompt + iline)[:w - 1]
            try:
                self.stdscr.addstr(irow, 0, display, curses.color_pair(PAIR_INPUT))
            except curses.error:
                pass

        # --- Status bar ---
        status = self._get_status()
        status_pad = status.ljust(w - 1)[:w - 1]
        try:
            self.stdscr.addstr(h - 1, 0, status_pad,
                               curses.color_pair(PAIR_STATUS) | curses.A_BOLD)
        except curses.error:
            pass

        # --- Help overlay ---
        if self.show_help:
            self._draw_help_overlay(h, w)

        # --- Move cursor to input ---
        cur_row = input_start + self.input_box.cursor_row
        cur_col = (2 if self.input_box.cursor_row == 0 else 2) + self.input_box.cursor_col
        if 0 <= cur_row < h and 0 <= cur_col < w:
            try:
                self.stdscr.move(cur_row, cur_col)
            except curses.error:
                pass

        self.stdscr.refresh()

    def _visible_chat_lines(self, chat_h: int) -> List[ChatLine]:
        total = len(self.chat_lines)
        # scroll=0 → show last chat_h lines
        start = max(0, total - chat_h - self.chat_scroll)
        end = start + chat_h
        return self.chat_lines[start:end]

    def _draw_help_overlay(self, h: int, w: int) -> None:
        box_h = min(len(HELP_LINES) + 2, h - 4)
        box_w = min(max(len(l) for l in HELP_LINES) + 4, w - 4)
        top = (h - box_h) // 2
        left = (w - box_w) // 2
        for i in range(box_h):
            row = top + i
            if row >= h:
                break
            if i == 0 or i == box_h - 1:
                line = "╔" + "═" * (box_w - 2) + "╗" if i == 0 else "╚" + "═" * (box_w - 2) + "╝"
            else:
                content = HELP_LINES[i - 1] if i - 1 < len(HELP_LINES) else ""
                line = "║ " + content.ljust(box_w - 3) + "║"
            try:
                self.stdscr.addstr(row, left, line[:w - left],
                                   curses.color_pair(PAIR_HEADER) | curses.A_BOLD)
            except curses.error:
                pass

    # ------------------------------------------------------------------
    # Slash commands
    # ------------------------------------------------------------------

    def _handle_slash(self, text: str) -> bool:
        """Handle /commands. Returns True if consumed."""
        parts = text.strip().split(None, 1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if cmd == "/help":
            self.show_help = not self.show_help
            return True

        if cmd == "/clear":
            self.session.clear()
            self.chat_lines.clear()
            self.chat_scroll = 0
            self._set_status("Conversation cleared.")
            return True

        if cmd == "/quit":
            raise KeyboardInterrupt

        if cmd == "/tools":
            self.session.enable_tools = not self.session.enable_tools
            state = "ON" if self.session.enable_tools else "OFF"
            self._set_status(f"Tools turned {state}.")
            return True

        if cmd == "/provider":
            providers = list(self.config.get("providers", {}).keys())
            self._push_separator()
            self._push_lines("Available providers:", PAIR_MUTED)
            for i, p in enumerate(providers):
                marker = " *" if p == self.provider_name else "  "
                self._push_lines(f"{marker} {i+1}. {p}", PAIR_TOOL)
            self._push_lines("Type /provider <name> to switch.", PAIR_MUTED)
            return True

        if cmd.startswith("/provider") and arg:
            self._switch_provider(arg.strip())
            return True

        if cmd == "/model" and arg:
            pc = self.config["providers"].get(self.provider_name, {})
            pc["model"] = arg.strip()
            self.config["providers"][self.provider_name] = pc
            self._build_session()
            self._set_status(f"Model changed to: {arg.strip()}")
            return True

        if cmd == "/save":
            self._save_session()
            return True

        if cmd == "/sessions":
            self._list_sessions()
            return True

        if cmd.startswith("/load") and arg:
            self._load_session(arg.strip())
            return True

        if cmd == "/config":
            self._push_lines(f"Config: {CONFIG_FILE}", PAIR_MUTED)
            return True

        return False

    # ------------------------------------------------------------------
    # Session persistence
    # ------------------------------------------------------------------

    def _save_session(self) -> None:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = SESSIONS_DIR / f"session_{ts}.json"
        data = {
            "provider": self.provider_name,
            "model": self.model_name,
            "messages": [m.to_dict() for m in self.session.messages],
            "saved_at": ts,
        }
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._set_status(f"Session saved: {path.name}")

    def _list_sessions(self) -> None:
        sessions = sorted(SESSIONS_DIR.glob("session_*.json"))
        if not sessions:
            self._push_lines("No saved sessions.", PAIR_MUTED)
            return
        self._push_separator()
        self._push_lines("Saved sessions:", PAIR_MUTED, bold=True)
        for i, s in enumerate(sessions):
            self._push_lines(f"  {i+1}. {s.name}", PAIR_TOOL)
        self._push_lines("Use /load <number> to restore.", PAIR_MUTED)

    def _load_session(self, num_or_name: str) -> None:
        sessions = sorted(SESSIONS_DIR.glob("session_*.json"))
        target = None
        try:
            idx = int(num_or_name) - 1
            if 0 <= idx < len(sessions):
                target = sessions[idx]
        except ValueError:
            for s in sessions:
                if num_or_name in s.name:
                    target = s
                    break
        if not target:
            self._set_status(f"Session not found: {num_or_name}")
            return
        data = json.loads(target.read_text(encoding="utf-8"))
        from ghost.llm import Message
        self.session.messages = [
            Message(
                role=m["role"],
                content=m.get("content", ""),
                tool_calls=m.get("tool_calls"),
                tool_call_id=m.get("tool_call_id"),
                name=m.get("name"),
            )
            for m in data.get("messages", [])
        ]
        self.chat_lines.clear()
        self.chat_scroll = 0
        # Reconstruct display from history
        for m in self.session.messages:
            if m.role == "user":
                self._push_separator()
                self._push_lines(m.content, PAIR_USER, prefix="You: ", bold=True)
            elif m.role == "assistant" and m.content:
                self._push_lines(m.content, PAIR_ASSISTANT)
            elif m.role == "tool":
                self._push_lines(
                    f"[tool:{m.name}] {m.content[:200]}",
                    PAIR_TOOL,
                )
        self._set_status(f"Loaded: {target.name}")

    # ------------------------------------------------------------------
    # Async generation
    # ------------------------------------------------------------------

    def _run_generation(self, user_text: str) -> None:
        """Called in a background thread."""
        self._stop_event.clear()
        self.generating = True
        self._dirty.set()

        # Buffer for streaming tokens
        stream_buf: List[str] = []
        stream_lock = threading.Lock()

        def stream_cb(token: Optional[str]) -> None:
            if self._stop_event.is_set():
                return
            if token is None:
                return
            with stream_lock:
                stream_buf.append(token)
            self._dirty.set()

        def tool_cb(name: str, args: dict, result: str) -> None:
            summary = json.dumps(args, ensure_ascii=False)[:80]
            self._push_lines(
                f"⚙ {name}({summary}) → {result[:120]}",
                PAIR_TOOL,
            )
            self._dirty.set()

        # Flush streamed tokens to chat_lines periodically
        def flush_stream() -> None:
            with stream_lock:
                if not stream_buf:
                    return
                text = "".join(stream_buf)
                stream_buf.clear()
            # Append to last assistant line or create new one
            if self.chat_lines and self.chat_lines[-1].pair == PAIR_ASSISTANT:
                # Extend last line — simple approach: re-push
                pass
            self._push_lines(text, PAIR_ASSISTANT)

        # Start flush ticker (runs in this same thread via polling)
        # We use a simpler approach: flush at end
        try:
            final = self.session.run_turn(
                user_text,
                stream_callback=stream_cb,
                tool_callback=tool_cb,
            )
            # Flush any remaining streamed tokens
            remaining = "".join(stream_buf)
            if remaining:
                self._push_lines(remaining, PAIR_ASSISTANT)
            elif final and not self.chat_lines or (
                self.chat_lines and self.chat_lines[-1].pair != PAIR_ASSISTANT
            ):
                self._push_lines(final, PAIR_ASSISTANT)
        except Exception as exc:  # noqa: BLE001
            self._push_lines(f"[Error: {exc}]", PAIR_ERROR)
        finally:
            self.generating = False
            self._dirty.set()

    def _send_message(self) -> None:
        text = self.input_box.get_text()
        if not text:
            return
        self.input_box.clear()

        # Handle slash commands
        if text.startswith("/"):
            if self._handle_slash(text):
                return

        # Display user message
        self._push_separator()
        self._push_timestamp("You")
        self._push_lines(text, PAIR_USER, prefix="  ", bold=True)
        self._push_separator()
        self._push_timestamp("Ghost")
        self.chat_scroll = 0  # snap to bottom

        # Run in background thread
        t = threading.Thread(target=self._run_generation, args=(text,), daemon=True)
        t.start()

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self) -> None:
        _init_colors()
        curses.curs_set(1)
        self.stdscr.timeout(100)  # non-blocking getch with 100ms timeout
        self.stdscr.keypad(True)

        # Welcome message
        self._push_lines(" Ghost Agent — type /help for commands", PAIR_MUTED)
        self._push_lines(
            f" Provider: {self.provider_name} | Model: {self.model_name}",
            PAIR_MUTED,
        )

        while True:
            if self._dirty.is_set():
                self._dirty.clear()
                try:
                    self._draw()
                except curses.error:
                    pass

            try:
                key = self.stdscr.getch()
            except KeyboardInterrupt:
                if self.generating:
                    self._stop_event.set()
                    self._set_status("Generation cancelled.")
                    continue
                break

            if key == -1:
                # No key — just redraw if dirty
                continue

            # Global shortcuts
            if key == curses.KEY_F1:
                self.show_help = not self.show_help
                self._dirty.set()
                continue

            if self.show_help:
                self.show_help = False
                self._dirty.set()
                continue

            # Ctrl-Q → quit
            if key in (curses.ascii.ctrl(ord("q")), curses.ascii.ctrl(ord("Q"))):
                break

            # Ctrl-C → cancel
            if key == curses.ascii.ctrl(ord("c")):
                if self.generating:
                    self._stop_event.set()
                    self._set_status("Generation cancelled.")
                continue

            # Ctrl-J → send
            if key == curses.ascii.ctrl(ord("j")):
                if not self.generating:
                    self._send_message()
                continue

            # Ctrl-L → clear
            if key == curses.ascii.ctrl(ord("l")):
                self._handle_slash("/clear")
                continue

            # Ctrl-T → toggle tools
            if key == curses.ascii.ctrl(ord("t")):
                self._handle_slash("/tools")
                continue

            # Ctrl-S → save
            if key == curses.ascii.ctrl(ord("s")):
                self._save_session()
                continue

            # Ctrl-P → provider menu
            if key == curses.ascii.ctrl(ord("p")):
                self._handle_slash("/provider")
                continue

            # Scroll keys (when input empty or explicit scroll keys)
            chat_h = self._chat_height()
            if key == curses.KEY_PPAGE:  # Page Up
                self.chat_scroll = min(
                    self.chat_scroll + chat_h - 1,
                    max(0, len(self.chat_lines) - chat_h),
                )
                self._dirty.set()
                continue

            if key == curses.KEY_NPAGE:  # Page Down
                self.chat_scroll = max(0, self.chat_scroll - (chat_h - 1))
                self._dirty.set()
                continue

            # Up/Down arrows in empty input → scroll
            if key == curses.KEY_UP and self.input_box.is_empty():
                self.chat_scroll = min(
                    self.chat_scroll + 3,
                    max(0, len(self.chat_lines) - chat_h),
                )
                self._dirty.set()
                continue

            if key == curses.KEY_DOWN and self.input_box.is_empty():
                self.chat_scroll = max(0, self.chat_scroll - 3)
                self._dirty.set()
                continue

            # Input editing
            if key == curses.KEY_BACKSPACE or key == 127 or key == 8:
                self.input_box.backspace()
            elif key == curses.KEY_LEFT:
                self.input_box.move_left()
            elif key == curses.KEY_RIGHT:
                self.input_box.move_right()
            elif key == curses.KEY_UP:
                self.input_box.move_up()
            elif key == curses.KEY_DOWN:
                self.input_box.move_down()
            elif key == curses.KEY_ENTER or key == ord("\n"):
                # Enter → newline in input (Ctrl-J to send)
                self.input_box.newline()
            elif 32 <= key <= 126:
                self.input_box.insert_char(chr(key))
            elif key > 127:
                # Multi-byte UTF-8 — curses delivers them as individual ints
                # This handles basic Unicode input on terminals that send UTF-8
                try:
                    ch = chr(key)
                    self.input_box.insert_char(ch)
                except (ValueError, OverflowError):
                    pass

            self._dirty.set()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run_tui(provider: Optional[str] = None) -> None:
    config = load_config()

    def _main(stdscr) -> None:
        app = GhostTUI(stdscr, config, initial_provider=provider)
        app.run()

    try:
        curses.wrapper(_main)
    except KeyboardInterrupt:
        pass
