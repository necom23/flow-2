"""Flow 2.0 pour Windows — ce qui se passe quand on appuie sur le raccourci.

Même déroulé que la version Mac (flow.py : _analyze_selection, _run_ask_inner) :
1. la question SOUS LA SOURIS (rien à sélectionner), sinon la sélection ;
2. on lit la page (UI Automation) : QCM, case, menu, ou rien ;
3. Claude répond (flow_ask.ask, la même consigne que sur Mac) ;
4. on coche / on remplit / on remplace la sélection / ou une bulle répond.

Sans fenêtre : l'interface (bulle, notifications) est passée en `ui`, et la
réponse de Claude en `answer_fn` (les tests en donnent une fausse).
"""

import os
import re
import threading
import time

import uia
import winsys

LOG = print
PLACEHOLDER = "[à compléter]"
MEM_TTL = 3600         # contexte mémorisé oublié 1 h après le dernier ajout
MEM_MAX = 400000       # caractères gardés au plus (les plus anciens sautent)


class NullUI:
    """Interface muette (tests)."""

    def bubble_start(self, x, y):
        pass

    def bubble_update(self, text):
        pass

    def bubble_finish(self, answer, err, note):
        pass

    def notify(self, title, text):
        pass


def claude_answer_fn(get_key, get_model):
    """Réponse de Claude via flow_ask.ask (streaming)."""
    def answer(req, on_text):
        import flow_ask
        parts, err, note = [], None, ""

        def emit(msg):
            nonlocal err, note
            if "t" in msg:
                parts.append(msg["t"])
                on_text("".join(parts))
            elif "model" in msg:
                answer.meta["model"] = msg["model"]
                LOG("analyse: modèle", msg["model"], "| effort", msg.get("effort"))
            elif "error" in msg:
                err = msg["error"]
            elif "done" in msg:
                answer.meta["usage"] = msg.get("usage") or {}
                LOG("analyse: tokens", msg.get("usage"))
                if msg.get("truncated"):
                    note = "Réponse coupée (trop longue)"
        req = dict(req, model=get_model())
        try:
            flow_ask.ask(req, emit=emit, key=get_key())
        except Exception as e:
            err = "Erreur : %s" % e
        return "".join(parts).strip(), err, note
    answer.meta = {}          # modèle et jetons de la dernière question (historique)
    return answer


class Engine:
    def __init__(self, ui, answer_fn, config):
        self.ui = ui
        self.answer_fn = answer_fn
        self.config = config               # dict : ask_page_context…
        self.own_pid = os.getpid()
        self._inflight = set()             # questions en cours (appuis répétés)
        self._inflight_lock = threading.Lock()
        self._mem, self._mem_t = [], 0.0   # pages mémorisées (Ctrl + Alt + L)

    # ------------------------------------------------- contexte mémorisé
    def memo(self):
        """Texte des pages mémorisées (vide s'il a expiré)."""
        if self._mem and time.time() - self._mem_t > MEM_TTL:
            LOG("contexte mémorisé expiré → oublié")
            self._mem = []
        return "\n\n".join("<document titre=\"%s\">\n%s\n</document>"
                           % (m["title"].replace('"', "'"), m["text"]) for m in self._mem)

    def memorize(self):
        """Ctrl + Alt + L : garde la page sous la souris en mémoire (ou, si du
        texte est sélectionné, seulement cet extrait, qui s'ajoute) ; les
        questions suivantes s'en servent, même sur une autre page. Deux fois
        de suite sur la même page (moins de 4 s) = tout oublier.
        → l'emoji à montrer : ✅ gardée, 🗑️ oubliée, ❌ page illisible."""
        winsys.wait_modifiers_released(2.0)
        x, y = winsys.cursor_pos()
        hwnd = winsys.window_at(x, y) or winsys.foreground()
        pid = winsys.window_pid(hwnd)
        if not hwnd or not pid or pid == self.own_pid:
            LOG("mémoriser: pas de page sous la souris")
            return "❌"
        # Texte sélectionné : on garde seulement cet extrait (presse-papier
        # rendu tel qu'il était).
        sel = ""
        try:
            saved = winsys.clip_get()
            sel = (winsys.copy_selection(timeout=0.5) or "").strip()
            time.sleep(0.05)
            if saved is not None:
                winsys.clip_set(saved)
        except Exception as e:
            LOG("mémoriser: sélection:", e)
        if len(sel) >= 20:
            import hashlib
            title = "Extrait sélectionné %s" % hashlib.sha1(sel.encode("utf-8")).hexdigest()[:8]
            text = sel
            LOG("mémoriser: sélection |", len(sel), "car.")
        else:
            try:
                scan = uia.page_scan(hwnd, "", None) or {}
            except Exception as e:
                LOG("mémoriser: page_scan:", e)
                scan = {}
            title = (scan.get("title") or winsys.window_title(hwnd) or "page").strip()
            text = (scan.get("context") or "").strip()
        now = time.time()
        self.memo()                               # purge si expiré
        if self._mem and now - self._mem_t < 4 and self._mem[-1]["title"] == title:
            self._mem, self._mem_t = [], 0.0
            LOG("mémoriser: contexte vidé (deux fois de suite)")
            return "🗑️"
        if len(text) < 20:
            LOG("mémoriser: page illisible |", len(text), "car.")
            return "❌"
        self._mem = [m for m in self._mem if m["title"] != title]   # même page : mise à jour
        self._mem.append({"title": title, "text": text})
        while len(self._mem) > 1 and sum(len(m["text"]) for m in self._mem) > MEM_MAX:
            self._mem.pop(0)
        self._mem_t = now
        LOG("mémoriser:", title[:60], "|", len(text), "car. | contexte", len(self._mem),
            "doc(s),", sum(len(m["text"]) for m in self._mem), "car.")
        return "✅"

    # --------------------------------------------------------- raccourci
    def on_shortcut(self):
        """Appelé dans un fil à part après le raccourci."""
        winsys.wait_modifiers_released(2.0)
        x, y = winsys.cursor_pos()
        return self.handle_at(x, y)

    def handle_at(self, x, y):
        try:
            hover, pid, info = uia.hover_question(x, y, self.own_pid)
        except Exception as e:
            LOG("hover:", e)
            hover, pid, info = "", 0, {}
        if hover and pid and pid != self.own_pid:
            LOG("analyse: question sous la souris |", repr(hover[:70]))
            hwnd = winsys.window_at(x, y)
            return self.run(hover, pid, hwnd, (x, y), hover=True, point=(x, y))
        saved = winsys.clip_get()
        sel = winsys.copy_selection(timeout=0.6)
        time.sleep(0.05)
        if saved is not None:
            winsys.clip_set(saved)           # on rend le presse-papier d'origine
        hpid = info.get("pid") or 0
        if not sel.strip() and hpid and hpid != self.own_pid:
            # Souris à côté du texte (case, marge, réponse) : la question la
            # plus proche, trouvée dans la page.
            LOG("analyse: rien de lisible sous la souris (", info.get("status"),
                ") → question la plus proche")
            hwnd = winsys.window_at(x, y)
            return self.run("", hpid, hwnd, (x, y), hover=True, point=(x, y))
        if not sel.strip():
            LOG("analyse: rien sous la souris ni sélectionné")
            self.ui.notify("Flow 2.0", "Mets la souris sur la question (ou sélectionne "
                                       "un texte), puis réappuie sur ton raccourci.")
            return {"mode": None}
        hwnd = winsys.foreground()
        return self.run(sel.strip(), winsys.window_pid(hwnd), hwnd, (x, y))

    # ------------------------------------------------------------ analyse
    def _ensure_front(self, pid, hwnd):
        if winsys.window_pid(winsys.foreground()) == pid:
            return True
        winsys.bring_front(hwnd)
        time.sleep(0.15)
        return winsys.window_pid(winsys.foreground()) == pid

    def run(self, text, pid, hwnd, pos, hover=False, point=None):
        app_name = winsys.process_name(pid) or "inconnue"
        role = None if hover else uia.focused_field(pid)
        fill = role is not None
        scan = {}
        try:
            scan = uia.page_scan(hwnd, text, point) or {}
        except Exception as e:
            LOG("page_scan:", e)
        target = None if fill else scan.get("target")
        kind = (target or {}).get("kind")
        field = target if kind == "field" else None
        options, multi = [], False
        if kind == "choice":
            options, multi = [o["label"] for o in target["options"]], target["multi"]
        elif kind == "select":
            options = uia.options_of(target)
        mode = ("fill" if fill else "field" if field
                else "choice" if kind == "choice" or (kind == "select" and len(options) >= 2)
                else "select" if kind == "select" else "explain")
        if mode in ("field", "choice", "select") and scan.get("question"):
            text = scan["question"]
        if not text.strip():
            LOG("analyse: aucune question trouvée près de la souris")
            self.ui.notify("Flow 2.0", "Je ne trouve pas de question ici : mets la souris "
                                       "sur la question ou ses réponses, puis réappuie.")
            return {"mode": None}
        # Appuis répétés : une seule analyse à la fois par question, sinon la
        # réponse serait écrite deux fois.
        key = (pid, " ".join(text.lower().split())[:160])
        with self._inflight_lock:
            if key in self._inflight:
                LOG("analyse: déjà en cours pour cette question → appui ignoré")
                return {"mode": None, "note": "déjà en cours"}
            self._inflight.add(key)
        try:
            return self._answer(text, pid, hwnd, pos, app_name, scan, target, kind, field,
                                options, multi, mode, role)
        finally:
            with self._inflight_lock:
                self._inflight.discard(key)

    def _answer(self, text, pid, hwnd, pos, app_name, scan, target, kind, field,
                options, multi, mode, role):
        single = role == "single" or (field or {}).get("role") == "single"
        LOG("analyse:", len(text), "car. | app", app_name, "| mode", mode)
        if mode == "explain":
            self.ui.bubble_start(*pos)

        def ask(with_page):
            req = {"text": text, "mode": mode, "app": app_name,
                   "title": scan.get("title", "") or winsys.window_title(hwnd),
                   "context": scan.get("context", "") if with_page else "",
                   "full_page": bool(with_page),
                   "field_label": (field or {}).get("label", ""), "single_line": single,
                   "options": options, "multi": multi, "memo": self.memo()}
            on_text = self.ui.bubble_update if mode == "explain" else (lambda t: None)
            return self.answer_fn(req, on_text)

        with_page = bool(self.config.get("ask_page_context", True))
        answer, err, note = ask(with_page)
        if (not err and not with_page and scan.get("context")
                and mode in ("field", "fill", "choice", "select")
                and (PLACEHOLDER in answer
                     or (mode == "choice" and not any(
                         1 <= int(x) <= len(options) for x in re.findall(r"\d+", answer))))):
            LOG("analyse: réponse incomplète sans la page → je relis toute la page")
            answer, err, note = ask(True)
        if not answer and not err:
            err = "Claude n'a rien répondu."
        if single:
            answer = " ".join(answer.split())
        LOG("analyse fin | mode", mode, "| réponse", len(answer), "car. | erreur", err)

        typed = False
        if not err and mode == "choice":
            nums = [int(x) for x in re.findall(r"\d+", answer)]
            picked = [options[i - 1] for i in nums if 1 <= i <= len(options)]
            if not picked:
                note = "Je n'ai pas su choisir : voici ma réponse"
            elif kind == "select":
                if self._ensure_front(pid, hwnd) and uia.select_pick(target, picked[0]):
                    typed = True
                else:
                    note = "Choisis « %s » dans le menu" % picked[0]
            else:
                uia.choose(target, nums)
                typed = True
            LOG("analyse: réponse(s) choisie(s)", picked)
            answer = " · ".join(picked) or answer
        elif not err and mode == "select":
            answer = answer.splitlines()[0].strip()
            if self._ensure_front(pid, hwnd) and uia.select_pick(target, answer):
                typed = True
            else:
                note = "Choisis « %s » dans le menu" % answer
        elif not err and mode == "field":
            now_val = uia._live_value(field)
            if isinstance(now_val, str):
                field["value"] = now_val       # relu juste avant d'écrire
            mine = PLACEHOLDER in (field["value"] or "")
            # 11/12 : l'éditeur Moodle vide contient « \ufeff » (invisible).
            if uia.visible(field["value"]) and not mine:
                note = "Case déjà remplie : je n'y touche pas"
            elif not self._ensure_front(pid, hwnd):
                note = "Tu as changé de fenêtre : rien n'a été rempli"
            else:
                typed = uia.fill_field(field, answer, replace=mine)
                if not typed:
                    note = "Je n'ai pas réussi à écrire dans la case"
        elif not err and mode == "fill":
            if self._ensure_front(pid, hwnd):
                winsys.paste_text(answer)      # remplace la sélection
                typed = True
            else:
                note = "Tu as changé de fenêtre : rien n'a été remplacé"

        if typed:
            pass
        elif mode == "explain":
            self.ui.bubble_finish(answer, err, note)
        else:
            self.ui.notify(note or "Flow 2.0", err or ("Pas écrit : " + answer[:120]))
        return {"mode": mode, "answer": answer, "err": err, "note": note, "typed": typed,
                "options": options, "question": text, "nodes": scan.get("nodes", 0),
                "app": app_name, "title": scan.get("title", "")}
