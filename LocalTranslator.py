import os
import sys
import subprocess
import threading
import time
import queue
import tkinter as tk
import pyperclip
from playwright.sync_api import sync_playwright

# =====================================================
# Global state
# =====================================================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(APP_DIR, ".venv")
task_queue = queue.Queue()
SHUTDOWN = False

REQUIRED_PACKAGES = [
    "playwright",
    "pyperclip",
]

# =====================================================
# Bootstrap helpers (first run setup)
# =====================================================
def run(cmd):
    subprocess.check_call(cmd, shell=True)

def venv_python():
    if sys.platform == "win32":
        return os.path.join(VENV_DIR, "Scripts", "python.exe")
    return os.path.join(VENV_DIR, "bin", "python")

def ensure_venv():
    if not os.path.exists(VENV_DIR):
        run(f'"{sys.executable}" -m venv "{VENV_DIR}"')

def ensure_packages():
    py = venv_python()
    run(f'"{py}" -m pip install --upgrade pip')
    for pkg in REQUIRED_PACKAGES:
        run(f'"{py}" -m pip install {pkg}')
    run(f'"{py}" -m playwright install chromium')

def relaunch_in_venv():
    py = venv_python()
    if sys.executable != py:
        subprocess.Popen([py, __file__], cwd=APP_DIR)
        sys.exit(0)

# =====================================================
# Translator worker
# =====================================================
def translator_worker(show_result):
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-gpu", "--no-sandbox", "--disable-dev-shm-usage"],
        )
        page = browser.new_page()

        page.goto(
            "https://translate.google.com/?sl=auto&tl=en&op=translate",
            timeout=60000,
        )
        page.wait_for_load_state("networkidle")

        source = page.locator("textarea[aria-label='Source text']")
        target = page.locator("span[jsname='W297wb']")
        source.wait_for(timeout=20000)

        while not SHUTDOWN:
            try:
                text = task_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            if text is None:
                break

            try:
                source.fill("")
                source.type(text, delay=3)

                translated = ""
                for _ in range(50):  # ~5s max
                    if SHUTDOWN:
                        break
                    page.wait_for_timeout(100)
                    translated = " ".join(
                        t.strip()
                        for t in target.all_inner_texts()
                        if t.strip()
                    )
                    if translated:
                        break

                if not translated:
                    translated = "[Translation timed out]"

                show_result(translated)

            except Exception as e:
                show_result(f"[Translation failed]\n{e}")

        browser.close()

# =====================================================
# UI components
# =====================================================
class ResultWindow:
    def __init__(self, master):
        self.root = tk.Toplevel(master)
        self.root.title("Translation")
        self.root.geometry("520x300")
        self.root.attributes("-topmost", True)

        self.text = tk.Text(self.root, wrap="word")
        self.text.pack(expand=True, fill="both")

        tk.Button(
            self.root,
            text="Close",
            command=self.root.withdraw
        ).pack(pady=4)

        self.root.withdraw()

    def show(self, content):
        self.text.delete("1.0", tk.END)
        self.text.insert(tk.END, content)
        self.root.deiconify()
        self.root.lift()

class FloatingButton:
    def __init__(self, on_translate, on_exit):
        self.root = tk.Toplevel()
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.geometry("90x40+50+200")

        self.btn = tk.Button(
            self.root,
            text="Translate",
            bg="#4CAF50",
            fg="white",
            command=on_translate
        )
        self.btn.pack(expand=True, fill="both")

        # Dragging
        self.btn.bind("<ButtonPress-1>", self.start_move)
        self.btn.bind("<B1-Motion>", self.do_move)

        # Right-click menu
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Translate", command=on_translate)
        self.menu.add_command(label="Hide", command=self.root.withdraw)
        self.menu.add_separator()
        self.menu.add_command(label="Exit", command=on_exit)

        self.btn.bind("<Button-3>", self.show_menu)

    def start_move(self, e):
        self.x, self.y = e.x, e.y

    def do_move(self, e):
        self.root.geometry(f"+{e.x_root-self.x}+{e.y_root-self.y}")

    def show_menu(self, e):
        self.menu.tk_popup(e.x_root, e.y_root)

# =====================================================
# Actions
# =====================================================
def on_translate_click(result_window):
    text = pyperclip.paste()
    if not text.strip():
        result_window.show(
            "Clipboard is empty.\n\nSelect text → Ctrl+C → Translate"
        )
        return

    result_window.show("Translating via Google Translate…")
    task_queue.put(text)

def safe_exit(root):
    global SHUTDOWN
    SHUTDOWN = True
    try:
        task_queue.put(None)
    except:
        pass

    try:
        root.quit()
        root.destroy()
    except:
        pass

    # Hard exit to avoid zombie Playwright processes
    os._exit(0)

# =====================================================
# App runner
# =====================================================
def run_app():
    root = tk.Tk()
    root.withdraw()

    result_window = ResultWindow(root)

    worker = threading.Thread(
        target=translator_worker,
        args=(result_window.show,),
        daemon=True
    )
    worker.start()

    FloatingButton(
        lambda: on_translate_click(result_window),
        lambda: safe_exit(root)
    )

    # Emergency exit hotkey
    root.bind_all("<Control-Alt-q>", lambda e: safe_exit(root))

    root.mainloop()
    task_queue.put(None)

# =====================================================
# Entry point
# =====================================================
if __name__ == "__main__":
    ensure_venv()
    ensure_packages()
    relaunch_in_venv()
    run_app()
