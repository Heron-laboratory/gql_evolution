from uoishelpers.dataloaders.IDLoader import IDLoader

from src.DBDefinitions import CollectionModel
from src.ServiceDefinitions.BaseService import BaseService, ServiceExceptionWithCode
from src.ServiceDefinitions.ServiceContext import ServiceContext
from . import errors
from .helpers import get_user_id, select_by
from .roles import is_admin


class CollectionService(BaseService[IDLoader[CollectionModel]]):
    @classmethod
    async def getLoader(cls, ctx: ServiceContext) -> IDLoader[CollectionModel]:
        return ctx.loaders.CollectionModel

    @classmethod
    async def EnsureOwner(cls, ctx, collection_id) -> CollectionModel:
        """Načte kolekci a ověří, že patří přihlášenému uživateli."""
        # nejdřív přihlášení, ať nepřihlášený nezjistí, zda kolekce existuje
        user_id = get_user_id(ctx)
        # loader.load(None) vyhazuje TypeError, proto None zachytíme dřív
        collection = None if collection_id is None else await cls.ReadById(ctx, collection_id)
        if collection is None:
            raise ServiceExceptionWithCode(
                "Collection not found", code=errors.COLLECTION_NOT_FOUND, location="EnsureOwner"
            )
        if collection.owner_id != user_id:
            raise ServiceExceptionWithCode(
                "You are not owner of the collection",
                code=errors.COLLECTION_NOT_OWNER,
                location="EnsureOwner",
            )
        return collection

    @classmethod
    async def EnsureOwnerOrAdmin(cls, ctx, collection_id) -> CollectionModel:
        """Načte kolekci a ověří, že ji přihlášený uživatel smí upravovat (vlastník nebo administrátor)."""
        user_id = get_user_id(ctx)
        collection = None if collection_id is None else await cls.ReadById(ctx, collection_id)
        if collection is None:
            raise ServiceExceptionWithCode(
                "Collection not found", code=errors.COLLECTION_NOT_FOUND, location="EnsureOwnerOrAdmin"
            )
        if collection.owner_id != user_id and not is_admin(ctx):
            raise ServiceExceptionWithCode(
                "You are neither owner of the collection nor administrator",
                code=errors.COLLECTION_NOT_OWNER,
                location="EnsureOwnerOrAdmin",
            )
        return collection

    @classmethod
    def CanReadOverview(cls, ctx, owner_id) -> bool:
        """Přehled (metadata a struktura, bez entity_id) smí číst vlastník a administrátor."""
        try:
            get_user_id(ctx)  # nepřihlášený nesmí nic, ani kdyby nesl roli
        except ServiceExceptionWithCode:
            return False
        return cls.IsOwner(ctx, owner_id) or is_admin(ctx)

    @classmethod
    def IsOwner(cls, ctx, owner_id) -> bool:
        """Vrátí True, pokud je přihlášený uživatel vlastníkem; nepřihlášený = False."""
        try:
            user_id = get_user_id(ctx)  # pokud je to IDType, vezmeme jeho hodnotu
            return owner_id is not None and f'{owner_id}' == f'{user_id}'
        except ServiceExceptionWithCode:
            return False

    @classmethod
    async def CreateForUser(cls, ctx, entity):
        """Vlastníkem je vždy přihlášený uživatel, ne hodnota ze vstupu."""
        entity.owner_id = get_user_id(ctx)
        return await cls.Create(ctx, entity)

    @classmethod
    async def UpdateByOwner(cls, ctx, entity):
        """Update názvu, popisu a barvy vlastníkem nebo administrátorem.
        Vlastník kolekce se tímto způsobem změnit nedá. Do ``changedby_id`` se
        zapíše, kdo změnu provedl, aby byl dohledatelný zásah administrátora.
        """
        collection = await cls.EnsureOwnerOrAdmin(ctx, entity.id)
        if hasattr(entity, "owner_id"):
            entity.owner_id = collection.owner_id   # vlastníka nelze změnit
        entity.changedby_id = get_user_id(ctx)
        result = await cls.Update(ctx, entity)
        if result is None:
            raise ServiceExceptionWithCode(
                "Collection was changed by someone else", code=errors.COLLECTION_CONFLICT, location="UpdateByOwner"
            )
        return result

    @classmethod
    async def DeleteByOwner(cls, ctx, entity):
        collection = await cls.EnsureOwner(ctx, entity.id)
        lastchange = getattr(entity, "lastchange", None)
        if lastchange is not None and lastchange != collection.lastchange:
            raise ServiceExceptionWithCode(
                "Collection was changed by someone else", code=errors.COLLECTION_CONFLICT, location="DeleteByOwner"
            )
        # nejdřív položky (FK), potom kolekce
        await ctx.Services.CollectionItemService.DeleteAllInCollection(ctx, entity.id)
        return await cls.Delete(ctx, entity)

    @classmethod
    async def ReadMine(cls, ctx):
        loader = await cls.getLoader(ctx)
        return await select_by(ctx, loader, owner_id=get_user_id(ctx))