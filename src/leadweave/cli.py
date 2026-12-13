import argparse
import sys
from pathlib import Path

from waitress import serve

from .demo import example
from .model import MAX_INPUT, Network, Scenario, canonical, strict_json
from .planner import solve
from .store import Store
from .web import app_for


def load(path):
    with path.open("rb") as stream:
        return strict_json(stream.read(MAX_INPUT + 1))


def main(argv=None):
    root = argparse.ArgumentParser(prog="leadweave")
    root.add_argument("--workspace", type=Path, default=Path("leadweave.sqlite"))
    sub = root.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--sample", action="store_true")
    imported = sub.add_parser("import")
    imported.add_argument("network", type=Path)
    run = sub.add_parser("plan")
    run.add_argument("network", type=Path)
    run.add_argument("scenario", type=Path)
    replay = sub.add_parser("replay")
    replay.add_argument("record", type=Path)
    app = sub.add_parser("serve")
    app.add_argument("--port", type=int, default=8040)
    sub.add_parser("example")
    args = root.parse_args(argv)
    store = Store(args.workspace)
    try:
        if args.command == "init":
            store.init()
            if args.sample:
                print(store.put_training(example()))
        elif args.command == "example":
            print(example().model_dump_json(indent=2))
        elif args.command == "import":
            print(store.import_network(Network.model_validate(load(args.network))))
        elif args.command == "plan":
            result = solve(
                Network.model_validate(load(args.network)),
                Scenario.model_validate(load(args.scenario)),
            )
            print(canonical(result))
            return 0 if result["status"] == "optimal" else 2
        elif args.command == "replay":
            with args.record.open("rb") as stream:
                raw = stream.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("record exceeds 2 MB")
            import json

            body = json.loads(raw)
            if not isinstance(body, dict) or not {"network", "scenario", "result"} <= body.keys():
                raise ValueError("replay requires an object with network, scenario and result")
            result = solve(
                Network.model_validate(body["network"]), Scenario.model_validate(body["scenario"])
            )
            if canonical(result) != canonical(body["result"]):
                raise ValueError("replay differs from observed result")
            print(result["inputs_hash"])
        elif args.command == "serve":
            if not 1024 <= args.port <= 65535:
                raise ValueError("port must fall between 1024 and 65535")
            serve(
                app_for(store),
                host="127.0.0.1",
                port=args.port,
                threads=3,
                connection_limit=32,
                channel_timeout=25,
                max_request_body_size=MAX_INPUT + 4096,
                max_request_header_size=16_384,
            )
        return 0
    except (OSError, ValueError, KeyError, ArithmeticError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
