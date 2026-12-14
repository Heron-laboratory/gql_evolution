"""Oprávnění domény Collections.

Permission třídy samy nic nerozhodují, jen se ptají service vrstvy
(CollectionService), aby byla pravidla na jediném místě.

OnlyForOwner:
    Hodnotu atributu vidí jen vlastník. Používá se pro obsah kolekce (entity_id).

OnlyForOwnerOrAdmin:
    Hodnotu atributu vidí vlastník a administrátor. Používá se pro metadata
    a strukturu kolekce (název, popis, barva, položky, pozice, typy).

ENTITY_TYPE_ADMIN_ROLES:
    Role smějící spravovat číselník typů entit. Je to tatáž role „administrátor“,
    proto se přebírá z ServiceDefinitions/Domain_Collections/roles.py.
"""
import typing

from strawberry.permission import BasePermission

from src.ServiceDefinitions.Domain_Collections.roles import ADMIN_ROLES

ENTITY_TYPE_ADMIN_ROLES = ADMIN_ROLES

class OnlyForOwner(BasePermission):
    message = 'Only the owner of the collection (or its item) can read this attribute'

    def has_permission(self, source: typing.Any, info: typing.Any, **kwargs) -> bool:
        owner_id = getattr(source, 'owner_id') if source is not None else None
        service_ctx = info.ServiceCtx
        return service_ctx.Services.CollectionService.IsOwner(service_ctx, owner_id)


    def on_unauthorized(self):
        return None  # atribut se tiše vrátí jako null


class OnlyForOwnerOrAdmin(BasePermission):
    message = 'Only the owner of the collection or an administrator can read this attribute'

    def has_permission(self, source: typing.Any, info: typing.Any, **kwargs) -> bool:
        if source is None:
            return False
        service_ctx = info.ServiceCtx
        return service_ctx.Services.CollectionService.CanReadOverview(service_ctx, source.owner_id)

    def on_unauthorized(self):
        return None  # atribut se tiše vrátí jako null