import types
from sqlalchemy import select
from uoishelpers.dataloaders.IDLoader import GLOBAL_ASYNCIO_LOCK, IDLoader

from src.DBDefinitions import CollectionItemModel
from src.ServiceDefinitions.BaseService import BaseService, ServiceExceptionWithCode
from src.ServiceDefinitions.ServiceContext import ServiceContext
from . import errors
from .helpers import get_user_id


def _sort_key(item):
    # None pozice patří na konec, aby se po normalizaci „zařadily“ za ostatní
    return (item.position is None, item.position or 0)


class CollectionItemService(BaseService[IDLoader[CollectionItemModel]]):
    @classmethod
    async def getLoader(cls, ctx: ServiceContext) -> IDLoader[CollectionItemModel]:
        return ctx.loaders.CollectionItemModel

    # ---------- čtení ----------
    @classmethod
    async def GetOrdered(cls, ctx, collection_id) -> list:
        # Čteme přímo ze session, ne přes FKeyLoader: ten si výsledek pro dané
        # collection_id pamatuje (cache) a po vložení/přesunu by vracel zastaralá data.
        loader = await cls.getLoader(ctx)
        model = loader.getModel()
        statement = (
            select(model)
            .where(model.collection_id == collection_id)
            .execution_options(populate_existing=True)
        )
        # stejný zámek jako loadery: jedna session nesmí běžet souběžně
        # (např. items a itemsOrdered v jednom dotazu)
        async with GLOBAL_ASYNCIO_LOCK:
            rows = (await ctx.session.execute(statement)).scalars().all()
        return sorted(rows, key=_sort_key)

    # ---------- nízkoúrovňový zápis pozice ----------
    @classmethod
    async def _set_position(cls, ctx, row, position: int):
        """Změní jen sloupec position jedné položky (ostatní sloupce zůstanou)."""
        if row.position == position:
            return row
        loader = await cls.getLoader(ctx)
        updated_row = await loader.update(
            entity=types.SimpleNamespace(
                id=row.id,
                lastchange=row.lastchange,
                position=position,
            )
        )
        if updated_row is None:
            raise ServiceExceptionWithCode(
                "Collection item was changed by someone else",
                code=errors.ITEM_CONFLICT,
                location="_set_position",
            )
        row.position = updated_row.position
        row.lastchange = updated_row.lastchange
        return updated_row

    @classmethod
    async def _apply_order(cls, ctx, ordered: list):
        """Přečísluje položky na 1..n, zapíše jen ty, které se změnily."""
        for index, row in enumerate(ordered, start=1):
            await cls._set_position(ctx, row, index)

    # ---------- doménové operace ----------
    @classmethod
    async def AddItem(cls, ctx, entity):
        """Přidá položku. position=None => na konec; jinak vloží a posune ostatní."""
        user_id = get_user_id(ctx)
        collection = await ctx.Services.CollectionService.EnsureOwner(ctx, entity.collection_id)

        # --- validace (před jakýmkoli zápisem) ---
        if entity.entity_id is None:
            raise ServiceExceptionWithCode(
                "entity_id is required", code=errors.ITEM_ENTITY_MISSING, location="AddItem"
            )
        await ctx.Services.EntityTypeService.EnsureExists(ctx, entity.entity_type_id)

        items = await cls.GetOrdered(ctx, entity.collection_id)
        if any(i.entity_id == entity.entity_id and i.entity_type_id == entity.entity_type_id for i in items):
            raise ServiceExceptionWithCode(
                "Entity already in collection", code=errors.ITEM_DUPLICATE_ENTITY, location="AddItem"
            )

        target = len(items) + 1 if entity.position is None else entity.position
        if target < 1 or target > len(items) + 1:
            raise ServiceExceptionWithCode(
                "Position out of range", code=errors.ITEM_INVALID_POSITION, location="AddItem"
            )

        # --- zápis ---
        # Stará data mohou mít position=None nebo mezery. Nejdřív je znormalizujeme
        # na 1..n (zapíšou se jen změněné řádky), teprve potom posouváme.
        await cls._apply_order(ctx, items)
        for row in items[target - 1:]:            # posun ostatních o +1
            await cls._set_position(ctx, row, row.position + 1)
        entity.owner_id = user_id
        entity.rbacobject_id = collection.rbacobject_id or collection.id
        entity.position = target
        return await cls.Create(ctx, entity)

    @classmethod
    async def RemoveItem(cls, ctx, entity):
        """Smaže položku a zacelí mezeru v pozicích."""
        item = await cls._load_owned_item(ctx, entity.id)
        cls._ensure_lastchange(entity, item)
        items = await cls.GetOrdered(ctx, item.collection_id)
        remaining = [i for i in items if i.id != item.id]
        result = await cls.Delete(ctx, entity)
        await cls._apply_order(ctx, remaining)
        return result

    @classmethod
    async def MoveItem(cls, ctx, entity, new_position: int):
        """Přesune položku na new_position (1..n), ostatní se přeskládají."""
        item = await cls._load_owned_item(ctx, entity.id, allow_admin=True)
        cls._ensure_lastchange(entity, item)
        items = await cls.GetOrdered(ctx, item.collection_id)
        if new_position < 1 or new_position > len(items):
            raise ServiceExceptionWithCode(
                "Position out of range", code=errors.ITEM_INVALID_POSITION, location="MoveItem"
            )
        ordered = [i for i in items if i.id != item.id]
        ordered.insert(new_position - 1, item)
        await cls._apply_order(ctx, ordered)
        return item

    @classmethod
    async def DeleteAllInCollection(cls, ctx, collection_id):
        # GetOrdered čte přímo ze session; loader.filter_by by vracel generátor
        # a po dřívějším vložení/smazání zastaralá data z cache.
        loader = await cls.getLoader(ctx)
        for row in await cls.GetOrdered(ctx, collection_id):
            await loader.delete(row.id)

    # ---------- pomocné ----------
    @classmethod
    async def _load_owned_item(cls, ctx, item_id, allow_admin: bool = False):
        """Načte položku a ověří práva k její kolekci.

        allow_admin=True pustí kromě vlastníka i administrátora (přesun);
        výchozí False znamená jen vlastníka (odebrání).
        """
        item = None
        if item_id is not None:
            loader = await cls.getLoader(ctx)
            model = loader.getModel()
            statement = (
                select(model)
                .where(model.id == item_id)
                .execution_options(populate_existing=True)
            )
            item = (await ctx.session.execute(statement)).scalar_one_or_none()
        if item is None:
            raise ServiceExceptionWithCode(
                "Collection item not found", code=errors.ITEM_NOT_FOUND, location="_load_owned_item"
            )
        collections = ctx.Services.CollectionService
        ensure = collections.EnsureOwnerOrAdmin if allow_admin else collections.EnsureOwner
        await ensure(ctx, item.collection_id)
        return item

    @classmethod
    def _ensure_lastchange(cls, entity, item):
        lastchange = getattr(entity, "lastchange", None)
        if lastchange is not None and lastchange != item.lastchange:
            raise ServiceExceptionWithCode(
                "Collection item was changed by someone else",
                code=errors.ITEM_CONFLICT,
                location="CollectionItemService",
            )