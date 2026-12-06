"""
Miscrits Autobot Search - desktop interface for miscrits_hunter.py

Run:  python app/miscrits_ui.py   (or double-click "Start Miscrits Hunter.bat")
"""

import glob
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cv2  # noqa: E402

import miscrits_hunter as hunter  # noqa: E402

SWATCH = {"Common": "#9e9e9e", "Rare": "#3b82f6", "Epic": "#22c55e", "Exotic": "#a855f7", "Legendary": "#f59e0b"}


class LiveChoice:
    """Selected rarities, read by the hunter every battle so changes apply while running."""

    def __init__(self):
        self.items = ()

    def __contains__(self, x):
        return x in self.items

    def __iter__(self):
        return iter(self.items)


class QueueWriter:
    """Redirects printed output to the log box."""

    def __init__(self, q):
        self.q = q

    def write(self, s):
        if s:
            self.q.put(s)

    def flush(self):
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.choice = LiveChoice()
        self.worker = None
        sys.stdout = sys.stderr = QueueWriter(self.q)

        root.title("Miscrits Hunter")
        root.minsize(620, 440)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        # --- rarity choice ---
        box = ttk.LabelFrame(root, text=" Stop when the wild crit is ", padding=10)
        box.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        self.vars = {}
        for i, r in enumerate(hunter.RARITIES):
            v = tk.BooleanVar(value=(r in hunter.STOP_RARITIES))
            v.trace_add("write", lambda *_: self.update_choice())
            self.vars[r] = v
            tk.Label(box, bg=SWATCH[r], width=2, relief="solid", bd=1).grid(row=i, column=0, padx=(0, 8), pady=2)
            ttk.Checkbutton(box, text=r, variable=v).grid(row=i, column=1, sticky="w")
        quick = ttk.Frame(box)
        quick.grid(row=0, column=2, rowspan=5, sticky="ne", padx=(30, 0))
        ttk.Button(quick, text="Legendary only", command=lambda: self.pick(["Legendary"])).pack(fill="x", pady=2)
        ttk.Button(quick, text="Epic and up", command=lambda: self.pick(["Epic", "Exotic", "Legendary"])).pack(
            fill="x", pady=2
        )
        ttk.Button(quick, text="All except Common", command=lambda: self.pick(hunter.RARITIES[1:])).pack(
            fill="x", pady=2
        )
        ttk.Button(quick, text="Clear", command=lambda: self.pick([])).pack(fill="x", pady=2)

        # --- buttons ---
        bar = ttk.Frame(root)
        bar.grid(row=1, column=0, sticky="ew", padx=12, pady=6)
        self.start_btn = ttk.Button(bar, text="▶  Start", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="■  Stop (F8)", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        self.test_btn = ttk.Button(bar, text="Test detection", command=self.test)
        self.test_btn.pack(side="left")

        # --- object picker ---
        ttk.Label(bar, text="Object:").pack(side="left", padx=(14, 4))
        self.target_var = tk.StringVar()
        self.target_box = ttk.Combobox(
            bar, textvariable=self.target_var, state="readonly", width=18, postcommand=self.scan_targets
        )
        self.target_box.pack(side="left")
        self.target_box.bind("<<ComboboxSelected>>", lambda _: self.show_preview())
        self.preview = tk.Label(bar)
        self.preview.pack(side="left", padx=6)
        self.preview_img = None

        self.status = ttk.Label(root, text="Idle", foreground="#666")
        self.status.grid(row=3, column=0, sticky="w", padx=12, pady=(0, 8))

        # --- log ---
        logf = ttk.Frame(root)
        logf.grid(row=2, column=0, sticky="nsew", padx=12, pady=(0, 12))
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)
        self.log = tk.Text(
            logf,
            height=14,
            wrap="word",
            state="disabled",
            font=("Consolas", 9),
            bg="#1e1e1e",
            fg="#d4d4d4",
            insertbackground="#d4d4d4",
        )
        self.log.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(logf, command=self.log.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.log["yscrollcommand"] = sb.set
        self.log.tag_config("found", foreground="#facc15", font=("Consolas", 9, "bold"))
        self.log.tag_config("warn", foreground="#f87171")

        hunter.load_targets = self.load_selected_targets  # hunter clicks the object picked here
        self.scan_targets()
        self.show_preview()
        self.update_choice()
        print(
            "Keep the game window fully on screen and put this window beside it.\n"
            "Tick the rarities to stop on, then press Start."
        )
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self.pump)

    # --- object picker ---
    ALL_TARGETS = "All targets"

    def target_files(self):
        """{file name: path} for images/target.png and images/target_*.png"""
        found = {}
        for pattern in ("target.png", "target_*.png"):
            for p in sorted(glob.glob(os.path.join(hunter.IMG_DIR, pattern))):
                found[os.path.basename(p)] = p
        return found

    def scan_targets(self):
        names = list(self.target_files())
        values = names + ([self.ALL_TARGETS] if len(names) > 1 else [])
        self.target_box["values"] = values
        if self.target_var.get() not in values:
            self.target_var.set(values[0] if values else "")
            self.show_preview()

    def show_preview(self):
        path = self.target_files().get(self.target_var.get())
        self.preview_img = None
        if path:
            try:
                img = tk.PhotoImage(file=path)
                f = max(1, -(-max(img.width(), img.height()) // 40))  # shrink to about 40 px
                self.preview_img = img.subsample(f, f)
            except tk.TclError:
                pass
        self.preview.config(image=self.preview_img or "")

    def load_selected_targets(self):
        files = self.target_files()
        if not files:
            sys.exit(f"No object picture found. Save it as {os.path.join(hunter.IMG_DIR, 'target_<name>.png')}")
        choice = self.target_var.get()
        paths = list(files.values()) if choice == self.ALL_TARGETS or choice not in files else [files[choice]]
        targets = []
        for p in paths:
            img = cv2.imread(p, cv2.IMREAD_COLOR)
            if img is None:
                sys.exit(f"Could not read {p}")
            targets.append((os.path.basename(p), img))
        print(f"Object: {', '.join(n for n, _ in targets)}")
        return targets

    # --- rarity choice ---
    def pick(self, names):
        for r, v in self.vars.items():
            v.set(r in names)

    def update_choice(self):
        self.choice.items = tuple(r for r in hunter.RARITIES if self.vars[r].get())
        if self.worker and self.worker.is_alive():
            self.status.config(text="Running - stop on: " + (", ".join(self.choice.items) or "nothing!"))

    # --- running ---
    def busy(self, running, text):
        self.start_btn.config(state="disabled" if running else "normal")
        self.test_btn.config(state="disabled" if running else "normal")
        self.stop_btn.config(state="normal" if running else "disabled")
        self.target_box.config(state="disabled" if running else "readonly")
        self.status.config(text=text)

    def run_in_thread(self, fn, text):
        hunter.STOP.clear()

        def target():
            try:
                fn()
            except SystemExit as e:  # hunter exits on missing files; log it instead of closing
                if e.code not in (None, 0):
                    print(str(e.code))
            except hunter.Stopped:
                print("Stopped.")
            except Exception as e:
                print(f"ERROR: {e}")
            finally:
                self.q.put(None)  # signals the job finished

        self.busy(True, text)
        self.worker = threading.Thread(target=target, daemon=True)
        self.worker.start()

    def start(self):
        if not self.choice.items:
            print("Tick at least one rarity first.")
            return
        self.run_in_thread(lambda: hunter.hunt(self.choice), "Running - stop on: " + ", ".join(self.choice.items))

    def test(self):
        self.run_in_thread(hunter.test, "Testing...")

    def stop(self):
        hunter.STOP.set()
        self.status.config(text="Stopping...")

    def close(self):
        hunter.STOP.set()
        self.root.destroy()

    # --- log box ---
    def pump(self):
        try:
            while True:
                s = self.q.get_nowait()
                if s is None:
                    self.finished()
                    continue
                tag = (
                    ("found",)
                    if "FOUND" in s
                    else ("warn",) if ("WARNING" in s or "NOT" in s or "ERROR" in s or "Missing" in s) else ()
                )
                self.log.config(state="normal")
                self.log.insert("end", s, tag)
                self.log.see("end")
                self.log.config(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    def finished(self):
        self.busy(False, "Idle")
        self.root.deiconify()  # bring the window to the front to show why it stopped
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(1500, lambda: self.root.attributes("-topmost", False))


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
