import os
import queue
import re
import tkinter as tk
import tkinter.font as tkfont
from threading import Lock, Thread
from tkinter import ttk

if os.name == 'nt':
    from winpty import PtyProcess as PTY
else:
    from ptyprocess import PtyProcessUnicode as PTY

try:
    import pyte
except ImportError:  # full-screen apps need pyte; plain shells still work without it
    pyte = None

from mono.theme import Theme
from mono.utils import Scrollbar

from .ansi import replace_newline, strip_ansi_escape_sequences
from .text import TerminalText


# OSC escape sequences (window title, current directory, ...). These are not
# handled by strip_ansi_escape_sequences, so remove them before displaying.
OSC = re.compile(r"\x1b\].*?(?:\x07|\x1b\\)", re.DOTALL)


if pyte is not None:
    class _TerminalScreen(pyte.Screen):
        """pyte screen that keeps track of alternate-screen (full-screen) mode."""

        in_app_mode = False

        def set_mode(self, *modes, **kwargs) -> None:
            super().set_mode(*modes, **kwargs)
            if kwargs.get("private") and any(m in modes for m in (47, 1047, 1049)):
                # Entered a full-screen program (nano, vim, less, top, ...).
                self.in_app_mode = True
                self.erase_in_display(2)
                self.cursor_position(0, 0)

        def reset_mode(self, *modes, **kwargs) -> None:
            super().reset_mode(*modes, **kwargs)
            if kwargs.get("private") and any(m in modes for m in (47, 1047, 1049)):
                # Returned to the normal shell screen.
                self.in_app_mode = False
                self.erase_in_display(2)
                self.cursor_position(0, 0)
else:
    _TerminalScreen = None


# Key sequences sent to a full-screen program while it is running.
KEY_SEQUENCES = {
    "Return": "\r",
    "KP_Enter": "\r",
    "Tab": "\t",
    "ISO_Left_Tab": "\x1b[Z",
    "BackSpace": "\x7f",
    "Escape": "\x1b",
    "Up": "\x1b[A",
    "Down": "\x1b[B",
    "Right": "\x1b[C",
    "Left": "\x1b[D",
    "Home": "\x1b[H",
    "End": "\x1b[F",
    "Prior": "\x1b[5~",
    "Next": "\x1b[6~",
    "Insert": "\x1b[2~",
    "Delete": "\x1b[3~",
    "F1": "\x1bOP",
    "F2": "\x1bOQ",
    "F3": "\x1bOR",
    "F4": "\x1bOS",
    "F5": "\x1b[15~",
    "F6": "\x1b[17~",
    "F7": "\x1b[18~",
    "F8": "\x1b[19~",
    "F9": "\x1b[20~",
    "F10": "\x1b[21~",
    "F11": "\x1b[23~",
    "F12": "\x1b[24~",
}


class Terminal(ttk.Frame):
    """Terminal abstract class. All shell types should inherit from this class.
    The inherited class should implement following attributes:
        name (str): Name of the terminal.
        shell (str): command / path to shell executable.
        
    Args:
        master (tk.Tk): Main window.
        cwd (str): Working directory."""
    
    name: str
    shell: str

    def __init__(self, master, cwd=".", theme: Theme=None, standalone=True, *args, **kwargs) -> None:
        super().__init__(master, *args, **kwargs)
        self.master = master
        self.standalone = standalone
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.alive = False
        self.cwd = cwd
        self.p = None

        # Output from the pty / channel is read on a background thread and
        # queued here, then inserted into the text widget on the Tk thread.
        # Tk widgets must only be touched from the main thread.
        self._output = queue.Queue()
        self._drain_id = None
        self._last_size = None

        # When a full-screen program is running, pyte owns the screen and
        # keystrokes are forwarded instead of being edited locally.
        self._app_mode = False
        self._screen_lock = Lock()
        self._last_reader_p = None
        if _TerminalScreen is not None:
            self._screen = _TerminalScreen(80, 24)
            self._stream = pyte.Stream(self._screen)
        else:
            self._screen = None
            self._stream = None

        if self.standalone:
            self.base = self

            from .styles import Styles
            from .theme import Theme
            self.theme = theme or Theme()
            self.style = Styles(self, self.theme)
        else:
            self.base = master.base
            self.theme = self.base.theme

        self.text = TerminalText(self, relief=tk.FLAT, padx=10, pady=10, font=("Consolas", 11))
        self.text.config(bg=self.theme.terminal[0], fg=self.theme.terminal[1], insertbackground=self.theme.terminal[1])
        self.text.grid(row=0, column=0, sticky=tk.NSEW)
        self.text.bind("<Return>", self.enter)
        self.text.bind("<Control-c>", self.interrupt)
        self.text.bind("<Control-Shift-C>", self.copy_selection)
        self.text.bind("<Control-Shift-V>", self.paste_clipboard)
        self.text.bind("<Control-Insert>", self.copy_selection)
        self.text.bind("<Shift-Insert>", self.paste_clipboard)
        self.text.bind("<Key>", self._app_key)
        self.text.bind("<Up>", self._history_up)
        self.text.bind("<Down>", self._history_down)
        self.text.bind("<Configure>", self._on_resize)

        self.terminal_scrollbar = Scrollbar(self, style="MonoScrollbar")
        self.terminal_scrollbar.grid(row=0, column=1, sticky='NSW')

        self.text.config(yscrollcommand=self.terminal_scrollbar.set)
        self.terminal_scrollbar.config(command=self.text.yview, orient=tk.VERTICAL)

        self.text.tag_config("prompt", foreground="orange")
        self.text.tag_config("command", foreground="yellow")

        self.bind("<Destroy>", self.stop_service)
        self._schedule_drain()

    @property
    def line_ending(self) -> str:
        """The character used to submit a command.

        A pty receives one newline, not a CRLF pair. Sending an extra newline
        makes the remote shell execute the command and then run two empty
        commands, which shows up as several prompts after every command."""

        return "\r" if os.name == 'nt' else "\n"

    def check_shell(self):
        """Check if the shell is available in the system path."""
        
        import shutil
        self.shell = shutil.which(self.shell)
        return self.shell
    
    def start_service(self, *_) -> None:
        """Start the terminal service."""

        self.alive = True
        self.last_command = None
        self._app_mode = False

        self.p = PTY.spawn([self.shell])
        self._last_size = None
        Thread(target=self._write_loop, daemon=True).start()

    def stop_service(self, *_) -> None:
        """Stop the terminal service."""

        self.alive = False

        if self._drain_id is not None:
            try:
                self.after_cancel(self._drain_id)
            except tk.TclError:
                pass
            self._drain_id = None

        if self.p is not None and hasattr(self.p, "close"):
            try:
                self.p.close()
            except (EOFError, OSError):
                pass

    def run_command(self, command: str) -> None:
        """Run a command in the terminal.
        TODO: Implement a queue for running multiple commands."""

        self.text.insert("end", command, "command")
        self.enter()

    def enter(self, *_) -> str:
        """Enter key event handler for running commands."""

        # In a full-screen program Enter is just another key to forward.
        if self._app_mode:
            self._write_raw("\r")
            return "break"

        # The text widget always ends with a newline, so strip it before
        # sending. Otherwise every command ends with an extra blank line.
        command = self.text.get('input', 'end').rstrip('\r\n')
        self.last_command = command
        self.text.register_history(command)
        if command.strip():
            self.text.delete('input', 'end')

        self._write_raw(command + self.line_ending)
        return "break"

    def interrupt(self, event=None) -> str:
        """Ctrl+C: forward the interrupt, or copy when text is selected."""

        if self._app_mode:
            self._write_raw("\x03")
        elif event is not None and self.text.tag_ranges("sel"):
            self.copy_selection()
        elif self.p is not None and hasattr(self.p, "sendintr"):
            try:
                self.p.sendintr()
            except (EOFError, OSError):
                self.alive = False
        else:
            self._write_raw("\x03")

        return "break"

    def copy_selection(self, *_) -> str:
        """Copy selected text (Ctrl+Shift+C / Ctrl+Insert)."""

        try:
            selection = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"

        self.clipboard_clear()
        self.clipboard_append(selection)
        return "break"

    def paste_clipboard(self, *_) -> str:
        """Paste the clipboard (Ctrl+Shift+V / Shift+Insert)."""

        try:
            data = self.clipboard_get()
        except tk.TclError:
            return "break"

        if self._app_mode:
            self._write_raw(data.replace("\r\n", "\r").replace("\n", "\r"))
        else:
            self.text.insert("insert", data)

        return "break"

    def _write_raw(self, data: str) -> None:
        if self.p is None:
            return

        try:
            self.p.write(data)
        except (EOFError, OSError):
            self.alive = False

    def _history_up(self, event=None):
        if self._app_mode:
            return self._app_key(event)
        return self.text.history_up(event)

    def _history_down(self, event=None):
        if self._app_mode:
            return self._app_key(event)
        return self.text.history_down(event)

    def _app_key(self, event=None):
        """Forward keystrokes to a running full-screen program."""

        if not self._app_mode:
            return None

        data = self._translate_key(event)
        if data:
            self._write_raw(data)
        return "break"

    def _translate_key(self, event) -> str:
        key = event.keysym
        state = event.state
        ctrl = bool(state & 0x0004)
        shift = bool(state & 0x0001)
        alt = bool(state & 0x20000)

        if key in KEY_SEQUENCES:
            return KEY_SEQUENCES[key]

        if ctrl and shift:
            if key.lower() == 'c':
                self.copy_selection()
                return ''
            if key.lower() == 'v':
                self.paste_clipboard()
                return ''

        if ctrl and len(key) == 1 and key.isalpha():
            return chr(ord(key.lower()) - ord('a') + 1)

        if ctrl and key == 'space':
            return '\x00'
        if ctrl and key == '[':
            return '\x1b'
        if ctrl and event.char and len(event.char) == 1 and ord(event.char) < 32:
            return event.char

        if alt and event.char:
            return '\x1b' + event.char
        if event.char and not ctrl:
            return event.char

        return ''

    def _on_resize(self, event=None) -> None:
        """Resize the pty / SSH channel and the emulated screen."""

        if self.p is None or not hasattr(self.p, "setwinsize"):
            return

        try:
            font = tkfont.Font(font=self.text.cget("font"))
            width = event.width if event is not None else self.text.winfo_width()
            height = event.height if event is not None else self.text.winfo_height()
            # Text padding is inside the widget, so do not count it as usable
            # character space (otherwise the right edge of the screen wraps).
            pad_x = int(self.text.cget("padx") or 0)
            pad_y = int(self.text.cget("pady") or 0)
            width = max(width - 2 * pad_x, 1)
            height = max(height - 2 * pad_y, 1)
            columns = max(width // max(font.measure("0"), 1), 1)
            rows = max(height // max(font.metrics("linespace"), 1), 1)
        except (tk.TclError, ValueError):
            return

        # Ignore the placeholder size the widget reports before it is mapped.
        if width <= 1 or height <= 1:
            return

        if (rows, columns) == self._last_size:
            return
        self._last_size = (rows, columns)

        try:
            self.p.setwinsize(rows, columns)
        except (EOFError, OSError, AttributeError):
            pass

        if self._screen is not None:
            with self._screen_lock:
                self._screen.resize(rows, columns)
                if self._app_mode:
                    screen_text = "\n".join(self._screen.display)
                    cursor = (self._screen.cursor.y, self._screen.cursor.x)
                else:
                    screen_text = None
                    cursor = None

            if screen_text is not None:
                self._replace_with_screen(screen_text, cursor)

    def _schedule_drain(self) -> None:
        if self._drain_id is None:
            try:
                self._drain_id = self.after(20, self._drain)
            except tk.TclError:
                self._drain_id = None

    def _drain(self) -> None:
        """Insert queued output from the reader thread (main thread only)."""

        self._drain_id = None

        try:
            while True:
                try:
                    item = self._output.get_nowait()
                except queue.Empty:
                    break

                if item[0] == "text":
                    self._insert(item[1])
                else:
                    _, screen_text, cursor = item
                    self._replace_with_screen(screen_text, cursor)
        except tk.TclError:
            return

        # A pty that was attached after the widget was mapped (as SSH.py does)
        # has not received a <Configure> event yet, so sync its size here.
        if self._last_size is None:
            self._on_resize()

        self._schedule_drain()

    def _write_loop(self) -> None:
        p = self.p

        # A new process / channel means a fresh session (e.g. reconnect).
        if p is not None and self._last_reader_p is not p:
            self._last_reader_p = p
            self._app_mode = False

        # Stop if this process/channel has been replaced (e.g. by a reconnect).
        while self.alive and p is not None and p is self.p:
            try:
                buf = p.read()
            except (EOFError, OSError):
                break

            # An empty read means the pty / SSH channel was closed.
            if not buf:
                break

            if self._stream is not None:
                with self._screen_lock:
                    self._stream.feed(buf)
                    app_mode = self._screen.in_app_mode
                    was_app_mode = self._app_mode
                    if app_mode or was_app_mode:
                        screen_text = "\n".join(self._screen.display)
                        cursor = (self._screen.cursor.y, self._screen.cursor.x)

                self._app_mode = app_mode
                if app_mode or was_app_mode:
                    self._output.put(("screen", screen_text, cursor if app_mode else None))
                    continue

            buf = OSC.sub("", buf)
            buf = replace_newline(buf)
            buf = strip_ansi_escape_sequences(buf)
            if buf and p is self.p:
                self._output.put(("text", buf))

        if p is self.p:
            self.alive = False

    def _insert(self, output: str, tag='') -> None:
        # Insert before any partially typed command so incoming output does
        # not strand what the user has typed (and send it later by accident).
        index = self.text.index('input')
        self.text.mark_set('_output_end', index)
        self.text.mark_gravity('_output_end', 'right')
        self.text.insert(index, output, tag)
        self.text.mark_set('input', '_output_end')
        self.text.mark_unset('_output_end')
        #self.terminal.tag_add("prompt", "insert linestart", "insert")
        self.text.see(tk.END)

    def _replace_with_screen(self, screen_text: str, cursor=None) -> None:
        """Render an emulated full screen into the text widget."""

        if cursor is None:
            # Leaving a full-screen program: drop the blank rows below the
            # prompt so normal output continues right after it.
            lines = [line.rstrip() for line in screen_text.split("\n")]
            while lines and not lines[-1]:
                lines.pop()
            screen_text = "\n".join(lines)

        self.text.proxy_enabled = False
        try:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", screen_text)
        except tk.TclError:
            return
        finally:
            self.text.proxy_enabled = True

        if cursor is not None:
            y, x = cursor
            self.text.mark_set("insert", f"{y + 1}.{x}")
            self.text.see("insert")
        else:
            self.text.mark_set("insert", "end")
            self.text.see("end")
            self.text.mark_set("input", "insert")
    
    def _newline(self):
        self._insert('\n')

    def clear(self) -> None:
        """Clear the terminal."""
        
        self.text.clear()

    # TODO: Implement a better way to handle key events.
    def _ctrl_key(self, key: str) -> None:
        if key == 'c':
            self.interrupt()
            
    def __str__(self) -> str:
        return self.name
