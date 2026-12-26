# NOVA: new in the fork from Open Ultron by Poorav Solanki, 26 December 2026.
"""Entry point for the frozen backend that NOVA's installer carries.

It is the same CLI the app runs with `uv run ultron serve`, frozen so that a machine
with no Python, no uv and no git can still run the backend this release was built and
tested with.
"""


def main() -> int:
    from ultron.cli import main as cli

    # ultron.cli.main() is the console-script entry point: it reads sys.argv itself,
    # so the arguments the app passes ("serve --port 8000") arrive unchanged.
    cli()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
