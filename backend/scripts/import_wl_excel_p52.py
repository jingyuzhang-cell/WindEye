"""P5-2 一次性导入三张 Excel（临时执行脚本，运行后可删）。"""
import asyncio
import sys

sys.path.insert(0, ".")

import config.settings  # noqa: F401  (load .env)

from sqlalchemy import func, select

from db import get_db
from db.models import WlCompanyBasic, WlListingInfo, WlShareholder, Whitelist


async def main():
    from modules.governance.list_import import service

    db = get_db()
    async with db._session_factory() as s:
        r1 = await service.import_company_basic(s)
        print("basic:", r1)
        r2 = await service.import_listing_info(s)
        print("listing:", r2)
        r3 = await service.import_shareholder(s)
        print("shareholder:", r3)

        for name, model in [
            ("basic", WlCompanyBasic),
            ("listing", WlListingInfo),
            ("shareholder", WlShareholder),
            ("whitelist", Whitelist),
        ]:
            cnt = (await s.execute(select(func.count()).select_from(model))).scalar()
            print(f"{name} rows: {cnt}")


asyncio.run(main())
