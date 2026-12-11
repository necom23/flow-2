"""Flow 2.0 pour Windows — lecture et action dans les fenêtres (UI Automation).

Équivalent Windows de l'Accessibilité macOS de la version Mac (flow.py :
_ax_walk, _find_target, ax_page_scan, ax_choose, ax_hover_question…) : on lit
la page en une liste ordonnée de textes, cases, réponses de QCM, menus et
boutons, on retrouve la question, puis ce qui sert à y répondre.
La logique de choix (_find_target et ses règles) est la MÊME que sur Mac :
garder les deux en phase quand l'une change.
"""

import re
import threading
import time

import comtypes
import comtypes.client

try:
    from comtypes.gen import UIAutomationClient as UIA
except ImportError:
    comtypes.client.GetModule("UIAutomationCore.dll")
    from comtypes.gen import UIAutomationClient as UIA

import winsys

LOG = print                               # remplacé par flow2.py (journal)


def _c(name, default):
    return getattr(UIA, name, default)


# Propriétés
P_RECT = _c("UIA_BoundingRectanglePropertyId", 30001)
P_PID = _c("UIA_ProcessIdPropertyId", 30002)
P_CT = _c("UIA_ControlTypePropertyId", 30003)
P_LOCTYPE = _c("UIA_LocalizedControlTypePropertyId", 30004)
P_NAME = _c("UIA_NamePropertyId", 30005)
P_ENABLED = _c("UIA_IsEnabledPropertyId", 30010)
P_HELP = _c("UIA_HelpTextPropertyId", 30013)
P_OFFSCREEN = _c("UIA_IsOffscreenPropertyId", 30022)
P_FRAMEWORK = _c("UIA_FrameworkIdPropertyId", 30024)
P_INVOKE_OK = _c("UIA_IsInvokePatternAvailablePropertyId", 30031)
P_VALUE_OK = _c("UIA_IsValuePatternAvailablePropertyId", 30043)
P_VALUE = _c("UIA_ValueValuePropertyId", 30045)
P_READONLY = _c("UIA_ValueIsReadOnlyPropertyId", 30046)
P_SELECTED = _c("UIA_SelectionItemIsSelectedPropertyId", 30079)
P_TOGGLE = _c("UIA_ToggleToggleStatePropertyId", 30086)
P_LEGACY_ACTION = _c("UIA_LegacyIAccessibleDefaultActionPropertyId", 30100)

# Types de contrôle
T_BUTTON, T_CHECKBOX, T_COMBO, T_EDIT = 50000, 50002, 50003, 50004
T_LINK, T_IMAGE, T_LISTITEM, T_LIST = 50005, 50006, 50007, 50008
T_RADIO, T_SPINNER, T_TEXT, T_CUSTOM = 50013, 50016, 50020, 50025
T_GROUP, T_DATAITEM, T_DOCUMENT, T_WINDOW, T_PANE = 50026, 50029, 50030, 50032, 50033
T_MENU, T_MENUBAR, T_MENUITEM, T_TOOLBAR = 50009, 50010, 50011, 50021
# Barres d'un éditeur de texte (Gras, Italique, Modifier, Insérer…) : jamais
# des réponses (11/12 : prises pour un QCM dans Moodle).
_SKIP = (T_MENU, T_MENUBAR, T_MENUITEM, T_TOOLBAR)

# Motifs (patterns)
PAT_INVOKE, PAT_VALUE, PAT_EXPAND = 10000, 10002, 10005
PAT_SELITEM, PAT_TOGGLE, PAT_SCROLLITEM, PAT_LEGACY = 10010, 10015, 10017, 10018

SCOPE_ELEMENT, SCOPE_SUBTREE = 1, 7
BROWSER_FRAMEWORKS = {"Chrome", "Gecko"}

_PROPS = [P_CT, P_NAME, P_VALUE, P_ENABLED, P_SELECTED, P_TOGGLE, P_INVOKE_OK,
          P_HELP, P_LOCTYPE, P_RECT, P_READONLY, P_LEGACY_ACTION, P_VALUE_OK]

_tls = threading.local()


def U():
    """Objet UI Automation du fil courant (un par fil, en MTA)."""
    u = getattr(_tls, "u", None)
    if u is None:
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        try:
            u = comtypes.client.CreateObject(UIA.CUIAutomation8,
                                             interface=UIA.IUIAutomation2)
            u.ConnectionTimeout = 3000
            u.TransactionTimeout = 6000
        except Exception:
            u = comtypes.client.CreateObject(UIA.CUIAutomation,
                                             interface=UIA.IUIAutomation)
        _tls.u = u
        _tls.cr = None
    return u


def _cache_request():
    if getattr(_tls, "cr", None) is None:
        u = U()
        cr = u.CreateCacheRequest()
        for p in _PROPS:
            cr.AddProperty(p)
        cr.TreeScope = SCOPE_SUBTREE
        cr.TreeFilter = u.ControlViewCondition
        _tls.cr = cr
    return _tls.cr


# ------------------------------------------------------------- lecture
def _val(el, pid, cached=True):
    try:
        v = el.GetCachedPropertyValue(pid) if cached else el.GetCurrentPropertyValue(pid)
    except Exception:
        return None
    if isinstance(v, (str, int, float, bool, tuple, list)):
        return v
    return None                            # « non pris en charge » (objet COM)


def _s(el, pid, cached=True):
    v = _val(el, pid, cached)
    return v if isinstance(v, str) else ""


def _kids(el):
    try:
        arr = el.GetCachedChildren()
    except Exception:
        return []
    if not arr:
        return []
    try:
        return [arr.GetElement(i) for i in range(arr.Length)]
    except Exception:
        return []


def _rect(el, cached=True):
    """(gauche, haut, droite, bas) en pixels écran, ou None."""
    v = _val(el, P_RECT, cached)
    if isinstance(v, (tuple, list)) and len(v) == 4:
        x, y, w, h = v                     # UIA : gauche, haut, largeur, hauteur
        return x, y, x + w, y + h
    try:
        r = el.CurrentBoundingRectangle
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return None


def _checked(el, cached=True):
    return _val(el, P_TOGGLE, cached) == 1 or _val(el, P_SELECTED, cached) is True


def _norm(s):
    return " ".join(str(s or "").lower().split())


def _text_of(el, limit=40):
    """Texte visible d'un élément et de ses enfants (déjà en cache)."""
    out, stack = [], [el]
    while stack and limit > 0:
        limit -= 1
        e = stack.pop()
        ct = _val(e, P_CT)
        if ct == T_TEXT:
            t = (_s(e, P_NAME) or _s(e, P_VALUE)).strip()
            if t:
                out.append(t)
            continue
        if ct == T_IMAGE:                  # réponse en image : son texte alternatif
            t = _s(e, P_NAME).strip()
            if t:
                out.append(t)
            continue
        stack.extend(reversed(_kids(e)))
    return " ".join(out)


def _single_line(el, cached=True):
    r = _rect(el, cached)
    return bool(r) and (r[3] - r[1]) < 46


def _is_search(el):
    lt = _s(el, P_LOCTYPE).lower()
    return "search" in lt or "recherche" in lt


_CONTROLS = (T_RADIO, T_CHECKBOX, T_EDIT, T_SPINNER, T_COMBO, T_BUTTON)


def _has_control(el, limit=30):
    """Une vraie case (radio, case à cocher, champ…) dans l'élément ?"""
    stack = list(_kids(el))
    while stack and limit > 0:
        limit -= 1
        e = stack.pop()
        if _val(e, P_CT) in _CONTROLS:
            return True
        stack.extend(_kids(e))
    return False


def _inline_para(el, kids=None):
    """Texte d'un paragraphe coupé par du gras / un lien (11/12, Moodle :
    « which of the following is <b>not</b> explicitly… » lu en 3 morceaux →
    question tronquée et case introuvable). None sinon."""
    kids = list(_kids(el)) if kids is None else list(kids)
    if not 2 <= len(kids) <= 40:
        return None
    runs, direct = [], 0
    for k in kids:
        ct = _val(k, P_CT)
        if ct == T_TEXT and not _kids(k):
            direct += 1
            runs.append(_s(k, P_NAME) or _s(k, P_VALUE))
            continue
        if ct not in (T_TEXT, T_GROUP, T_LINK, T_CUSTOM):
            return None
        gk = list(_kids(k))
        if not gk or len(gk) > 6 or any(_val(g, P_CT) != T_TEXT or _kids(g) for g in gk):
            return None
        runs.append(" ".join(_s(g, P_NAME) or _s(g, P_VALUE) for g in gk))
    if not direct:
        return None
    out = ""
    for r in runs:
        r = " ".join(str(r or "").split())
        if not r:
            continue
        if out and not out.endswith(("(", "'", "’", '"')) and not re.match(r"[,.;:!?)»%]", r):
            out += " "
        out += r
    return out if 8 <= len(out) <= 1500 else None


def _editor_frame(el):
    """Page intégrée minuscule, faite seulement de texte (TinyMCE de Moodle :
    Chrome n'y déclare aucune case, juste « Rich Text Area » et un groupe)."""
    stack, n = list(_kids(el)), 0
    while stack:
        e = stack.pop()
        n += 1
        if n > 40 or _val(e, P_CT) not in (T_DOCUMENT, T_GROUP, T_TEXT, T_PANE, T_CUSTOM):
            return False
        stack.extend(_kids(e))
    return n >= 1


def _merge_runs(nodes):
    """Chrome sous Windows livre « …is generally » / « not feasible » / « for
    most… » à plat, sans paragraphe autour : on recolle les morceaux d'une même
    phrase (l'un finit ou l'autre commence par une espace). « runs » garde les
    morceaux pour retrouver celui qui est sous la souris."""
    out = []
    for n in nodes:
        if n["kind"] == "text":
            prev = out[-1] if out and out[-1]["kind"] == "text" else None
            a, b = (prev["text"] if prev else ""), n["text"]
            if prev and (a[-1:].isspace() or b[:1].isspace()) \
                    and not a.rstrip().endswith((".", "?", "!", ":")):
                prev["text"] = a + b
                prev["runs"].append(b)
                prev["els"].append(n.get("el"))
                continue
            n = dict(n, runs=[b], els=[n.get("el")])
        out.append(n)
    return out


def _rich_editable(el):
    """Zone de texte d'un éditeur (TinyMCE de Moodle : le texte est dans une
    page intégrée modifiable), pas un <input>."""
    return _val(el, P_VALUE_OK) is True and _val(el, P_READONLY) is False


def _press_items(kids):
    """Options d'une liste de choix (role=listbox / option). Une liste à puces
    qui contient de vrais boutons radio (quiz WordPress) n'en est pas une :
    on descend jusqu'aux boutons."""
    out = []
    for k in kids:
        if _val(k, P_CT) not in (T_LISTITEM, T_TEXT, T_GROUP, T_DATAITEM, T_CUSTOM):
            return []
        if _has_control(k):
            return []
        label = (_s(k, P_NAME) or _s(k, P_VALUE) or _text_of(k, 12)).strip()
        if not label or len(label) > 120:
            return []
        out.append({"kind": "press", "type": "listopt", "el": k, "label": label,
                    "checked": _val(k, P_SELECTED) is True, "enabled": True})
    return out


def _clickable(el):
    return (_val(el, P_INVOKE_OK) is True
            or _s(el, P_LEGACY_ACTION).lower() in ("click", "cliquer", "press", "appuyer",
                                                    "jump", "activate"))


def _press_card(el):
    """Groupe cliquable au texte court (carte de réponse) → option, sinon None.
    Un groupe qui contient un vrai bouton radio n'est pas une carte : on lit
    le bouton."""
    if _has_control(el):
        return None
    if not _clickable(el):
        return None
    label = _text_of(el, 12).strip()
    if not label or len(label) > 80:
        return None
    return {"kind": "press", "type": "card", "el": el, "label": label,
            "checked": False, "enabled": True}


_DIAG = {"radio": False}


def _hint_unnamed(el, kids, hints):
    """<li><input type=radio> <span>Rome</span></li> : Chrome laisse le bouton
    sans nom. Si la ligne ne contient qu'une case sans nom, la case prend le
    texte de la ligne (son nom, sinon ses textes)."""
    boxes = [k for k in kids if _val(k, P_CT) in (T_RADIO, T_CHECKBOX)]
    if len(boxes) != 1 or _s(boxes[0], P_NAME).strip():
        return
    label = _s(el, P_NAME).strip() or _text_of(el, 12).strip()
    if not _DIAG["radio"]:
        _DIAG["radio"] = True
        LOG("analyse: case sans nom | ligne", _val(el, P_CT), repr(_s(el, P_NAME))[:40],
            "| enfants", [(_val(k, P_CT), _s(k, P_NAME)[:20]) for k in kids][:6],
            "| texte", repr(label)[:40])
    if label and len(label) <= 120:
        hints[id(boxes[0])] = label


def walk(root, max_nodes=20000, budget=5.0):
    """Textes et champs de la fenêtre (élément mis en cache), dans l'ordre de
    lecture. Même forme de nœuds que _ax_walk sur Mac."""
    nodes, stack, t0 = [], [root], time.time()
    hints = {}            # radio sans nom → texte de la ligne qui le contient
    while stack and len(nodes) < max_nodes and time.time() - t0 < budget:
        el = stack.pop()
        ct = _val(el, P_CT)
        name, value = _s(el, P_NAME), _s(el, P_VALUE)
        if ct in (T_RADIO, T_CHECKBOX) and not name.strip():
            name = hints.pop(id(el), "")
        enabled = _val(el, P_ENABLED) is not False
        if ct in _SKIP:
            continue
        # Page intégrée modifiable (TinyMCE) — pas un groupe : Chrome donne
        # aussi une « valeur » modifiable aux groupes de faux boutons radio.
        if ct == T_DOCUMENT and el is not root and (_rich_editable(el) or _editor_frame(el)):
            nodes.append({"kind": "field", "el": el, "role": "rich",
                          "value": "" if value.startswith("about:") else (value or _text_of(el, 40)),
                          "label": " ".join(x for x in (name, _s(el, P_HELP)) if x),
                          "enabled": enabled})
            continue
        if ct == T_TEXT:
            t = name or value
            if t.strip():
                nodes.append({"kind": "text", "text": t, "el": el})
            continue
        if ct in (T_EDIT, T_SPINNER):
            if not _is_search(el):
                nodes.append({"kind": "field", "el": el,
                              "role": "single" if _single_line(el) else "multi",
                              "value": value,
                              "label": " ".join(x for x in (name, _s(el, P_HELP)) if x),
                              "enabled": enabled})
                continue
        elif ct in (T_RADIO, T_CHECKBOX):
            nodes.append({"kind": "option", "el": el,
                          "type": "radio" if ct == T_RADIO else "checkbox",
                          "label": name.strip(), "checked": _checked(el),
                          "enabled": enabled})
            continue
        elif ct == T_COMBO:
            # Menu déroulant (<select>) : ses options sont ses descendants.
            opts, st = [], list(_kids(el))
            while st and len(opts) < 200:
                k = st.pop(0)
                if _val(k, P_CT) == T_LISTITEM:
                    t = _s(k, P_NAME).strip()
                    if t:
                        opts.append({"label": t, "el": k})
                else:
                    st.extend(_kids(k))
            nodes.append({"kind": "select", "el": el, "role": "combo", "value": value,
                          "label": name, "enabled": enabled, "items": opts})
            continue
        elif ct == T_BUTTON:
            label = name.strip() or _text_of(el, 12)
            nodes.append({"kind": "press", "type": "button", "el": el,
                          "label": label.strip(), "checked": False, "enabled": enabled})
            continue
        kids = _kids(el)
        if ct in (T_GROUP, T_CUSTOM) and 2 <= len(kids) <= 40:
            para = _inline_para(el, kids)
            if para:
                nodes.append({"kind": "text", "text": para, "el": el})
                continue
        _hint_unnamed(el, kids, hints)
        if ct == T_LIST and 2 <= len(kids) <= 40:
            items = _press_items(kids)
            if items:
                nodes.extend(items)
                continue
        elif ct in (T_GROUP, T_CUSTOM, T_LISTITEM) and len(kids) <= 3:
            card = _press_card(el)
            if card:
                nodes.append(card)
                continue
        stack.extend(reversed(kids))
    return _merge_runs(nodes)


# --------------------------------------------- même logique que sur Mac
_NAV_BUTTON = re.compile(
    r"^(valider|suivant\w*|pr[ée]c[ée]dent\w*|retour|next|back|previous|prev|submit|"
    r"envoyer|soumettre|continuer|continue|terminer|finish|passer|skip|effacer|"
    r"r[ée]initialiser|reset|v[ée]rifier|check|ok|annuler|cancel|fermer|close|"
    r"commencer|d[ée]marrer|start|recommencer|indice|hint|aide|help|partager|share|"
    r"enregistrer|save|imprimer|print|signaler|report)\b", re.I)

_MULTI_HINT = re.compile(
    r"plusieurs|toutes? les (bonnes )?r[ée]ponses|tous ceux|toutes celles|"
    r"cochez tout|select all|all that apply|multiple", re.I)


def _same_question(label, sel):
    lw = set(re.findall(r"\w{3,}", _norm(label)))
    sw = set(re.findall(r"\w{3,}", _norm(sel)))
    return bool(sw) and len(lw & sw) >= 0.6 * len(sw)


def _is_opt_text(t, label):
    lab = _norm(label)
    return bool(lab) and (t == lab or lab.endswith(t) or lab.startswith(t))


def find_target(nodes, idx, selection):
    """Case de texte, menu déroulant ou groupe de réponses de QCM qui suit la
    question nodes[idx] ; None si rien de sûr (→ bulle)."""
    passed, opts = 0, []
    for j in range(idx + 1, min(len(nodes), idx + 80)):
        n = nodes[j]
        nxt = nodes[j + 1] if j + 1 < len(nodes) else None
        if n["kind"] in ("select", "press") and _LANG_RE.search(
                _norm(n.get("label", "") + " " + str(n.get("value") or ""))):
            continue                      # menu de langue / notifications (Moodle)
        if n["kind"] in ("option", "press"):
            if n["kind"] == "press" and _NAV_BUTTON.match(_norm(n["label"])):
                break
            if n["kind"] == "press" and _META_RE.match(_norm(n["label"])):
                continue              # « Veuillez choisir une réponse. » (Aside, 11/12)
            if opts and n["type"] != opts[0]["type"]:
                break
            if not n["label"] and nxt and nxt["kind"] == "text":
                n["label"] = nxt["text"].strip()
            if n["label"] and any(_norm(o["label"]) == _norm(n["label"]) for o in opts):
                continue
            opts.append(n)
            continue
        if n["kind"] == "text":
            t = _norm(n["text"])
            if len(t) <= 2 or any(_is_opt_text(t, o["label"]) for o in opts):
                continue
            if nxt and nxt["kind"] == "option" and (
                    not nxt["label"] or _norm(nxt["label"]) == t):
                nxt["label"] = nxt["label"] or n["text"].strip()
                continue
            if len(opts) == 1 and opts[0]["kind"] == "press":
                opts = []
            if opts:
                break
            passed += 1 if len(t) > 30 else 0.25
            if passed > 3:
                break
            continue
        if len(opts) == 1 and opts[0]["kind"] == "press":
            opts = []
        if opts:
            break
        # « Réponse : », « Votre réponse », compteur de mots (textes courts,
        # 0,25 chacun) ne séparent pas la question de sa case (11/12, Moodle).
        ok = (_same_question(n["label"], selection) or passed < 1
              or (not n["label"].strip() and passed <= 1))
        return n if ok and n["enabled"] else None
    opts = [o for o in opts if o["enabled"] and o["label"]]
    if len(opts) >= 2:
        multi = opts[0]["type"] == "checkbox" or (
            opts[0]["kind"] == "press" and bool(_MULTI_HINT.search(selection or "")))
        return {"kind": "choice", "options": opts, "multi": multi}
    return None


PAGE_MAX = 250000

_INVISIBLES = dict.fromkeys(map(ord, "\ufeff\u200b\u200c\u200d\u2060\u00a0\u00ad"), " ")


def visible(text):
    """Le texte sans les caractères invisibles (éditeurs riches vides)."""
    return (text or "").translate(_INVISIBLES).strip()

# Menus du haut de page (langue, notifications, compte…) : jamais une réponse.
_LANG_RE = re.compile(r"\b(langue|language|idioma|sprache|lingua|notifications?|messag\w*|"
                      r"menu|utilisateur|user|compte|account|profil\w*|recherche|search|"
                      r"navigation|tiroir|drawer|paramètres|settings)\b|‎\(\w\w\)‎|\((fr|en)\)")
# Lignes d'un bloc de question qui ne sont pas la question (Moodle, Forms…).
_META_RE = re.compile(r"(passer au contenu|aller au contenu|skip to|question \d+$|question$|"
                      r"noté sur|pas encore répondu|non répondu|texte de la question|texte de réponse|"
                      r"zone de texte riche|rich text area|"
                      r"marquer la question|veuillez choisir|choisissez une|sélectionnez une|"
                      r"select one|choose one|réponse ?:?$|votre réponse$|your answer$|"
                      r"obligatoire$|required$|\*$)")


def _node_rect(n):
    """(gauche, haut, droite, bas) d'un nœud (union de ses morceaux), ou None."""
    rs = [r for r in (_rect(e) for e in (n.get("els") or [n.get("el")]) if e is not None)
          if r and r[2] > r[0] and r[3] > r[1]]
    if not rs:
        return None
    return (min(r[0] for r in rs), min(r[1] for r in rs),
            max(r[2] for r in rs), max(r[3] for r in rs))


def _is_label_of_option(nodes, i):
    t = _norm(nodes[i].get("text") or "")
    if not t:
        return False
    for j in (i - 2, i - 1, i + 1, i + 2):
        if 0 <= j < len(nodes) and nodes[j]["kind"] == "option" and nodes[j].get("label") \
                and _is_opt_text(t, nodes[j]["label"]):
            return True
    return False


def _q_like(nodes, i):
    n = nodes[i]
    if n["kind"] != "text":
        return False
    t = _norm(n["text"])
    return len(t) >= 6 and not _META_RE.match(t) and not _is_label_of_option(nodes, i)


def _target_nodes(target):
    if not target:
        return []
    if target.get("kind") == "choice":
        return list(target["options"])
    return [target]


def _question_blocks(nodes):
    """Les questions de la page qui ont de quoi répondre (comme sur Mac)."""
    blocks, order = {}, []
    for i in range(len(nodes)):
        if not _q_like(nodes, i):
            continue
        parts = _target_nodes(find_target(nodes, i, nodes[i]["text"]))
        if not parts:
            continue
        key = id(parts[0])
        if key not in blocks:
            blocks[key] = {"first": i, "last": i, "parts": parts}
            order.append(key)
        else:
            blocks[key]["last"] = i
    return [blocks[k] for k in order]


def _block_of(nodes, blocks, idx, selection):
    t = _norm(nodes[idx].get("text") or "")
    want = nodes[idx] if nodes[idx]["kind"] in ("option", "field", "select") else None
    for j in (idx - 1, idx + 1, idx - 2, idx + 2) if want is None else ():
        if 0 <= j < len(nodes) and nodes[j]["kind"] == "option" and nodes[j].get("label") \
                and _is_opt_text(t, nodes[j]["label"]):
            want = nodes[j]
            break
    if want is None:
        parts = _target_nodes(find_target(nodes, idx, selection))
        want = parts[0] if parts else None
    if want is None:
        return None
    return next((b for b in blocks if any(p is want for p in b["parts"])), None)


def _hit(nodes, point):
    """Le plus petit nœud (texte, réponse, case) qui contient la souris."""
    px, py = point
    best, area = None, None
    for i, n in enumerate(nodes):
        if n["kind"] not in ("text", "option", "field", "select", "press"):
            continue
        r = _node_rect(n)
        if r and r[0] <= px <= r[2] and r[1] <= py <= r[3]:
            a = (r[2] - r[0]) * (r[3] - r[1])
            if area is None or a < area:
                best, area = i, a
    return best


def _question_at_point(blocks, nodes, point):
    px, py = point
    best, best_d = None, None
    for b in blocks:
        f = _node_rect(nodes[b["first"]])
        bottoms = [r[3] for r in (_node_rect(p) for p in b["parts"]) if r]
        if not f or not bottoms:
            continue
        top, bottom = f[1], max(bottoms + [f[3]])
        if top - 25 <= py <= bottom + 25:
            d = -1.0 / max(1.0, bottom - top)
        else:
            d = (top - py) if py < top else (py - bottom)
            if d > 60:
                continue
        if best_d is None or d < best_d:
            best, best_d = b, d
    return best


def _find_document(root):
    u = U()
    try:
        cond = u.CreatePropertyCondition(P_CT, T_DOCUMENT)
        return root.FindFirst(4, cond)                            # descendants
    except Exception:
        return None


def _snapshot(el):
    try:
        return el.BuildUpdatedCache(_cache_request())
    except Exception as e:
        LOG("uia: cache impossible:", e)
        return None


def page_scan(hwnd, selection, point=None):
    """Lit la fenêtre `hwnd` autour de la sélection.
    → {"title", "context", "target", "question"} (comme sur Mac), ou None."""
    u = U()
    try:
        root = u.ElementFromHandle(hwnd)
    except Exception as e:
        LOG("uia: fenêtre illisible:", e)
        return None
    title = ""
    try:
        title = root.CurrentName or ""
    except Exception:
        pass
    doc = _find_document(root)
    if doc is None:
        # Chrome / Edge n'allument leur arbre qu'à la demande : on relit un peu.
        for _ in range(8):
            time.sleep(0.3)
            doc = _find_document(root)
            if doc is not None:
                break
    nodes = []
    for attempt in range(11):
        snap = _snapshot(doc if doc is not None else root)
        nodes = walk(snap) if snap is not None else []
        if len(nodes) >= 8:
            break
        time.sleep(0.3)
        if doc is None:
            doc = _find_document(root)

    sel = _norm(selection)
    key = sel[:40]
    idx = None
    # D'abord le morceau exact sous la souris (« Which of the following is »
    # est aussi DANS la question d'avant), puis un début, puis n'importe où.
    for test in (lambda t, n: sel and any(_norm(r) == sel for r in n.get("runs", ())),
                 lambda t, n: key and t.startswith(key),
                 lambda t, n: (key and key in t) or (len(t) >= 12 and t in sel)):
        for i, n in enumerate(nodes):
            if n["kind"] == "text":
                t = _norm(n["text"])
                if t and test(t, n):
                    idx = i
                    break
        if idx is not None:
            break

    no_target = False
    if point is not None:
        # Souris (pas une sélection) : ce qui est visé est rattaché à SA question
        # (réponse, consigne, titre, case…), sinon la question la plus proche.
        blocks = _question_blocks(nodes)
        for _ in range(8):
            if blocks or doc is None:
                break
            time.sleep(0.3)               # Chrome / Edge remplissent la page petit à petit
            snap = _snapshot(doc)
            nodes = walk(snap) if snap is not None else nodes
            blocks = _question_blocks(nodes)
        text_idx, idx = idx, _hit(nodes, point)
        if idx is not None and nodes[idx]["kind"] == "text":
            selection = nodes[idx]["text"]
        b = _block_of(nodes, blocks, idx, selection) if idx is not None else None
        if b is None:
            b = _question_at_point(blocks, nodes, point)
            if b is not None:
                LOG("analyse: question la plus proche de la souris")
        if b is None and text_idx is not None:
            idx = text_idx
            b = _block_of(nodes, blocks, idx, selection)
        if b is not None:
            if b["last"] != idx:
                LOG("analyse: rattaché à la question", repr(nodes[b["last"]]["text"][:50]))
            idx, selection = b["last"], nodes[b["last"]]["text"]
        elif idx is not None:
            if nodes[idx]["kind"] != "text":
                idx = text_idx
            no_target = True              # ex. menu du haut de page : rien à remplir

    texts, last = [], None
    for i, n in enumerate(nodes):
        if n["kind"] == "text":
            t = n["text"].strip()
        elif n["kind"] == "field" and len((n["value"] or "").strip()) > 200:
            t = n["value"].strip()
        elif n["kind"] == "press":
            t = n["label"]
        else:
            t = ""
        if t and t != last:
            texts.append((i, t))
            last = t
    context = "\n".join(t for _, t in texts)
    if len(context) > PAGE_MAX:
        pos = 0
        for i, t in texts:
            if idx is not None and i >= idx:
                break
            pos += len(t) + 1
        head, half = int(PAGE_MAX * 0.6), int(PAGE_MAX * 0.2)
        if idx is None or pos + half <= PAGE_MAX:
            context = context[:PAGE_MAX]
        else:
            context = (context[:head] + "\n[…]\n"
                       + context[max(head, pos - half):pos + half])

    target = find_target(nodes, idx, selection) if idx is not None and not no_target else None
    LOG("analyse: page", len(nodes), "éléments,", len(context), "car. | sélection trouvée",
        idx is not None, "| cible", target and (
            target["kind"], target.get("label") or
            [o["label"] for o in target.get("options", [])]))
    if target is None and idx is not None:
        # Pour comprendre un raté : ce qui suit la question, en bref.
        LOG("analyse: après la question →", " | ".join(
            "%s:%s:%s" % (n["kind"], n.get("type", ""),
                          (n.get("label") if n["kind"] != "text" else n["text"])[:30])
            for n in nodes[idx + 1:idx + 14]))
    question = nodes[idx]["text"].strip() if idx is not None else ""
    return {"title": title, "context": context.strip(), "target": target,
            "question": question, "nodes": len(nodes)}


# ---------------------------------------------------- sous la souris
def _parent(el):
    try:
        return U().ControlViewWalker.GetParentElement(el)
    except Exception:
        return None


def _hover_read(x, y):
    """→ (texte, pid, statut) ; statut = ok / field / big / empty."""
    u = U()
    try:
        el = u.ElementFromPoint(UIA.tagPOINT(int(x), int(y)))
    except Exception:
        return "", 0, "empty"
    if not el:
        return "", 0, "empty"
    try:
        pid = int(el.CurrentProcessId)
    except Exception:
        pid = 0
    snap = _snapshot(el)
    if snap is None:
        return "", pid, "empty"
    ct = _val(snap, P_CT)
    if ct in (T_EDIT, T_SPINNER):
        return "", pid, "field"
    r = _rect(snap)
    if ct not in (T_TEXT, T_LINK) and r and r[3] - r[1] > 260 and ct != T_DOCUMENT:
        # Grande zone : son 1er texte serait le haut de la page
        # (« Passer au contenu principal »), pas la question.
        return "", pid, "big"
    if ct == T_DOCUMENT and _s(snap, P_FRAMEWORK, cached=False) not in BROWSER_FRAMEWORKS:
        return "", pid, "field"           # Word, Bloc-notes : zone de saisie
    text = "" if ct == T_DOCUMENT else _text_of(snap)
    if ct == T_TEXT:
        # Morceau d'une phrase coupée par du gras : la phrase entière.
        up = el
        for _ in range(2):
            up = _parent(up)
            if up is None:
                break
            us = _snapshot(up)
            para = _inline_para(us) if us is not None else None
            if para and len(para) > len(text):
                text = para
                break
    if not text and ct != T_DOCUMENT:
        par = _parent(el)
        try:
            par_ct = par.CurrentControlType if par else None
        except Exception:
            par_ct = None
        if par_ct is not None and par_ct not in (T_DOCUMENT, T_WINDOW, T_PANE):
            ps = _snapshot(par)
            text = _text_of(ps) if ps is not None else ""
    if not text:
        return "", pid, "empty"
    if len(text) > 600:
        return "", pid, "big"
    return text, pid, "ok"


def hover_question(x, y, own_pid=0):
    """(texte, pid) de la question sous la souris, ou ("", 0).
    Chrome / Edge n'exposent leur page qu'après une première demande : si on
    ne lit rien, on relit pendant ~3,5 s (comme sur Mac)."""
    text, pid, status = _hover_read(x, y)
    if status == "empty" and pid and pid != own_pid:
        LOG("analyse: page muette, je relis | pid", pid)
        deadline = time.time() + 3.5
        while status == "empty" and time.time() < deadline:
            time.sleep(0.25)
            text, pid, status = _hover_read(x, y)
    info = {"point": (x, y), "pid": pid, "status": status}
    if status != "ok":
        return "", 0, info
    return text, pid, info


# ------------------------------------------------------- champ actif
def _in_browser_chrome(el):
    """Champ hors de la page dans un navigateur (barre d'adresse…) ?"""
    walker = U().ControlViewWalker
    cur, win = el, None
    for _ in range(40):
        try:
            ct = cur.CurrentControlType
        except Exception:
            break
        if ct == T_DOCUMENT:
            return False
        if ct == T_WINDOW:
            win = cur
        try:
            nxt = walker.GetParentElement(cur)
        except Exception:
            break
        if not nxt:
            break
        cur = nxt
    root = win or cur
    doc = _find_document(root)
    if doc is None:
        return False
    try:
        return doc.CurrentFrameworkId in BROWSER_FRAMEWORKS
    except Exception:
        return False


def focused_field(pid):
    """"single" / "multi" si le focus est dans un champ de saisie de l'app
    `pid` (la réponse remplacera alors la sélection), sinon None."""
    try:
        el = U().GetFocusedElement()
        if not el or int(el.CurrentProcessId) != pid:
            return None
        ct = el.CurrentControlType
        fw = el.CurrentFrameworkId or ""
    except Exception as e:
        LOG("focused_field:", e)
        return None
    LOG("analyse: focus type", ct, "| framework", fw)
    if ct in (T_EDIT, T_SPINNER, T_COMBO):
        if _val(el, P_READONLY, cached=False) is True:
            return None
        if ct == T_COMBO and _val(el, P_VALUE_OK, cached=False) is not True:
            return None
        if _in_browser_chrome(el):
            LOG("analyse: focus dans la barre du navigateur, ignoré")
            return None
        return "single" if _single_line(el, cached=False) else "multi"
    if ct == T_DOCUMENT and fw not in BROWSER_FRAMEWORKS:
        if _val(el, P_READONLY, cached=False) is True:
            return None
        return "multi"                     # Word, Bloc-notes…
    return None


# ------------------------------------------------------------- actions
def _pattern(el, pid, iface):
    try:
        unk = el.GetCurrentPattern(pid)
        if not unk:
            return None
        return unk.QueryInterface(iface)
    except Exception:
        return None


def _scroll_into_view(el):
    p = _pattern(el, PAT_SCROLLITEM, UIA.IUIAutomationScrollItemPattern)
    if p is not None:
        try:
            p.ScrollIntoView()
            time.sleep(0.15)
        except Exception:
            pass


def _offscreen(el):
    return _val(el, P_OFFSCREEN, cached=False) is True


def _click_center(el):
    if _offscreen(el):
        _scroll_into_view(el)
    r = _rect(el, cached=False)
    LOG("clic: rectangle", r)
    if not r or r[2] <= r[0] or r[3] <= r[1]:
        return False
    winsys.click_at((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
    return True


def press(el, want_checked=None):
    """Clique une réponse (bouton radio, case, bouton, option, carte).
    want_checked : état attendu après coup ; s'il n'est pas atteint, on essaie
    le moyen suivant (comme au clavier : focus + Espace, puis vrai clic)."""
    def ok():
        return want_checked is None or _checked(el, cached=False) == want_checked
    for pid, iface, act in (
            (PAT_SELITEM, UIA.IUIAutomationSelectionItemPattern, "Select"),
            (PAT_TOGGLE, UIA.IUIAutomationTogglePattern, "Toggle"),
            (PAT_INVOKE, UIA.IUIAutomationInvokePattern, "Invoke"),
            (PAT_LEGACY, UIA.IUIAutomationLegacyIAccessiblePattern, "DoDefaultAction")):
        p = _pattern(el, pid, iface)
        if p is None:
            continue
        try:
            getattr(p, act)()
        except Exception as e:
            LOG("press", act, "refusé:", e)
            continue
        time.sleep(0.15)
        if ok():
            return True
        LOG("press", act, "sans effet")
        if want_checked is None:
            return True
    if want_checked is not None:
        try:
            el.SetFocus()
            time.sleep(0.15)
            if not el.CurrentHasKeyboardFocus:
                # Espace sans focus ferait défiler la page vers le bas (11/12).
                raise RuntimeError("pas de focus")
            winsys.key_combo(0x20)                 # Espace
            time.sleep(0.2)
            if ok():
                LOG("press: coché par focus + Espace")
                return True
        except Exception as e:
            LOG("press: focus refusé:", e)
    LOG("press: vrai clic sur la réponse")
    _click_center(el)
    time.sleep(0.2)
    return ok()


def choose(target, nums):
    """Coche les réponses n° `nums` (à partir de 1). Renvoie leurs libellés."""
    opts = target["options"]
    chosen = [opts[i - 1] for i in nums if 1 <= i <= len(opts)]
    if not target["multi"]:
        chosen = chosen[:1]
    for o in chosen:
        if not o["checked"]:
            want = True if o["kind"] == "option" or o["type"] == "listopt" else None
            press(o["el"], want_checked=want)
            time.sleep(0.08)
    return [o["label"] for o in chosen]


def _focus(el):
    try:
        el.SetFocus()
        time.sleep(0.2)
        return True
    except Exception as e:
        LOG("focus refusé:", e)
        return _click_center(el)


def _live_value(field):
    el = field["el"]
    try:
        if field.get("role") == "rich":
            return _text_of(el.BuildUpdatedCache(_cache_request()), 60)
        return _s(el, P_VALUE, cached=False)
    except Exception:
        return None


def fill_field(field, text, replace=False):
    """Met le focus dans la case puis y colle la réponse. Vrai = texte arrivé.
    11/12 (« il faut appuyer plusieurs fois ») : si rien n'est arrivé dans la
    case, vrai clic dedans et on recolle, une fois."""
    before = _live_value(field)
    # 11/12 : focus sans toucher à la souris ; clic seulement si refusé.
    el = field["el"]
    try:
        el.SetFocus()
        time.sleep(0.2)
        focused = bool(el.CurrentHasKeyboardFocus)
    except Exception:
        focused = False
    if not focused:
        _click_center(el)
        time.sleep(0.2)
    for essai in (1, 2):
        if replace and field.get("value"):
            winsys.key_combo(winsys.VK_CONTROL, ord("A"))
            time.sleep(0.1)
        winsys.paste_text(text)
        if before is None:
            return True                   # valeur illisible : on ne peut pas vérifier
        end = time.time() + 1.6
        while time.time() < end:
            time.sleep(0.15)
            now = _live_value(field)
            if now is None or now != before:
                return True
        if essai == 1:
            now = _live_value(field)
            if isinstance(now, str) and text.strip()[:20] in now:
                return True               # arrivé en retard : surtout ne pas recoller
            LOG("écriture: rien n'est arrivé dans la case → clic dedans, je recolle")
            _click_center(field["el"])
            time.sleep(0.25)
    LOG("écriture: échec, la case est restée vide")
    return False


def select_pick(node, answer):
    """Choisit `answer` dans un menu déroulant. Vrai si le menu l'affiche."""
    el = node["el"]
    b = _norm(answer)

    def shown():
        a = _norm(_s(el, P_VALUE, cached=False) or _s(el, P_NAME, cached=False))
        return bool(a) and (a == b or a.startswith(b[:3]) or b.startswith(a[:3]))

    items = node.get("items") or []
    best = next((it for it in items if _norm(it["label"]) == b), None) or next(
        (it for it in items if _norm(it["label"]).startswith(b) or b.startswith(
            _norm(it["label"]))), None)
    if best is not None:
        p = _pattern(best["el"], PAT_SELITEM, UIA.IUIAutomationSelectionItemPattern)
        if p is not None:
            try:
                p.Select()
                time.sleep(0.25)
                if shown():
                    return True
            except Exception as e:
                LOG("menu: Select refusé:", e)
    before = _norm(_s(el, P_VALUE, cached=False))
    _focus(el)
    winsys.type_unicode(answer.strip()[:24])           # sélection par frappe
    time.sleep(0.3)
    after = _norm(_s(el, P_VALUE, cached=False))
    LOG("menu: avant", repr(before), "| après", repr(after))
    return bool(after) and after != before and shown()


def options_of(node):
    return [it["label"] for it in node.get("items") or []]


def element_rect(el):
    return _rect(el, cached=False)


def find_text(hwnd, text):
    """Élément texte de la fenêtre dont le nom est `text` (tests)."""
    u = U()
    root = u.ElementFromHandle(hwnd)
    cond = u.CreateAndCondition(u.CreatePropertyCondition(P_CT, T_TEXT),
                                u.CreatePropertyCondition(P_NAME, text))
    try:
        return root.FindFirst(4, cond)
    except Exception:
        return None


def scroll_into_view(el):
    _scroll_into_view(el)
