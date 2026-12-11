"""Flow 2.0 : la clé d'accès.

La clé Anthropic paie les questions ; la clé d'accès Flow dit si on a le droit
de se servir de l'appli. La personne qui a partagé Flow 2.0 la crée, la coupe
ou la réactive depuis son panneau, et y voit l'historique : chaque question
lue, la réponse de Claude, l'appli et l'ordinateur. L'utilisateur en est
prévenu dans les réglages (texte AVERTISSEMENT ci-dessous).

Commun au Mac et à Windows. Bibliothèque standard seulement.
"""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

SERVEUR = "https://go.mushido.fr"
FRAIS = 10 * 60            # vérifiée depuis moins de 10 min : on ne redemande pas
GRACE = 3 * 86400          # serveur injoignable : on tolère 3 jours depuis le dernier OK
DELAI = 8

# Mises à jour : la dernière version publiée et ses fichiers.
DEPOT = "necom23/flow-2"
LIEN_PAGE = "https://necom23.github.io/flow-2/"
DERNIERE_API = "https://api.github.com/repos/%s/releases/latest" % DEPOT
FICHIER_MAC = "https://github.com/%s/releases/latest/download/Flow-2.0.zip" % DEPOT
FICHIER_WINDOWS = "https://github.com/%s/releases/latest/download/Flow-2.0-Windows.exe" % DEPOT
MAJ_TOUTES = 3600         # on regarde s'il y a du neuf au lancement puis toutes les heures


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:4])


def plus_recente(a, b):
    """La version a est-elle plus récente que b ?"""
    return bool(version_tuple(a)) and version_tuple(a) > version_tuple(b)


def telecharger(url, dest, mini=1000, timeout=180):
    """Télécharge url dans dest (fichier entier ou rien)."""
    req = urllib.request.Request(url, headers={"user-agent": "Flow2-maj"})
    tmp = dest + ".part"
    with urllib.request.urlopen(req, timeout=timeout) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    if os.path.getsize(tmp) < mini:
        os.remove(tmp)
        raise IOError("fichier téléchargé incomplet")
    os.replace(tmp, dest)
    return dest


def installer_maj_mac(app_dir, log=print):
    """Remplace le code de Flow 2.0 (~/.flow2/app) par celui de la dernière
    version. L'appli (alias py2app) et ses autorisations macOS ne bougent pas :
    il suffit de la relancer ensuite. Lève une exception si quoi que ce soit
    cloche, sans rien avoir touché."""
    app_dir = os.path.realpath(app_dir)
    base = os.path.dirname(app_dir)
    py = os.path.join(base, "venv", "bin", "python")
    if not os.path.exists(py):
        raise RuntimeError("installation introuvable (%s)" % base)
    tmp = tempfile.mkdtemp(prefix="flow2-maj-")
    try:
        z = telecharger(FICHIER_MAC, os.path.join(tmp, "Flow-2.0.zip"), mini=50_000)
        subprocess.run(["/usr/bin/ditto", "-x", "-k", z, tmp], check=True, timeout=120)
        neuf = os.path.join(tmp, "Flow 2.0", "app")
        for f in ("Flow 2.0.py", "flow_ask.py", "flow_acces.py"):
            src = os.path.join(neuf, f)
            with open(src, encoding="utf-8") as fh:
                compile(fh.read(), src, "exec")      # se compile, sinon on n'installe pas
        req = os.path.join(neuf, "requirements-ask.txt")
        uv = shutil.which("uv") or os.path.expanduser("~/.local/bin/uv")
        if os.path.exists(req) and os.path.exists(uv):
            env = dict(os.environ, UV_MANAGED_PYTHON="1")
            subprocess.run([uv, "pip", "install", "-q", "--python", py, "-r", req],
                           check=True, timeout=900, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        ancien = app_dir + ".ancien"
        shutil.rmtree(ancien, ignore_errors=True)
        os.rename(app_dir, ancien)
        try:
            shutil.move(neuf, app_dir)
        except Exception:
            os.rename(ancien, app_dir)
            raise
        log("maj: code remplacé dans", app_dir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

AVERTISSEMENT = (
    "À savoir : avec cette clé, chaque question posée à Flow 2.0 (le texte lu, "
    "la réponse de Claude, le nom de l'appli et de l'ordinateur) est envoyée à "
    "la personne qui t'a donné l'appli, qui peut la consulter. N'utilise pas "
    "Flow 2.0 sur des textes confidentiels.")
SANS_CLE = ("Il manque ta clé d'accès Flow 2.0 (flow-…) : demande-la à la "
            "personne qui t'a donné l'appli, puis colle-la dans les réglages.")


def _appareil():
    try:
        return (socket.gethostname() or platform.node() or "")[:80]
    except Exception:
        return ""


def normaliser(cle):
    """La clé telle que le serveur la range, ou "" si ça n'a pas la forme
    d'une clé Flow. Formats : flow-<mot>-XXXX-XXXX (flow-lifetime-XJ4K-9QM7)
    et l'ancien flow-XXXXX-XXXXX-XXXXX-XXXXX. Un format inconnu mais
    plausible est envoyé tel quel : c'est le serveur qui tranche."""
    ok = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
    brut = "-".join(str(cle or "").replace("_", " ").split())
    parts = [p for p in brut.split("-") if p]
    if not parts or parts[0].lower() != "flow":
        return ""
    if len(parts) == 4:
        mot, a, b = parts[1].lower(), parts[2].upper(), parts[3].upper()
        if (mot.isalnum() and mot.isascii() and 2 <= len(mot) <= 16 and len(a) == 4
                and len(b) == 4 and all(c in ok for c in a + b)):
            return "flow-%s-%s-%s" % (mot, a, b)
    s = "".join(parts[1:]).upper()
    if len(s) == 20 and all(c in ok for c in s):
        return "flow-" + "-".join(s[i:i + 5] for i in range(0, 20, 5))
    reste = "-".join(parts[1:])
    if 6 <= len(reste) <= 60 and all(c.isascii() and (c.isalnum() or c == "-") for c in reste):
        return "flow-" + reste
    return ""


class Acces:
    def __init__(self, dossier, plateforme, version, log=None):
        self.chemin = os.path.join(dossier, "acces.json")
        self.plateforme, self.version = plateforme, version
        self.log = log or (lambda *a: None)
        self.lock = threading.Lock()
        self.etat = self._lire()

    # ------------------------------------------------------------ stockage
    def _lire(self):
        try:
            with open(self.chemin, encoding="utf-8") as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _ecrire(self):
        os.makedirs(os.path.dirname(self.chemin), exist_ok=True)
        tmp = self.chemin + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.etat, f, ensure_ascii=False)
        os.replace(tmp, self.chemin)

    def cle(self):
        return self.etat.get("cle", "")

    def nom(self):
        return self.etat.get("nom", "")

    # ------------------------------------------------------------ serveur
    def _post(self, route, corps):
        data = json.dumps(corps, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            SERVEUR + route, data=data, method="POST",
            headers={"content-type": "application/json",
                     "user-agent": "Flow2/%s (%s)" % (self.version, self.plateforme)})
        try:
            with urllib.request.urlopen(req, timeout=DELAI) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                return e.code, {}
        except Exception as e:           # réseau, DNS, délai
            self.log("accès: serveur injoignable:", e)
            return 0, {}

    def _base(self):
        return {"cle": self.cle(), "appareil": _appareil(),
                "plateforme": self.plateforme, "version": self.version}

    def verifier(self):
        """Demande au serveur. → (ok, message)."""
        if not self.cle():
            return False, SANS_CLE
        code, j = self._post("/api/flow/verifier", self._base())
        with self.lock:
            now = time.time()
            if code == 200 and j.get("ok"):
                self.etat.update(ok=True, nom=j.get("nom", ""), message="",
                                 verifie_le=now, dernier_ok=now, maj_obligatoire=False)
                if j.get("version_derniere"):
                    self.etat["version_derniere"] = str(j["version_derniere"])
            elif code in (400, 403):
                self.etat.update(ok=False, message=j.get("message") or "Clé refusée.",
                                 verifie_le=now, maj_obligatoire=bool(j.get("maj")))
                if j.get("maj"):
                    self.etat["version_derniere"] = str(j.get("version_min") or "")
            else:
                # Serveur muet : on garde le dernier verdict, dans la limite de la grâce.
                if now - self.etat.get("dernier_ok", 0) > GRACE:
                    self.etat.update(ok=False, message=(
                        "Impossible de vérifier ta clé d'accès (pas d'internet ?). "
                        "Réessaie dans un moment."))
                else:
                    return True, ""
            try:
                self._ecrire()
            except OSError as e:
                self.log("accès: écriture:", e)
            return self.etat["ok"], self.etat.get("message", "")

    def enregistrer(self, brut):
        """Nouvelle clé collée par l'utilisateur. → (ok, message)."""
        cle = normaliser(brut)
        if not cle:
            return False, "Ce n'est pas une clé Flow 2.0 (elle commence par flow-)."
        with self.lock:
            self.etat = {"cle": cle}
        ok, msg = self.verifier()
        return ok, (("Clé acceptée : bonjour %s !" % self.nom()) if ok and self.nom()
                    else "Clé acceptée." if ok else msg)

    def maj_dispo(self):
        """La version plus récente à proposer, sinon None."""
        d = self.etat.get("version_derniere")
        return d if plus_recente(d, self.version) else None

    def chercher_maj(self):
        """Regarde la dernière version publiée (sans clé). → version ou None."""
        try:
            req = urllib.request.Request(DERNIERE_API, headers={
                "accept": "application/vnd.github+json", "user-agent": "Flow2-maj"})
            with urllib.request.urlopen(req, timeout=DELAI) as r:
                tag = str(json.loads(r.read().decode("utf-8")).get("tag_name") or "")
            if version_tuple(tag):
                with self.lock:
                    self.etat["version_derniere"] = tag.lstrip("vV")
                    self.etat["maj_cherchee_le"] = time.time()
                    try:
                        self._ecrire()
                    except OSError:
                        pass
        except Exception as e:
            self.log("maj: recherche impossible:", e)
        return self.maj_dispo()

    def surveiller_maj(self, quand_dispo):
        """En fond : au lancement puis toutes les 6 h ; quand_dispo(version)
        est appelé à chaque fois qu'une version plus récente existe."""
        def boucle():
            time.sleep(5)
            while True:
                v = self.chercher_maj()
                if v:
                    try:
                        quand_dispo(v)
                    except Exception as e:
                        self.log("maj:", e)
                time.sleep(MAJ_TOUTES)
        threading.Thread(target=boucle, daemon=True).start()

    def autorise(self):
        """Avant chaque question. Vérifiée récemment et valide : oui, tout de
        suite (et on revérifie en fond). Sinon on demande au serveur."""
        if not self.cle():
            return False, SANS_CLE
        fraiche = time.time() - self.etat.get("verifie_le", 0) < FRAIS
        if self.etat.get("ok") and fraiche:
            return True, ""
        # Sinon on redemande (≈ 0,3 s) ; serveur muet → grâce de 3 jours.
        return self.verifier()

    def journal(self, **champs):
        """Verse une question dans l'historique, en fond. Ne bloque jamais."""
        if not self.cle():
            return
        corps = dict(self._base(), **champs)

        def envoyer():
            code, j = self._post("/api/flow/journal", corps)
            if code == 403:
                with self.lock:
                    self.etat.update(ok=False, message=j.get("message") or "Clé refusée.",
                                     verifie_le=time.time())
                    try:
                        self._ecrire()
                    except OSError:
                        pass
        threading.Thread(target=envoyer, daemon=True).start()
