# Shorts "histoire + choix moral" (manga noir et blanc)

Chaque jour, GitHub Actions génère 3 shorts verticaux : histoire dark fantasy originale,
images manga en noir et blanc, voix off, sous-titres, puis un dilemme moral A / B en fin de vidéo.
Les vidéos arrivent sur ton Telegram, tu les regardes et tu publies toi-même.

## Mise en place

1. **Crée un dépôt GitHub** (public = Actions illimité, privé = quota gratuit mensuel).
2. **Ajoute les fichiers** :
   - `main.py` et `requirements.txt` à la racine
   - `daily.yml` dans le dossier `.github/workflows/` (à créer)
3. **Clé Gemini** : https://aistudio.google.com/apikey (palier gratuit).
4. **Bot Telegram** :
   - Écris à `@BotFather`, commande `/newbot`, récupère le token.
   - Envoie un message à ton nouveau bot, puis ouvre
     `https://api.telegram.org/bot<TOKEN>/getUpdates` et note le nombre après `"chat":{"id":`.
5. **Secrets** : dans le dépôt, Settings > Secrets and variables > Actions > New repository secret :
   - `GEMINI_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
6. **Test** : onglet Actions > "Shorts quotidiens" > Run workflow. Compte 15 à 40 minutes.

## Réglages (variables d'environnement, à ajouter dans `env:` du workflow)

| Variable | Défaut | Rôle |
|---|---|---|
| `VIDEOS_PER_RUN` | `3` | nombre de shorts par exécution |
| `LANGUAGE` | `français` | langue des histoires |
| `TTS_VOICE` | `fr-FR-HenriNeural` | voix (liste : `edge-tts --list-voices`) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | modèle Gemini |
| `FOOTER_TEXT` | `A ou B ? Dis-le en commentaire` | texte de fin |

Pour passer en anglais : `LANGUAGE=anglais`, `TTS_VOICE=en-US-GuyNeural`, `FOOTER_TEXT="A or B? Tell me in the comments"`.

## Qualité et monétisation

- Les univers, formes de récit et dilemmes sont tirés au hasard et `history.json` évite les répétitions.
  Pour garder une chaîne monétisable, **regarde chaque vidéo avant de publier** et jette celles qui sont faibles.
- Ajoute ta touche : titre accrocheur, première phrase, réponse à des commentaires, épisodes "suite" selon le vote.
- Personnages et univers sont originaux : ne mets jamais de noms ou de personnages d'œuvres existantes dans les prompts.

## Ce qui est gratuit, et jusqu'où

- **GitHub Actions** : illimité en dépôt public. En privé, environ 2 000 min/mois (calcul sur la base de 12 $ offerts).
  Un run de 3 shorts dure 20 à 40 min, donc ~600 à 1 200 min/mois : ça passe, mais sans grande marge.
- **Gemini** : palier gratuit limité par projet (requêtes/minute et par jour). 3 scénarios par jour restent très en dessous.
  Les chiffres exacts sont dans Google AI Studio et peuvent changer sans préavis.
- **Pollinations** : sans clé, environ 1 image toutes les 15 s, avec filigrane possible, sans garantie de disponibilité.
  Le script attend 16 s entre deux images (donc ~5 min d'attente par short). Une clé gratuite (auth.pollinations.ai) lève ces limites.
- **edge-tts, FFmpeg, Telegram** : gratuits, sans clé pour les deux premiers.

## Si quelque chose casse

- **Images** : le service gratuit Pollinations peut ralentir ou changer. La fonction `make_image` est le seul endroit à adapter.
- **Gemini** : si le modèle n'existe plus, change `GEMINI_MODEL`.
- **Vidéos de plus de 50 Mo** : Telegram les refuserait. Baisse la qualité en passant `-crf 23` à `-crf 28` dans `build_clip`.
