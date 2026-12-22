"""Provision a local key or test a single synthetic decision. No network by default."""
import argparse
import getpass
import json
import os
import sys
import warnings

from freshbind.continuum import key_store, deciders, snapshot


def synthetic(live):
    # Fixed prompt and endpoint. This CLI never reads captured traces or accepts free-form text.
    example = snapshot.generate(3, seed=91171)["snapshots"][0]
    prompt = snapshot.render(example, "temporal")

    def fake(*args):
        return [], None, {"content": [{"type": "text", "text": '{"site":"A"}'}],
                          "stop_reason": "end_turn", "usage": {"input_tokens": 300,
                                                               "output_tokens": 7}}, 0.01
    fake.is_mock = True
    backend = deciders.AnthropicBackend(
        "claude-haiku-5-5", key_env=key_store.ENV, allow_paid=live,
        budget_usd=0.01, price_in_per_mtok=0.10, price_out_per_mtok=0.50,
        max_output_tokens=64, timeout_s=20, transport=deciders.http_json if live else fake)
    result = backend.decide(prompt)
    print(json.dumps(dict(mode="live" if live else "offline_mock", decision=result), sort_keys=True))
    return 0 if result.get("label") and (not live or result.get("cost_usd") is not None) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action")
    save = actions.add_parser("save", help="use exported project variable or a hidden terminal prompt")
    save.add_argument("--replace", action="store_true", help="replace an existing credential")
    actions.add_parser("check", help="validate the file only, without printing the key or connecting")
    actions.add_parser("mock", help="synthetic, no key, no network")
    probe = actions.add_parser("probe", help="one billable synthetic request, with explicit opt-in")
    probe.add_argument("--live", action="store_true", required=True)
    args = parser.parse_args()
    try:
        if args.action == "save":
            value = os.environ.get(key_store.ENV)
            if not value:
                if not sys.stdin.isatty():
                    raise key_store.KeyProblem("use an interactive terminal or export " + key_store.ENV)
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    value = getpass.getpass("Chave Anthropic (entrada oculta): ")
            key_store.save(value, replace=args.replace)
            print("Arquivo privado salvo. Use check após remover a variável do terminal.")
        elif args.action == "check":
            key_store.load_file()
            print("Arquivo local OK (0600). Autenticação remota não testada.")
            if key_store.ENV in os.environ:
                print("Aviso: a variável do projeto tem precedência sobre o arquivo.")
        elif args.action in ("mock", "probe"):
            return synthetic(args.action == "probe")
        else:
            parser.print_help()
    except (key_store.KeyProblem, deciders.PaidAPIDisabled) as exc:
        print("Bloqueado: " + str(exc), file=sys.stderr)
        return 2
    except (OSError, EOFError, getpass.GetPassWarning):
        print("Verifique o arquivo privado, as permissões e o terminal.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
