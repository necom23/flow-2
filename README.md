# Flow 2.0

Claude répond à tes questions d'un raccourci clavier, sur Mac.

Mets la souris sur une question (QCM, formulaire, quiz, mail…) et appuie sur **ton raccourci** (tu le choisis, ex. ⌘ + ⌥) :

- **QCM** : Flow 2.0 coche la bonne réponse.
- **Question avec une case** : il écrit la réponse dedans.
- **Texte sélectionné dans un champ** : la réponse le remplace (⌘Z pour annuler).
- **Sinon** : une petite bulle répond près de la souris (réponse copiée).

Ajoute la touche `=` en même temps pour que Claude lise toute la page.

## Il te faut

- Un Mac, Apple Silicon (M1…) ou Intel (même un MacBook Pro de 2017 sous macOS Ventura).
- Ta propre clé API Anthropic : [console.anthropic.com](https://console.anthropic.com/settings/keys) → ajoute un peu de crédit (Billing) → API Keys → Create Key. Les questions sont facturées sur ton compte (quelques centimes par question).

## Installer

**En une ligne** (colle-la dans le Terminal) :

```bash
curl -fsSL https://raw.githubusercontent.com/necom23/flow-2/main/install.sh | bash
```

**Ou à la main** : télécharge [Flow-2.0.zip](https://github.com/necom23/flow-2/releases/latest/download/Flow-2.0.zip), dézippe, clic droit sur « Installer Flow 2.0.command » → Ouvrir → Ouvrir.

## Au premier lancement

La fenêtre s'ouvre toute seule :

1. **Autorisations** (étape 3) : Accessibilité et Surveillance de la saisie, puis « Quitter & relancer ».
2. **Ton raccourci** : « Choisir mon raccourci », appuie sur tes touches en même temps, relâche.
3. **Ta clé API** : colle-la, Enregistrer. C'est prêt.

## Tester

Entraîne-toi sur le [QCM de test](https://necom23.github.io/flow-2/test.html) : 19 types de questions (choix unique, multiple, vrai/faux, menus, cases texte…), la note s'affiche en haut. Aussi accessible par le bouton « Tester sur un QCM » dans la fenêtre.

Flow 2.0 n'utilise pas le micro et n'envoie rien tant que tu n'appuies pas sur ton raccourci. Ta clé reste sur ton Mac.

## Désinstaller

Supprime « Flow 2.0 » dans ton dossier Applications, le dossier caché `~/.flow2` et `~/Library/Application Support/Flow 2.0` (il contient ta clé).
