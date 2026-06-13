"""
Ghost Agent CLI entry point.

Usage:
  ghost                        # launch TUI with default provider
  ghost --provider ollama      # launch TUI with specific provider
  ghost --list-providers       # list configured providers
  ghost --set-key <provider> <key>   # store API key in config
  ghost --set-model <provider> <model>
  ghost --no-tools             # start with tools disabled
  ghost config                 # print config file path
  ghost --version              # print version
"""
import argparse
import sys
from typing import Optional


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="ghost",
        description="Ghost Agent — TUI LLM harness for iSH / Alpine Linux",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--version", action="store_true", help="Print version and exit")
    parser.add_argument("--provider", "-p", default=None, help="Provider to use")
    parser.add_argument("--list-providers", action="store_true", help="List providers")
    parser.add_argument("--set-key", nargs=2, metavar=("PROVIDER", "KEY"),
                        help="Set API key for a provider")
    parser.add_argument("--set-model", nargs=2, metavar=("PROVIDER", "MODEL"),
                        help="Set model for a provider")
    parser.add_argument("--no-tools", action="store_true", help="Disable tools")
    parser.add_argument("command", nargs="?", help="Subcommand (config, ...)")

    args = parser.parse_args(argv)

    if args.version:
        from ghost import __version__
        print(f"Ghost Agent {__version__}")
        return 0

    from ghost.config import load_config, save_config, CONFIG_FILE

    config = load_config()

    if args.command == "config":
        print(f"Config file: {CONFIG_FILE}")
        return 0

    if args.list_providers:
        providers = config.get("providers", {})
        default = config.get("default_provider", "")
        print("Configured providers:")
        for name, pc in providers.items():
            marker = " (default)" if name == default else ""
            model = pc.get("model", "?")
            base = pc.get("base_url", "")
            has_key = "✓ key" if pc.get("api_key") and pc["api_key"] not in ("", "none", "ollama") else "  no key"
            print(f"  {name}{marker}: {model} @ {base}  [{has_key}]")
        return 0

    if args.set_key:
        prov, key = args.set_key
        if prov not in config.get("providers", {}):
            print(f"Error: unknown provider '{prov}'", file=sys.stderr)
            return 1
        config["providers"][prov]["api_key"] = key
        save_config(config)
        print(f"API key set for provider '{prov}'.")
        return 0

    if args.set_model:
        prov, model = args.set_model
        if prov not in config.get("providers", {}):
            print(f"Error: unknown provider '{prov}'", file=sys.stderr)
            return 1
        config["providers"][prov]["model"] = model
        save_config(config)
        print(f"Model for '{prov}' set to '{model}'.")
        return 0

    if args.no_tools:
        config.setdefault("agent", {})["enable_tools"] = False

    # Launch TUI
    from ghost.tui import run_tui
    run_tui(provider=args.provider)
    return 0


if __name__ == "__main__":
    sys.exit(main())
