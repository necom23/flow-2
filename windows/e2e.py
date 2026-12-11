"""Test de bout en bout de Flow 2.0 pour Windows, sur une vraie page.

Lancé par la fabrication (GitHub Actions, vrai Windows) : ouvre le QCM de
test dans un navigateur, met la souris sur chaque question et lance le même
déroulé que le raccourci. Seule la réponse de Claude est simulée (la bonne,
lue dans la page) : on teste la lecture de la page et les clics, pas Claude.

Usage : Flow-2.0.exe --e2e <chrome|edge|firefox> <test.html> <rapport.json>
"""

import ctypes
import html as htmlmod
import json
import os
import re
import subprocess
import time
import traceback
import unicodedata
from ctypes import wintypes as wt
from pathlib import Path

import engine
import uia
import winsys

BROWSERS = {
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
    "firefox": [r"C:\Program Files\Mozilla Firefox\firefox.exe"],
}

_LINES = []


def log(*a):
    line = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    _LINES.append(line)


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join(s.split())


def parse(path):
    """Questions de la page : test.html (<p class="qt">) ou la copie Moodle
    (<div class="qtext"><p>…</p>, avec du gras dans la phrase)."""
    s = open(path, encoding="utf-8").read()
    out = []
    for m in re.finditer(r'data-k="(\d+)" data-exp="([^"]*)"[^>]*>'
                         r'(.*?)(?:<p class="qt">|<div class="qtext"><p>)(.*?)</p>', s, re.S):
        q = htmlmod.unescape(re.sub(r"<[^>]+>", "", m.group(4)))
        q = " ".join(q.split())
        out.append({"k": int(m.group(1)), "exp": htmlmod.unescape(m.group(2)), "q": q})
    return out


def page_title(path):
    m = re.search(r"<title>(.*?)</title>", open(path, encoding="utf-8").read(), re.S)
    return htmlmod.unescape(m.group(1)).split("—")[0].strip()[:20] if m else "QCM d"


def fake_answer(qs):
    """Ce que Claude répondrait, à partir des bonnes réponses de la page."""
    def answer(req, on_text):
        t = norm(req["text"])
        q = next((x for x in qs if norm(x["q"]) in t or t in norm(x["q"])), None)
        exp = q["exp"] if q else "bulle"
        mode = req["mode"]
        log("   claude(faux) mode", mode, "| question", req["text"][:60], "| options",
            req.get("options"), "| page", len(req.get("context") or ""), "car.")
        if mode == "choice":
            want = [norm(w) for w in exp.split("|")]
            nums = [i + 1 for i, o in enumerate(req.get("options") or [])
                    if any(norm(o) == w or norm(o).endswith(" " + w) for w in want)]
            return (", ".join(map(str, nums)) or "0"), None, ""
        if mode in ("field", "fill", "select"):
            if exp == "*":
                return ("Le pixel Meta mesure ce que font les visiteurs sur le site. Il "
                        "sert à suivre les ventes et à mieux cibler les publicités."), None, ""
            return exp.lstrip("~"), None, ""
        on_text("Oui")
        return "Oui : l'eau bout à 100 °C au niveau de la mer.", None, ""
    return answer


class RecUI(engine.NullUI):
    def __init__(self):
        self.events = []

    def bubble_start(self, x, y):
        self.events.append("bulle")

    def bubble_finish(self, answer, err, note):
        self.events.append("bulle: " + (answer or err or "")[:60])

    def notify(self, title, text):
        self.events.append("notif: %s | %s" % (title, text[:80]))


EnumWindowsProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def find_window(title_part, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        found = []

        def cb(h, _):
            if ctypes.windll.user32.IsWindowVisible(h):
                t = winsys.window_title(h)
                if title_part in t:
                    found.append(h)
            return True
        ctypes.windll.user32.EnumWindows(EnumWindowsProc(cb), 0)
        if found:
            return found[0]
        time.sleep(0.5)
    return None


def find_question(hwnd, text, timeout=8, prefix=False):
    """Élément texte de la page qui contient la question (le navigateur
    n'expose sa page qu'après la première demande : on réessaie)."""
    end = time.time() + timeout
    while True:
        try:
            el = _find_question(hwnd, text, prefix)
        except Exception as e:          # page pas encore prête (COMError)
            log("find_question: page pas prête", e)
            el = None
        if el is not None or time.time() > end:
            return el
        time.sleep(0.5)


def _find_question(hwnd, text, prefix=False):
    u = uia.U()
    root = u.ElementFromHandle(hwnd)
    doc = uia._find_document(root) or root
    snap = uia._snapshot(doc)
    if snap is None:
        return None
    want, stack = norm(text), [snap]
    while stack:
        el = stack.pop()
        if uia._val(el, uia.P_CT) == uia.T_TEXT:
            nm = norm(uia._s(el, uia.P_NAME))
            if (nm.startswith(want) if prefix else want in nm):
                return el
        stack.extend(reversed(uia._kids(el)))
    return None


def dump_tree(hwnd, max_lines=700):
    """Relevé brut de la page (type, nom, valeur modifiable ?) pour diagnostiquer."""
    u = uia.U()
    doc = uia._find_document(u.ElementFromHandle(hwnd))
    snap = uia._snapshot(doc)
    out, stack = [], [(snap, 0)] if snap is not None else []
    while stack and len(out) < max_lines:
        el, d = stack.pop()
        kids = uia._kids(el)
        out.append("%s%s %d %r v=%s ro=%s val=%r" % (
            "  " * min(d, 20), uia._val(el, uia.P_CT), len(kids),
            uia._s(el, uia.P_NAME)[:50], uia._val(el, uia.P_VALUE_OK),
            uia._val(el, uia.P_READONLY), uia._s(el, uia.P_VALUE)[:30]))
        stack.extend((k, d + 1) for k in reversed(kids))
    return out


def page_texts(hwnd):
    u = uia.U()
    snap = uia._snapshot(uia._find_document(u.ElementFromHandle(hwnd)))
    out, stack = [], [snap] if snap is not None else []
    while stack:
        el = stack.pop()
        if uia._val(el, uia.P_CT) == uia.T_TEXT:
            out.append(uia._s(el, uia.P_NAME))
        stack.extend(reversed(uia._kids(el)))
    return out


def main(args):
    browser, page, out = args[0], args[1], args[2]
    engine.LOG = uia.LOG = log
    rep = {"browser": browser, "results": [], "score": None}
    proc = None
    try:
        exe = next((p for p in BROWSERS[browser] if os.path.exists(p)), None)
        if not exe:
            raise RuntimeError("navigateur introuvable : " + browser)
        url = Path(page).resolve().as_uri()
        prof = os.path.join(os.environ.get("TEMP", "."), "flow-e2e-" + browser)
        os.makedirs(prof, exist_ok=True)
        if browser == "firefox":
            cmd = [exe, "-no-remote", "-profile", prof, "-new-window", url]
        else:
            cmd = [exe, "--user-data-dir=" + prof, "--no-first-run",
                   "--no-default-browser-check", "--start-maximized", "--new-window",
                   "--disable-features=Translate,msEdgeWelcomePage,msImplicitSignin",
                   "--disable-sync", url]
        log("lance", cmd)
        proc = subprocess.Popen(cmd)
        hwnd = find_window(page_title(page))
        if not hwnd:
            raise RuntimeError("fenêtre du QCM introuvable")
        ctypes.windll.user32.ShowWindow(hwnd, 3)                   # agrandie
        winsys.bring_front(hwnd)
        time.sleep(3)
        qs = parse(page)
        eng = engine.Engine(RecUI(), fake_answer(qs), {"ask_page_context": True})
        for q in qs:
            r = {"k": q["k"], "exp": q["exp"]}
            try:
                winsys.bring_front(hwnd)
                # Phrase entière ; sinon son début (le gras la coupe en morceaux).
                el = (find_question(hwnd, q["q"], timeout=4)
                      or find_question(hwnd, q["q"][:18], timeout=3, prefix=True))
                if el is None:
                    r["err"] = "question introuvable"
                    rep["results"].append(r)
                    log("Q%d introuvable" % q["k"])
                    continue
                # Comme quelqu'un qui clique à côté avant de passer à la suite :
                # l'éditeur rempli juste avant perd le curseur (sinon il ramène
                # la page vers lui pendant qu'on vise la question suivante).
                winsys.set_cursor(12, 300)
                winsys.click_at(12, 300)
                time.sleep(0.6)
                uia.scroll_into_view(el)
                time.sleep(1.2)
                rc = uia.element_rect(el)
                # Un éditeur qui garde le curseur peut ramener la page vers lui
                # après coup : on attend que la question ne bouge plus.
                for _ in range(6):
                    time.sleep(0.4)
                    rc2 = uia.element_rect(el)
                    if rc2 == rc:
                        break
                    uia.scroll_into_view(el)
                    rc = rc2
                x = rc[0] + min(40, max(4, (rc[2] - rc[0]) // 3))
                y = (rc[1] + rc[3]) // 2
                winsys.set_cursor(x, y)
                time.sleep(0.3)
                # Vérifie ce qui est VRAIMENT sous la souris (Chrome annonce
                # parfois la position avant d'avoir fini de défiler).
                for _ in range(4):
                    seen, _p, _i = uia.hover_question(x, y)
                    if seen and norm(seen)[:15] in norm(q["q"]):
                        break
                    log("Q%d sous la souris : %r, je revise" % (q["k"], (seen or "")[:40]))
                    uia.scroll_into_view(el)
                    time.sleep(1.5)
                    rc = uia.element_rect(el)
                    x = rc[0] + min(40, max(4, (rc[2] - rc[0]) // 3))
                    y = (rc[1] + rc[3]) // 2
                    winsys.set_cursor(x, y)
                    time.sleep(0.3)
                log("Q%d souris en" % q["k"], (x, y), "| rect", rc, q["q"][:50])
                eng.ui.events = []
                t0 = time.time()
                res = eng.handle_at(x, y)
                r.update({k: res.get(k) for k in ("mode", "answer", "err", "note", "typed",
                                                  "options", "nodes")})
                r["secs"] = round(time.time() - t0, 2)
                r["ui"] = eng.ui.events
                log("Q%d →" % q["k"], json.dumps(r, ensure_ascii=False))
            except Exception:
                r["err"] = traceback.format_exc()
                log("Q%d plantage" % q["k"], r["err"])
            rep["results"].append(r)
            time.sleep(0.4)
        time.sleep(1.2)
        if "moodle" in page.lower():
            # Viser large : souris à côté de la question, sur une réponse, à
            # droite des réponses, dans la case. Flow doit retrouver la question.
            rep["in_field"] = []
            try:
                u = uia.U()
                doc = uia._find_document(u.ElementFromHandle(hwnd))
                nodes = uia.walk(uia._snapshot(doc))
                blocks = uia._question_blocks(nodes)
                log("viser: %d questions" % len(blocks))
                for bl in blocks:
                    exp = nodes[bl["last"]]["text"].strip()
                    winsys.set_cursor(12, 300)
                    winsys.click_at(12, 300)
                    first_part = bl["parts"][0]["el"]
                    uia.scroll_into_view(first_part)
                    time.sleep(1.5)
                    nodes = uia.walk(uia._snapshot(doc))        # positions à jour
                    bl = next((x for x in uia._question_blocks(nodes)
                               if nodes[x["last"]]["text"].strip() == exp), None)
                    if bl is None:
                        rep["in_field"].append({"seen": "bloc perdu: " + exp[:40], "ok": False})
                        continue
                    f = uia._node_rect(nodes[bl["last"]])
                    probes = []
                    if f:
                        probes.append(("à droite de la question", f[2] + 120, (f[1] + f[3]) // 2))
                    for prt in bl["parts"][:1]:
                        r = uia._node_rect(prt)
                        if not r:
                            continue
                        if prt["kind"] == "field":
                            probes.append(("dans la case", (r[0] + r[2]) // 2, r[1] + min(25, (r[3] - r[1]) // 2)))
                        else:
                            probes.append(("sur la réponse", r[0] + 4, (r[1] + r[3]) // 2))
                            probes.append(("à droite des réponses", r[0] + 600, (r[1] + r[3]) // 2))
                    for quoi, x, y in probes:
                        winsys.set_cursor(x, y)
                        time.sleep(0.3)
                        seen, _p, info = uia.hover_question(x, y)
                        sc = uia.page_scan(hwnd, seen or "", (x, y)) or {}
                        q = (sc.get("question") or "").strip()
                        ok = q[:30] == exp[:30] and sc.get("target") is not None
                        rep["in_field"].append({"quoi": quoi, "pos": [x, y], "seen": q[:80], "ok": ok})
                        log("viser", quoi, (x, y), "→", repr(q[:60]), "ok" if ok else "RATÉ (attendu %r)" % exp[:40])
            except Exception:
                rep["in_field"].append({"err": traceback.format_exc(), "ok": False})
            # Mémoire (Ctrl + Alt + L) : la page entière gardée, puis oubliée
            # au deuxième appui.
            try:
                winsys.set_cursor(12, 300)
                time.sleep(0.3)
                e1 = eng.memorize()
                memo = eng.memo()
                q1 = norm(qs[0]["q"])[:25]
                e2 = eng.memorize()
                ok = e1 == "✅" and q1 in norm(memo) and e2 == "🗑️" and not eng.memo()
                rep["memoire"] = {"ok": ok, "car": len(memo), "emojis": [e1, e2]}
                log("mémoire", "ok" if ok else "RATÉ", rep["memoire"])
                # Sélection + Ctrl + Alt + L : seulement l'extrait (indicatif).
                el = find_question(hwnd, qs[0]["q"], timeout=4)
                if el is not None:
                    uia.scroll_into_view(el)
                    time.sleep(0.8)
                    rc = uia.element_rect(el)
                    x, y = rc[0] + 10, (rc[1] + rc[3]) // 2
                    for _ in range(3):                       # triple clic = la ligne
                        winsys.click_at(x, y, restore=False)
                    time.sleep(0.4)
                    winsys.clip_set("PRESSE-PAPIER")
                    e3 = eng.memorize()
                    m = eng.memo()
                    rep["selection"] = {"emoji": e3, "car": len(m), "extrait": "Extrait" in m,
                                        "presse_papier": winsys.clip_get() == "PRESSE-PAPIER"}
                    log("sélection", rep["selection"], repr(m[:120]))
                    eng.memorize()
            except Exception:
                rep["memoire"] = {"ok": False, "err": traceback.format_exc()}
            try:
                rep["tree"] = dump_tree(hwnd)
            except Exception:
                rep["tree"] = [traceback.format_exc()]
        texts = page_texts(hwnd)
        rep["score"] = next((t for t in texts if re.fullmatch(r"\d+ / \d+", t.strip())), None)
        rep["statuses"] = [t for t in texts if t.startswith(("✓", "✗", "pas répondu"))]
        try:
            from PIL import ImageGrab
            ImageGrab.grab(all_screens=True).save(os.path.splitext(out)[0] + ".png")
        except Exception as e:
            log("capture:", e)
    except Exception:
        rep["fatal"] = traceback.format_exc()
    finally:
        rep["log"] = _LINES
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=1)
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
    return 0
