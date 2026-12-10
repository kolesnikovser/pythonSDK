import argparse
import logging

from .runner import Stand, run_demo


def main():
    parser = argparse.ArgumentParser(description="Демонстрация долговременной памяти")
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--format", choices=["table", "list"], default="table")
    parser.add_argument("--url", help="Only for the bundled test server")
    args = parser.parse_args()
    instance = Stand(url=args.url)
    logging.basicConfig(
        filename=instance.folder / "operations.log",
        level=logging.INFO,
        format="%(asctime)s %(name)s %(message)s",
        encoding="utf8",
    )
    with instance as stand:
        if args.gui:
            from .window import launch

            launch(stand)
        else:
            run_demo(stand, args.format)


if __name__ == "__main__":
    main()
