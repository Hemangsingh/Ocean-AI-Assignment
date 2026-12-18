import argparse
import json
import sys
from pathlib import Path

from .agent import Runner
from .factory import forge
from .model import ForgeError, Model


def parser():
    cli = argparse.ArgumentParser(prog="python -m forgeai")
    modes = cli.add_subparsers(dest="command", required=True)
    modes.add_parser("doctor", help="Test model connectivity.")
    build = modes.add_parser("build", help="Generate, evaluate, and refine an agent.")
    build.add_argument("--brief", type=Path, required=True, help="Text file with the requester brief.")
    build.add_argument("--docs", type=Path, required=True, help="Input document folder.")
    build.add_argument("--out", type=Path, required=True, help="Empty output directory.")
    build.add_argument("--interactive", action="store_true", help="Ask up to five intake questions.")
    build.add_argument("--iterations", type=int, choices=range(4), default=3)
    build.add_argument("--max-requests", type=int, default=220)
    chat = modes.add_parser("chat", help="Run a generated agent.")
    chat.add_argument("--agent", type=Path, required=True)
    chat.add_argument("--docs", type=Path, help="Override the definition's document path.")
    chat.add_argument("--question", help="Ask one question and emit its JSON response.")
    return cli


def main():
    args = parser().parse_args()
    deps = Path(__file__).resolve().parent.parent / ".deps"
    if deps.is_dir():
        sys.path.append(str(deps))
    try:
        if args.command == "doctor":
            model = Model(max_requests=4)
            result = model.ask("Reply with the JSON object containing ready set to true.", {}, 350)
            if result.get("ready") is not True:
                raise ForgeError("Provider responded, but failed the JSON response check.")
            print(f"Model ready: {model.name}")
        elif args.command == "build":
            brief = args.brief.read_text(encoding="utf-8-sig").strip()
            if not brief or len(brief) > 6000:
                raise ForgeError("The brief must contain between 1 and 6,000 characters.")
            if args.max_requests < 1:
                raise ForgeError("--max-requests must be positive.")
            forge(Model(args.max_requests), brief, args.docs, args.out, args.interactive, args.iterations)
        else:
            runner = Runner.load(args.agent, Model(max_requests=500), args.docs)
            if args.question:
                print(json.dumps(runner.answer(args.question), ensure_ascii=True, indent=2))
                return 0
            history = []
            print("Agent ready. Type /quit to exit.")
            while True:
                try:
                    question = input("> ").strip()
                except EOFError:
                    break
                if question == "/quit":
                    break
                if question:
                    result = runner.answer(question, history)
                    print(result["answer"])
                    for row in result["cited_evidence"]:
                        print(f"  [{row['id']}] {row.get('document', row.get('tool'))} {row.get('locator', '')}".rstrip())
                    history = [*history[-1:], {"question": question, "answer": result["answer"]}]
        return 0
    except (ForgeError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"ForgeAI: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nForgeAI interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
