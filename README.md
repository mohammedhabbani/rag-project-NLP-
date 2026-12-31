# Système RAG : interroger ses documents

Projet réalisé avec LangChain, ChromaDB, un modèle d'embeddings Hugging Face exécuté en local et un LLM open source appelé par API.

## Installation

Il faut Python 3.10 ou plus récent.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # Windows : copy .env.example .env
```

Créez une clé gratuite sur https://console.groq.com/keys et collez-la dans `.env`. Elle sert aux commandes `ask`, `chat` et `evaluate`. Les commandes `index` et `search` fonctionnent sans clé.

Le premier lancement télécharge le modèle d'embeddings (environ 500 Mo).

Sous Linux sans carte graphique, installez d'abord la version CPU de PyTorch pour éviter plusieurs Go de paquets : `pip install torch --index-url https://download.pytorch.org/whl/cpu`.

## Tester avec vos propres documents

```bash
python cli.py index --data-dir "chemin/vers/votre/dossier" --collection mes_docs
python cli.py search "votre requête" --collection mes_docs
python cli.py ask "votre question" --collection mes_docs
python cli.py chat --collection mes_docs
```

Les formats PDF, Markdown et texte sont acceptés, sous-dossiers compris. Pour des PDF scannés, installez Tesseract et passez `loader.ocr` à `true` dans `config.yaml`.

## Cas d'usage fournis

```bash
python cli.py index              # indexe les 3 dossiers de data/
python cli.py collections

python cli.py ask "Quel score DeepSeek-R1 obtient-il sur AIME 2024 ?" --collection articles_ia
python cli.py ask "Dans quel délai signaler une violation de données ?" --collection rgpd_cnil
python cli.py ask "Puis-je télétravailler depuis le Maroc ?" --collection entreprise
```

Relancer `index` ne traite que les fichiers nouveaux ou modifiés, et retire de la base les fichiers supprimés du dossier.

## Évaluation

```bash
python cli.py evaluate --questions evaluation/entreprise.json --collection entreprise
python cli.py evaluate --questions evaluation/entreprise.json --collection entreprise --retrieval-only
```

La seconde commande évalue la recherche seule, sans clé d'API. Avec le quota gratuit, une évaluation complète peut prendre plusieurs minutes : le programme attend et réessaie tout seul.

Pour évaluer vos documents, créez un fichier JSON. Seul `question` est obligatoire :

```json
[
  {
    "question": "Quel est le plafond pour une nuit d'hôtel à Lyon ?",
    "reference": "110 euros",
    "source": "FIN-02_frais_professionnels.pdf",
    "evidence": "110 euros"
  },
  {"question": "Quel est le montant de la prime ?", "answerable": false}
]
```

`evidence` est un texte exact du bon passage. `answerable: false` signale une question piège, à laquelle le système doit refuser de répondre.

## Organisation

| Fichier | Rôle |
| --- | --- |
| `cli.py` | Ligne de commande |
| `config.yaml` | Tous les réglages : modèles, découpage, prompts |
| `src/loader.py`, `splitter.py`, `embeddings.py`, `vector_store.py`, `indexer.py` | Q1 : indexation |
| `src/retriever.py` | Q2 : recherche et scores |
| `src/llm.py`, `qa.py` | Q3 : question-réponse |
| `src/evaluation.py` | Q4 : évaluation |
| `src/chatbot.py` | Q5 : chatbot avec historique |
| `src/application.py` | Assemblage des composants |
| `tests/` | Tests automatiques, sans réseau ni clé : `python -m pytest` |

## Changer de LLM

Toute API compatible OpenAI convient. Modifiez `base_url`, `model_name` et `api_key_env` dans les sections `llm` et `judge` de `config.yaml`. Mettez `reasoning_effort: null` si le modèle ne gère pas ce paramètre.
