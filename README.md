# Flow 2.0

Claude répond à tes questions d'un raccourci clavier, sur Mac et sur Windows.

Mets la souris sur une question (QCM, formulaire, quiz, mail…) et appuie sur **ton raccourci** :

- **QCM** : Flow 2.0 coche la bonne réponse.
- **Question avec une case** : il écrit la réponse dedans.
- **Texte sélectionné dans un champ** : la réponse le remplace (⌘Z / Ctrl+Z pour annuler).
- **Sinon** : une petite bulle répond près de la souris (réponse copiée).

## Il te faut

- **Ta clé d'accès Flow 2.0** (`flow-XXXXX-…`) : demande-la à la personne qui t'a envoyé l'appli. Sans elle, Flow 2.0 ne répond pas.
- **Ta propre clé API Anthropic** : [console.anthropic.com](https://console.anthropic.com/settings/keys) → ajoute un peu de crédit (Billing) → API Keys → Create Key. Les questions sont facturées sur ton compte (quelques centimes par question).

> **À savoir, avant d'installer.** Avec ta clé d'accès, chaque question posée à Flow 2.0 (le texte lu, la réponse de Claude, le nom de l'appli et de l'ordinateur) est envoyée à la personne qui t'a donné l'appli. Elle peut la consulter, et couper ton accès. N'utilise pas Flow 2.0 sur des textes confidentiels. Ta clé Anthropic, elle, reste sur ton ordinateur et n'est jamais envoyée.

## Sur Mac

Un Mac Apple Silicon (M1…) ou Intel (même un MacBook Pro de 2017 sous macOS Ventura).

**En une ligne** (colle-la dans le Terminal) :

```bash
curl -fsSL https://raw.githubusercontent.com/necom23/flow-2/main/install.sh | bash
```

**Ou à la main** : télécharge [Flow-2.0.zip](https://github.com/necom23/flow-2/releases/latest/download/Flow-2.0.zip), dézippe, clic droit sur « Installer Flow 2.0.command » → Ouvrir → Ouvrir.

Au premier lancement, la fenêtre s'ouvre toute seule :

1. **Ta clé d'accès Flow 2.0** : colle-la, Enregistrer.
2. **Autorisations** (étape 3) : Accessibilité et Surveillance de la saisie, puis « Quitter & relancer ».
3. **Ton raccourci** : « Choisir mon raccourci », appuie sur tes touches en même temps (ex. ⌘ + ⌥), relâche.
4. **Ta clé API Anthropic** : colle-la, Enregistrer. C'est prêt.

Désinstaller : supprime « Flow 2.0 » dans Applications, le dossier caché `~/.flow2` et `~/Library/Application Support/Flow 2.0`.

## Sur Windows

Windows 10 ou 11, avec Chrome, Edge ou Firefox. Rien d'autre à installer.

1. Télécharge [Flow-2.0-Windows.exe](https://github.com/necom23/flow-2/releases/latest/download/Flow-2.0-Windows.exe) et ouvre-le.
2. Windows affiche peut-être « Windows a protégé votre ordinateur » (l'appli n'est pas signée) : clique sur **Informations complémentaires**, puis **Exécuter quand même**.
3. La fenêtre de Flow 2.0 s'ouvre : colle ta **clé d'accès**, puis ta **clé API Anthropic** (boutons « Coller » puis « Enregistrer »).
4. Le raccourci par défaut est **Ctrl + Alt + Q** (« Changer » pour en choisir un autre).

Flow 2.0 reste ouvert en fond : son icône est près de l'horloge (flèche ^ en bas à droite). Clic sur l'icône → Réglages. Coche « Lancer Flow 2.0 au démarrage de Windows » pour qu'il soit toujours là.

Désinstaller : quitte Flow 2.0 (icône près de l'horloge), supprime le fichier `.exe` et le dossier `%APPDATA%\Flow 2.0`.

## Tester

Entraîne-toi sur le [QCM de test](https://necom23.github.io/flow-2/test.html) : 19 types de questions (choix unique, multiple, vrai/faux, menus, cases texte…), la note s'affiche en haut. Aussi accessible par le bouton « Tester sur un QCM ».

Flow 2.0 n'utilise pas le micro et n'envoie rien tant que tu n'appuies pas sur ton raccourci.
