"""Flow 2.0 pour Windows — Claude répond à tes questions, d'un raccourci.

Souris sur une question (QCM, formulaire, quiz, mail…) puis le raccourci
(Ctrl + Alt + Q par défaut) : QCM coché, case remplie, sélection remplacée,
ou une petite bulle répond près de la souris.

Fils : Tk (fenêtres) sur le fil principal ; le raccourci (RegisterHotKey) ;
l'icône près de l'horloge (pystray) ; un fil par question (UI Automation +
Claude). Les autres fils passent par App.call() pour toucher aux fenêtres.
"""

import sys

sys.coinit_flags = 0                       # COM en MTA (UI Automation), avant comtypes

import json
import os
import queue
import threading
import time
import traceback
import webbrowser

import flow_acces

APP_NAME = "Flow 2.0"
VERSION = "1.2.7"
TEST_URL = "https://necom23.github.io/flow-2/test.html"
KEY_URL = "https://console.anthropic.com/settings/keys"
SUPPORT_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
CONFIG_PATH = os.path.join(SUPPORT_DIR, "config.json")
KEY_PATH = os.path.join(SUPPORT_DIR, "anthropic_key")
LOG_PATH = os.path.join(SUPPORT_DIR, "flow.log")
os.environ.setdefault("FLOW_SUPPORT_DIR", SUPPORT_DIR)    # lu par flow_ask

ASK_MODELS = [
    ("auto", "Auto — selon la question (recommandé)"),
    ("claude-opus-5-5", "Opus 5.5 — le plus intelligent"),
    ("claude-sonnet-5-5", "Sonnet 5.5 — équilibré"),
    ("claude-haiku-5-5", "Haiku 5.5 — le plus rapide"),
]
HK_ASK = 1
HK_MEM = 2                                      # Ctrl + Alt + L : mémoriser la page
MEM_COMBO = (0x2 | 0x1, 0x4C)
DEFAULTS = {
    "hotkey": {"mods": 0x2 | 0x1, "vk": 0x51},      # Ctrl + Alt + Q
    "ask_model": "auto",
    "ask_page_context": True,                         # Claude lit toute la page
}


# ------------------------------------------------------------ mise à jour
def script_remplacement(neuf, exe, cmd, relancer=True):
    """Écrit le .cmd qui attend que Flow 2.0 soit fermé, met le nouvel .exe à
    la place de l'ancien et le relance. Si l'ancien reste bloqué (dossier
    protégé), il lance le nouveau là où il a été téléchargé."""
    # « Léa » : cmd lit mal les accents → dossiers en chemin court (8.3). Le
    # NOM de l'appli reste entier, sinon elle serait renommée « FLOW20~1.EXE ».
    neuf = _court(neuf)
    exe = os.path.join(_court(os.path.dirname(exe)), os.path.basename(exe))
    lignes = [
        "@echo off",
        "chcp 65001 >nul",
        "set N=0",
        ":attente",
        "timeout /t 1 /nobreak >nul",
        'move /y "%s" "%s" >nul 2>&1' % (neuf, exe),
        "if not errorlevel 1 goto lance",
        "set /a N+=1",
        "if %N% lss 40 goto attente",
        ('start "" "%s"' % neuf) if relancer else "rem",
        "goto fin",
        ":lance",
        ('start "" "%s"' % exe) if relancer else "rem",
        ":fin",
        '(goto) 2>nul & del "%~f0"',
    ]
    with open(cmd, "w", encoding="utf-8") as f:
        f.write("\r\n".join(lignes) + "\r\n")
    return cmd


def _court(path):
    """Chemin court 8.3 (sans accents) quand Windows en fournit un."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 1024):
            return buf.value
    except Exception:
        pass
    return path


def lancer_cmd(cmd, attendre=False):
    import subprocess
    flags = 0x08000000 | (0 if attendre else 0x00000008)   # sans fenêtre, détaché
    p = subprocess.Popen(["cmd", "/c", cmd], creationflags=flags, close_fds=True)
    if attendre:
        p.wait(timeout=120)


def telecharger_exe(dest):
    flow_acces.telecharger(flow_acces.FICHIER_WINDOWS, dest, mini=5_000_000, timeout=300)
    with open(dest, "rb") as f:
        if f.read(2) != b"MZ":
            os.remove(dest)
            raise IOError("le fichier téléchargé n'est pas un programme Windows")
    return dest


def _maj_dir():
    return os.path.join(SUPPORT_DIR, "maj")


def maj_preparee(dossier=None, version=None):
    """Version téléchargée en fond qui attend le prochain démarrage, ou None
    (une version déjà en place ou périmée est effacée)."""
    d = dossier or _maj_dir()
    try:
        with open(os.path.join(d, "version.txt"), encoding="utf-8") as f:
            v = f.read().strip()
    except OSError:
        return None
    if os.path.exists(os.path.join(d, "Flow-2.0-Windows.exe")) and \
            flow_acces.plus_recente(v, version or VERSION):
        return v
    import shutil
    shutil.rmtree(d, ignore_errors=True)
    return None


def preparer_maj(v, dossier=None):
    """11/12 : télécharge la nouvelle version À CÔTÉ, sans rien fermer ni
    relancer. Elle prend la place de l'ancienne au prochain démarrage."""
    d = dossier or _maj_dir()
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, "telechargement.exe")
    telecharger_exe(tmp)
    os.replace(tmp, os.path.join(d, "Flow-2.0-Windows.exe"))
    with open(os.path.join(d, "version.txt"), "w", encoding="utf-8") as f:
        f.write(v)


def appliquer_maj_preparee(relancer=True):
    """Au démarrage (l'appli s'ouvre de toute façon) : une version prête est
    mise à la place de l'ancienne, puis lancée. Vrai = cette instance s'arrête."""
    if not getattr(sys, "frozen", False):
        return False
    v = maj_preparee()
    if not v:
        return False
    d = _maj_dir()
    exe = os.path.abspath(sys.executable)
    cmd = script_remplacement(os.path.join(d, "Flow-2.0-Windows.exe"), exe,
                              os.path.join(d, "maj.cmd"), relancer=relancer)
    try:
        os.remove(os.path.join(d, "version.txt"))   # jamais deux fois de suite
    except OSError:
        pass
    log("maj: v%s prête → mise en place au démarrage" % v)
    lancer_cmd(cmd)
    return True


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def log(*a):
    try:
        os.makedirs(SUPPORT_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 2_000_000:
            os.replace(LOG_PATH, LOG_PATH + ".old")
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a) + "\n")
    except OSError:
        pass


def load_config():
    c = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            c.update(json.load(f))
    except (OSError, ValueError):
        pass
    return c


def save_config(c):
    os.makedirs(SUPPORT_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=1)


def load_api_key():
    try:
        with open(KEY_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def save_api_key(key):
    os.makedirs(SUPPORT_DIR, exist_ok=True)
    with open(KEY_PATH, "w", encoding="utf-8") as f:
        f.write(key.strip())


def autostart_command():
    if getattr(sys, "frozen", False):
        return '"%s"' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s"' % (pyw if os.path.exists(pyw) else sys.executable,
                          os.path.abspath(__file__))


# =====================================================================
# Bulle de réponse
# =====================================================================
BG, FG, MUTED, ACCENT, WARN = "#1d1d1f", "#f2f2f2", "#9a9a9a", "#f5c400", "#ff9f1c"


class Bubble:
    """Posée près de la souris, sans barre de titre ; la réponse s'y écrit au
    fil de l'eau puis part dans le presse-papier. Ne prend jamais le focus.
    Se ferme avec Échap, un clic ailleurs ou sa croix."""

    WIDTH_CH = 48
    MAX_LINES = 22

    def __init__(self, root):
        import tkinter as tk
        self.tk = tk
        self.root = root
        self.win = None
        self.visible = False
        self.dismissed = False
        self.pos = (0, 0)
        self._mouse_was_down = True
        self._shown_at = 0.0

    def _build(self):
        tk = self.tk
        import winsys
        w = tk.Toplevel(self.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BG, highlightthickness=1, highlightbackground="#3a3a3c")
        top = tk.Frame(w, bg=BG)
        top.pack(fill="x")
        self.title = tk.Label(top, text="Flow 2.0", bg=BG, fg=ACCENT,
                              font=("Segoe UI Semibold", 9), anchor="w", padx=14, pady=6)
        self.title.pack(side="left")
        x = tk.Label(top, text="✕", bg=BG, fg=MUTED, font=("Segoe UI", 10), padx=10,
                     cursor="hand2")
        x.pack(side="right")
        x.bind("<Button-1>", lambda e: self.hide(dismiss=True))
        self.txt = tk.Text(w, wrap="word", bg=BG, fg=FG, bd=0, highlightthickness=0,
                           font=("Segoe UI", 11), padx=14, pady=2, width=self.WIDTH_CH,
                           height=1, cursor="arrow", relief="flat", spacing2=2)
        self.txt.pack(fill="both", expand=True)
        self.foot = tk.Label(w, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9),
                             anchor="w", padx=14, pady=7)
        self.foot.pack(fill="x")
        w.update_idletasks()
        try:
            hwnd = int(w.wm_frame(), 16)
            winsys.make_non_activating(hwnd)
            winsys.round_corners(hwnd)
        except Exception as e:
            log("bulle: style", e)
        self.win = w
        self._poll()

    def _set_text(self, text, color=FG):
        self.txt.configure(state="normal", fg=color)
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)
        self.txt.configure(state="disabled")
        self._fit()

    def _fit(self):
        self.win.update_idletasks()
        try:
            n = self.txt.count("1.0", "end", "displaylines")
            n = n[0] if isinstance(n, tuple) else int(n or 1)
        except Exception:
            n = self.txt.get("1.0", "end").count("\n") + 1
        self.txt.configure(height=max(1, min(n, self.MAX_LINES)))
        self.win.update_idletasks()
        self._place()

    def _place(self):
        import winsys
        x, y = self.pos
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        l, t, r, b = winsys.work_area(x, y)
        nx, ny = x + 14, y + 20
        if nx + w > r:
            nx = max(l, x - w - 14)
        if ny + h > b:
            ny = max(t, y - h - 14)
        self.win.geometry("+%d+%d" % (nx, ny))

    def _show(self):
        import winsys
        prev = winsys.foreground()
        self.win.deiconify()
        self.win.lift()
        self.win.attributes("-topmost", True)
        self.win.update_idletasks()
        if prev and winsys.foreground() != prev:
            winsys.bring_front(prev)       # le focus reste dans l'app d'origine
        self.visible = True
        self._shown_at = time.time()
        self._mouse_was_down = True

    def start(self, x, y):
        if self.win is None:
            self._build()
        self.pos = (x, y)
        self.dismissed = False
        self._set_text("…", MUTED)
        self.foot.configure(text="Claude réfléchit…", fg=MUTED)
        self._show()

    def update(self, text):
        if self.win is None or self.dismissed:
            return
        self._set_text(text)

    def finish(self, answer, err, note):
        import winsys
        if self.win is None:
            self._build()
        # 11/12 : on ne copie plus la réponse dans le presse-papier.
        if self.dismissed and not err:
            return
        if err:
            self._set_text(err + (("\n\n" + answer) if answer else ""), WARN)
            self.foot.configure(text="Échap ou clic ailleurs pour fermer", fg=MUTED)
        else:
            self._set_text(answer)
            self.foot.configure(text=(note + " · " if note else "")
                               + "Échap ou clic ailleurs pour fermer",
                               fg=MUTED)
        if not self.visible:
            self._show()

    def hide(self, dismiss=False):
        if self.win is not None:
            self.win.withdraw()
        self.visible = False
        if dismiss:
            self.dismissed = True

    def _poll(self):
        import winsys
        try:
            if self.visible:
                if winsys.key_down(winsys.VK_ESCAPE):
                    self.hide(dismiss=True)
                down = winsys.key_down(winsys.VK_LBUTTON)
                if down and not self._mouse_was_down and time.time() - self._shown_at > 0.3:
                    x, y = winsys.cursor_pos()
                    wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
                    ww, wh = self.win.winfo_width(), self.win.winfo_height()
                    if not (wx <= x <= wx + ww and wy <= y <= wy + wh):
                        self.hide(dismiss=True)
                self._mouse_was_down = down
        except Exception as e:
            log("bulle:", e)
        self.root.after(60, self._poll)


# =====================================================================
# Fenêtre de réglages
# =====================================================================
class Settings:
    def __init__(self, app):
        self.app = app
        self.win = None
        self.capturing = False

    def open(self):
        if self.win is not None and self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
            return
        self._build()

    def _build(self):
        import tkinter as tk
        from tkinter import ttk
        import winsys
        app = self.app
        w = tk.Toplevel(app.root)
        self.win = w
        w.title(APP_NAME)
        w.resizable(False, False)
        try:
            w.iconbitmap(resource("icon.ico"))
        except Exception:
            pass
        f = ttk.Frame(w, padding=(22, 18, 22, 16))
        f.pack(fill="both", expand=True)
        s = ttk.Style(w)
        s.configure("Title.TLabel", font=("Segoe UI Semibold", 17))
        s.configure("H.TLabel", font=("Segoe UI Semibold", 11))
        s.configure("Mut.TLabel", foreground="#666666")
        s.configure("Ok.TLabel", foreground="#1e8e3e")
        s.configure("Err.TLabel", foreground="#c5221f")
        s.configure("Combo.TLabel", font=("Segoe UI Semibold", 12), padding=(10, 4),
                    relief="solid", borderwidth=1)

        ttk.Label(f, text=APP_NAME, style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text="Claude répond à tes questions, d'un raccourci.",
                  style="Mut.TLabel").pack(anchor="w", pady=(0, 12))

        # 0. Clé d'accès Flow 2.0
        ttk.Label(f, text="Ta clé d'accès Flow 2.0", style="H.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(6, 2), fill="x")
        self.acc_var = tk.StringVar(value=app.acces.cle())
        acc_entry = ttk.Entry(row, textvariable=self.acc_var, width=38)
        acc_entry.pack(side="left")
        ttk.Button(row, text="Coller", command=self._paste_acces).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Enregistrer", command=self._save_acces).pack(side="left",
                                                                           padx=(6, 0))
        acc_entry.bind("<Return>", lambda e: self._save_acces())
        ok_acc = bool(app.acces.cle()) and app.acces.etat.get("ok")
        self.acc_status = ttk.Label(
            f, text=("✓ Accès actif" + (" : " + app.acces.nom() if app.acces.nom() else ".")
                     if ok_acc else (app.acces.etat.get("message") or flow_acces.SANS_CLE)),
            style="Ok.TLabel" if ok_acc else "Err.TLabel", wraplength=440)
        self.acc_status.pack(anchor="w")
        ttk.Label(f, text=flow_acces.AVERTISSEMENT, style="Mut.TLabel",
                  wraplength=440).pack(anchor="w", pady=(2, 14))

        # 1. Raccourci
        ttk.Label(f, text="1. Ton raccourci", style="H.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(6, 2))
        self.combo_lbl = ttk.Label(row, text=app.hotkey_text(), style="Combo.TLabel")
        self.combo_lbl.pack(side="left")
        self.change_btn = ttk.Button(row, text="Changer", command=self._start_capture)
        self.change_btn.pack(side="left", padx=(10, 0))
        self.hk_status = ttk.Label(f, text="Souris sur une question (QCM, formulaire, "
                                           "quiz…), puis ce raccourci.", style="Mut.TLabel")
        self.hk_status.pack(anchor="w", pady=(2, 4))
        ttk.Label(f, text="Ctrl + Alt + L : mémorise la page sous la souris (ton cours, un "
                          "document…), ou seulement le texte sélectionné, un ✅ s'affiche. Pendant 1 h, les questions s'en "
                          "servent, même sur une autre page. Plusieurs pages possibles ; "
                          "deux fois de suite sur la même = tout oublier.",
                  style="Mut.TLabel", wraplength=430, justify="left").pack(
            anchor="w", pady=(0, 14))
        if not app.hotkey_ok:
            self.hk_status.configure(text="Ce raccourci est déjà pris par une autre appli : "
                                          "clique sur Changer.", style="Err.TLabel")

        # 2. Clé API
        ttk.Label(f, text="2. Ta clé API Anthropic", style="H.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(6, 2), fill="x")
        self.key_var = tk.StringVar(value=load_api_key())
        self.key_entry = ttk.Entry(row, textvariable=self.key_var, show="•", width=38)
        self.key_entry.pack(side="left")
        ttk.Button(row, text="Coller", command=self._paste_key).pack(side="left", padx=(8, 0))
        ttk.Button(row, text="Enregistrer", command=self._save_key).pack(side="left",
                                                                         padx=(6, 0))
        menu = tk.Menu(w, tearoff=0)
        menu.add_command(label="Coller", command=self._paste_key)
        self.key_entry.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))
        self.key_entry.bind("<Return>", lambda e: self._save_key())
        has_key = bool(load_api_key())
        self.key_status = ttk.Label(
            f, text="✓ Clé enregistrée." if has_key else
            "Colle ta clé (elle commence par sk-ant-), puis Enregistrer.",
            style="Ok.TLabel" if has_key else "Mut.TLabel")
        self.key_status.pack(anchor="w")
        link = ttk.Label(f, text="Pas encore de clé ? La créer sur console.anthropic.com",
                         foreground="#1a73e8", cursor="hand2")
        link.pack(anchor="w", pady=(2, 14))
        link.bind("<Button-1>", lambda e: webbrowser.open(KEY_URL))

        # 3. Réglages
        ttk.Label(f, text="3. Réglages", style="H.TLabel").pack(anchor="w")
        row = ttk.Frame(f)
        row.pack(anchor="w", pady=(6, 4))
        ttk.Label(row, text="Modèle :").pack(side="left")
        labels = [lbl for _, lbl in ASK_MODELS]
        ids = [i for i, _ in ASK_MODELS]
        cur = app.config.get("ask_model", "auto")
        self.model_var = tk.StringVar(value=labels[ids.index(cur)] if cur in ids else labels[0])
        cb = ttk.Combobox(row, textvariable=self.model_var, values=labels, state="readonly",
                          width=38)
        cb.pack(side="left", padx=(8, 0))
        cb.bind("<<ComboboxSelected>>", lambda e: self._set_model(ids[labels.index(
            self.model_var.get())]))
        self.page_var = tk.BooleanVar(value=bool(app.config.get("ask_page_context", True)))
        ttk.Checkbutton(f, text="Claude lit toute la page (plus juste, un peu plus cher)",
                        variable=self.page_var, command=self._set_page).pack(anchor="w")
        self.auto_var = tk.BooleanVar(value=bool(winsys.autostart_get(APP_NAME)))
        ttk.Checkbutton(f, text="Lancer Flow 2.0 au démarrage de Windows",
                        variable=self.auto_var, command=self._set_auto).pack(anchor="w",
                                                                             pady=(2, 16))

        row = ttk.Frame(f)
        row.pack(fill="x")
        ttk.Button(row, text="Tester sur un QCM",
                   command=lambda: webbrowser.open(TEST_URL)).pack(side="left")
        ttk.Button(row, text="Quitter Flow 2.0", command=app.quit).pack(side="right")
        ttk.Label(f, text="Flow 2.0 reste ouvert en fond : son icône est près de l'horloge "
                          "(flèche ^ en bas à droite).", style="Mut.TLabel",
                  wraplength=440).pack(anchor="w", pady=(12, 0))
        vrow = ttk.Frame(f)
        vrow.pack(fill="x", pady=(8, 0))
        ttk.Label(vrow, text="Flow 2.0 · version %s" % VERSION).pack(side="left")
        ttk.Button(vrow, text="Mettre à jour",
                   command=lambda: app.call(app._maj_clic)).pack(side="left", padx=(10, 0))
        ttk.Label(f, text="Les mises à jour se téléchargent toutes seules et servent au prochain "
                          "démarrage de Flow 2.0 (rien ne se ferme) ; ta clé d'accès, ta clé "
                          "API et tes réglages sont toujours gardés.", style="Mut.TLabel",
                  wraplength=440).pack(anchor="w")

        w.protocol("WM_DELETE_WINDOW", self._close)
        w.bind("<KeyPress>", self._on_key)
        w.update_idletasks()
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        w.geometry("+%d+%d" % ((sw - w.winfo_reqwidth()) // 2,
                               max(20, (sh - w.winfo_reqheight()) // 3)))
        w.deiconify()
        w.lift()
        w.attributes("-topmost", True)
        w.after(300, lambda: w.attributes("-topmost", False))
        w.focus_force()
        if not has_key:
            self.key_entry.focus_set()

    def _close(self):
        if self.capturing:
            self._end_capture(None, None)
        self.win.destroy()
        self.win = None

    # ---- raccourci
    def _start_capture(self):
        self.capturing = True
        self.app.hk.clear(HK_ASK)
        self.combo_lbl.configure(text="Appuie sur tes touches…")
        self.change_btn.configure(text="Annuler", command=lambda: self._end_capture(None, None))
        self.hk_status.configure(text="Ex. : Ctrl + Alt + Q. Au moins Ctrl, Alt ou Win, "
                                      "plus une touche. Échap pour annuler.", style="Mut.TLabel")
        self.win.focus_force()

    def _on_key(self, e):
        if not self.capturing:
            return
        import winsys
        vk = int(e.keycode)
        if vk == winsys.VK_ESCAPE:
            self._end_capture(None, None)
            return "break"
        if vk in winsys.MODIFIER_VKS:
            return "break"
        mods = winsys.current_mods()
        if not mods & (winsys.MOD_CONTROL | winsys.MOD_ALT | winsys.MOD_WIN):
            self.hk_status.configure(text="Ajoute Ctrl, Alt ou Win à ta touche.",
                                     style="Err.TLabel")
            return "break"
        self._end_capture(mods, vk)
        return "break"

    def _end_capture(self, mods, vk):
        self.capturing = False
        self.change_btn.configure(text="Changer", command=self._start_capture)
        app = self.app
        if mods is None:
            app.register_hotkey()
            self.combo_lbl.configure(text=app.hotkey_text())
            self.hk_status.configure(text="Souris sur une question (QCM, formulaire, quiz…), "
                                          "puis ce raccourci.", style="Mut.TLabel")
            return
        old = dict(app.config["hotkey"])
        app.config["hotkey"] = {"mods": mods, "vk": vk}
        if app.register_hotkey():
            save_config(app.config)
            self.hk_status.configure(text="✓ C'est enregistré. Souris sur une question, "
                                          "puis ce raccourci.", style="Ok.TLabel")
        else:
            app.config["hotkey"] = old
            app.register_hotkey()
            self.hk_status.configure(text="Ce raccourci est déjà pris par Windows ou une "
                                          "autre appli : choisis-en un autre.",
                                     style="Err.TLabel")
        self.combo_lbl.configure(text=app.hotkey_text())

    # ---- clé
    def _paste_acces(self):
        import winsys
        t = (winsys.clip_get() or "").strip()
        if t:
            self.acc_var.set(t)
            self._save_acces()

    def _save_acces(self):
        brut = self.acc_var.get()
        self.acc_status.configure(text="Je vérifie ta clé…", style="Mut.TLabel")

        def check():
            ok, msg = self.app.acces.enregistrer(brut)
            log("clé d'accès:", "acceptée" if ok else "refusée", "|", msg)
            def show():
                if self.win:
                    self.acc_status.configure(text=("✓ " if ok else "") + msg,
                                              style="Ok.TLabel" if ok else "Err.TLabel")
                    if ok:
                        self.acc_var.set(self.app.acces.cle())
            self.app.call(show)
        threading.Thread(target=check, daemon=True).start()

    def _paste_key(self):
        import winsys
        t = (winsys.clip_get() or "").strip()
        if t:
            self.key_var.set(t)
            self._save_key()

    def _save_key(self):
        key = "".join(self.key_var.get().split())
        if not key.startswith("sk-ant-"):
            self.key_status.configure(text="Ça ne ressemble pas à une clé Anthropic : elle "
                                           "commence par sk-ant-.", style="Err.TLabel")
            return
        save_api_key(key)
        self.key_var.set(key)
        self.key_status.configure(text="Clé enregistrée, je la vérifie…", style="Mut.TLabel")

        def check():
            msg, ok = "✓ Clé valide : c'est prêt ! Souris sur une question, puis ton raccourci.", True
            try:
                import anthropic
                anthropic.Anthropic(api_key=key, max_retries=0, timeout=15).models.list(limit=1)
            except Exception as e:
                name = type(e).__name__
                ok = False
                if name in ("AuthenticationError", "PermissionDeniedError"):
                    msg = "Clé refusée par Anthropic : recopie-la depuis la console."
                else:
                    msg, ok = "✓ Clé enregistrée (vérification impossible : internet ?).", True
            self.app.call(lambda: self.win and self.key_status.configure(
                text=msg, style="Ok.TLabel" if ok else "Err.TLabel"))
        threading.Thread(target=check, daemon=True).start()

    # ---- réglages
    def _set_model(self, mid):
        self.app.config["ask_model"] = mid
        save_config(self.app.config)

    def _set_page(self):
        self.app.config["ask_page_context"] = bool(self.page_var.get())
        save_config(self.app.config)

    def _set_auto(self):
        import winsys
        try:
            winsys.autostart_set(APP_NAME, autostart_command() if self.auto_var.get() else None)
        except OSError as e:
            log("démarrage auto:", e)


# =====================================================================
# Application
# =====================================================================
class TkUI:
    """Interface vue par le moteur (appelée depuis un autre fil)."""

    def __init__(self, app):
        self.app = app

    def bubble_start(self, x, y):
        self.app.call(self.app.bubble.start, x, y)

    def bubble_update(self, text):
        self.app.call(self.app.bubble.update, text)

    def bubble_finish(self, answer, err, note):
        self.app.call(self.app.bubble.finish, answer, err, note)

    def notify(self, title, text):
        self.app.notify(title, text)


class App:
    def __init__(self):
        import tkinter as tk
        import winsys
        import engine
        import uia
        engine.LOG = uia.LOG = log
        self.config = load_config()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        try:
            self.root.iconbitmap(default=resource("icon.ico"))
        except Exception:
            pass
        self.q = queue.Queue()
        self.bubble = Bubble(self.root)
        self.settings = Settings(self)
        self.busy = threading.Lock()
        self.acces = flow_acces.Acces(SUPPORT_DIR, "windows", VERSION, log)
        self.answer_fn = engine.claude_answer_fn(
            load_api_key, lambda: self.config.get("ask_model", "auto"))
        self.engine = engine.Engine(TkUI(self), self.answer_fn, self.config)
        # 11/12 : self.tray DOIT exister avant register_hotkey (qui le lit),
        # sinon plantage au lancement (« 'App' object has no attribute 'tray' »).
        self.tray = None
        self.hk = winsys.HotkeyThread(self._on_hotkey)
        self.hk.start()
        self.hotkey_ok = self.register_hotkey()
        self.mem_ok = self.hk.set(HK_MEM, *MEM_COMBO)
        self._flash_win = None
        self._maj_en_cours = False
        self._maj_vue = None
        self._start_tray()
        self.root.after(30, self._pump)
        self.acces.surveiller_maj(lambda v: self.call(self._maj_annonce, v))
        log("démarrage", VERSION, "| raccourci", self.hotkey_text(), "| ok", self.hotkey_ok)
        if not self.acces.cle() or not load_api_key() or not self.hotkey_ok:
            self.root.after(400, self.settings.open)
        else:
            threading.Thread(target=self.acces.verifier, daemon=True).start()
            self.notify(APP_NAME, "Prêt : souris sur une question, puis %s."
                        % self.hotkey_text())

    def hotkey_text(self):
        import winsys
        hk = self.config.get("hotkey") or DEFAULTS["hotkey"]
        return winsys.combo_text(hk["mods"], hk["vk"])

    def register_hotkey(self):
        hk = self.config.get("hotkey") or DEFAULTS["hotkey"]
        ok = self.hk.set(HK_ASK, int(hk["mods"]), int(hk["vk"]))
        self.hotkey_ok = ok
        if self.tray is not None:
            self.tray.title = "%s — %s" % (APP_NAME, self.hotkey_text())
        return ok

    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
            img = Image.open(resource("icon.png"))
            menu = pystray.Menu(
                pystray.MenuItem("Flow 2.0 · version %s" % VERSION, None, enabled=False),
                pystray.MenuItem("Réglages…", lambda: self.call(self.settings.open),
                                 default=True),
                pystray.MenuItem("Tester sur un QCM", lambda: webbrowser.open(TEST_URL)),
                pystray.MenuItem(lambda item: self._maj_texte(),
                                 lambda: self.call(self._maj_clic)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quitter Flow 2.0", lambda: self.call(self.quit)))
            self.tray = pystray.Icon("Flow 2.0", img, "%s — %s" % (APP_NAME, self.hotkey_text()),
                                     menu)
            self.tray.run_detached()
        except Exception as e:
            log("icône:", e, traceback.format_exc())
            self.tray = None

    # ---------------------------------------------------- mise à jour
    def _maj_texte(self):
        if self._maj_en_cours:
            return "Mise à jour en cours…"
        v = self.acces.maj_dispo()
        prete = getattr(self, "_maj_prete", None)
        if prete and not (v and flow_acces.plus_recente(v, prete)):
            return "✓ v%s prête (au prochain démarrage)" % prete
        return ("⬆ Mettre à jour vers la v%s" % v) if v else "Rechercher une mise à jour"

    def _maj_annonce(self, v):
        try:
            if self.tray is not None:
                self.tray.update_menu()
        except Exception as e:
            log("maj: menu:", e)
        # 11/12 : mise à jour automatique, sans rien demander.
        # 11/12 : jamais de relance. La version est téléchargée en fond et prise
        # au prochain démarrage de l'appli (connexion, réouverture).
        prete = getattr(self, "_maj_prete", None) or maj_preparee()
        if v and getattr(sys, "frozen", False) and not self._maj_en_cours \
                and not (prete and not flow_acces.plus_recente(v, prete)) \
                and time.time() - getattr(self, "_maj_echec_le", 0) > 3600:
            log("maj: v%s disponible → téléchargement en fond (prise au prochain démarrage)" % v)
            self._maj_installer(v, relancer=False)

    def _maj_clic(self):
        from tkinter import messagebox
        if self._maj_en_cours:
            return
        v = self.acces.chercher_maj() or self.acces.maj_dispo()
        if not v:
            messagebox.showinfo(APP_NAME, "Flow 2.0 est à jour (v%s)." % VERSION)
            return
        if not getattr(sys, "frozen", False):
            messagebox.showinfo(APP_NAME, "Version de développement : mets à jour à la main.")
            return
        log("maj: bouton → installation de la v%s" % v)
        if getattr(self, "_maj_prete", None) == v or maj_preparee() == v:
            # Déjà téléchargée : on la met en place tout de suite (demandé).
            if appliquer_maj_preparee(relancer=True):
                self.quit()
            return
        self._maj_installer(v, relancer=True)

    def _maj_installer(self, v, relancer=True):
        eng = getattr(self, "engine", None)
        if eng is not None and getattr(eng, "_inflight", None):
            # Une analyse est en cours : on réessaie dans une minute.
            threading.Timer(60, lambda: self.call(self._maj_annonce, v)).start()
            return
        self._maj_en_cours = True
        log("maj: téléchargement de la v%s" % v)
        try:
            if self.tray is not None:
                self.tray.update_menu()
        except Exception:
            pass

        def travail():
            import tempfile
            try:
                if not relancer:
                    preparer_maj(v)
                    self._maj_prete = v
                    self._maj_en_cours = False
                    log("maj: v%s téléchargée, prise au prochain démarrage" % v)
                    self.call(self._maj_annonce, None)
                    return
                exe = os.path.abspath(sys.executable)
                dossier = tempfile.mkdtemp(prefix="flow2-maj-")
                neuf = telecharger_exe(os.path.join(dossier, "Flow-2.0-Windows.exe"))
                cmd = script_remplacement(neuf, exe, os.path.join(dossier, "maj.cmd"))
                log("maj: v%s téléchargée, remplacement de" % v, exe)
                lancer_cmd(cmd)
                self.call(self.quit)
            except Exception as e:
                log("maj: échec:", traceback.format_exc())
                self._maj_echec_le = time.time()
                self._maj_en_cours = False
                self.notify(APP_NAME, "La mise à jour n'a pas marché (%s). Retélécharge "
                                      "Flow 2.0 depuis %s." % (e, flow_acces.LIEN_PAGE))
        threading.Thread(target=travail, daemon=True).start()

    def notify(self, title, text):
        # 11/12 : jamais de notification (demande explicite) → journal seulement.
        log("notification coupée:", title, "|", text)

    def call(self, fn, *a):
        self.q.put((fn, a))

    def _pump(self):
        try:
            while True:
                fn, a = self.q.get_nowait()
                try:
                    fn(*a)
                except Exception:
                    log("interface:", traceback.format_exc())
        except queue.Empty:
            pass
        self.root.after(30, self._pump)

    def _on_hotkey(self, hid):
        if hid == HK_ASK:
            threading.Thread(target=self._ask, daemon=True).start()
        elif hid == HK_MEM:
            threading.Thread(target=self._memorize, daemon=True).start()

    def _memorize(self):
        log("raccourci Ctrl + Alt + L | mémoriser")
        try:
            emoji = self.engine.memorize()
        except Exception:
            log("mémoriser:", traceback.format_exc())
            emoji = "❌"
        self.call(self.flash, emoji)

    def flash(self, emoji):
        """Petit emoji près de la souris (ne prend pas le focus)."""
        import tkinter as tk
        import winsys
        try:
            if self._flash_win is not None:
                self._flash_win.destroy()
            x, y = winsys.cursor_pos()
            w = tk.Toplevel(self.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            w.configure(bg="#010101")
            try:
                w.attributes("-transparentcolor", "#010101")
            except Exception:
                pass
            tk.Label(w, text=emoji, font=("Segoe UI Emoji", 26), bg="#010101",
                     fg="#ffffff").pack()
            w.geometry("+%d+%d" % (x + 14, y + 14))
            w.update_idletasks()
            try:
                winsys.make_non_activating(int(w.wm_frame(), 16))
            except Exception:
                pass
            self._flash_win = w
            w.after(1100 if emoji == "✅" else 700,
                    lambda: (w.destroy(), setattr(self, "_flash_win", None)))
        except Exception as e:
            log("flash:", e)

    def _ask(self):
        if not self.busy.acquire(blocking=False):
            log("raccourci: une question est déjà en cours")
            return
        try:
            log("raccourci", self.hotkey_text())
            ok, msg = self.acces.autorise()
            if not ok:
                log("accès refusé:", msg)
                self.notify(APP_NAME, msg)
                self.call(self.settings.open)
                return
            if not load_api_key():
                self.notify(APP_NAME, "Il manque ta clé API Anthropic : colle-la dans la "
                                      "fenêtre de Flow 2.0.")
                self.call(self.settings.open)
                return
            t0 = time.time()
            self.answer_fn.meta = {}
            r = self.engine.on_shortcut() or {}
            if r.get("mode"):
                self._journal(r, time.time() - t0)
        except Exception:
            log("analyse:", traceback.format_exc())
            self.notify(APP_NAME, "Oups, ça n'a pas marché. Réessaie.")
        finally:
            self.busy.release()

    def _journal(self, r, secs):
        """Historique (la personne est prévenue dans les réglages)."""
        meta = self.answer_fn.meta or {}
        usage = meta.get("usage") or {}
        q = r.get("question") or ""
        if r.get("options"):
            q += "\nChoix : " + " / ".join(r["options"])
        self.acces.journal(
            mode=r["mode"], appli=r.get("app", ""), titre=r.get("title", ""),
            question=q, reponse=r.get("answer") or "", modele=meta.get("model", ""),
            erreur=r.get("err") or (r.get("note") if not r.get("typed") and
                                     r["mode"] != "explain" else "") or "",
            duree_ms=int(secs * 1000),
            tokens_entree=usage.get("in"), tokens_sortie=usage.get("out"))

    def quit(self):
        log("quitter")
        try:
            self.hk.clear(HK_ASK)
            self.hk.clear(HK_MEM)
        except Exception:
            pass
        try:
            if self.tray is not None:
                self.tray.stop()
        except Exception:
            pass
        self.root.after(50, lambda: os._exit(0))

    def run(self):
        self.root.mainloop()


# =====================================================================
# Modes spéciaux (fabrication)
# =====================================================================
def selftest(out):
    """Vérifie que l'exe contient tout (lancé par la fabrication)."""
    rep = {"ok": False}
    try:
        import winsys
        winsys.dpi_aware()
        import uia
        import engine  # noqa: F401
        import flow_ask
        import anthropic
        import pystray  # noqa: F401
        from PIL import Image
        import tkinter as tk
        u = uia.U()
        fg = winsys.foreground()
        rep["uia_root"] = u.GetRootElement().CurrentName
        rep["foreground"] = winsys.window_title(fg)
        rep["anthropic"] = anthropic.__version__
        rep["prompt_pc"] = "installé sur le PC de" in flow_ask.SYSTEM
        rep["icon"] = Image.open(resource("icon.png")).size
        r = tk.Tk()
        r.withdraw()
        rep["tk"] = r.tk.call("info", "patchlevel")
        r.destroy()
        rep["clip"] = winsys.clip_set("flow-selftest") and winsys.clip_get() == "flow-selftest"
        import tempfile
        # Le serveur des clés d'accès répond (une clé bidon doit être refusée).
        rep["acces"] = flow_acces.Acces(tempfile.mkdtemp(), "windows", VERSION).enregistrer(
            "flow-AAAAA-AAAAA-AAAAA-AAAAA")
        rep["ok"] = True
    except Exception:
        rep["error"] = traceback.format_exc()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return 0 if rep["ok"] else 1


def startup_test(out):
    """Lance la VRAIE appli (fenêtre, icône, raccourci) 4 s puis la ferme :
    ce que fait un double-clic. Le selftest ne passait pas par App()."""
    rep = {"ok": False}

    def ecrire():
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)

    try:
        import winsys
        winsys.dpi_aware()
        app = App()

        def fin():
            rep.update(ok=True, hotkey_ok=app.hotkey_ok, tray=app.tray is not None,
                       reglages_ouverts=bool(app.settings.win is not None)
                       if hasattr(app.settings, "win") else None)
            ecrire()
            app.quit()
        app.root.after(4000, fin)
        app.run()
    except Exception:
        rep["error"] = traceback.format_exc()
        ecrire()
    return 0 if rep["ok"] else 1


def update_test(out):
    """CI : la dernière version se télécharge et le .cmd remplace bien un .exe."""
    import tempfile
    rep = {"ok": False}
    try:
        d = tempfile.mkdtemp(prefix="flow2-test-maj-Léa-")
        cible, neuf = os.path.join(d, "Flow 2.0.exe"), os.path.join(d, "neuf.exe")
        with open(cible, "w") as f:
            f.write("VIEUX")
        with open(neuf, "w") as f:
            f.write("NEUF")
        lancer_cmd(script_remplacement(neuf, cible, os.path.join(d, "maj.cmd"), relancer=False),
                   attendre=True)
        rep["fichiers"] = sorted(os.listdir(d))
        rep["remplace"] = (os.path.exists(cible) and open(cible).read() == "NEUF"
                           and not os.path.exists(neuf))
        a = flow_acces.Acces(d, "windows", "0.0.1", log)
        rep["derniere"] = a.chercher_maj()
        exe = telecharger_exe(os.path.join(d, "dl.exe"))
        rep["taille"] = os.path.getsize(exe)
        # Mise à jour en fond : préparée sans rien relancer, reconnue au
        # démarrage seulement si plus récente, effacée sinon.
        dm = os.path.join(d, "maj")
        preparer_maj("9.9.9", dm)
        rep["preparee"] = maj_preparee(dm, "1.0.0")
        rep["ignoree_si_deja_a_jour"] = maj_preparee(dm, "9.9.9") is None and not os.path.exists(dm)
        rep["ok"] = bool(rep["remplace"] and rep["derniere"] and rep["taille"] > 5_000_000
                         and rep["preparee"] == "9.9.9" and rep["ignoree_si_deja_a_jour"])
    except Exception:
        rep["error"] = traceback.format_exc()
    with open(out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    return 0 if rep["ok"] else 1


def main():
    args = sys.argv[1:]
    if args[:1] == ["--update-test"]:
        sys.exit(update_test(args[1] if len(args) > 1 else "update.json"))
    if args[:1] == ["--startup-test"]:
        sys.exit(startup_test(args[1] if len(args) > 1 else "startup.json"))
    if args[:1] == ["--selftest"]:
        sys.exit(selftest(args[1] if len(args) > 1 else "selftest.json"))
    if args[:1] == ["--e2e"]:
        import winsys
        winsys.dpi_aware()
        import e2e
        sys.exit(e2e.main(args[1:]))
    import winsys
    winsys.dpi_aware()
    if not winsys.single_instance():
        winsys.message_box("Flow 2.0 est déjà ouvert : son icône est près de l'horloge "
                           "(flèche ^ en bas à droite de l'écran). Clic dessus pour les "
                           "réglages.")
        return
    try:
        if appliquer_maj_preparee():
            return                   # la nouvelle version prend le relais
    except Exception:
        log("maj au démarrage:", traceback.format_exc())
    try:
        App().run()
    except Exception:
        log("plantage:", traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
