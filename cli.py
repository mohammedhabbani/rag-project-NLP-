"""Interface en ligne de commande du système RAG."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.application import RagApplication
from src.config import AppConfig
from src.exceptions import RagError
from src.qa import Answer

PROJECT_ROOT = Path(__file__).resolve().parent


class CommandLineInterface:
    """Lit les arguments, appelle l'application et affiche les résultats."""

    _EXCERPT_LENGTH = 300

    def __init__(self) -> None:
        self._parser = self._build_parser()

    def run(self, arguments: list[str] | None = None) -> int:
        """Exécute la commande et renvoie le code de sortie du programme."""
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # les consoles Windows refusent certains symboles
                stream.reconfigure(errors="replace")
        args = self._parser.parse_args(arguments)
        logging.basicConfig(level=logging.WARNING, format="%(message)s", stream=sys.stderr)
        logging.getLogger("src").setLevel(logging.INFO)
        load_dotenv(PROJECT_ROOT / ".env")
        try:
            args.handler(RagApplication(AppConfig.from_yaml(args.config)), args)
        except RagError as error:
            print(f"Erreur : {error}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("\nInterrompu.", file=sys.stderr)
            return 130
        except Exception as error:  # les erreurs de l'API sont résumées, les autres remontent
            if not self._is_api_error(error):
                raise
            print(f"Erreur de l'API du LLM : {error}", file=sys.stderr)
            return 1
        return 0

    @staticmethod
    def _is_api_error(error: Exception) -> bool:
        from openai import OpenAIError

        return isinstance(error, OpenAIError)

    def _build_parser(self) -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(description="Système RAG : interroger ses documents.")
        parser.add_argument("--config", type=Path, default=PROJECT_ROOT / "config.yaml")
        commands = parser.add_subparsers(required=True, metavar="commande")

        def add(name: str, handler, description: str) -> argparse.ArgumentParser:
            command = commands.add_parser(name, help=description, description=description)
            command.set_defaults(handler=handler)
            return command

        index = add("index", self._index, "indexer un dossier de documents")
        index.add_argument(
            "--data-dir", type=Path, help="dossier à indexer (défaut : chaque sous-dossier de data/)"
        )
        index.add_argument("--force", action="store_true", help="tout réindexer")

        search = add("search", self._search, "chercher les documents et passages pertinents")
        search.add_argument("query")
        search.add_argument("--top-k", type=int, help="nombre de passages affichés")

        ask = add("ask", self._ask, "poser une question")
        ask.add_argument("question")

        chat = add("chat", self._chat, "discuter avec les documents")

        evaluate = add("evaluate", self._evaluate, "évaluer le système")
        evaluate.add_argument("--questions", type=Path, required=True, help="fichier JSON")
        evaluate.add_argument(
            "--retrieval-only", action="store_true", help="évaluer la recherche seule, sans LLM"
        )

        for command in (index, search, ask, chat, evaluate):
            command.add_argument("--collection", help="nom de la collection")
        add("collections", self._collections, "lister les collections indexées")
        return parser

    def _index(self, app: RagApplication, args: argparse.Namespace) -> None:
        if args.data_dir:
            folders = [args.data_dir]
        else:
            data_dir = app.config.paths.data_dir
            folders = sorted(path for path in data_dir.glob("*") if path.is_dir())
            if not folders:
                raise RagError(f"Aucun sous-dossier dans {data_dir}. Utilisez --data-dir.")
            if args.collection:
                raise RagError("--collection s'utilise avec --data-dir.")
        for folder in folders:
            name, report = app.index(folder, args.collection, args.force)
            print(f"\nCollection « {name} »")
            for source, count in report.indexed.items():
                print(f"  indexé    {source} ({count} chunks)")
            for source in report.unchanged:
                print(f"  inchangé  {source}")
            for source in report.removed:
                print(f"  retiré    {source}")
            for source, reason in report.failed.items():
                print(f"  ÉCHEC     {source} : {reason}")

    def _search(self, app: RagApplication, args: argparse.Namespace) -> None:
        if args.top_k is not None and args.top_k < 1:
            raise RagError("--top-k doit être supérieur ou égal à 1.")
        retriever = app.retriever(args.collection)
        print("Documents les plus pertinents :")
        for document in retriever.rank_documents(args.query):
            print(f"  {document.score:.3f}  {document.source}")
        print("\nPassages les plus pertinents :")
        for number, chunk in enumerate(retriever.search(args.query, args.top_k), start=1):
            excerpt = " ".join(chunk.text.split())[: self._EXCERPT_LENGTH]
            print(f"\n[{number}] {chunk.score:.3f}  {chunk.location}\n    {excerpt}...")

    def _ask(self, app: RagApplication, args: argparse.Namespace) -> None:
        self._print_answer(app.qa_system(args.collection).answer(args.question))

    def _chat(self, app: RagApplication, args: argparse.Namespace) -> None:
        chatbot = app.chatbot(args.collection)
        print("Posez vos questions. /reset efface l'historique, /quit termine.")
        while True:
            try:
                message = input("\nVous > ").strip()
            except EOFError:
                break
            if message == "/quit":
                break
            if message == "/reset":
                chatbot.reset()
                print("Historique effacé.")
            elif message:
                self._print_answer(chatbot.ask(message))

    def _evaluate(self, app: RagApplication, args: argparse.Namespace) -> None:
        evaluator = app.evaluator(args.collection, args.retrieval_only)
        result = evaluator.evaluate(evaluator.load_questions(args.questions))
        print("\nRésultats :")
        for name, value in result["metrics"].items():
            print(f"  {name:<24} {'-' if value is None else value}")
        path = evaluator.save(result, app.config.paths.results_dir, args.questions.stem)
        print(f"\nDétail enregistré dans {path}")

    def _collections(self, app: RagApplication, args: argparse.Namespace) -> None:
        print("\n".join(app.list_collections()) or "Aucune collection indexée.")

    @staticmethod
    def _print_answer(answer: Answer) -> None:
        print(f"\n{answer.text}")
        if answer.refused or not answer.cited_numbers:
            return
        print("\nSources :")
        for number in answer.cited_numbers:
            chunk = answer.chunks[number - 1]
            print(f"  [{number}] {chunk.location} (score {chunk.score:.3f})")


if __name__ == "__main__":
    sys.exit(CommandLineInterface().run())
