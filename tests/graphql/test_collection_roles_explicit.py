"""Role v doméně Collections: vlastník, administrátor, cizí uživatel."""

from __future__ import annotations

import uuid

import pytest

from src.ServiceDefinitions.Domain_Collections import errors
from src.ServiceDefinitions.Domain_Collections.roles import ADMIN_ROLES, is_admin
from tests.support.asserts import assert_delete, assert_insert, assert_typename_with_error, assert_update


def make_user(role_name: str | None = None, valid: bool = True) -> dict:
    """Testovací uživatel ve tvaru, jaký vrací WhoAmIExtension."""
    roles = [] if role_name is None else [{"roletype": {"name": role_name}, "valid": valid}]
    return {"id": str(uuid.uuid4()), "name": "pytest role user", "roles": roles}


@pytest.fixture
def AsUser(WhoAmIExtensionOverride):
    """Přepne uživatele, za kterého se provádějí další GraphQL operace."""
    yield WhoAmIExtensionOverride.set_user
    WhoAmIExtensionOverride.reset()


COLLECTION_FIELDS = "__typename id lastchange name description color"

COLLECTION_INSERT = """
mutation I($collection: CollectionInsertGQLModel!) {
  collectionInsert(collection: $collection) {
    __typename
    ... on CollectionGQLModel { id name lastchange }
    ... on CollectionGQLModelInsertError { msg code location }
  }
}
"""

COLLECTION_UPDATE = """
mutation U($collection: CollectionUpdateGQLModel!) {
  collectionUpdate(collection: $collection) {
    __typename
    ... on CollectionGQLModel { id name description color lastchange changedbyId }
    ... on CollectionGQLModelUpdateError { msg code location }
  }
}
"""

COLLECTION_DELETE = """
mutation D($collection: CollectionDeleteGQLModel!) {
  collectionDelete(collection: $collection) {
    __typename
    ... on CollectionGQLModelDeleteError { msg code location }
  }
}
"""

ITEM_INSERT = """
mutation II($collectionItem: CollectionItemInsertGQLModel!) {
  collectionItemInsert(collectionItem: $collectionItem) {
    __typename
    ... on CollectionItemGQLModel { id lastchange entityId }
    ... on CollectionItemGQLModelInsertError { msg code location }
  }
}
"""

ITEM_MOVE = """
mutation IU($collectionItem: CollectionItemUpdateGQLModel!) {
  collectionItemUpdate(collectionItem: $collectionItem) {
    __typename
    ... on CollectionItemGQLModel { id position entityId lastchange }
    ... on CollectionItemGQLModelUpdateError { msg code location }
  }
}
"""

ITEM_DELETE = """
mutation ID($collectionItem: CollectionItemDeleteGQLModel!) {
  collectionItemDelete(collectionItem: $collectionItem) {
    __typename
    ... on CollectionItemGQLModelDeleteError { msg code location }
  }
}
"""

READ = f"""
query R($id: UUID!) {{
  collectionById(id: $id) {{
    {COLLECTION_FIELDS}
    items {{ id }}
    itemsOrdered {{ id position entityId entityTypeId collectionId lastchange }}
  }}
}}
"""


async def read(execute, collection_id) -> dict:
    result = await execute(READ, {"id": collection_id})
    assert result.get("errors") is None, result
    return result["data"]["collectionById"]


async def prepare(execute, as_user):
    """Vlastník vytvoří kolekci se dvěma položkami; typ entity založí administrátor."""
    owner, admin = make_user(), make_user(ADMIN_ROLES[0])

    as_user(admin)
    entity_type = await execute(
        'mutation { entityTypeInsert(entityType: {name: "pytest role type"}) '
        '{ __typename ... on EntityTypeGQLModel { id } } }'
    )
    type_id = entity_type["data"]["entityTypeInsert"]["id"]

    as_user(owner)
    collection = assert_insert(await execute(COLLECTION_INSERT, {"collection": {
        "id": str(uuid.uuid4()), "name": "Soukromá", "description": "popis", "color": "#F5B301"}}))
    for _ in range(2):
        assert_insert(await execute(ITEM_INSERT, {"collectionItem": {
            "collectionId": collection["id"], "entityTypeId": type_id, "entityId": str(uuid.uuid4())}}))
    return owner, admin, type_id, await read(execute, collection["id"])


@pytest.mark.explicit
@pytest.mark.asyncio
async def test_admin_sees_overview_without_entity_id(SchemaExecutor, AsUser):
    owner, admin, type_id, original = await prepare(SchemaExecutor, AsUser)
    assert all(item["entityId"] for item in original["itemsOrdered"])  # vlastník vidí vše

    AsUser(admin)
    seen = await read(SchemaExecutor, original["id"])
    assert (seen["name"], seen["description"], seen["color"]) == ("Soukromá", "popis", "#F5B301")
    assert len(seen["items"]) == 2
    assert [i["position"] for i in seen["itemsOrdered"]] == [1, 2]
    assert [i["entityTypeId"] for i in seen["itemsOrdered"]] == [type_id, type_id]
    assert [i["entityId"] for i in seen["itemsOrdered"]] == [None, None]


@pytest.mark.explicit
@pytest.mark.asyncio
async def test_admin_can_edit_and_reorder(SchemaExecutor, AsUser):
    owner, admin, _, original = await prepare(SchemaExecutor, AsUser)
    first, second = original["itemsOrdered"]

    AsUser(admin)
    updated = assert_update(await SchemaExecutor(COLLECTION_UPDATE, {"collection": {
        "id": original["id"], "lastchange": original["lastchange"],
        "name": "Upraveno", "description": "nový popis", "color": "#000000"}}))
    assert (updated["name"], updated["description"], updated["color"]) == ("Upraveno", "nový popis", "#000000")
    assert updated["changedbyId"] == admin["id"]

    moved = assert_update(await SchemaExecutor(ITEM_MOVE, {"collectionItem": {
        "id": second["id"], "lastchange": second["lastchange"], "position": 1}}))
    assert moved["position"] == 1
    assert moved["entityId"] is None  # ani odpověď mutace nesmí obsah prozradit

    AsUser(owner)
    after = await read(SchemaExecutor, original["id"])
    assert [i["id"] for i in after["itemsOrdered"]] == [second["id"], first["id"]]


@pytest.mark.explicit
@pytest.mark.asyncio
async def test_admin_cannot_add_remove_or_delete(SchemaExecutor, AsUser):
    _, admin, type_id, original = await prepare(SchemaExecutor, AsUser)
    item = original["itemsOrdered"][0]

    AsUser(admin)
    added = await SchemaExecutor(ITEM_INSERT, {"collectionItem": {
        "collectionId": original["id"], "entityTypeId": type_id, "entityId": str(uuid.uuid4())}})
    assert_typename_with_error(added, code=errors.COLLECTION_NOT_OWNER)
    removed = await SchemaExecutor(ITEM_DELETE, {"collectionItem": {"id": item["id"], "lastchange": item["lastchange"]}})
    assert_typename_with_error(removed, code=errors.COLLECTION_NOT_OWNER)
    deleted = await SchemaExecutor(COLLECTION_DELETE, {"collection": {
        "id": original["id"], "lastchange": original["lastchange"]}})
    assert_typename_with_error(deleted, code=errors.COLLECTION_NOT_OWNER)


@pytest.mark.explicit
@pytest.mark.asyncio
@pytest.mark.parametrize("stranger", [make_user(), make_user("student"), make_user(ADMIN_ROLES[0], valid=False)])
async def test_non_admin_stranger_has_no_access(SchemaExecutor, AsUser, stranger):
    _, _, _, original = await prepare(SchemaExecutor, AsUser)
    item = original["itemsOrdered"][0]

    AsUser(stranger)
    seen = await read(SchemaExecutor, original["id"])
    assert [seen[k] for k in ("name", "description", "color", "items", "itemsOrdered")] == [None] * 5
    updated = await SchemaExecutor(COLLECTION_UPDATE, {"collection": {
        "id": original["id"], "lastchange": original["lastchange"], "name": "ukradeno"}})
    assert_typename_with_error(updated, code=errors.COLLECTION_NOT_OWNER)
    moved = await SchemaExecutor(ITEM_MOVE, {"collectionItem": {
        "id": item["id"], "lastchange": item["lastchange"], "position": 2}})
    assert_typename_with_error(moved, code=errors.COLLECTION_NOT_OWNER)


@pytest.mark.explicit
@pytest.mark.asyncio
async def test_owner_can_delete_item_and_collection(SchemaExecutor, AsUser):
    owner, _, _, original = await prepare(SchemaExecutor, AsUser)
    item = original["itemsOrdered"][0]

    AsUser(owner)
    assert_delete(await SchemaExecutor(ITEM_DELETE, {"collectionItem": {"id": item["id"], "lastchange": item["lastchange"]}}))
    current = await read(SchemaExecutor, original["id"])
    assert_delete(await SchemaExecutor(COLLECTION_DELETE, {"collection": {
        "id": original["id"], "lastchange": current["lastchange"]}}))


@pytest.mark.explicit
@pytest.mark.asyncio
async def test_items_cannot_be_filtered_by_entity_id(SchemaExecutor, AsUser):
    AsUser(make_user(ADMIN_ROLES[0]))
    result = await SchemaExecutor(
        "query F($where: CollectionItemInputFilter) { collectionItemPage(where: $where) { id } }",
        {"where": {"entity_id": {"_eq": str(uuid.uuid4())}}},
    )
    assert result.get("errors")


@pytest.mark.parametrize("user", [None, {}, {"roles": None}, {"roles": [{"roletype": None}]}])
def test_is_admin_handles_incomplete_user(user):
    ctx = type("Ctx", (), {"user": user})()
    assert is_admin(ctx) is False