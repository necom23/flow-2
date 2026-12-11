"""Flow 2.0 pour Windows — accès au système (Win32 via ctypes).

Presse-papier, frappes et clics simulés, souris, fenêtre au premier plan,
raccourci global (RegisterHotKey : pas de « hook » clavier, rien n'écoute
les autres touches), démarrage avec Windows, instance unique.
"""

import ctypes
import os
import queue
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

# --------------------------------------------------------------- signatures
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
user32.IsClipboardFormatAvailable.restype = wt.BOOL
user32.GetClipboardSequenceNumber.restype = wt.DWORD
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL

user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.WindowFromPoint.argtypes = [wt.POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetKeyNameTextW.argtypes = [wt.LONG, wt.LPWSTR, ctypes.c_int]
user32.MessageBoxW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.UINT]
user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HANDLE
user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.c_void_p]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.GetCurrentThreadId.restype = wt.DWORD

if ctypes.sizeof(ctypes.c_void_p) == 8:
    _GetWindowLong = user32.GetWindowLongPtrW
    _SetWindowLong = user32.SetWindowLongPtrW
else:
    _GetWindowLong = user32.GetWindowLongW
    _SetWindowLong = user32.SetWindowLongW
_GetWindowLong.argtypes = [wt.HWND, ctypes.c_int]
_GetWindowLong.restype = ctypes.c_ssize_t
_SetWindowLong.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
_SetWindowLong.restype = ctypes.c_ssize_t


def dpi_aware():
    """Coordonnées en vrais pixels partout (souris, UI Automation, fenêtres)."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # Per-Monitor v2
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ------------------------------------------------------------ presse-papier
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _open_clip():
    for _ in range(25):                    # une autre app peut le tenir un instant
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clip_get():
    """Texte du presse-papier ; "" s'il est vide, None s'il contient autre
    chose que du texte (image, fichiers) ou s'il est inaccessible."""
    if not _open_clip():
        return None
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return None
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = kernel32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def clip_set(text):
    if text is None:
        return False
    if not _open_clip():
        return False
    try:
        user32.EmptyClipboard()
        buf = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(buf)
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not h:
            return False
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, buf, size)
        kernel32.GlobalUnlock(h)
        return bool(user32.SetClipboardData(CF_UNICODETEXT, h))
    finally:
        user32.CloseClipboard()


def clip_seq():
    return int(user32.GetClipboardSequenceNumber())


# ------------------------------------------------------- clavier et souris
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x1, 0x2, 0x4
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x2, 0x4

VK_SHIFT, VK_CONTROL, VK_MENU = 0x10, 0x11, 0x12
VK_LWIN, VK_RWIN = 0x5B, 0x5C
VK_LBUTTON, VK_ESCAPE = 0x01, 0x1B
MODIFIER_VKS = {VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN,
                0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}


def _send(inputs):
    arr = (INPUT * len(inputs))(*inputs)
    return user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _key(vk, up=False):
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0,
                        time=0, dwExtraInfo=0)
    return i


def key_combo(*vks):
    """Appuie les touches dans l'ordre, puis les relâche à l'envers (Ctrl+C…)."""
    seq = [_key(v) for v in vks] + [_key(v, up=True) for v in reversed(vks)]
    _send(seq)


def type_unicode(text):
    """Tape du texte caractère par caractère (sans passer par le presse-papier)."""
    data = text.encode("utf-16-le")
    for k in range(0, len(data), 2):
        code = int.from_bytes(data[k:k + 2], "little")
        down = INPUT(type=INPUT_KEYBOARD)
        down.u.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0,
                               dwExtraInfo=0)
        up = INPUT(type=INPUT_KEYBOARD)
        up.u.ki = KEYBDINPUT(wVk=0, wScan=code,
                             dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0,
                             dwExtraInfo=0)
        _send([down, up])
        time.sleep(0.01)


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def wait_modifiers_released(timeout=2.0):
    """Le raccourci vient d'être pressé : on attend que Ctrl / Alt / Maj / Win
    soient relâchés, sinon notre Ctrl+C partirait avec Alt en plus."""
    end = time.time() + timeout
    while time.time() < end:
        if not any(key_down(v) for v in (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN)):
            return True
        time.sleep(0.02)
    return False


def cursor_pos():
    p = wt.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def set_cursor(x, y):
    user32.SetCursorPos(int(x), int(y))


def click_at(x, y, restore=True):
    """Vrai clic gauche en (x, y), puis la souris revient où elle était."""
    ox, oy = cursor_pos()
    set_cursor(x, y)
    time.sleep(0.05)
    a, b = INPUT(type=INPUT_MOUSE), INPUT(type=INPUT_MOUSE)
    a.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTDOWN, time=0,
                        dwExtraInfo=0)
    b.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_LEFTUP, time=0,
                        dwExtraInfo=0)
    _send([a])
    time.sleep(0.03)
    _send([b])
    time.sleep(0.05)
    if restore:
        set_cursor(ox, oy)


def copy_selection(timeout=0.6):
    """Ctrl+C dans l'app au premier plan ; le texte copié, "" si rien n'est
    sélectionné (le presse-papier ne change pas)."""
    before = clip_seq()
    key_combo(VK_CONTROL, ord("C"))
    end = time.time() + timeout
    while time.time() < end:
        if clip_seq() != before:
            time.sleep(0.03)
            return clip_get() or ""
        time.sleep(0.02)
    return ""


def paste_text(text, restore=True):
    """Colle `text` là où est le curseur (Ctrl+V), puis rend le presse-papier."""
    # Alt / Win / Maj encore enfoncées (raccourci de Flow) changeraient Ctrl+V
    # en autre chose : on attend qu'elles soient relâchées (4 s au plus).
    end = time.time() + 4
    while time.time() < end and any(key_down(v) for v in (0x12, 0x5B, 0x5C, 0x10)):
        time.sleep(0.05)
    saved = clip_get() if restore else None
    clip_set(text)
    time.sleep(0.03)
    key_combo(VK_CONTROL, ord("V"))
    time.sleep(0.45)                       # l'app lit le presse-papier
    if restore and saved is not None:
        clip_set(saved)


# ----------------------------------------------------------------- fenêtres
GA_ROOT = 2


def window_at(x, y):
    h = user32.WindowFromPoint(wt.POINT(int(x), int(y)))
    return user32.GetAncestor(h, GA_ROOT) if h else None


def foreground():
    return user32.GetForegroundWindow()


def window_pid(hwnd):
    pid = wt.DWORD(0)
    if hwnd:
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_title(hwnd):
    if not hwnd:
        return ""
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def process_name(pid):
    """« chrome », « msedge », « WINWORD »… ("" si inconnu)."""
    h = kernel32.OpenProcess(0x1000, False, pid)        # QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wt.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return os.path.splitext(os.path.basename(buf.value))[0]
        return ""
    finally:
        kernel32.CloseHandle(h)


def bring_front(hwnd):
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD)]


def work_area(x, y):
    """Zone utile (sans la barre des tâches) de l'écran qui contient (x, y)."""
    mon = user32.MonitorFromPoint(wt.POINT(int(x), int(y)), 2)    # NEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if mon and user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        r = mi.rcWork
        return r.left, r.top, r.right, r.bottom
    return 0, 0, 1920, 1080


GWL_EXSTYLE = -20
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x8, 0x80, 0x08000000
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wt.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40


def make_non_activating(hwnd):
    """Bulle : ne prend jamais le focus (on reste dans l'app d'origine)."""
    ex = _GetWindowLong(hwnd, GWL_EXSTYLE)
    _SetWindowLong(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
                   | WS_EX_TOPMOST)


def show_no_activate(hwnd):
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW)


def round_corners(hwnd):
    """Coins arrondis (Windows 11 ; sans effet ailleurs)."""
    try:
        pref = ctypes.c_int(2)                                    # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def message_box(text, title="Flow 2.0"):
    user32.MessageBoxW(None, text, title, 0x40)                   # MB_ICONINFORMATION


# ------------------------------------------------------- raccourci global
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_APP = 0x0312, 0x8000


class HotkeyThread(threading.Thread):
    """RegisterHotKey dans un fil qui a sa propre boucle de messages.
    set(id, mods, vk) → True si Windows l'a accepté (False : déjà pris)."""

    def __init__(self, on_hotkey):
        super().__init__(daemon=True, name="hotkeys")
        self.on_hotkey = on_hotkey
        self.tid = None
        self.ready = threading.Event()
        self.jobs = queue.Queue()
        self.active = set()

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)    # crée la file
        self.ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.on_hotkey(int(msg.wParam))
                except Exception:
                    pass
            elif msg.message == WM_APP:
                while not self.jobs.empty():
                    job, hid, mods, vk, res = self.jobs.get()
                    if hid in self.active:
                        user32.UnregisterHotKey(None, hid)
                        self.active.discard(hid)
                    ok = True
                    if job == "set":
                        ok = bool(user32.RegisterHotKey(None, hid, mods | MOD_NOREPEAT, vk))
                        if ok:
                            self.active.add(hid)
                    res.put(ok)

    def _do(self, job, hid, mods=0, vk=0):
        self.ready.wait(3)
        res = queue.Queue()
        self.jobs.put((job, hid, mods, vk, res))
        user32.PostThreadMessageW(self.tid, WM_APP, 0, 0)
        try:
            return res.get(timeout=3)
        except queue.Empty:
            return False

    def set(self, hid, mods, vk):
        return self._do("set", hid, mods, vk)

    def clear(self, hid):
        return self._do("clear", hid)


def vk_name(vk):
    names = {0x20: "Espace", 0x0D: "Entrée", 0x09: "Tab", 0x08: "Retour arrière",
             0x2E: "Suppr", 0x2D: "Inser", 0x24: "Début", 0x23: "Fin",
             0x21: "Page préc.", 0x22: "Page suiv.", 0x25: "←", 0x26: "↑",
             0x27: "→", 0x28: "↓", 0x13: "Pause", 0x91: "Arrêt défil"}
    if vk in names:
        return names[vk]
    if 0x70 <= vk <= 0x87:
        return "F%d" % (vk - 0x6F)
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x60 <= vk <= 0x69:
        return "Pavé %d" % (vk - 0x60)
    ch = user32.MapVirtualKeyW(vk, 2) & 0xFFFF                     # MAPVK_VK_TO_CHAR
    if ch:
        return chr(ch).upper()
    sc = user32.MapVirtualKeyW(vk, 0)
    buf = ctypes.create_unicode_buffer(64)
    if user32.GetKeyNameTextW(sc << 16, buf, 64):
        return buf.value
    return "Touche %d" % vk


def combo_text(mods, vk):
    parts = []
    if mods & MOD_CONTROL:
        parts.append("Ctrl")
    if mods & MOD_ALT:
        parts.append("Alt")
    if mods & MOD_SHIFT:
        parts.append("Maj")
    if mods & MOD_WIN:
        parts.append("Win")
    parts.append(vk_name(vk))
    return " + ".join(parts)


def current_mods():
    m = 0
    if key_down(VK_CONTROL):
        m |= MOD_CONTROL
    if key_down(VK_MENU):
        m |= MOD_ALT
    if key_down(VK_SHIFT):
        m |= MOD_SHIFT
    if key_down(VK_LWIN) or key_down(VK_RWIN):
        m |= MOD_WIN
    return m


# ------------------------------------------------- démarrage avec Windows
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_get(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def autostart_set(name, command):
    """command=None → retire Flow 2.0 du démarrage."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                        winreg.KEY_SET_VALUE) as k:
        if command:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass


# ------------------------------------------------------- instance unique
_mutex = None


def single_instance(name="Local\\Flow2.0-Windows"):
    """False si Flow 2.0 tourne déjà."""
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183                         # ALREADY_EXISTS
