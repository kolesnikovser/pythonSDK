"""Read-only check against a team-supplied URL. Never seeds data."""

import argparse
import asyncio
import os

from metagraph_sdk import Client


async def main():
    p = argparse.ArgumentParser(description="Проверка доступности хранилища без записи")
    p.add_argument("url")
    p.add_argument("--element", help="Известный GEP ID, например Atom#101")
    args = p.parse_args()
    async with Client(args.url, token=os.getenv("METAGRAPH_TOKEN")) as client:
        print((await client.health()).wire())
        print((await client.head()).wire())
        if args.element:
            item = await client.get(args.element)
            print(item.id, item.type, item.revision)
        print("Чтение прошло успешно. Совместимость записи и поиска памяти проверяется отдельно.")


if __name__ == "__main__":
    asyncio.run(main())
