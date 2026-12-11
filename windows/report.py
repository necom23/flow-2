"""Résumé lisible d'un rapport e2e ; --check : échoue si un navigateur rate une question."""
import json
import sys

args = sys.argv[1:]
check = args[:1] == ["--check"]
bad = False
for path in [a for a in args if a != "--check"]:
    try:
        rep = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(path, "illisible :", e)
        bad = True
        continue
    print("=" * 70)
    print(rep.get("browser"), "| score", rep.get("score"))
    if rep.get("fatal"):
        print(rep["fatal"])
    for r in rep.get("results", []):
        print("Q%-2s %-8s %-5s %5ss  attendu=%-18s réponse=%s %s" % (
            r.get("k"), r.get("mode"), r.get("typed"), r.get("secs"), r.get("exp"),
            (r.get("answer") or "")[:40], r.get("err") or r.get("note") or ""))
    for f in rep.get("in_field", []):
        print("   viser", f.get("quoi", ""), ":", "ok " if f.get("ok") else "RATÉ", f.get("seen") or f.get("err", "")[-300:])
        if not f.get("ok"):
            bad = True
    if "in_field" in rep and not rep["in_field"]:
        print("   viser : aucune question trouvée")
        bad = True
    if "memoire" in rep:
        m = rep["memoire"]
        print("   mémoire Ctrl+Alt+L :", "ok" if m.get("ok") else "RATÉ", m)
        if not m.get("ok"):
            bad = True
    if "selection" in rep:
        print("   sélection + Ctrl+Alt+L (indicatif) :", rep["selection"])
    for s in rep.get("statuses", []):
        print("   page:", s)
    if not check:
        print("\n".join(rep.get("log", [])[-400:]))
    score = rep.get("score") or "0 / 1"
    a, b = [int(x) for x in score.split("/")]
    if a != b:
        bad = True
sys.exit(1 if (check and bad) else 0)
