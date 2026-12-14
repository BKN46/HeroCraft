from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

db_path = Path(tempfile.gettempdir()) / f"herocraft-test-{uuid.uuid4().hex}.db"
os.environ["HEROCRAFT_DATABASE_URL"] = f"sqlite:///{db_path}"
os.environ["HEROCRAFT_LLM_MOCK"] = "true"
os.environ["HEROCRAFT_BATTLE_IMAGE_MOCK"] = "true"
os.environ["HEROCRAFT_BATTLE_IMAGE_STORAGE_DIR"] = str(Path(tempfile.gettempdir()) / f"herocraft-battle-images-{uuid.uuid4().hex}")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, inspect, select  # noqa: E402

from backend.app.db import Base, SessionLocal, engine  # noqa: E402
from backend.app.main import app  # noqa: E402
from backend.app.models import AdminAudit, Battle, BattleImageGeneration, Bounty, BountyClaim, BountyTempMaterial, BountyTempMaterialUse, CustomBattleScene, DailyContest, DailyContestSubmission, Friendship, GameObject, LeaderboardCache, LLMProviderProfile, LLMProviderSetting, LLMTokenUsageRecord, Loadout, ObjectCategory, ObjectCategoryAssignment, PlayerBitmap, PlayerDiscovery, PlayerObjectPreference, PlazaCraftPurchase, PlazaCraftUse, PlazaDisplay, Recipe, SceneLeaderboardCache, Season, SpeedrunChallengeSetting, SpeedrunRecord, User  # noqa: E402
from backend.app.services import battle as battle_service, craft as craft_service, equipment_enrichment as equipment_enrichment_service, object_catalog, player_objects  # noqa: E402
from backend.app.services import daily_contest as daily_contest_service  # noqa: E402
from backend.app.routers import plaza as plaza_router  # noqa: E402
from backend.app.services.bitmap import has_object, set_object  # noqa: E402
from backend.app.services.consistency import combined_consistency_report  # noqa: E402
from backend.app.services.craft import load_recipe_cache, recipe_cache_key, recipe_cache_snapshot  # noqa: E402
from backend.app.services.easter_eggs import EASTER_EGG_SOURCE, EASTER_EGG_UNOPENED_REASON  # noqa: E402
from backend.app.services.economy import STAMINA_MAX  # noqa: E402
from backend.app.services.llm import DailyContestJudgmentValidationError, LLMBattleResult, LLMCustomSceneReviewResult, LLMDailyContestJudgment, LLMDailyContestTheme, LLMEquipmentEnrichmentResult, LLMObjectCategoryResult, LLMObjectResult, LLMProviderBusyError, LLMWishResult, TimedResult  # noqa: E402
from backend.app.services.llm_usage import LLMTokenUsage, record_llm_usage  # noqa: E402
from backend.app.services.metrics import snapshot as metrics_snapshot  # noqa: E402
from backend.app.services.player_objects import PLAYER_OBJECT_STORAGE_LIMIT  # noqa: E402
from backend.app.services.rate_limit import reset_rate_limits  # noqa: E402
from backend.app.services.tasks import consistency_check_job, refresh_scene_leaderboards_job  # noqa: E402
from backend.scripts.normalize_language_data import apply_normalization, build_report  # noqa: E402


def _register(client: TestClient, login: str, nickname: str, headers: dict[str, str] | None = None):
    response = client.post(
        "/api/auth/register",
        json={"login": login, "nickname": nickname, "password": "password123"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.cookies


def _objects(client: TestClient, cookies):
    response = client.get("/api/objects/mine?limit=500", cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _object_named(client: TestClient, cookies, name: str):
    return next(item for item in _objects(client, cookies) if item["name"] == name)


def _unique_label() -> str:
    return str(uuid.uuid4().int % 10**12)


def _battle_result(winner: str, summary: str, *, environment: str = "测试战场", weather: str = "晴朗") -> LLMBattleResult:
    return LLMBattleResult(environment=environment, weather=weather, winner=winner, battle_summary=summary)


def _craft(client: TestClient, cookies, a: str, b: str, operation: str = "add"):
    first = _object_named(client, cookies, a)
    second = _object_named(client, cookies, b)
    response = client.post(
        "/api/craft",
        json={"ingredient_ids": [first["id"], second["id"]], "operation": operation},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _prepare_solo_loadout(client: TestClient, cookies):
    _craft(client, cookies, "水", "土")
    _craft(client, cookies, "植物", "水")
    _craft(client, cookies, "生命", "土")
    _craft(client, cookies, "土", "火")
    _craft(client, cookies, "熔岩", "水")
    _craft(client, cookies, "石头", "火")
    _craft(client, cookies, "金属", "人")
    character = _object_named(client, cookies, "人")
    equipment = _object_named(client, cookies, "剑")
    response = client.put(
        "/api/loadouts/solo",
        json={"members": [{"character_id": character["id"], "equipment_ids": [equipment["id"]]}]},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text


def _make_admin(login: str) -> None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        user.is_admin = True
        db.commit()


def _set_diamonds(login: str, diamonds: int) -> None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        user.diamonds = diamonds
        db.commit()


def _current_user(client: TestClient, cookies) -> dict:
    response = client.get("/api/auth/me", cookies=cookies)
    assert response.status_code == 200, response.text
    return response.json()["user"]


def _befriend(client: TestClient, requester_cookies, accepter_cookies) -> int:
    accepter = _current_user(client, accepter_cookies)
    request = client.post("/api/friends/requests", json={"to_user_id": accepter["id"]}, cookies=requester_cookies)
    assert request.status_code == 200, request.text
    accepted = client.post("/api/friends/requests/accept", json={"request_id": request.json()["request_id"]}, cookies=accepter_cookies)
    assert accepted.status_code == 200, accepted.text
    return int(accepter["id"])


def _record_battle(
    attacker_login: str,
    defender_login: str,
    mode: str,
    winner_login: str,
    background_pool: str = "现实",
    created_at: datetime | None = None,
) -> None:
    with SessionLocal() as db:
        attacker = db.scalar(select(User).where(User.login == attacker_login))
        defender = db.scalar(select(User).where(User.login == defender_login))
        winner = db.scalar(select(User).where(User.login == winner_login))
        assert attacker is not None
        assert defender is not None
        assert winner is not None
        db.add(
            Battle(
                attacker_id=attacker.id,
                defender_id=defender.id,
                mode=mode,
                battle_type="ranked",
                background_pool=background_pool,
                attacker_snapshot="{}",
                defender_snapshot="{}",
                environment="测试场",
                weather="晴",
                winner_user_id=winner.id,
                summary="测试战斗",
                created_at=created_at or datetime.now(timezone.utc),
            )
        )
        db.commit()


def _prepare_mythic_solo_loadout(client: TestClient, cookies, login: str, name: str) -> None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        character = GameObject(
            name=name,
            emoji="🌌",
            type="creature",
            description=f"{name}是测试用神话生物。",
            character_summary="测试神话生物",
            background="神话",
            specialty="神话叙事",
            weakness="传说边界",
        )
        db.add(character)
        db.flush()
        set_object(db, user.id, character.id)
        db.add(PlayerDiscovery(user_id=user.id, object_id=character.id, method="test"))
        db.commit()
        character_id = character.id
    response = client.put(
        "/api/loadouts/solo",
        json={"members": [{"character_id": character_id, "equipment_ids": []}]},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text


def _prepare_custom_solo_loadout(
    client: TestClient,
    cookies,
    login: str,
    *,
    name: str,
    background: str,
    description: str,
    specialty: str = "测试特长",
    weakness: str = "测试弱点",
) -> int:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        character = GameObject(
            name=name,
            emoji="🧪",
            type="creature",
            description=description,
            character_summary="测试生物",
            background=background,
            specialty=specialty,
            weakness=weakness,
        )
        db.add(character)
        db.flush()
        assert set_object(db, user.id, character.id)
        db.add(PlayerDiscovery(user_id=user.id, object_id=character.id, method="test"))
        db.commit()
        character_id = character.id
    response = client.put(
        "/api/loadouts/solo",
        json={"members": [{"character_id": character_id, "equipment_ids": []}]},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text
    return character_id


def _prepare_solo_loadout_with_legacy_equipment(client: TestClient, cookies, login: str, equipment_name: str) -> int:
    _craft(client, cookies, "水", "土")
    _craft(client, cookies, "植物", "水")
    _craft(client, cookies, "生命", "土")
    character = _object_named(client, cookies, "人")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        equipment = object_catalog.create_game_object(
            db,
            name=equipment_name,
            emoji="🛡️",
            type="equipment",
            description="旧数据中的测试装备，缺少背景、特长和弱点。",
        )
        assert set_object(db, user.id, equipment.id)
        db.add(PlayerDiscovery(user_id=user.id, object_id=equipment.id, method="test"))
        db.commit()
        equipment_id = equipment.id
    response = client.put(
        "/api/loadouts/solo",
        json={"members": [{"character_id": character["id"], "equipment_ids": [equipment_id]}]},
        cookies=cookies,
    )
    assert response.status_code == 200, response.text
    return equipment_id


def _grant_extra_objects(login: str, count: int, prefix: str) -> list[int]:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        ids: list[int] = []
        for index in range(count):
            obj = object_catalog.create_game_object(
                db,
                name=f"{prefix}{index}{_unique_label()}",
                emoji="✨",
                type="item",
                description="同步测试对象",
            )
            ids.append(obj.id)
            assert set_object(db, user.id, obj.id)
            db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method="test"))
        db.commit()
        return ids


def _grant_named_object(login: str, name: str) -> int:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.login == login))
        assert user is not None
        obj = object_catalog.create_game_object(
            db,
            name=name,
            emoji="🎁",
            type="item",
            description="测试战利品对象。",
        )
        assert set_object(db, user.id, obj.id)
        db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method="test"))
        db.commit()
        return obj.id


def _force_match(monkeypatch, defender_login: str) -> None:
    def fake_find_match(db, _user, mode, _attacker_loadout, **_kwargs):
        defender = db.scalar(select(User).where(User.login == defender_login))
        assert defender is not None
        scene = _kwargs.get("scene")
        scene_id = getattr(scene, "id", None) or "casual"
        loadout = db.scalar(select(Loadout).where(Loadout.user_id == defender.id, Loadout.mode == mode, Loadout.scene_id == scene_id))
        assert loadout is not None
        return defender, loadout

    monkeypatch.setattr(battle_service, "find_match", fake_find_match)


def _keep_only_solo_loadouts(*logins: str) -> None:
    with SessionLocal() as db:
        keep_ids = list(db.scalars(select(User.id).where(User.login.in_(logins))).all())
        assert keep_ids
        db.query(Loadout).filter(Loadout.mode == "solo", ~Loadout.user_id.in_(keep_ids)).delete(synchronize_session=False)
        db.commit()


def _clear_daily_contests() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        db.query(DailyContestSubmission).delete()
        db.query(DailyContest).delete()
        db.commit()


def test_register_grants_initial_objects_and_craft_cache_is_orderless():
    with TestClient(app) as client:
        cookies = _register(client, "craft-user", "合成玩家")
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert before["stamina"] == STAMINA_MAX
        assert before["permanent_stamina"] == 100
        assert before["diamonds"] == 0
        names = {item["name"] for item in _objects(client, cookies)}
        assert {"水", "火", "土", "风"}.issubset(names)

        first = _craft(client, cookies, "水", "火")
        second = _craft(client, cookies, "火", "水")
        assert first["result"]["name"] == "蒸汽"
        assert second["result"]["name"] == "蒸汽"
        assert second["cached"] is True
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == before["stamina"] - 2


def test_reset_objects_restores_initial_library_and_preserves_account_resources():
    with TestClient(app) as client:
        cookies = _register(client, "reset-objects-player", "重置对象玩家")
        _prepare_solo_loadout(client, cookies)
        water = _object_named(client, cookies, "水")
        sword = _object_named(client, cookies, "剑")

        category = client.post("/api/object-categories", json={"name": "重置前"}, cookies=cookies)
        assert category.status_code == 200, category.text
        assignment = client.put(
            f"/api/objects/{sword['id']}/categories",
            json={"category_ids": [category.json()["id"]]},
            cookies=cookies,
        )
        assert assignment.status_code == 200, assignment.text
        preferences = client.put(
            "/api/object-preferences",
            json={
                "category_tab_order": [f"category:{category.json()['id']}"],
                "object_order": [sword["id"], water["id"]],
                "object_groups": [{"id": "reset-group", "object_ids": [sword["id"], water["id"]]}],
            },
            cookies=cookies,
        )
        assert preferences.status_code == 200, preferences.text

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "reset-objects-player"))
            assert user is not None
            user.stamina = 17
            user.permanent_stamina = 123
            user.stamina_updated_at = datetime.now(timezone.utc)
            user.battle_chances = 3
            user.battle_chances_date = date.today()
            user.solo_elo = 1234
            user.team_elo = 1401
            user.solo_reality_elo = 1333
            user.team_history_elo = 1444
            user.diamonds = 777
            user.sync_count = 2
            user.sync_count_date = date.today()
            display = PlazaDisplay(user_id=user.id, object_id=sword["id"])
            db.add(display)
            db.flush()
            db.add(
                PlazaCraftUse(
                    user_id=user.id,
                    display_user_id=user.id,
                    display_object_id=sword["id"],
                    plaza_display_id=display.id,
                    operation="add",
                    result_status="success",
                    usage_date=date.today(),
                )
            )
            db.commit()

        reset = client.post("/api/auth/reset-objects", cookies=cookies)
        assert reset.status_code == 200, reset.text
        reset_user = reset.json()["user"]
        assert reset_user["stamina"] == 17
        assert reset_user["permanent_stamina"] == 123
        assert reset_user["battle_chances"] == 3
        assert "solo_elo" not in reset_user
        assert "team_elo" not in reset_user
        assert "elo_ratings" not in reset_user
        assert reset_user["diamonds"] == 777
        assert reset_user["sync_count_today"] == 2
        assert reset_user["object_storage_count"] == 4

        objects = _objects(client, cookies)
        assert {item["name"] for item in objects} == {"水", "火", "土", "风"}
        assert {item["discovery_method"] for item in objects} == {"initial"}
        assert client.get("/api/object-categories", cookies=cookies).json() == []
        assert client.get("/api/object-preferences", cookies=cookies).json()["object_groups"] == []
        assert all(not item["members"] for item in client.get("/api/loadouts", cookies=cookies).json())

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "reset-objects-player"))
            assert user is not None
            assert user.solo_elo == 1234
            assert user.team_elo == 1401
            assert user.solo_reality_elo == 1333
            assert user.team_history_elo == 1444
            assert db.scalar(select(func.count(ObjectCategory.id)).where(ObjectCategory.user_id == user.id)) == 0
            assert db.scalar(select(func.count(ObjectCategoryAssignment.id)).where(ObjectCategoryAssignment.user_id == user.id)) == 0
            assert db.get(PlayerObjectPreference, user.id) is None
            assert db.scalar(select(PlazaDisplay).where(PlazaDisplay.user_id == user.id)) is None
            plaza_use = db.scalar(select(PlazaCraftUse).where(PlazaCraftUse.user_id == user.id))
            assert plaza_use is not None
            assert plaza_use.plaza_display_id is None
            assert db.scalar(select(func.count(Loadout.id)).where(Loadout.user_id == user.id)) == 0
            assert db.scalar(select(func.count(PlayerDiscovery.id)).where(PlayerDiscovery.user_id == user.id)) == 4
            assert db.scalar(select(func.count(PlayerBitmap.user_id)).where(PlayerBitmap.user_id == user.id)) == 1
            assert db.get(GameObject, sword["id"]) is not None

        second_reset = client.post("/api/auth/reset-objects", cookies=cookies)
        assert second_reset.status_code == 200, second_reset.text
        assert second_reset.json()["user"]["object_storage_count"] == 4
        assert {item["name"] for item in _objects(client, cookies)} == {"水", "火", "土", "风"}


def test_mock_craft_equipment_returns_background_specialty_and_weakness():
    with TestClient(app) as client:
        cookies = _register(client, "equipment-craft-user", "装备合成玩家")
        _craft(client, cookies, "水", "土")
        _craft(client, cookies, "植物", "水")
        _craft(client, cookies, "生命", "土")
        _craft(client, cookies, "土", "火")
        _craft(client, cookies, "熔岩", "水")
        _craft(client, cookies, "石头", "火")
        response = _craft(client, cookies, "金属", "人")
        assert response["success"] is True
        sword = response["result"]
        assert sword["name"] == "剑"
        assert sword["type"] == "equipment"
        assert sword["background"] == "历史"
        assert sword["specialty"]
        assert sword["weakness"]


def test_object_categories_are_player_private_and_returned_with_objects():
    with TestClient(app) as client:
        alice = _register(client, "category-alice", "分类玩家A")
        bob = _register(client, "category-bob", "分类玩家B")
        water = _object_named(client, alice, "水")
        fire = _object_named(client, alice, "火")

        create = client.post("/api/object-categories", json={"name": "  常用  "}, cookies=alice)
        assert create.status_code == 200, create.text
        category = create.json()
        assert category["name"] == "常用"
        duplicate = client.post("/api/object-categories", json={"name": "常用"}, cookies=alice)
        assert duplicate.status_code == 409

        update = client.put(
            f"/api/objects/{water['id']}/categories",
            json={"category_ids": [category["id"]]},
            cookies=alice,
        )
        assert update.status_code == 200, update.text
        assert update.json()["category_ids"] == [category["id"]]
        detail = client.get(f"/api/objects/{water['id']}", cookies=alice)
        assert detail.status_code == 200, detail.text
        assert detail.json()["category_ids"] == [category["id"]]
        listed = _object_named(client, alice, "水")
        assert listed["category_ids"] == [category["id"]]

        forbidden_object = client.put(
            f"/api/objects/{water['id']}/categories",
            json={"category_ids": [category["id"]]},
            cookies=bob,
        )
        assert forbidden_object.status_code in {400, 403}
        forbidden_category = client.put(
            f"/api/objects/{fire['id']}/categories",
            json={"category_ids": [category["id"] + 99999]},
            cookies=alice,
        )
        assert forbidden_category.status_code == 400

        rename = client.patch(f"/api/object-categories/{category['id']}", json={"name": "素材"}, cookies=alice)
        assert rename.status_code == 200, rename.text
        assert rename.json()["name"] == "素材"
        delete = client.delete(f"/api/object-categories/{category['id']}", cookies=alice)
        assert delete.status_code == 200, delete.text
        assert _object_named(client, alice, "水")["category_ids"] == []


def test_auto_object_category_charges_and_adds_matches(monkeypatch):
    async def fake_matches(category_name: str, requirement: str, object_names: list[str], **_kwargs) -> TimedResult:
        assert category_name == "水系"
        assert requirement == "名字里像水"
        assert object_names
        indexes = [index for index, name in enumerate(object_names) if name in {"水", "火"}]
        result = LLMObjectCategoryResult(matched_indexes=indexes)
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr("backend.app.services.object_auto_category.generate_object_category_matches", fake_matches)
    with TestClient(app) as client:
        cookies = _register(client, "auto-category-player", "自动分类玩家")
        _set_diamonds("auto-category-player", 1500)
        response = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "  水系  ", "requirement": " 名字里像水 "},
            cookies=cookies,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["category"]["name"] == "水系"
        assert body["cost_diamonds"] == 1000
        assert body["diamonds"] == 500
        assert body["evaluated_count"] == 4
        assert body["matched_count"] == 2
        assert body["assigned_count"] == 2
        category_id = body["category"]["id"]
        assert category_id in _object_named(client, cookies, "水")["category_ids"]
        assert category_id in _object_named(client, cookies, "火")["category_ids"]
        with SessionLocal() as db:
            audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "auto_classify_objects").order_by(AdminAudit.id.desc()))
            assert audit is not None
            assert audit.admin_user_id is None
            assert '"matched_count": 2' in audit.detail_json


def test_auto_object_category_reuses_existing_category_without_removing_members(monkeypatch):
    call_count = 0

    async def fake_matches(_category_name: str, _requirement: str, object_names: list[str], **_kwargs) -> TimedResult:
        nonlocal call_count
        call_count += 1
        wanted = {"水"} if call_count == 1 else {"火"}
        indexes = [index for index, name in enumerate(object_names) if name in wanted]
        result = LLMObjectCategoryResult(matched_indexes=indexes)
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr("backend.app.services.object_auto_category.generate_object_category_matches", fake_matches)
    with TestClient(app) as client:
        cookies = _register(client, "auto-category-reuse-player", "复用分类玩家")
        _set_diamonds("auto-category-reuse-player", 3000)
        first = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "常用", "requirement": "水"},
            cookies=cookies,
        )
        assert first.status_code == 200, first.text
        category_id = first.json()["category"]["id"]
        second = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "常用", "requirement": "火"},
            cookies=cookies,
        )
        assert second.status_code == 200, second.text
        assert second.json()["category"]["id"] == category_id
        assert second.json()["assigned_count"] == 1
        assert category_id in _object_named(client, cookies, "水")["category_ids"]
        assert category_id in _object_named(client, cookies, "火")["category_ids"]
        user = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert user["diamonds"] == 1000


def test_auto_object_category_zero_match_charges(monkeypatch):
    async def fake_matches(_category_name: str, _requirement: str, _object_names: list[str], **_kwargs) -> TimedResult:
        result = LLMObjectCategoryResult(matched_indexes=[])
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr("backend.app.services.object_auto_category.generate_object_category_matches", fake_matches)
    with TestClient(app) as client:
        cookies = _register(client, "auto-category-empty-player", "空分类玩家")
        _set_diamonds("auto-category-empty-player", 1000)
        response = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "空分类", "requirement": "没有命中"},
            cookies=cookies,
        )
        assert response.status_code == 200, response.text
        assert response.json()["matched_count"] == 0
        assert response.json()["assigned_count"] == 0
        assert client.get("/api/auth/me", cookies=cookies).json()["user"]["diamonds"] == 0


def test_auto_object_category_failure_and_insufficient_diamonds_do_not_write(monkeypatch):
    async def fake_matches(_category_name: str, _requirement: str, _object_names: list[str], **_kwargs) -> TimedResult:
        raise RuntimeError("classification down")

    monkeypatch.setattr("backend.app.services.object_auto_category.generate_object_category_matches", fake_matches)
    with TestClient(app) as client:
        poor = _register(client, "auto-category-poor-player", "穷分类玩家")
        poor_response = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "失败分类", "requirement": "水"},
            cookies=poor,
        )
        assert poor_response.status_code == 400, poor_response.text
        assert client.get("/api/object-categories", cookies=poor).json() == []

        rich = _register(client, "auto-category-fail-player", "失败分类玩家")
        _set_diamonds("auto-category-fail-player", 2000)
        fail_response = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "失败分类", "requirement": "水"},
            cookies=rich,
        )
        assert fail_response.status_code == 502, fail_response.text
        assert client.get("/api/auth/me", cookies=rich).json()["user"]["diamonds"] == 2000
        assert client.get("/api/object-categories", cookies=rich).json() == []


def test_auto_object_category_invalid_llm_index_does_not_charge(monkeypatch):
    async def invalid_matches(_category_name: str, _requirement: str, object_names: list[str], **_kwargs) -> TimedResult:
        result = LLMObjectCategoryResult(matched_indexes=[len(object_names)])
        result.validate_for_batch(len(object_names))
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr("backend.app.services.object_auto_category.generate_object_category_matches", invalid_matches)
    with TestClient(app) as client:
        cookies = _register(client, "auto-category-invalid-player", "非法分类玩家")
        _set_diamonds("auto-category-invalid-player", 2000)
        response = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "非法分类", "requirement": "水"},
            cookies=cookies,
        )
        assert response.status_code == 502, response.text
        assert client.get("/api/auth/me", cookies=cookies).json()["user"]["diamonds"] == 2000
        assert client.get("/api/object-categories", cookies=cookies).json() == []


def test_craft_result_inherits_shared_ingredient_categories():
    with TestClient(app) as client:
        cookies = _register(client, "craft-category-player", "合成分类玩家")
        category = client.post("/api/object-categories", json={"name": "基础元素"}, cookies=cookies)
        assert category.status_code == 200, category.text
        category_id = category.json()["id"]
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        for obj in (water, fire):
            update = client.put(
                f"/api/objects/{obj['id']}/categories",
                json={"category_ids": [category_id]},
                cookies=cookies,
            )
            assert update.status_code == 200, update.text

        crafted = _craft(client, cookies, "水", "火")
        assert category_id in crafted["result"]["category_ids"]
        assert category_id in _object_named(client, cookies, "蒸汽")["category_ids"]


def test_cached_craft_result_inherits_shared_ingredient_categories():
    with TestClient(app) as client:
        first_player = _register(client, "craft-category-cache-source", "缓存源玩家")
        first = _craft(client, first_player, "水", "火")
        result_id = first["result"]["id"]

        cookies = _register(client, "craft-category-cache-player", "缓存分类玩家")
        category = client.post("/api/object-categories", json={"name": "缓存分类"}, cookies=cookies)
        assert category.status_code == 200, category.text
        category_id = category.json()["id"]
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        for obj in (water, fire):
            update = client.put(
                f"/api/objects/{obj['id']}/categories",
                json={"category_ids": [category_id]},
                cookies=cookies,
            )
            assert update.status_code == 200, update.text
        key = craft_service.recipe_cache_key("add", water["id"], fire["id"])
        craft_service.recipe_cache[key] = craft_service.RecipeCacheValue(False, result_id, None)

        cached = _craft(client, cookies, "水", "火")
        assert cached["cached"] is True
        assert category_id in cached["result"]["category_ids"]
        assert category_id in _object_named(client, cookies, "蒸汽")["category_ids"]


def test_craft_category_inheritance_preference_controls_cached_results(monkeypatch):
    with TestClient(app) as client:
        cookies = _register(client, "craft-category-preference-player", "分类偏好玩家")
        category = client.post("/api/object-categories", json={"name": "偏好分类"}, cookies=cookies)
        assert category.status_code == 200, category.text
        category_id = category.json()["id"]
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        for obj in (water, fire):
            update = client.put(
                f"/api/objects/{obj['id']}/categories",
                json={"category_ids": [category_id]},
                cookies=cookies,
            )
            assert update.status_code == 200, update.text

        disabled_name = f"关闭继承物-{_unique_label()}"
        enabled_name = f"开启继承物-{_unique_label()}"
        with SessionLocal() as db:
            disabled_obj = GameObject(name=disabled_name, emoji="📦", type="item", description="用于分类继承偏好测试。")
            enabled_obj = GameObject(name=enabled_name, emoji="📦", type="item", description="用于分类继承偏好测试。")
            db.add_all([disabled_obj, enabled_obj])
            db.commit()
            disabled_id = disabled_obj.id
            enabled_id = enabled_obj.id

        monkeypatch.setattr(
            craft_service,
            "recipe_cache",
            {
                craft_service.recipe_cache_key("add", water["id"], fire["id"]): craft_service.RecipeCacheValue(
                    False, disabled_id, None
                ),
                craft_service.recipe_cache_key("subtract", water["id"], fire["id"]): craft_service.RecipeCacheValue(
                    False, enabled_id, None
                ),
            },
        )

        disabled_profile = client.patch(
            "/api/auth/profile",
            json={"craft_category_inheritance_enabled": False},
            cookies=cookies,
        )
        assert disabled_profile.status_code == 200, disabled_profile.text

        disabled_craft = _craft(client, cookies, "水", "火")
        assert disabled_craft["cached"] is True
        assert category_id not in disabled_craft["result"]["category_ids"]
        assert category_id not in _object_named(client, cookies, disabled_name)["category_ids"]

        enabled_profile = client.patch(
            "/api/auth/profile",
            json={"craft_category_inheritance_enabled": True},
            cookies=cookies,
        )
        assert enabled_profile.status_code == 200, enabled_profile.text

        enabled_craft = _craft(client, cookies, "水", "火", operation="subtract")
        assert enabled_craft["cached"] is True
        assert category_id in enabled_craft["result"]["category_ids"]
        assert category_id in _object_named(client, cookies, enabled_name)["category_ids"]


def test_delete_object_category_removes_stale_assignments():
    with TestClient(app) as client:
        alice = _register(client, "category-delete-alice", "删分类玩家A")
        bob = _register(client, "category-delete-bob", "删分类玩家B")
        water = _object_named(client, alice, "水")

        create = client.post("/api/object-categories", json={"name": "待删除"}, cookies=alice)
        assert create.status_code == 200, create.text
        category_id = create.json()["id"]

        with SessionLocal() as db:
            bob_user = db.scalar(select(User).where(User.login == "category-delete-bob"))
            assert bob_user is not None
            db.add(ObjectCategoryAssignment(user_id=bob_user.id, object_id=water["id"], category_id=category_id))
            db.commit()

        delete = client.delete(f"/api/object-categories/{category_id}", cookies=alice)
        assert delete.status_code == 200, delete.text

        with SessionLocal() as db:
            remaining = db.scalars(
                select(ObjectCategoryAssignment).where(ObjectCategoryAssignment.category_id == category_id)
            ).all()
            assert remaining == []


def test_object_preferences_are_player_private_and_cleaned():
    with TestClient(app) as client:
        alice = _register(client, "preference-alice", "偏好玩家A")
        bob = _register(client, "preference-bob", "偏好玩家B")
        alice_water = _object_named(client, alice, "水")
        alice_fire = _object_named(client, alice, "火")

        category = client.post("/api/object-categories", json={"name": "素材"}, cookies=alice)
        assert category.status_code == 200, category.text
        bob_category = client.post("/api/object-categories", json={"name": "素材"}, cookies=bob)
        assert bob_category.status_code == 200, bob_category.text

        empty = client.get("/api/object-preferences", cookies=alice)
        assert empty.status_code == 200, empty.text
        assert empty.json()["category_tab_order"] == []
        assert empty.json()["object_order"] == []
        assert empty.json()["object_groups"] == []

        save = client.put(
            "/api/object-preferences",
            json={
                "category_tab_order": [
                    "category:%s" % category.json()["id"],
                    "category:%03d" % category.json()["id"],
                    "category:%s" % bob_category.json()["id"],
                    "first_craft",
                    "none",
                    "unknown",
                    "first_craft",
                ],
                "object_order": [alice_fire["id"], True, 999999, alice_water["id"], alice_fire["id"]],
                "object_groups": [
                    {"id": "stale-single", "object_ids": [alice_fire["id"], 999999]},
                    {"id": "materials", "object_ids": [alice_fire["id"], alice_fire["id"], alice_water["id"], 999999]},
                    {"id": "duplicate-member", "object_ids": [alice_water["id"], alice_fire["id"]]},
                    {"id": "single", "object_ids": [alice_water["id"]]},
                    {"id": "", "object_ids": [alice_water["id"], alice_fire["id"]]},
                ],
            },
            cookies=alice,
        )
        assert save.status_code == 200, save.text
        assert save.json()["category_tab_order"] == [
            "category:%s" % category.json()["id"],
            "first_craft",
            "none",
        ]
        assert save.json()["object_order"] == [alice_fire["id"], alice_water["id"]]
        assert save.json()["object_groups"] == [
            {"id": "materials", "object_ids": [alice_fire["id"], alice_water["id"]]}
        ]

        bob_preferences = client.get("/api/object-preferences", cookies=bob)
        assert bob_preferences.status_code == 200, bob_preferences.text
        assert bob_preferences.json()["category_tab_order"] == []
        assert bob_preferences.json()["object_order"] == []
        assert bob_preferences.json()["object_groups"] == []


def test_objects_include_discovery_method_for_first_craft_filter():
    with TestClient(app) as client:
        first = _register(client, "discovery-method-user", "发现来源玩家")
        second = _register(client, "discovery-method-user-2", "发现来源玩家二")
        with SessionLocal() as db:
            first_user = db.scalar(select(User).where(User.login == "discovery-method-user"))
            second_user = db.scalar(select(User).where(User.login == "discovery-method-user-2"))
            assert first_user is not None
            assert second_user is not None
            obj = object_catalog.create_game_object(
                db,
                name=f"首发测试对象{_unique_label()}",
                emoji="✨",
                type="item",
                description="首发字段测试对象。",
                first_discoverer_id=first_user.id,
                first_discoverer_nickname=first_user.nickname,
            )
            assert set_object(db, first_user.id, obj.id)
            assert set_object(db, second_user.id, obj.id)
            db.add(PlayerDiscovery(user_id=first_user.id, object_id=obj.id, method="craft"))
            db.add(PlayerDiscovery(user_id=second_user.id, object_id=obj.id, method="recipe_cache"))
            db.commit()
            object_name = obj.name

        first_listed = _object_named(client, first, object_name)
        second_listed = _object_named(client, second, object_name)
        assert first_listed["discovery_method"] == "craft"
        assert second_listed["discovery_method"] == "recipe_cache"
        assert first_listed["is_first_discoverer"] is True
        assert second_listed["is_first_discoverer"] is False
        assert first_listed["first_discoverer_id"] == first_user.id
        assert second_listed["first_discoverer_id"] == first_user.id
        assert _object_named(client, first, "水")["discovery_method"] == "initial"


def test_subtract_craft_is_directional_and_cached():
    with TestClient(app) as client:
        cookies = _register(client, "subtract-craft-user", "减法玩家")
        steam = _craft(client, cookies, "水", "火")["result"]
        fire = _object_named(client, cookies, "火")
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]

        first = client.post(
            "/api/craft",
            json={"ingredient_ids": [steam["id"], fire["id"]], "operation": "subtract"},
            cookies=cookies,
        )
        assert first.status_code == 200, first.text
        assert first.json()["success"] is True
        assert first.json()["cached"] is False
        assert first.json()["result"]["name"] == "水"

        second = client.post(
            "/api/craft",
            json={"ingredient_ids": [steam["id"], fire["id"]], "operation": "subtract"},
            cookies=cookies,
        )
        assert second.status_code == 200, second.text
        assert second.json()["success"] is True
        assert second.json()["cached"] is True
        assert second.json()["result"]["name"] == "水"

        reversed_subtract = client.post(
            "/api/craft",
            json={"ingredient_ids": [fire["id"], steam["id"]], "operation": "subtract"},
            cookies=cookies,
        )
        assert reversed_subtract.status_code == 200, reversed_subtract.text
        assert reversed_subtract.json()["success"] is False
        assert reversed_subtract.json()["cached"] is False

        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == before["stamina"] - 2


def test_object_detail_lists_only_discovered_craft_sources():
    with TestClient(app) as client:
        cookies = _register(client, "detail-source-user", "来源玩家")
        outsider_cookies = _register(client, "detail-source-outsider", "来源外部玩家")
        crafted = _craft(client, cookies, "水", "火")
        steam = crafted["result"]
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")

        with SessionLocal() as db:
            hidden = object_catalog.create_game_object(
                db,
                name=f"隐藏材料{_unique_label()}",
                emoji="🧪",
                type="item",
                description="未发现来源测试材料",
            )
            db.add(
                Recipe(
                    ingredient_a_id=water["id"],
                    ingredient_b_id=hidden.id,
                    result_object_id=steam["id"],
                    failed=False,
                )
            )
            db.commit()
            hidden_id = hidden.id

        hidden_response = client.get(f"/api/objects/{hidden_id}", cookies=outsider_cookies)
        assert hidden_response.status_code == 403, hidden_response.text
        assert hidden_response.json()["detail"] == "对象尚未被该玩家发现"

        response = client.get(f"/api/objects/{steam['id']}", cookies=cookies)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["type"] == "element"
        assert [(source["ingredient_a"]["id"], source["ingredient_b"]["id"]) for source in body["craft_sources"]] == [
            (water["id"], fire["id"])
        ]


def test_object_detail_rate_limit_is_per_player_and_suppresses_rejection_logs(caplog):
    with TestClient(app) as client:
        first_cookies = _register(client, "detail-rate-first", "详情限流甲")
        second_cookies = _register(client, "detail-rate-second", "详情限流乙")
        first_object = _object_named(client, first_cookies, "水")
        second_object = _object_named(client, second_cookies, "水")

        first = client.get(f"/api/objects/{first_object['id']}", cookies=first_cookies)
        assert first.status_code == 200, first.text

        caplog.clear()
        rejected = client.get(f"/api/objects/{first_object['id']}", cookies=first_cookies)
        assert rejected.status_code == 429, rejected.text
        assert rejected.headers["retry-after"] == "1"
        assert not any(
            record.name == "herocraft" and '"status_code": 429' in record.getMessage()
            for record in caplog.records
        )

        other_player = client.get(f"/api/objects/{second_object['id']}", cookies=second_cookies)
        assert other_player.status_code == 200, other_player.text


def test_auth_tracks_last_login_and_admin_player_summary():
    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        cookies = _register(
            client,
            "login-audit-user",
            "登录审计玩家",
            headers={"x-forwarded-for": "198.51.100.23, 10.0.0.2"},
        )
        registered = client.get("/api/auth/me", cookies=cookies)
        assert registered.status_code == 200, registered.text
        user_body = registered.json()["user"]
        assert user_body["created_at"]
        assert user_body["last_login_at"]
        assert "last_login_ip" not in user_body

        old_login = datetime(2000, 1, 1)
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "login-audit-user"))
            assert user is not None
            assert user.last_login_ip == "198.51.100.23"
            user.last_login_at = old_login
            db.commit()

        failed = client.post(
            "/api/auth/login",
            json={"login": "login-audit-user", "password": "wrongpassword"},
            headers={"x-real-ip": "203.0.113.99"},
        )
        assert failed.status_code == 401
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "login-audit-user"))
            assert user is not None
            assert user.last_login_ip == "198.51.100.23"

        relogin = client.post(
            "/api/auth/login",
            json={"login": "login-audit-user", "password": "password123"},
            headers={"x-real-ip": "203.0.113.77"},
        )
        assert relogin.status_code == 200, relogin.text
        relogin_user = relogin.json()["user"]
        assert "last_login_ip" not in relogin_user
        refreshed_at = datetime.fromisoformat(relogin_user["last_login_at"].replace("Z", "+00:00"))
        if refreshed_at.tzinfo is not None:
            refreshed_at = refreshed_at.replace(tzinfo=None)
        assert refreshed_at > old_login
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "login-audit-user"))
            assert user is not None
            assert user.last_login_ip == "203.0.113.77"

        admin = _register(client, "login-audit-admin", "登录审计管理员")
        _make_admin("login-audit-admin")
        players = client.get("/api/admin/players?q=登录审计玩家", cookies=admin)
        assert players.status_code == 200, players.text
        player = players.json()["items"][0]
        assert player["last_login_at"]
        assert player["last_login_ip"] == "203.0.113.77"
        detail = client.get(f"/api/admin/players/{player['id']}", cookies=admin)
        assert detail.status_code == 200, detail.text
        assert detail.json()["last_login_ip"] == "203.0.113.77"

        ip_search = client.get("/api/admin/players?q=203.0.113.77", cookies=admin)
        assert ip_search.status_code == 200, ip_search.text
        assert ip_search.json()["items"][0]["login"] == "login-audit-user"


def test_banned_player_cannot_login_or_use_existing_session():
    with TestClient(app) as client:
        player = _register(client, "ban-login-player", "封号玩家")
        admin = _register(client, "ban-login-admin", "封号管理员")
        other_admin = _register(client, "ban-login-admin-two", "封号管理员二")
        _make_admin("ban-login-admin")
        _make_admin("ban-login-admin-two")
        with SessionLocal() as db:
            player_user = db.scalar(select(User).where(User.login == "ban-login-player"))
            admin_user = db.scalar(select(User).where(User.login == "ban-login-admin"))
            other_admin_user = db.scalar(select(User).where(User.login == "ban-login-admin-two"))
            assert player_user is not None
            assert admin_user is not None
            assert other_admin_user is not None
            player_id = player_user.id
            admin_id = admin_user.id
            other_admin_id = other_admin_user.id

        banned = client.patch(
            f"/api/admin/players/{player_id}/ban",
            json={"is_banned": True, "note": "测试封禁"},
            cookies=admin,
        )
        assert banned.status_code == 200, banned.text
        assert banned.json()["player"]["is_banned"] is True

        existing_session = client.get("/api/auth/me", cookies=player)
        assert existing_session.status_code == 403
        relogin = client.post("/api/auth/login", json={"login": "ban-login-player", "password": "password123"})
        assert relogin.status_code == 403
        assert relogin.json()["detail"] == "账号已被限制"

        self_ban = client.patch(f"/api/admin/players/{admin_id}/ban", json={"is_banned": True}, cookies=admin)
        assert self_ban.status_code == 400
        other_admin_ban = client.patch(f"/api/admin/players/{other_admin_id}/ban", json={"is_banned": True}, cookies=admin)
        assert other_admin_ban.status_code == 400

        unbanned = client.patch(f"/api/admin/players/{player_id}/ban", json={"is_banned": False}, cookies=admin)
        assert unbanned.status_code == 200, unbanned.text
        relogin_after_unban = client.post("/api/auth/login", json={"login": "ban-login-player", "password": "password123"})
        assert relogin_after_unban.status_code == 200, relogin_after_unban.text


def test_auth_rejects_sensitive_nicknames_and_keeps_duplicate_errors():
    with TestClient(app) as client:
        blocked = client.post(
            "/api/auth/register",
            json={"login": "bad-nickname-register", "nickname": "习近平", "password": "password123"},
        )
        assert blocked.status_code == 400
        assert blocked.json()["detail"] == "昵称包含不适合展示的内容，请更换昵称"

        cookies = _register(client, "nickname-safe-user", "安全昵称玩家")
        rename_blocked = client.patch("/api/auth/profile", json={"nickname": "色情玩家"}, cookies=cookies)
        assert rename_blocked.status_code == 400
        assert rename_blocked.json()["detail"] == "昵称包含不适合展示的内容，请更换昵称"

        _register(client, "nickname-duplicate-user", "重复昵称玩家")
        duplicate = client.patch("/api/auth/profile", json={"nickname": "重复昵称玩家"}, cookies=cookies)
        assert duplicate.status_code == 409
        assert duplicate.json()["detail"] == "昵称已存在"


def test_profile_rename_updates_public_nickname_snapshots():
    with TestClient(app) as client:
        label = _unique_label()
        old_nickname = f"改名前{label}"
        new_nickname = f"改名后{label}"
        conflicting_nickname = f"已存在昵称{label}"
        cookies = _register(client, f"profile-rename-{label}", old_nickname)
        _register(client, f"profile-rename-conflict-{label}", conflicting_nickname)
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]

        with SessionLocal() as db:
            obj = GameObject(
                name=f"改名首发对象{label}",
                emoji="✨",
                type="concept",
                description="验证玩家改名后首发昵称同步。",
                first_discoverer_id=user_id,
                first_discoverer_nickname=old_nickname,
            )
            contest = DailyContest(
                contest_date=date(1900, 1, 1),
                title="改名同步测试",
                description="验证日赛公开昵称同步。",
                judging_goal="昵称一致",
                constraints_json="[]",
            )
            season = Season(
                month=f"n{label[-6:]}",
                starts_at=datetime(1900, 1, 1, tzinfo=timezone.utc),
                ends_at=datetime(1900, 2, 1, tzinfo=timezone.utc),
                status="archived",
            )
            db.add_all([obj, contest, season])
            db.flush()
            assert set_object(db, user_id, obj.id)
            db.add(PlayerDiscovery(user_id=user_id, object_id=obj.id, method="craft"))
            db.add(
                DailyContestSubmission(
                    contest_id=contest.id,
                    user_id=user_id,
                    user_nickname=old_nickname,
                    object_id=obj.id,
                    object_snapshot_json="{}",
                    eligible=True,
                    entered_leaderboard=True,
                    final_rank=1,
                    judge_comment="测试",
                    comparison_json="[]",
                )
            )
            db.add(LeaderboardCache(season_id=season.id, mode="solo", background_pool="现实", entries_json="[]"))
            scene_cache_id = f"nickname-{label}"
            db.add(SceneLeaderboardCache(scene_id=scene_cache_id, entries_json="[]"))
            db.commit()
            object_id = obj.id
            contest_id = contest.id
            season_id = season.id

        conflict = client.patch("/api/auth/profile", json={"nickname": conflicting_nickname}, cookies=cookies)
        assert conflict.status_code == 409, conflict.text
        with SessionLocal() as db:
            obj = db.get(GameObject, object_id)
            assert obj is not None
            assert obj.first_discoverer_nickname == old_nickname
            assert db.scalar(select(LeaderboardCache).where(LeaderboardCache.season_id == season_id)) is not None
            assert db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_cache_id)) is not None

        unchanged = client.patch("/api/auth/profile", json={"nickname": old_nickname}, cookies=cookies)
        assert unchanged.status_code == 200, unchanged.text
        with SessionLocal() as db:
            assert db.scalar(select(LeaderboardCache).where(LeaderboardCache.season_id == season_id)) is not None
            assert db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_cache_id)) is not None

        renamed = client.patch("/api/auth/profile", json={"nickname": new_nickname}, cookies=cookies)
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["user"]["nickname"] == new_nickname
        listed = _object_named(client, cookies, f"改名首发对象{label}")
        assert listed["first_discoverer_nickname"] == new_nickname
        detail = client.get(f"/api/objects/{object_id}", cookies=cookies)
        assert detail.status_code == 200, detail.text
        assert detail.json()["first_discoverer_nickname"] == new_nickname

        with SessionLocal() as db:
            obj = db.get(GameObject, object_id)
            assert obj is not None
            assert obj.first_discoverer_nickname == new_nickname
            submission = db.scalar(
                select(DailyContestSubmission).where(DailyContestSubmission.contest_id == contest_id)
            )
            assert submission is not None
            assert submission.user_nickname == new_nickname
            assert db.scalar(select(LeaderboardCache).where(LeaderboardCache.season_id == season_id)) is None
            assert db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_cache_id)) is None


def test_profile_updates_craft_category_inheritance_preference():
    with TestClient(app) as client:
        cookies = _register(client, "profile-preference-player", "偏好玩家")
        user = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert user["craft_category_inheritance_enabled"] is True

        disabled = client.patch(
            "/api/auth/profile",
            json={"craft_category_inheritance_enabled": False},
            cookies=cookies,
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["user"]["nickname"] == "偏好玩家"
        assert disabled.json()["user"]["craft_category_inheritance_enabled"] is False

        enabled = client.patch(
            "/api/auth/profile",
            json={"nickname": "偏好玩家新", "craft_category_inheritance_enabled": True},
            cookies=cookies,
        )
        assert enabled.status_code == 200, enabled.text
        assert enabled.json()["user"]["nickname"] == "偏好玩家新"
        assert enabled.json()["user"]["craft_category_inheritance_enabled"] is True


def test_sync_pull_daily_limit_counts_only_first_page():
    with TestClient(app) as client:
        cookies = _register(client, "sync-limit-user", "同步次数玩家")

        first = client.get("/api/sync/pull?page=1&page_size=2", cookies=cookies)
        assert first.status_code == 200, first.text
        assert first.json()["sync_count_today"] == 1
        assert len(first.json()["items"]) == 2
        after_first_me = client.get("/api/auth/me", cookies=cookies)
        assert after_first_me.status_code == 200, after_first_me.text
        assert after_first_me.json()["user"]["sync_count_today"] == 1
        assert after_first_me.json()["user"]["sync_remaining_today"] == 1

        page_two = client.get("/api/sync/pull?page=2&page_size=2", cookies=cookies)
        assert page_two.status_code == 200, page_two.text
        assert page_two.json()["sync_count_today"] == 1

        second = client.get("/api/sync/pull?page=1&page_size=2", cookies=cookies)
        assert second.status_code == 200, second.text
        assert second.json()["sync_count_today"] == 2

        limited = client.get("/api/sync/pull?page=1&page_size=2", cookies=cookies)
        assert limited.status_code == 429
        assert limited.json()["detail"] == "今日手动同步次数已达上限"
        after_limited_me = client.get("/api/auth/me", cookies=cookies)
        assert after_limited_me.status_code == 200, after_limited_me.text
        assert after_limited_me.json()["user"]["sync_remaining_today"] == 0


def test_sync_pull_paginates_large_discovery_set():
    with TestClient(app) as client:
        cookies = _register(client, "sync-page-user", "同步分页玩家")
        extra_ids = _grant_extra_objects("sync-page-user", 9, "同步分页")

        page_one = client.get("/api/sync/pull?page=1&page_size=5", cookies=cookies)
        page_two = client.get("/api/sync/pull?page=2&page_size=5", cookies=cookies)
        page_three = client.get("/api/sync/pull?page=3&page_size=5", cookies=cookies)
        assert page_one.status_code == 200, page_one.text
        assert page_two.status_code == 200, page_two.text
        assert page_three.status_code == 200, page_three.text
        assert page_one.json()["total"] == 13
        assert page_two.json()["total"] == 13
        assert page_three.json()["total"] == 13
        collected = [item["id"] for item in [*page_one.json()["items"], *page_two.json()["items"], *page_three.json()["items"]]]
        discovered_at = [
            item["discovered_at"] for item in [*page_one.json()["items"], *page_two.json()["items"], *page_three.json()["items"]]
        ]
        assert len(collected) == 13
        assert all(discovered_at)
        assert set(extra_ids).issubset(set(collected))
        assert page_three.json()["sync_count_today"] == 1


def test_objects_mine_supports_offset_beyond_first_page():
    with TestClient(app) as client:
        cookies = _register(client, "object-page-user", "对象分页玩家")
        extra_ids = _grant_extra_objects("object-page-user", 501, "对象分页")

        page_two = client.get("/api/objects/mine?limit=500&offset=500", cookies=cookies)
        assert page_two.status_code == 200, page_two.text
        body = page_two.json()
        assert body["total"] == 505
        assert body["offset"] == 500
        assert len(body["items"]) == 5
        returned_ids = {item["id"] for item in body["items"]}
        assert extra_ids[-1] in returned_ids


def test_plaza_requires_300_discoveries_for_core_actions():
    with TestClient(app) as client:
        alice = _register(client, "plaza-locked-alice", "广场未解锁甲")
        bob = _register(client, "plaza-locked-bob", "广场未解锁乙")
        bob_water = _object_named(client, bob, "水")
        alice_fire = _object_named(client, alice, "火")

        status = client.get("/api/plaza/status", cookies=alice)
        assert status.status_code == 200, status.text
        assert status.json()["unlocked"] is False
        assert status.json()["discovered_count"] == 4

        list_response = client.get("/api/plaza/displays", cookies=alice)
        assert list_response.status_code == 403

        set_response = client.put("/api/plaza/display", json={"object_id": alice_fire["id"]}, cookies=alice)
        assert set_response.status_code == 403

        craft_response = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": alice_fire["id"], "source": "owned"},
                    {"object_id": bob_water["id"], "source": "plaza", "plaza_display_id": 9999},
                ]
            },
            cookies=alice,
        )
        assert craft_response.status_code == 403


def test_plaza_display_list_filters_and_hotness_sorting():
    with TestClient(app) as client:
        alice = _register(client, "plaza-list-alice", "广场列表甲")
        bob = _register(client, "plaza-list-bob", "广场列表乙")
        carol = _register(client, "plaza-list-carol", "广场列表丙")
        _grant_extra_objects("plaza-list-alice", 296, "甲广场门槛")
        bob_ids = _grant_extra_objects("plaza-list-bob", 296, "乙广场门槛")
        carol_ids = _grant_extra_objects("plaza-list-carol", 296, "丙广场门槛")

        bob_display = client.put("/api/plaza/display", json={"object_id": bob_ids[0]}, cookies=bob)
        carol_display = client.put("/api/plaza/display", json={"object_id": carol_ids[0]}, cookies=carol)
        assert bob_display.status_code == 200, bob_display.text
        assert carol_display.status_code == 200, carol_display.text

        with SessionLocal() as db:
            bob_user = db.scalar(select(User).where(User.login == "plaza-list-bob"))
            carol_user = db.scalar(select(User).where(User.login == "plaza-list-carol"))
            alice_user = db.scalar(select(User).where(User.login == "plaza-list-alice"))
            assert bob_user is not None and carol_user is not None and alice_user is not None
            db.add(
                PlazaCraftUse(
                    user_id=alice_user.id,
                    display_user_id=carol_user.id,
                    display_object_id=carol_ids[0],
                    plaza_display_id=carol_display.json()["my_display"]["id"],
                    operation="add",
                    result_status="failed",
                )
            )
            db.commit()

        response = client.get("/api/plaza/displays?sort=hot&limit=10", cookies=alice)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total"] >= 2
        assert body["items"][0]["nickname"] == "广场列表丙"
        assert body["items"][0]["hotness"] == 1
        assert all(item["nickname"] != "广场列表甲" for item in body["items"])

        query = client.get("/api/plaza/displays?query=丙广场门槛0&limit=10", cookies=alice)
        assert query.status_code == 200, query.text
        assert query.json()["total"] == 1
        assert query.json()["items"][0]["nickname"] == "广场列表丙"


def test_plaza_display_list_includes_own_display_with_hotness():
    with TestClient(app) as client:
        alice = _register(client, "plaza-own-alice", "广场自展示甲")
        bob = _register(client, "plaza-own-bob", "广场自展示乙")
        alice_ids = _grant_extra_objects("plaza-own-alice", 296, "甲自展示门槛")
        _grant_extra_objects("plaza-own-bob", 296, "乙自展示门槛")

        display_response = client.put("/api/plaza/display", json={"object_id": alice_ids[0]}, cookies=alice)
        assert display_response.status_code == 200, display_response.text
        display_id = display_response.json()["my_display"]["id"]

        with SessionLocal() as db:
            alice_user = db.scalar(select(User).where(User.login == "plaza-own-alice"))
            bob_user = db.scalar(select(User).where(User.login == "plaza-own-bob"))
            assert alice_user is not None and bob_user is not None
            db.add(
                PlazaCraftUse(
                    user_id=bob_user.id,
                    display_user_id=alice_user.id,
                    display_object_id=alice_ids[0],
                    plaza_display_id=display_id,
                    operation="add",
                    result_status="success",
                )
            )
            db.commit()

        status = client.get("/api/plaza/status", cookies=alice)
        assert status.status_code == 200, status.text
        assert status.json()["my_display"]["hotness"] == 1

        response = client.get("/api/plaza/displays?sort=hot&limit=10", cookies=alice)
        assert response.status_code == 200, response.text
        own_display = next(item for item in response.json()["items"] if item["user_id"] == status.json()["my_display"]["user_id"])
        assert own_display["nickname"] == "广场自展示甲"
        assert own_display["hotness"] == 1


def test_plaza_hides_and_clears_banned_display_object():
    with TestClient(app) as client:
        admin = _register(client, "plaza-ban-admin", "广场封禁管理员")
        _make_admin("plaza-ban-admin")
        alice = _register(client, "plaza-ban-alice", "广场封禁甲")
        alice_ids = _grant_extra_objects("plaza-ban-alice", 296, "甲封禁门槛")

        display_response = client.put("/api/plaza/display", json={"object_id": alice_ids[0]}, cookies=alice)
        assert display_response.status_code == 200, display_response.text
        display_id = display_response.json()["my_display"]["id"]

        ban_response = client.patch(
            f"/api/admin/objects/{alice_ids[0]}",
            json={"is_banned": True, "ban_reason": "广场测试封禁"},
            cookies=admin,
        )
        assert ban_response.status_code == 200, ban_response.text

        status = client.get("/api/plaza/status", cookies=alice)
        assert status.status_code == 200, status.text
        assert status.json()["my_display"] is None

        response = client.get("/api/plaza/displays?sort=hot&limit=10", cookies=alice)
        assert response.status_code == 200, response.text
        assert all(item["object"]["id"] != alice_ids[0] for item in response.json()["items"])

        with SessionLocal() as db:
            assert db.get(PlazaDisplay, display_id) is None


def test_admin_can_remove_plaza_display_with_audit():
    with TestClient(app) as client:
        admin = _register(client, "plaza-remove-admin", "广场撤展管理员")
        _make_admin("plaza-remove-admin")
        alice = _register(client, "plaza-remove-alice", "广场撤展甲")
        alice_ids = _grant_extra_objects("plaza-remove-alice", 296, "甲撤展门槛")

        display_response = client.put("/api/plaza/display", json={"object_id": alice_ids[0]}, cookies=alice)
        assert display_response.status_code == 200, display_response.text
        display_id = display_response.json()["my_display"]["id"]

        blocked = client.delete(f"/api/admin/plaza/displays/{display_id}", cookies=alice)
        assert blocked.status_code == 403
        admin_list = client.get("/api/plaza/displays?limit=10", cookies=admin)
        assert admin_list.status_code == 200, admin_list.text
        assert any(item["id"] == display_id for item in admin_list.json()["items"])

        with SessionLocal() as db:
            alice_user = db.scalar(select(User).where(User.login == "plaza-remove-alice"))
            assert alice_user is not None
            db.add(
                PlazaCraftUse(
                    user_id=alice_user.id,
                    display_user_id=alice_user.id,
                    display_object_id=alice_ids[0],
                    plaza_display_id=display_id,
                    operation="add",
                    result_status="failed",
                )
            )
            db.commit()

        remove_response = client.delete(f"/api/admin/plaza/displays/{display_id}", cookies=admin)
        assert remove_response.status_code == 200, remove_response.text
        assert remove_response.json() == {
            "ok": True,
            "removed_display_id": display_id,
            "user_id": display_response.json()["my_display"]["user_id"],
            "object_id": alice_ids[0],
        }

        status = client.get("/api/plaza/status", cookies=alice)
        assert status.status_code == 200, status.text
        assert status.json()["my_display"] is None

        displays = client.get("/api/plaza/displays?limit=10", cookies=alice)
        assert displays.status_code == 200, displays.text
        assert all(item["id"] != display_id for item in displays.json()["items"])

        missing = client.delete(f"/api/admin/plaza/displays/{display_id}", cookies=admin)
        assert missing.status_code == 404

        with SessionLocal() as db:
            assert db.get(PlazaDisplay, display_id) is None
            use = db.scalar(select(PlazaCraftUse).where(PlazaCraftUse.display_object_id == alice_ids[0]))
            assert use is not None
            assert use.plaza_display_id is None
            audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "remove_plaza_display").order_by(AdminAudit.id.desc()))
            assert audit is not None
            assert audit.target == f"plaza_display:{display_id}"
            assert "广场撤展甲" in audit.detail_json


def test_plaza_craft_consumes_daily_attempt_and_does_not_grant_borrowed_object(monkeypatch):
    async def fake_generate(a, b, operation, **_kwargs):
        result = LLMObjectResult(
            success=True,
            name=f"广场产物{_unique_label()}",
            emoji="🏛️",
            type="item",
            description=f"{a.name}与{b.name}形成的广场测试产物。",
            basis_category="抽象概念",
            basis_note="测试生成。",
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=3)

    monkeypatch.setattr(craft_service, "generate_craft_result", fake_generate)
    with TestClient(app) as client:
        alice = _register(client, "plaza-craft-alice", "广场合成甲")
        bob = _register(client, "plaza-craft-bob", "广场合成乙")
        _grant_extra_objects("plaza-craft-alice", 296, "甲合成门槛")
        bob_ids = _grant_extra_objects("plaza-craft-bob", 296, "乙合成门槛")
        alice_fire = _object_named(client, alice, "火")

        display = client.put("/api/plaza/display", json={"object_id": bob_ids[0]}, cookies=bob)
        assert display.status_code == 200, display.text
        display_id = display.json()["my_display"]["id"]
        craft_service.recipe_cache.pop(craft_service.recipe_cache_key("add", alice_fire["id"], bob_ids[0]), None)

        response = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": alice_fire["id"], "source": "owned"},
                    {"object_id": bob_ids[0], "source": "plaza", "plaza_display_id": display_id},
                ]
            },
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["success"] is True
        assert body["plaza_craft_remaining_today"] == 2

        with SessionLocal() as db:
            alice_user = db.scalar(select(User).where(User.login == "plaza-craft-alice"))
            assert alice_user is not None
            assert not has_object(db, alice_user.id, bob_ids[0])
            assert db.scalar(select(func.count(PlazaCraftUse.id)).where(PlazaCraftUse.user_id == alice_user.id)) == 1


def test_plaza_craft_cached_failure_counts_and_daily_limit():
    with TestClient(app) as client:
        alice = _register(client, "plaza-limit-alice", "广场次数甲")
        bob = _register(client, "plaza-limit-bob", "广场次数乙")
        _grant_extra_objects("plaza-limit-alice", 296, "甲次数门槛")
        bob_ids = _grant_extra_objects("plaza-limit-bob", 296, "乙次数门槛")
        alice_water = _object_named(client, alice, "水")
        display = client.put("/api/plaza/display", json={"object_id": bob_ids[0]}, cookies=bob)
        assert display.status_code == 200, display.text
        display_id = display.json()["my_display"]["id"]
        key = craft_service.recipe_cache_key("add", alice_water["id"], bob_ids[0])
        craft_service.recipe_cache[key] = craft_service.RecipeCacheValue(True, None, "广场缓存失败")

        for remaining in (2, 1, 0):
            response = client.post(
                "/api/craft",
                json={
                    "ingredient_sources": [
                        {"object_id": alice_water["id"], "source": "owned"},
                        {"object_id": bob_ids[0], "source": "plaza", "plaza_display_id": display_id},
                    ]
                },
                cookies=alice,
            )
            assert response.status_code == 200, response.text
            assert response.json()["success"] is False
            assert response.json()["plaza_craft_remaining_today"] == remaining

        blocked = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": alice_water["id"], "source": "owned"},
                    {"object_id": bob_ids[0], "source": "plaza", "plaza_display_id": display_id},
                ]
            },
            cookies=alice,
        )
        assert blocked.status_code == 429
        assert blocked.json()["detail"] == "今日广场合成次数已用完"
        craft_service.recipe_cache.pop(key, None)


def test_wallet_exchange_can_buy_extra_plaza_craft_chances_with_daily_doubling_cost():
    with TestClient(app) as client:
        locked = _register(client, "plaza-buy-locked", "广场购买未解锁")
        unlocked = _register(client, "plaza-buy-user", "广场购买玩家")
        _grant_extra_objects("plaza-buy-user", 296, "购买门槛")

        with SessionLocal() as db:
            locked_user = db.scalar(select(User).where(User.login == "plaza-buy-locked"))
            user = db.scalar(select(User).where(User.login == "plaza-buy-user"))
            assert locked_user is not None and user is not None
            locked_user.diamonds = 10_000
            user.diamonds = 20_000
            db.add(
                PlazaCraftUse(
                    user_id=user.id,
                    display_user_id=user.id,
                    display_object_id=1,
                    operation="add",
                    result_status="failed",
                )
            )
            db.commit()

        locked_purchase = client.post(
            "/api/wallet/exchange",
            json={"target": "plaza_craft", "amount": 1},
            cookies=locked,
        )
        assert locked_purchase.status_code == 403

        status = client.get("/api/plaza/status", cookies=unlocked)
        assert status.status_code == 200, status.text
        assert status.json()["daily_limit"] == 3
        assert status.json()["used_today"] == 1
        assert status.json()["remaining_today"] == 2
        assert status.json()["purchased_today"] == 0
        assert status.json()["next_purchase_cost"] == 1000

        first = client.post(
            "/api/wallet/exchange",
            json={"target": "plaza_craft", "amount": 1},
            cookies=unlocked,
        )
        assert first.status_code == 200, first.text
        assert first.json()["cost_diamonds"] == 1000
        assert first.json()["diamonds"] == 19_000
        assert first.json()["plaza_craft_daily_limit"] == 4
        assert first.json()["plaza_craft_remaining_today"] == 3
        assert first.json()["plaza_craft_purchased_today"] == 1
        assert first.json()["plaza_craft_next_cost"] == 2000

        second = client.post(
            "/api/wallet/exchange",
            json={"target": "plaza_craft", "amount": 1},
            cookies=unlocked,
        )
        assert second.status_code == 200, second.text
        assert second.json()["cost_diamonds"] == 2000
        assert second.json()["diamonds"] == 17_000
        assert second.json()["plaza_craft_daily_limit"] == 5
        assert second.json()["plaza_craft_remaining_today"] == 4
        assert second.json()["plaza_craft_purchased_today"] == 2
        assert second.json()["plaza_craft_next_cost"] == 4000

        bulk = client.post(
            "/api/wallet/exchange",
            json={"target": "plaza_craft", "amount": 2},
            cookies=unlocked,
        )
        assert bulk.status_code == 200, bulk.text
        assert bulk.json()["cost_diamonds"] == 12_000
        assert bulk.json()["diamonds"] == 5_000
        assert bulk.json()["plaza_craft_daily_limit"] == 7
        assert bulk.json()["plaza_craft_remaining_today"] == 6
        assert bulk.json()["plaza_craft_purchased_today"] == 4
        assert bulk.json()["plaza_craft_next_cost"] == 16_000

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "plaza-buy-user"))
            assert user is not None
            purchased = db.scalar(
                select(func.coalesce(func.sum(PlazaCraftPurchase.amount), 0)).where(PlazaCraftPurchase.user_id == user.id)
            )
            assert purchased == 4


def test_stamina_wallet_purchase_has_no_upper_limit():
    with TestClient(app) as client:
        cookies = _register(client, "unlimited-stamina-user", "无限永久体力玩家")
        _set_diamonds("unlimited-stamina-user", 200_000)

        response = client.post(
            "/api/wallet/exchange",
            json={"target": "stamina", "amount": 1001},
            cookies=cookies,
        )
        assert response.status_code == 200, response.text
        assert response.json()["cost_diamonds"] == 100_100
        assert response.json()["permanent_stamina"] == 1_101
        assert response.json()["diamonds"] == 99_900


def test_wallet_exchange_can_buy_object_storage_capacity_and_extend_craft_limit(monkeypatch):
    monkeypatch.setattr("backend.app.services.player_objects.PLAYER_OBJECT_STORAGE_LIMIT", 4)
    with TestClient(app) as client:
        cookies = _register(client, "storage-buy-user", "仓库购买玩家")
        _set_diamonds("storage-buy-user", 500)
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        key = craft_service.recipe_cache_key("add", water["id"], fire["id"])
        with SessionLocal() as db:
            new_obj = GameObject(name=f"扩容新物-{_unique_label()}", emoji="📦", type="item", description="用于扩容测试。")
            db.add(new_obj)
            db.commit()
            new_id = new_obj.id
        monkeypatch.setattr(craft_service, "recipe_cache", {key: craft_service.RecipeCacheValue(False, new_id, None)})

        before = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert before["object_storage_count"] == 4
        assert before["object_storage_limit"] == 4

        blocked = client.post("/api/craft", json={"ingredient_ids": [water["id"], fire["id"]]}, cookies=cookies)
        assert blocked.status_code == 400
        assert "对象库空间已满" in blocked.json()["detail"]

        purchase = client.post(
            "/api/wallet/exchange",
            json={"target": "object_storage", "amount": 1},
            cookies=cookies,
        )
        assert purchase.status_code == 200, purchase.text
        assert purchase.json()["cost_diamonds"] == 100
        assert purchase.json()["diamonds"] == 400
        assert purchase.json()["object_storage_count"] == 4
        assert purchase.json()["object_storage_limit"] == 104

        allowed = client.post("/api/craft", json={"ingredient_ids": [water["id"], fire["id"]]}, cookies=cookies)
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["success"] is True
        assert allowed.json()["new_discovery"] is True
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["object_storage_count"] == 5
        assert after["object_storage_limit"] == 104

        over_limit_amount = (
            (player_objects.PLAYER_OBJECT_STORAGE_MAX_LIMIT - after["object_storage_limit"])
            // player_objects.OBJECT_STORAGE_PURCHASE_UNIT
            + 1
        )
        too_much = client.post(
            "/api/wallet/exchange",
            json={"target": "object_storage", "amount": over_limit_amount},
            cookies=cookies,
        )
        assert too_much.status_code == 400
        assert "对象库上限最高" in too_much.json()["detail"]


def test_bounty_create_submit_and_temp_material_success_consumption(monkeypatch):
    target_name = f"悬赏目标{_unique_label()}"
    result_name = f"悬赏合成产物{_unique_label()}"

    async def fake_generate(a, b, operation, **_kwargs):
        result = LLMObjectResult(
            success=True,
            name=result_name,
            emoji="🎯",
            type="item",
            description=f"{a.name}与{b.name}形成的悬赏测试产物。",
            basis_category="抽象概念",
            basis_note="测试生成。",
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=3)

    monkeypatch.setattr(craft_service, "generate_craft_result", fake_generate)
    with TestClient(app) as client:
        publisher = _register(client, "bounty-publisher", "悬赏发布者")
        hunter = _register(client, "bounty-hunter", "悬赏猎人")
        _set_diamonds("bounty-publisher", 1000)
        target_id = _grant_named_object("bounty-hunter", target_name)
        publisher_water = _object_named(client, publisher, "水")

        created = client.post(
            "/api/bounties",
            json={"target_names": [target_name], "reward_diamonds": 500},
            cookies=publisher,
        )
        assert created.status_code == 200, created.text
        bounty = created.json()
        assert bounty["target_names"] == [target_name]
        assert bounty["payout_diamonds"] == 400
        assert client.get("/api/auth/me", cookies=publisher).json()["user"]["diamonds"] == 500

        second_create = client.post(
            "/api/bounties",
            json={"target_names": [f'另一个悬赏{_unique_label()}'], "reward_diamonds": 100},
            cookies=publisher,
        )
        assert second_create.status_code == 429

        own_submit = client.post(f"/api/bounties/{bounty['id']}/submit", json={"object_id": target_id}, cookies=publisher)
        assert own_submit.status_code in {400, 403}

        submitted = client.post(f"/api/bounties/{bounty['id']}/submit", json={"object_id": target_id}, cookies=hunter)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["payout_diamonds"] == 400
        assert submitted.json()["diamonds"] == 400

        claimed_cancel = client.delete(f"/api/bounties/{bounty['id']}", cookies=publisher)
        assert claimed_cancel.status_code == 409, claimed_cancel.text

        repeated = client.post(f"/api/bounties/{bounty['id']}/submit", json={"object_id": target_id}, cookies=hunter)
        assert repeated.status_code == 409

        status = client.get("/api/bounties/status", cookies=publisher)
        assert status.status_code == 200, status.text
        temp_material = status.json()["temp_materials"][0]
        assert temp_material["object"]["name"] == target_name
        assert temp_material["remaining_uses"] == 3
        assert all(item["name"] != target_name for item in _objects(client, publisher))

        key = craft_service.recipe_cache_key("add", publisher_water["id"], target_id)
        craft_service.recipe_cache.pop(key, None)
        for expected_remaining in (2, 1, 0):
            response = client.post(
                "/api/craft",
                json={
                    "ingredient_sources": [
                        {"object_id": publisher_water["id"], "source": "owned"},
                        {
                            "object_id": target_id,
                            "source": "bounty_temp",
                            "bounty_temp_material_id": temp_material["id"],
                        },
                    ]
                },
                cookies=publisher,
            )
            assert response.status_code == 200, response.text
            assert response.json()["success"] is True
            status_after_use = client.get("/api/bounties/status", cookies=publisher).json()
            if expected_remaining > 0:
                assert status_after_use["temp_materials"][0]["remaining_uses"] == expected_remaining
            else:
                assert status_after_use["temp_materials"] == []

        blocked = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": publisher_water["id"], "source": "owned"},
                    {"object_id": target_id, "source": "bounty_temp", "bounty_temp_material_id": temp_material["id"]},
                ]
            },
            cookies=publisher,
        )
        assert blocked.status_code == 400
        assert "临时悬赏材料已用完" in blocked.json()["detail"]

        with SessionLocal() as db:
            temp = db.scalar(select(BountyTempMaterial).where(BountyTempMaterial.id == temp_material["id"]))
            assert temp is not None
            assert temp.status == "used_up"
            assert temp.remaining_uses == 0
            assert db.scalar(select(func.count(BountyTempMaterialUse.id)).where(BountyTempMaterialUse.temp_material_id == temp.id)) == 3
            assert db.scalar(select(func.count(BountyClaim.id)).where(BountyClaim.bounty_id == bounty["id"])) == 1


def test_bounty_temp_material_failed_recipe_does_not_consume_use():
    target_name = f"失败悬赏目标{_unique_label()}"
    with TestClient(app) as client:
        publisher = _register(client, "bounty-fail-publisher", "失败悬赏发布者")
        hunter = _register(client, "bounty-fail-hunter", "失败悬赏猎人")
        _set_diamonds("bounty-fail-publisher", 1000)
        target_id = _grant_named_object("bounty-fail-hunter", target_name)
        publisher_fire = _object_named(client, publisher, "火")

        bounty = client.post(
            "/api/bounties",
            json={"target_names": [target_name], "reward_diamonds": 500},
            cookies=publisher,
        ).json()
        submitted = client.post(f"/api/bounties/{bounty['id']}/submit", json={"object_id": target_id}, cookies=hunter)
        assert submitted.status_code == 200, submitted.text
        temp_material = client.get("/api/bounties/status", cookies=publisher).json()["temp_materials"][0]
        key = craft_service.recipe_cache_key("add", publisher_fire["id"], target_id)
        craft_service.recipe_cache[key] = craft_service.RecipeCacheValue(True, None, "悬赏缓存失败")

        failed = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": publisher_fire["id"], "source": "owned"},
                    {"object_id": target_id, "source": "bounty_temp", "bounty_temp_material_id": temp_material["id"]},
                ]
            },
            cookies=publisher,
        )
        assert failed.status_code == 200, failed.text
        assert failed.json()["success"] is False
        assert client.get("/api/bounties/status", cookies=publisher).json()["temp_materials"][0]["remaining_uses"] == 3
        with SessionLocal() as db:
            assert db.scalar(select(func.count(BountyTempMaterialUse.id)).where(BountyTempMaterialUse.temp_material_id == temp_material["id"])) == 0
        craft_service.recipe_cache.pop(key, None)


def test_bounty_validation_does_not_spend_diamonds():
    with TestClient(app) as client:
        cookies = _register(client, "bounty-invalid-user", "非法悬赏玩家")
        _set_diamonds("bounty-invalid-user", 150)
        invalid = client.post(
            "/api/bounties",
            json={"target_names": ["色情魔法"], "reward_diamonds": 100},
            cookies=cookies,
        )
        assert invalid.status_code == 400
        assert client.get("/api/auth/me", cookies=cookies).json()["user"]["diamonds"] == 150

        expensive = client.post(
            "/api/bounties",
            json={"target_names": [f'昂贵悬赏{_unique_label()}'], "reward_diamonds": 200},
            cookies=cookies,
        )
        assert expensive.status_code == 400
        assert client.get("/api/auth/me", cookies=cookies).json()["user"]["diamonds"] == 150


def test_bounty_publisher_can_cancel_active_bounty_and_receive_refund():
    label = _unique_label()
    publisher_login = f"bounty-cancel-publisher-{label}"
    other_login = f"bounty-cancel-other-{label}"
    with TestClient(app) as client:
        publisher = _register(client, publisher_login, f"撤销发布者{label}")
        other = _register(client, other_login, f"撤销旁观者{label}")
        _set_diamonds(publisher_login, 800)

        created = client.post(
            "/api/bounties",
            json={"target_names": [f"撤销目标{label}"], "reward_diamonds": 500},
            cookies=publisher,
        )
        assert created.status_code == 200, created.text
        bounty_id = created.json()["id"]
        assert _current_user(client, publisher)["diamonds"] == 300

        forbidden = client.delete(f"/api/bounties/{bounty_id}", cookies=other)
        assert forbidden.status_code == 403, forbidden.text
        assert _current_user(client, publisher)["diamonds"] == 300

        cancelled = client.delete(f"/api/bounties/{bounty_id}", cookies=publisher)
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["bounty"]["status"] == "cancelled"
        assert cancelled.json()["diamonds"] == 800
        assert _current_user(client, publisher)["diamonds"] == 800
        assert client.get("/api/bounties", cookies=other).json()["total"] == 0
        status = client.get("/api/bounties/status", cookies=publisher).json()
        assert status["published_today"] == 1
        assert status["remaining_today"] == 0
        history = client.get("/api/bounties/mine", cookies=publisher).json()["published"]
        assert history["total"] == 1
        assert history["items"][0]["status"] == "cancelled"
        with SessionLocal() as db:
            audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "bounty_cancelled").order_by(AdminAudit.id.desc()))
            assert audit is not None
            assert audit.target == f"bounty:{bounty_id}"
            assert json.loads(audit.detail_json)["refund_diamonds"] == 500

        repeated = client.delete(f"/api/bounties/{bounty_id}", cookies=publisher)
        assert repeated.status_code == 409, repeated.text


def test_plaza_read_api_is_player_rate_limited(monkeypatch):
    reset_rate_limits()
    monkeypatch.setattr(plaza_router, "PLAZA_READ_RATE_LIMIT_PER_MINUTE", 2)
    with TestClient(app) as client:
        cookies = _register(client, "plaza-rate-user", "广场限速玩家")
        _grant_extra_objects("plaza-rate-user", 296, "限速门槛")

        first = client.get("/api/plaza/status", cookies=cookies)
        second = client.get("/api/plaza/status", cookies=cookies)
        limited = client.get("/api/plaza/status", cookies=cookies)

        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        assert limited.status_code == 429
        assert limited.json()["detail"] == "操作过于频繁，请稍后再试"
    reset_rate_limits()


def test_daily_contest_today_generates_and_reuses_theme():
    _clear_daily_contests()
    with TestClient(app) as client:
        cookies = _register(client, "daily-theme-user", "日赛主题玩家")

        first = client.get("/api/daily-contest/today", cookies=cookies)
        second = client.get("/api/daily-contest/today", cookies=cookies)

        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        first_body = first.json()
        second_body = second.json()
        assert first_body["contest"]["id"] == second_body["contest"]["id"]
        assert first_body["contest"]["title"]
        assert 2 <= len(first_body["contest"]["constraints"]) <= 4
        assert first_body["my_remaining_submissions"] == 3
        assert first_body["leaderboard"] == []


def test_concurrent_daily_contest_theme_waiter_releases_transaction(monkeypatch):
    _clear_daily_contests()
    calls = 0

    async def scenario():
        nonlocal calls
        started = asyncio.Event()
        finish = asyncio.Event()

        async def fake_generate(_contest_date, **_kwargs):
            nonlocal calls
            calls += 1
            started.set()
            await finish.wait()
            result = LLMDailyContestTheme(
                title="并发日赛主题",
                description="验证等待主题锁时不会占用数据库事务。",
                judging_goal="测试并发主题复用。",
                constraints=["限制一", "限制二"],
            )
            return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=10)

        monkeypatch.setattr(daily_contest_service, "generate_daily_contest_theme", fake_generate)
        with SessionLocal() as first_db, SessionLocal() as second_db:
            first_task = asyncio.create_task(daily_contest_service.ensure_daily_contest(first_db))
            await started.wait()
            second_task = asyncio.create_task(daily_contest_service.ensure_daily_contest(second_db))
            await asyncio.sleep(0.01)
            assert not second_db.in_transaction()
            finish.set()
            first, second = await asyncio.gather(first_task, second_task)
            return first.id, second.id

    try:
        first_id, second_id = asyncio.run(scenario())
        assert calls == 1
        assert first_id == second_id
    finally:
        _clear_daily_contests()


def test_daily_contest_rejects_undiscovered_object_without_consuming_attempts():
    _clear_daily_contests()
    with TestClient(app) as client:
        alice = _register(client, "daily-undiscovered-alice", "日赛未发现甲")
        _register(client, "daily-undiscovered-bob", "日赛未发现乙")
        bob_object_id = _grant_extra_objects("daily-undiscovered-bob", 1, "乙专属日赛对象")[0]

        denied = client.post("/api/daily-contest/submit", json={"object_id": bob_object_id}, cookies=alice)
        assert denied.status_code == 403

        today = client.get("/api/daily-contest/today", cookies=alice)
        assert today.status_code == 200, today.text
        assert today.json()["my_remaining_submissions"] == 3
        assert today.json()["my_submissions"] == []


def test_daily_contest_records_ineligible_submission_and_limit(monkeypatch):
    _clear_daily_contests()
    async def ineligible(_contest, candidate, _leaderboard, **_kwargs):
        name = candidate["object"]["name"]
        result = LLMDailyContestJudgment(
            eligible=False,
            ranked_submission_ids=[],
            candidate_rank=None,
            judge_comment=f"{name}不符合今日主题限制。",
            comparison=["该对象没有满足限制条件。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=9)

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", ineligible)
    with TestClient(app) as client:
        cookies = _register(client, "daily-limit-user", "日赛次数玩家")
        object_ids = [
            _object_named(client, cookies, "水")["id"],
            _object_named(client, cookies, "火")["id"],
            _object_named(client, cookies, "土")["id"],
        ]

        for object_id, expected_remaining in zip(object_ids, (2, 1, 0)):
            response = client.post("/api/daily-contest/submit", json={"object_id": object_id}, cookies=cookies)
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["submission"]["eligible"] is False
            assert body["submission"]["entered_leaderboard"] is False
            assert body["my_remaining_submissions"] == expected_remaining
            assert body["leaderboard"] == []

        blocked = client.post("/api/daily-contest/submit", json={"object_id": _object_named(client, cookies, "风")["id"]}, cookies=cookies)
        assert blocked.status_code == 429
        assert blocked.json()["detail"] == "今日日赛提交次数已用完"


def test_daily_contest_rejects_duplicate_object_without_consuming_attempt(monkeypatch):
    _clear_daily_contests()
    calls = 0

    async def always_rank(_contest, candidate, _leaderboard, **_kwargs):
        nonlocal calls
        calls += 1
        candidate_id = int(candidate["submission_id"])
        result = LLMDailyContestJudgment(
            eligible=True,
            ranked_submission_ids=[candidate_id],
            candidate_rank=1,
            judge_comment="候选对象符合今日主题并进入榜单。",
            comparison=["测试对象排在第一。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=5)

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", always_rank)
    with TestClient(app) as client:
        alice = _register(client, "daily-duplicate-alice", "日赛重复甲")
        bob = _register(client, "daily-duplicate-bob", "日赛重复乙")
        charlie = _register(client, "daily-duplicate-charlie", "日赛重复丙")
        water = _object_named(client, alice, "水")
        with SessionLocal() as db:
            charlie_user = db.scalar(select(User).where(User.login == "daily-duplicate-charlie"))
            assert charlie_user is not None
            same_name_object = object_catalog.create_game_object(
                db,
                name="水",
                emoji="📱",
                type="equipment",
                description="同名不同类型测试对象。",
                background="现实",
                specialty="测试",
                weakness="测试",
            )
            assert set_object(db, charlie_user.id, same_name_object.id)
            db.add(PlayerDiscovery(user_id=charlie_user.id, object_id=same_name_object.id, method="test"))
            db.commit()

        first = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=alice)
        assert first.status_code == 200, first.text
        assert first.json()["my_remaining_submissions"] == 2

        duplicate_by_same_user = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=alice)
        assert duplicate_by_same_user.status_code == 409
        assert duplicate_by_same_user.json()["detail"] == "这个对象今天已经提交过日赛"

        duplicate_by_other_user = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=bob)
        assert duplicate_by_other_user.status_code == 409
        assert duplicate_by_other_user.json()["detail"] == "这个对象今天已经提交过日赛"
        duplicate_by_same_name = client.post("/api/daily-contest/submit", json={"object_id": same_name_object.id}, cookies=charlie)
        assert duplicate_by_same_name.status_code == 409
        assert duplicate_by_same_name.json()["detail"] == "这个对象今天已经提交过日赛"
        assert calls == 1

        alice_today = client.get("/api/daily-contest/today", cookies=alice)
        bob_today = client.get("/api/daily-contest/today", cookies=bob)
        charlie_today = client.get("/api/daily-contest/today", cookies=charlie)
        assert alice_today.status_code == 200, alice_today.text
        assert bob_today.status_code == 200, bob_today.text
        assert charlie_today.status_code == 200, charlie_today.text
        assert alice_today.json()["my_remaining_submissions"] == 2
        assert bob_today.json()["my_remaining_submissions"] == 3
        assert charlie_today.json()["my_remaining_submissions"] == 3
        assert bob_today.json()["my_submissions"] == []
        assert charlie_today.json()["my_submissions"] == []


def test_daily_contest_ranks_top_five_and_keeps_single_best_per_player(monkeypatch):
    _clear_daily_contests()
    async def order_by_object_name(_contest, candidate, leaderboard, **_kwargs):
        candidate_id = int(candidate["submission_id"])
        score_by_prefix = {
            "终极对象": 100,
            "己对象": 90,
            "戊对象": 80,
            "丁对象": 70,
            "丙对象": 60,
            "乙对象": 50,
            "甲对象": 40,
        }

        def score(item):
            name = item["object"]["name"]
            return next((value for prefix, value in score_by_prefix.items() if name.startswith(prefix)), 0)

        rows = [*leaderboard, candidate]
        rows.sort(key=score, reverse=True)
        ranked_ids = [int(item["submission_id"]) for item in rows]
        result = LLMDailyContestJudgment(
            eligible=True,
            ranked_submission_ids=ranked_ids,
            candidate_rank=ranked_ids.index(candidate_id) + 1,
            judge_comment=f"{candidate['object']['name']}完成比较并进入排序。",
            comparison=["按测试名称倒序完成结构化比较。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=11)

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", order_by_object_name)
    with TestClient(app) as client:
        alpha = _register(client, "daily-rank-alpha", "日赛榜甲")
        beta = _register(client, "daily-rank-beta", "日赛榜乙")
        gamma = _register(client, "daily-rank-gamma", "日赛榜丙")
        delta = _register(client, "daily-rank-delta", "日赛榜丁")
        epsilon = _register(client, "daily-rank-epsilon", "日赛榜戊")
        zeta = _register(client, "daily-rank-zeta", "日赛榜己")

        names = ["甲对象", "乙对象", "丙对象", "丁对象", "戊对象", "己对象"]
        cookies_by_name = [alpha, beta, gamma, delta, epsilon, zeta]
        object_ids: list[int] = []
        for login, prefix in zip(
            ["daily-rank-alpha", "daily-rank-beta", "daily-rank-gamma", "daily-rank-delta", "daily-rank-epsilon", "daily-rank-zeta"],
            names,
        ):
            object_ids.append(_grant_extra_objects(login, 1, prefix)[0])

        for cookies, object_id in zip(cookies_by_name[:5], object_ids[:5]):
            response = client.post("/api/daily-contest/submit", json={"object_id": object_id}, cookies=cookies)
            assert response.status_code == 200, response.text

        sixth = client.post("/api/daily-contest/submit", json={"object_id": object_ids[5]}, cookies=zeta)
        assert sixth.status_code == 200, sixth.text
        leaderboard = sixth.json()["leaderboard"]
        assert len(leaderboard) == 5
        assert leaderboard[0]["object"]["name"].startswith("己对象")
        assert all(not item["object"]["name"].startswith("甲对象") for item in leaderboard)

        better_alpha_id = _grant_extra_objects("daily-rank-alpha", 1, "终极对象")[0]
        better = client.post("/api/daily-contest/submit", json={"object_id": better_alpha_id}, cookies=alpha)
        assert better.status_code == 200, better.text
        better_board = better.json()["leaderboard"]
        alpha_entries = [item for item in better_board if item["nickname"] == "日赛榜甲"]
        assert len(alpha_entries) == 1
        assert alpha_entries[0]["object"]["name"].startswith("终极对象")

        with SessionLocal() as db:
            contest_id = better.json()["contest"]["id"]
            active_alpha_entries = db.scalars(
                select(DailyContestSubmission).where(
                    DailyContestSubmission.contest_id == contest_id,
                    DailyContestSubmission.user_nickname == "日赛榜甲",
                    DailyContestSubmission.entered_leaderboard.is_(True),
                )
            ).all()
            assert len(active_alpha_entries) == 1


def test_daily_contest_llm_failure_does_not_consume_attempt(monkeypatch):
    _clear_daily_contests()
    async def fail_judge(_contest, _candidate, _leaderboard, **_kwargs):
        raise RuntimeError("daily judge down")

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", fail_judge)
    with TestClient(app) as client:
        cookies = _register(client, "daily-failure-user", "日赛异常玩家")
        water = _object_named(client, cookies, "水")

        response = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=cookies)
        assert response.status_code == 502, response.text
        today = client.get("/api/daily-contest/today", cookies=cookies)
        assert today.status_code == 200, today.text
        assert today.json()["my_remaining_submissions"] == 3
        assert today.json()["my_submissions"] == []


def test_daily_contest_validation_failure_is_visible_without_consuming_attempt(monkeypatch):
    _clear_daily_contests()

    async def invalid_judge(_contest, _candidate, _leaderboard, **_kwargs):
        raise DailyContestJudgmentValidationError("评审说明 judge_comment：必须使用简体中文。")

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", invalid_judge)
    with TestClient(app) as client:
        cookies = _register(client, "daily-validation-user", "日赛校验玩家")
        water = _object_named(client, cookies, "水")

        response = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=cookies)
        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "日赛评审结果校验失败：评审说明 judge_comment：必须使用简体中文。"
        today = client.get("/api/daily-contest/today", cookies=cookies)
        assert today.status_code == 200, today.text
        assert today.json()["my_remaining_submissions"] == 3
        assert today.json()["my_submissions"] == []


def test_admin_can_edit_daily_contest_and_reset_today_submissions(monkeypatch):
    _clear_daily_contests()

    async def always_rank(_contest, candidate, _leaderboard, **_kwargs):
        candidate_id = int(candidate["submission_id"])
        result = LLMDailyContestJudgment(
            eligible=True,
            ranked_submission_ids=[candidate_id],
            candidate_rank=1,
            judge_comment="候选对象符合旧主题并进入榜单。",
            comparison=["测试对象排在第一。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=5)

    monkeypatch.setattr(daily_contest_service, "judge_daily_contest_submission", always_rank)
    with TestClient(app) as client:
        player = _register(client, "daily-admin-edit-player", "日赛编辑玩家")
        admin = _register(client, "daily-admin-edit-admin", "日赛编辑管理员")
        _make_admin("daily-admin-edit-admin")
        water = _object_named(client, player, "水")

        submitted = client.post("/api/daily-contest/submit", json={"object_id": water["id"]}, cookies=player)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()["leaderboard"]
        assert submitted.json()["my_remaining_submissions"] == 2

        update = client.patch(
            "/api/admin/daily-contest/today",
            json={
                "title": "最会绕路的现实物品",
                "description": "比较对象在现实约束下制造绕路感的能力。",
                "judging_goal": "比较绕路程度、可解释性与趣味性。",
                "constraints": ["必须不是神话对象", "必须能在现实逻辑中解释"],
            },
            cookies=admin,
        )
        assert update.status_code == 200, update.text
        body = update.json()
        assert body["contest"]["title"] == "最会绕路的现实物品"
        assert body["cleared_submissions"] == 1

        refreshed = client.get("/api/daily-contest/today", cookies=player)
        assert refreshed.status_code == 200, refreshed.text
        refreshed_body = refreshed.json()
        assert refreshed_body["leaderboard"] == []
        assert refreshed_body["my_submissions"] == []
        assert refreshed_body["my_remaining_submissions"] == 3
        assert refreshed_body["contest"]["constraints"] == ["必须不是神话对象", "必须能在现实逻辑中解释"]

        audits = client.get("/api/admin/audits?action=update_daily_contest", cookies=admin)
        assert audits.status_code == 200, audits.text
        assert audits.json()["items"][0]["target"].startswith("daily_contest:")


def test_failed_craft_combination_is_cached(monkeypatch):
    async def fail_generate(_a, _b, _operation="add", **_kwargs):
        result = LLMObjectResult(success=False, failure_reason="测试用逻辑失败")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=7)

    with TestClient(app) as client:
        cookies = _register(client, "failed-craft-user", "失败合成玩家")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        with SessionLocal() as db:
            first_ingredient = object_catalog.create_game_object(
                db,
                name=f"失败原料甲{_unique_label()}",
                emoji="🧪",
                type="item",
                description="失败测试原料甲",
            )
            second_ingredient = object_catalog.create_game_object(
                db,
                name=f"失败原料乙{_unique_label()}",
                emoji="🧫",
                type="item",
                description="失败测试原料乙",
            )
            ingredient_ids = [first_ingredient.id, second_ingredient.id]
            for obj in (first_ingredient, second_ingredient):
                assert set_object(db, user_id, obj.id)
                db.add(PlayerDiscovery(user_id=user_id, object_id=obj.id, method="test"))
            db.commit()

        craft_service.recipe_cache.pop(craft_service.recipe_cache_key("add", *ingredient_ids), None)
        monkeypatch.setattr(craft_service, "generate_craft_result", fail_generate)
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]
        first = client.post(
            "/api/craft",
            json={"ingredient_ids": ingredient_ids},
            cookies=cookies,
        )
        assert first.status_code == 200, first.text
        assert first.json()["success"] is False
        assert first.json()["cached"] is False

        second = client.post(
            "/api/craft",
            json={"ingredient_ids": list(reversed(ingredient_ids))},
            cookies=cookies,
        )
        assert second.status_code == 200, second.text
        assert second.json()["success"] is False
        assert second.json()["cached"] is True
        assert second.json()["failure_reason"] == first.json()["failure_reason"]
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == before["stamina"]

        history = client.get("/api/craft/failures", cookies=cookies)
        assert history.status_code == 200, history.text
        assert history.json()["total"] == 1
        failure = history.json()["items"][0]
        assert {failure["ingredient_a"]["id"], failure["ingredient_b"]["id"]} == set(ingredient_ids)
        assert failure["failure_reason"] == first.json()["failure_reason"]

        other = _register(client, "failed-craft-other", "失败旁观者")
        hidden = client.get("/api/craft/failures", cookies=other)
        assert hidden.status_code == 200, hidden.text
        assert hidden.json()["total"] == 0


def test_language_normalization_script_merges_traditional_objects():
    with TestClient(app) as client:
        cookies = _register(client, "language-normalize-user", "语言修复玩家")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        suffix = _unique_label()
        with SessionLocal() as db:
            water = db.scalar(select(GameObject).where(GameObject.name == "水", GameObject.type == "element"))
            assert water is not None
            traditional = GameObject(
                name=f"龍騎士{suffix}",
                emoji="🐉",
                type="item",
                description="駕馭龍的戰士。",
            )
            simplified = GameObject(
                name=f"龙骑士{suffix}",
                emoji="🐉",
                type="item",
                description="驾驭龙的战士。",
            )
            db.add_all([traditional, simplified])
            db.flush()
            set_object(db, user_id, traditional.id)
            set_object(db, user_id, simplified.id)
            db.add(PlayerDiscovery(user_id=user_id, object_id=traditional.id, method="test"))
            db.add(PlayerDiscovery(user_id=user_id, object_id=simplified.id, method="test"))
            db.add(
                Recipe(
                    operation="add",
                    ingredient_a_id=traditional.id,
                    ingredient_b_id=water.id,
                    failed=True,
                    failure_reason="無法形成有依據的新對象。",
                )
            )
            db.commit()

        with SessionLocal() as db:
            report = build_report(db)
            assert report["stats"]["object_merges"] >= 1
            applied_report = apply_normalization(db)
            db.commit()
            assert applied_report["stats"]["object_merges"] >= 1

        with SessionLocal() as db:
            assert db.scalar(select(GameObject).where(GameObject.name == f"龍騎士{suffix}")) is None
            canonical = db.scalar(select(GameObject).where(GameObject.name == f"龙骑士{suffix}"))
            assert canonical is not None
            discoveries = db.scalars(
                select(PlayerDiscovery).where(
                    PlayerDiscovery.user_id == user_id,
                    PlayerDiscovery.object_id == canonical.id,
                )
            ).all()
            assert len(discoveries) == 1
            recipe = db.scalar(
                select(Recipe).where(
                    (Recipe.ingredient_a_id == canonical.id) | (Recipe.ingredient_b_id == canonical.id)
                )
            )
            assert recipe is not None
            assert recipe.failure_reason == "无法形成有依据的新对象。"


def test_craft_requires_stamina_for_success():
    with TestClient(app) as client:
        cookies = _register(client, "stamina-craft-user", "体力合成玩家")
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            user.stamina = 0
            user.permanent_stamina = 0
            db.commit()

        response = client.post("/api/craft", json={"ingredient_ids": [water["id"], fire["id"]]}, cookies=cookies)
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "体力不足"


def test_craft_uses_daily_stamina_before_permanent_stamina(monkeypatch):
    async def fake_generate(_a, _b, _operation="add", **_kwargs):
        return TimedResult(
            data=LLMObjectResult(
                success=True,
                name=f"永久体力合成产物{_unique_label()}",
                emoji="✨",
                type="item",
                description="每日免费体力优先测试产物",
                basis_category="现实机制",
                basis_note="验证每日免费体力优先用于成功合成。",
            ),
            raw="{}",
            latency_ms=5,
        )

    monkeypatch.setattr(craft_service, "generate_craft_result", fake_generate)
    with TestClient(app) as client:
        cookies = _register(client, "stamina-permanent-craft-user", "永久体力合成玩家")
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            user.stamina = 5
            user.permanent_stamina = 100
            db.commit()

        response = client.post("/api/craft", json={"ingredient_ids": [water["id"], fire["id"]]}, cookies=cookies)
        assert response.status_code == 200, response.text
        assert response.json()["success"] is True
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == 4
        assert after["permanent_stamina"] == 100


def test_concurrent_same_craft_combination_calls_llm_once(monkeypatch):
    calls = 0

    async def fake_generate(_a, _b, _operation="add", **_kwargs):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        result = LLMObjectResult(
            success=True,
            name=f"并发产物{_unique_label()}",
            emoji="✨",
            type="item",
            description="并发测试产物",
            basis_category="现实机制",
            basis_note="并发测试中的确定性产物。",
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=12)

    with TestClient(app) as client:
        alice = _register(client, "craft-race-alice", "合成并发甲")
        bob = _register(client, "craft-race-bob", "合成并发乙")
        alice_id = client.get("/api/auth/me", cookies=alice).json()["user"]["id"]
        bob_id = client.get("/api/auth/me", cookies=bob).json()["user"]["id"]
        with SessionLocal() as db:
            first = object_catalog.create_game_object(
                db,
                name=f"并发原料甲{_unique_label()}",
                emoji="🧪",
                type="item",
                description="并发测试原料甲",
            )
            second = object_catalog.create_game_object(
                db,
                name=f"并发原料乙{_unique_label()}",
                emoji="🧫",
                type="item",
                description="并发测试原料乙",
            )
            ingredient_ids = [first.id, second.id]
            for user_id in (alice_id, bob_id):
                for obj in (first, second):
                    assert set_object(db, user_id, obj.id)
                    db.add(PlayerDiscovery(user_id=user_id, object_id=obj.id, method="test"))
            db.commit()

        monkeypatch.setattr(craft_service, "generate_craft_result", fake_generate)

        async def run_for(user_id: int):
            with SessionLocal() as db:
                user = db.get(User, user_id)
                assert user is not None
                result = await craft_service.craft_objects(db, user, ingredient_ids)
                db.commit()
                return result

        async def run_both():
            return await asyncio.gather(run_for(alice_id), run_for(bob_id))

        first_result, second_result = asyncio.run(run_both())
        assert calls == 1
        assert first_result["success"] is True
        assert second_result["success"] is True
        assert first_result["cached"] is False
        assert second_result["cached"] is True
        assert first_result["result"].id == second_result["result"].id


def test_craft_rehydrates_database_recipe_without_calling_llm(monkeypatch):
    async def unexpected_generate(*_args, **_kwargs):
        raise AssertionError("LLM should not be called when the recipe already exists in the database")

    with TestClient(app) as client:
        cookies = _register(client, "craft-db-cache-user", "合成数据库缓存玩家")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            first = object_catalog.create_game_object(
                db,
                name=f"数据库缓存原料甲{_unique_label()}",
                emoji="🧱",
                type="item",
                description="数据库缓存回查测试原料甲。",
            )
            second = object_catalog.create_game_object(
                db,
                name=f"数据库缓存原料乙{_unique_label()}",
                emoji="🪵",
                type="item",
                description="数据库缓存回查测试原料乙。",
            )
            result = object_catalog.create_game_object(
                db,
                name=f"数据库缓存产物{_unique_label()}",
                emoji="🏠",
                type="item",
                description="数据库中已存在的合成产物。",
            )
            for ingredient in (first, second):
                assert set_object(db, user_id, ingredient.id)
                db.add(PlayerDiscovery(user_id=user_id, object_id=ingredient.id, method="test"))
            key = craft_service.recipe_cache_key("add", first.id, second.id)
            db.add(
                Recipe(
                    operation="add",
                    ingredient_a_id=key[1],
                    ingredient_b_id=key[2],
                    result_object_id=result.id,
                    failed=False,
                )
            )
            stamina_before = user.stamina
            ingredient_ids = [first.id, second.id]
            result_id = result.id
            db.commit()

        craft_service.recipe_cache.pop(key, None)
        monkeypatch.setattr(craft_service, "generate_craft_result", unexpected_generate)
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            response = asyncio.run(craft_service.craft_objects(db, user, ingredient_ids))

        assert response["success"] is True
        assert response["cached"] is True
        assert response["result"].id == result_id
        assert response["new_discovery"] is True
        with SessionLocal() as db:
            assert db.scalar(
                select(func.count(Recipe.id)).where(
                    Recipe.operation == key[0],
                    Recipe.ingredient_a_id == key[1],
                    Recipe.ingredient_b_id == key[2],
                )
            ) == 1
            assert db.scalar(
                select(func.count(PlayerDiscovery.id)).where(
                    PlayerDiscovery.user_id == user_id,
                    PlayerDiscovery.object_id == result_id,
                )
            ) == 1
            user = db.get(User, user_id)
            assert user is not None
            assert user.stamina == stamina_before - 1


def test_craft_llm_failure_returns_clear_error_without_recipe(monkeypatch, caplog):
    async def fail_generate(_a, _b, _operation="add", **_kwargs):
        raise RuntimeError("mock craft failure")

    with TestClient(app) as client:
        cookies = _register(client, "craft-error-user", "合成异常玩家")
        water = _object_named(client, cookies, "水")
        wind = _object_named(client, cookies, "风")
        pair = craft_service.normalize_pair(water["id"], wind["id"])
        craft_service.recipe_cache.pop(craft_service.recipe_cache_key("add", water["id"], wind["id"]), None)
        with SessionLocal() as db:
            db.query(Recipe).filter(
                Recipe.operation == "add",
                Recipe.ingredient_a_id == pair[0],
                Recipe.ingredient_b_id == pair[1],
            ).delete()
            db.commit()
        monkeypatch.setattr(craft_service, "generate_craft_result", fail_generate)

        with caplog.at_level(logging.ERROR, logger="herocraft"):
            response = client.post("/api/craft", json={"ingredient_ids": [water["id"], wind["id"]]}, cookies=cookies)
        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "合成生成暂时失败，请稍后重试"
        failure_logs = [record for record in caplog.records if '"event": "craft.generation_failed"' in record.message]
        assert len(failure_logs) == 1
        assert failure_logs[0].exc_info is None
        assert "Traceback" not in failure_logs[0].message
        payload = json.loads(failure_logs[0].message)
        assert payload["error_type"] == "RuntimeError"
        assert payload["failure_reason"] == "mock craft failure"
        with SessionLocal() as db:
            recipe = db.scalar(
                select(Recipe).where(Recipe.operation == "add", Recipe.ingredient_a_id == pair[0], Recipe.ingredient_b_id == pair[1])
            )
        assert recipe is None


def test_craft_llm_429_returns_ai_engine_busy_message(monkeypatch):
    async def fail_busy(_a, _b, _operation="add", **_kwargs):
        raise LLMProviderBusyError("upstream returned 429")

    with TestClient(app) as client:
        cookies = _register(client, "craft-busy-user", "合成繁忙玩家")
        water = _object_named(client, cookies, "水")
        wind = _object_named(client, cookies, "风")
        monkeypatch.setattr(craft_service, "generate_craft_result", fail_busy)

        response = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], wind["id"]]},
            cookies=cookies,
        )
        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "当前AI引擎忙，请稍后再试"


def test_craft_llm_failure_does_not_spend_stamina_or_plaza_attempt(monkeypatch):
    async def fail_generate(_a, _b, _operation="add", **_kwargs):
        raise RuntimeError("mock plaza craft timeout")

    monkeypatch.setattr(craft_service, "generate_craft_result", fail_generate)
    with TestClient(app) as client:
        alice = _register(client, "plaza-llm-fail-alice", "广场失败玩家")
        bob = _register(client, "plaza-llm-fail-bob", "广场展示玩家")
        alice_object_id = _grant_extra_objects("plaza-llm-fail-alice", 296, "广场失败材料")[0]
        bob_object_id = _grant_extra_objects("plaza-llm-fail-bob", 296, "广场展示材料")[0]
        display = client.put("/api/plaza/display", json={"object_id": bob_object_id}, cookies=bob)
        assert display.status_code == 200, display.text
        display_id = display.json()["my_display"]["id"]
        key = craft_service.recipe_cache_key("add", alice_object_id, bob_object_id)
        craft_service.recipe_cache.pop(key, None)
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "plaza-llm-fail-alice"))
            assert user is not None
            stamina_before = user.stamina
            permanent_before = user.permanent_stamina
            db.query(Recipe).filter(
                Recipe.operation == key[0], Recipe.ingredient_a_id == key[1], Recipe.ingredient_b_id == key[2]
            ).delete()
            db.commit()

        response = client.post(
            "/api/craft",
            json={
                "ingredient_sources": [
                    {"object_id": alice_object_id, "source": "owned"},
                    {"object_id": bob_object_id, "source": "plaza", "plaza_display_id": display_id},
                ]
            },
            cookies=alice,
        )
        assert response.status_code == 502, response.text
        assert client.get("/api/plaza/status", cookies=alice).json()["used_today"] == 0
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "plaza-llm-fail-alice"))
            assert user is not None
            assert user.stamina == stamina_before
            assert user.permanent_stamina == permanent_before
            use = db.scalar(select(PlazaCraftUse).where(PlazaCraftUse.user_id == user.id).order_by(PlazaCraftUse.id.desc()))
            assert use is not None
            assert use.result_status == "llm_error"


def test_craft_generation_timeout_does_not_write_recipe_or_spend_stamina(monkeypatch):
    async def slow_generate(_a, _b, _operation="add", **_kwargs):
        await asyncio.sleep(0.05)
        raise AssertionError("timed-out generation must be cancelled")

    monkeypatch.setattr(craft_service, "CRAFT_GENERATION_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(craft_service, "generate_craft_result", slow_generate)
    with TestClient(app) as client:
        cookies = _register(client, "craft-timeout-no-charge", "合成超时不扣费")
        water = _object_named(client, cookies, "水")
        wind = _object_named(client, cookies, "风")
        key = craft_service.recipe_cache_key("add", water["id"], wind["id"])
        craft_service.recipe_cache.pop(key, None)
        with SessionLocal() as db:
            db.query(Recipe).filter(
                Recipe.operation == key[0],
                Recipe.ingredient_a_id == key[1],
                Recipe.ingredient_b_id == key[2],
            ).delete()
            user = db.scalar(select(User).where(User.login == "craft-timeout-no-charge"))
            assert user is not None
            stamina_before = user.stamina
            permanent_before = user.permanent_stamina
            diamonds_before = user.diamonds
            db.commit()

        response = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], wind["id"]]},
            cookies=cookies,
        )
        assert response.status_code == 504, response.text
        assert response.json()["detail"] == "AI调用超时，本次不扣费，请稍后再试"

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "craft-timeout-no-charge"))
            assert user is not None
            assert user.stamina == stamina_before
            assert user.permanent_stamina == permanent_before
            assert user.diamonds == diamonds_before
            recipe = db.scalar(
                select(Recipe).where(
                    Recipe.operation == key[0],
                    Recipe.ingredient_a_id == key[1],
                    Recipe.ingredient_b_id == key[2],
                )
            )
            assert recipe is None


def test_craft_same_object_does_not_fail_when_releasing_connection(monkeypatch):
    async def fail_generate(_a, _b, _operation="add", **_kwargs):
        raise RuntimeError("same object generation stopped after release")

    with TestClient(app) as client:
        cookies = _register(client, "same-object-craft-user", "同物合成玩家")
        water = _object_named(client, cookies, "水")
        craft_service.recipe_cache.pop(craft_service.recipe_cache_key("add", water["id"], water["id"]), None)
        with SessionLocal() as db:
            db.query(Recipe).filter(
                Recipe.operation == "add",
                Recipe.ingredient_a_id == water["id"],
                Recipe.ingredient_b_id == water["id"],
            ).delete()
            db.commit()
        monkeypatch.setattr(craft_service, "generate_craft_result", fail_generate)

        response = client.post("/api/craft", json={"ingredient_ids": [water["id"], water["id"]]}, cookies=cookies)

        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "合成生成暂时失败，请稍后重试"


def test_ranked_payload_is_rejected_and_scene_battle_awards_wish_points(monkeypatch):
    async def attacker_wins(*_args, **_kwargs):
        result = _battle_result("attacker", "挑战方获胜并获得许愿值。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=10)

    monkeypatch.setattr(battle_service, "judge_battle", attacker_wins)
    with TestClient(app) as client:
        alice = _register(client, "alice-scene-battle", "场景战甲")
        bob = _register(client, "bob-scene-battle", "场景战乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        _force_match(monkeypatch, "bob-scene-battle")
        before = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert "elo_ratings" not in before

        ranked = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "ranked"},
            cookies=alice,
        )
        assert ranked.status_code == 400, ranked.text
        assert "竞技模式已下线" in ranked.json()["detail"]

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["mode"] == "solo"
        assert battle["battle_type"] == "casual"
        assert battle["scene_id"] == "casual"
        assert battle["scene"]["kind"] == "casual"
        assert battle["attacker_elo_before"] is None
        assert battle["attacker_elo_after"] is None
        assert battle["wish_points_awarded"] == 1
        assert battle["trophy"]["status"] == "not_applicable"
        after = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert after["battle_chances"] == before["battle_chances"] - 1
        assert after["wish_points"] == before["wish_points"] + 1
        assert "elo_ratings" not in after


def test_strict_scene_victory_copies_defender_object_as_trophy(monkeypatch):
    from backend.app.routers import loadouts as loadouts_router
    from backend.app.services.llm import LLMLoadoutReviewResult

    async def approve_review(_scene, _snapshot, **_kwargs):
        result = LLMLoadoutReviewResult(approved=True, reason="测试审核通过。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def attacker_wins(*_args, **_kwargs):
        result = _battle_result("attacker", "挑战方在严格场景中获胜。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=10)

    monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", approve_review)
    monkeypatch.setattr(battle_service, "judge_battle", attacker_wins)

    with TestClient(app) as client:
        attacker_login = f"strict-trophy-attacker-{_unique_label()}"
        defender_login = f"strict-trophy-defender-{_unique_label()}"
        attacker = _register(client, attacker_login, "战利品甲")
        defender = _register(client, defender_login, "战利品乙")
        _prepare_solo_loadout(client, attacker)
        _prepare_solo_loadout(client, defender)
        scene_id = "three_kingdoms_early"
        for cookies in (attacker, defender):
            character = _object_named(client, cookies, "人")
            saved = client.put(
                "/api/loadouts/solo",
                json={"scene_id": scene_id, "members": [{"character_id": character["id"], "equipment_ids": []}]},
                cookies=cookies,
            )
            assert saved.status_code == 200, saved.text
        trophy_id = _grant_named_object(defender_login, f"严格场景战利品{_unique_label()}")
        _force_match(monkeypatch, defender_login)

        battle = client.post("/api/battles/match", json={"mode": "solo", "scene_id": scene_id}, cookies=attacker)
        assert battle.status_code == 200, battle.text
        body = battle.json()
        assert body["scene_id"] == scene_id
        assert body["winner_user_id"] == body["attacker_id"]
        assert body["wish_points_awarded"] == 1
        assert body["trophy"]["status"] == "granted"
        assert body["trophy"]["object"]["id"] == trophy_id

        with SessionLocal() as db:
            attacker_user = db.scalar(select(User).where(User.login == attacker_login))
            assert attacker_user is not None
            assert has_object(db, attacker_user.id, trophy_id)
            discovery = db.scalar(
                select(PlayerDiscovery).where(
                    PlayerDiscovery.user_id == attacker_user.id,
                    PlayerDiscovery.object_id == trophy_id,
                )
            )
            assert discovery is not None
            assert discovery.method == "battle_trophy"


def test_strict_scene_loadout_review_saves_per_scene_and_rejects_failure(monkeypatch):
    from backend.app.routers import loadouts as loadouts_router
    from backend.app.services.llm import LLMLoadoutReviewResult

    captured_review: dict[str, dict] = {}

    async def approve_review(_scene, snapshot, **_kwargs):
        captured_review["snapshot"] = snapshot
        result = LLMLoadoutReviewResult(approved=True, reason="测试审核通过。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def reject_review(_scene, _snapshot, **_kwargs):
        result = LLMLoadoutReviewResult(approved=False, reason="测试拒绝：装备不符合该场景。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def fail_review(_scene, _snapshot, **_kwargs):
        raise RuntimeError("mock review failure")

    with TestClient(app) as client:
        cookies = _register(client, "strict-loadout-user", "严格阵容")
        _prepare_solo_loadout(client, cookies)
        character = _object_named(client, cookies, "人")
        equipment = _object_named(client, cookies, "剑")
        payload = {
            "scene_id": "pacific_1943",
            "members": [{"character_id": character["id"], "equipment_ids": [equipment["id"]]}],
        }
        monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", approve_review)
        saved = client.put("/api/loadouts/solo", json=payload, cookies=cookies)
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["scene_id"] == "pacific_1943"
        assert body["review_status"] == "approved"
        review_equipment = captured_review["snapshot"]["members"][0]["equipment"][0]
        for key in (
            "background",
            "inferred_background",
            "battle_pool",
            "effect_limited_by_background",
            "effectiveness_hint",
            "usability_note",
            "requires_operator_judgment",
        ):
            assert key not in review_equipment
        assert review_equipment["name"] == "剑"
        assert review_equipment["description"]
        assert review_equipment["specialty"]
        assert review_equipment["weakness"]
        assert captured_review["snapshot"]["members"][0]["character"]["background"]

        rows = client.get("/api/loadouts", cookies=cookies)
        assert rows.status_code == 200, rows.text
        scene_modes = {(item["scene_id"], item["mode"]) for item in rows.json()}
        assert ("casual", "solo") in scene_modes
        assert ("pacific_1943", "solo") in scene_modes

        monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", reject_review)
        rejected = client.put(
            "/api/loadouts/solo",
            json={**payload, "scene_id": "europe_1944_summer"},
            cookies=cookies,
        )
        assert rejected.status_code == 400, rejected.text
        assert "不符合该场景" in rejected.json()["detail"]

        monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", fail_review)
        failed = client.put(
            "/api/loadouts/solo",
            json={**payload, "scene_id": "three_kingdoms_early"},
            cookies=cookies,
        )
        assert failed.status_code == 502, failed.text
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "strict-loadout-user"))
            assert user is not None
            assert (
                db.scalar(
                    select(Loadout).where(
                        Loadout.user_id == user.id,
                        Loadout.mode == "solo",
                        Loadout.scene_id == "three_kingdoms_early",
                    )
                )
                is None
            )


def test_delete_loadout_removes_defender_from_scene_matching():
    with TestClient(app) as client:
        label = _unique_label()
        attacker_login = f"clear-loadout-attacker-{label}"
        defender_login = f"clear-loadout-defender-{label}"
        attacker = _register(client, attacker_login, f"清阵挑战者{label}")
        defender = _register(client, defender_login, f"清阵防守者{label}")
        _prepare_solo_loadout(client, attacker)
        _prepare_solo_loadout(client, defender)
        defender_id = _befriend(client, attacker, defender)
        _keep_only_solo_loadouts(attacker_login, defender_login)

        before_chances = _current_user(client, attacker)["battle_chances"]
        cleared = client.delete("/api/loadouts/solo/casual", cookies=defender)
        assert cleared.status_code == 200, cleared.text
        assert cleared.json() == {"mode": "solo", "scene_id": "casual", "deleted": True}

        repeated = client.delete("/api/loadouts/solo/casual", cookies=defender)
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["deleted"] is False

        rows = client.get("/api/loadouts", cookies=defender)
        assert rows.status_code == 200, rows.text
        casual_solo = next(
            item for item in rows.json() if item["mode"] == "solo" and item["scene_id"] == "casual"
        )
        assert casual_solo["members"] == []

        unmatched = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=attacker,
        )
        assert unmatched.status_code == 404, unmatched.text
        friend_challenge = client.post(
            "/api/battles/friend",
            json={"friend_id": defender_id, "mode": "solo", "scene_id": "casual"},
            cookies=attacker,
        )
        assert friend_challenge.status_code == 400, friend_challenge.text
        assert friend_challenge.json()["detail"] == "好友尚未设置该场景阵容"
        assert _current_user(client, attacker)["battle_chances"] == before_chances

        with SessionLocal() as db:
            attacker_user = db.scalar(select(User).where(User.login == attacker_login))
            defender_user = db.scalar(select(User).where(User.login == defender_login))
            assert attacker_user is not None
            assert defender_user is not None
            assert db.scalar(
                select(Loadout).where(
                    Loadout.user_id == attacker_user.id,
                    Loadout.mode == "solo",
                    Loadout.scene_id == "casual",
                )
            ) is not None
            assert db.scalar(
                select(Loadout).where(
                    Loadout.user_id == defender_user.id,
                    Loadout.mode == "solo",
                    Loadout.scene_id == "casual",
                )
            ) is None


def test_strict_scene_loadout_enriches_only_missing_equipment(monkeypatch):
    from backend.app.routers import loadouts as loadouts_router
    from backend.app.services.llm import LLMLoadoutReviewResult

    requested_ids: list[list[int]] = []

    async def enrich_missing_equipment(objects, **_kwargs):
        requested_ids.append([int(obj.id) for obj in objects])
        result = LLMEquipmentEnrichmentResult(
            items=[
                {
                    "id": int(obj.id),
                    "background": "历史",
                    "specialty": "阵地防护与火力支援",
                    "weakness": "机动缓慢且依赖维护",
                }
                for obj in objects
            ]
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def approve_review(_scene, _snapshot, **_kwargs):
        result = LLMLoadoutReviewResult(approved=True, reason="测试通过：装备符合该场景。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(loadouts_router, "generate_equipment_enrichment", enrich_missing_equipment)
    monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", approve_review)

    label = _unique_label()
    login = f"strict-mixed-equipment-{label}"
    with TestClient(app) as client:
        cookies = _register(client, login, f"混合装备{label}")
        _prepare_solo_loadout(client, cookies)
        character = _object_named(client, cookies, "人")
        sword = _object_named(client, cookies, "剑")

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == login))
            assert user is not None
            legacy_equipment = object_catalog.create_game_object(
                db,
                name=f"旧式场景装备{label}",
                emoji="🛡️",
                type="equipment",
                description="旧数据中的测试装备，缺少背景、特长和弱点。",
            )
            assert set_object(db, user.id, legacy_equipment.id)
            db.add(PlayerDiscovery(user_id=user.id, object_id=legacy_equipment.id, method="test"))
            db.commit()
            legacy_equipment_id = legacy_equipment.id

        response = client.put(
            "/api/loadouts/solo",
            json={
                "scene_id": "pacific_1943",
                "members": [{"character_id": character["id"], "equipment_ids": [sword["id"], legacy_equipment_id]}],
            },
            cookies=cookies,
        )
        assert response.status_code == 200, response.text
        assert requested_ids == [[legacy_equipment_id]]

        with SessionLocal() as db:
            equipment = db.get(GameObject, legacy_equipment_id)
            assert equipment is not None
            assert equipment.background == "历史"
            assert equipment.specialty == "阵地防护与火力支援"
            assert equipment.weakness == "机动缓慢且依赖维护"


def test_battle_corrects_misclassified_creature_before_matching():
    with TestClient(app) as client:
        alice = _register(client, "correct-bg-alice", "纠偏甲")
        bob = _register(client, "correct-bg-bob", "纠偏乙")
        alice_character_id = _prepare_custom_solo_loadout(
            client,
            alice,
            "correct-bg-alice",
            name="虚空终焉龙" + _unique_label(),
            background="现实",
            description="来自虚空的终焉巨龙。",
            specialty="虚空吞噬",
            weakness="光明秩序",
        )
        bob_character_id = _prepare_custom_solo_loadout(
            client,
            bob,
            "correct-bg-bob",
            name="火种机甲龙" + _unique_label(),
            background="幻想",
            description="幻想世界中的机甲巨龙。",
            specialty="火种合体",
            weakness="核心过热",
        )

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["background_pool"] == "幻想"
        assert battle["environment"]
        assert battle["weather"]
        assert battle["attacker_elo_before"] is None
        assert battle["attacker_elo_after"] is None
        with SessionLocal() as db:
            alice_character = db.get(GameObject, alice_character_id)
            bob_character = db.get(GameObject, bob_character_id)
            assert alice_character is not None
            assert bob_character is not None
            assert alice_character.background == "幻想"
            assert bob_character.background == "幻想"
            audit = db.scalar(
                select(AdminAudit).where(
                    AdminAudit.action == battle_service.BATTLE_BACKGROUND_CORRECTION_ACTION,
                    AdminAudit.target == f"object:{alice_character_id}",
                )
            )
            assert audit is not None


def test_scene_matchmaking_allows_repeat_opponents_without_ranked_cooldown():
    with TestClient(app) as client:
        alice = _register(client, "scene-repeat-alice", "复战甲")
        bob = _register(client, "scene-repeat-bob", "复战乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        _keep_only_solo_loadouts("scene-repeat-alice", "scene-repeat-bob")
        first = client.post("/api/battles/match", json={"mode": "solo", "scene_id": "casual"}, cookies=alice)
        assert first.status_code == 200, first.text
        second = client.post("/api/battles/match", json={"mode": "solo", "scene_id": "casual"}, cookies=alice)
        assert second.status_code == 200, second.text


def test_scene_draw_records_nullable_winner_without_wish_reward(monkeypatch):
    async def draw_judge(*_args, **_kwargs):
        result = _battle_result("draw", "双方难分胜负。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=10)

    monkeypatch.setattr(battle_service, "judge_battle", draw_judge)
    with TestClient(app) as client:
        alice = _register(client, "draw-alice", "平战甲")
        bob = _register(client, "draw-bob", "平战乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        _force_match(monkeypatch, "draw-bob")
        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "draw-alice"))
            defender = db.scalar(select(User).where(User.login == "draw-bob"))
            assert attacker is not None
            assert defender is not None
            attacker.solo_reality_elo = 900
            defender.solo_reality_elo = 1100
            db.commit()

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["winner_user_id"] is None
        assert battle["trophy"]["status"] == "not_applicable"
        assert battle["attacker_elo_before"] is None
        assert battle["defender_elo_before"] is None
        assert battle["wish_points_awarded"] == 0

        messages = client.get("/api/messages", cookies=alice).json()
        battle_message = next(item for item in messages if item["related_battle_id"] == battle["id"])
        assert "结果：平局" in battle_message["body"]
        with SessionLocal() as db:
            row = db.get(Battle, battle["id"])
            assert row is not None
            assert row.winner_user_id is None


def test_scene_leaderboard_counts_match_wins_and_skips_friend(monkeypatch):
    async def attacker_wins(*_args, **_kwargs):
        result = _battle_result("attacker", "挑战方取胜。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=9)

    monkeypatch.setattr(battle_service, "judge_battle", attacker_wins)
    with TestClient(app) as client:
        alice = _register(client, "scene-board-alice", "场榜甲")
        bob = _register(client, "scene-board-bob", "场榜乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        scene_id = "cold_war_cuba_1962"
        character = _object_named(client, alice, "人")
        equipment = _object_named(client, alice, "剑")
        bob_character = _object_named(client, bob, "人")
        bob_equipment = _object_named(client, bob, "剑")
        for cookies, char, equip in ((alice, character, equipment), (bob, bob_character, bob_equipment)):
            saved = client.put(
                "/api/loadouts/solo",
                json={"scene_id": scene_id, "members": [{"character_id": char["id"], "equipment_ids": [equip["id"]]}]},
                cookies=cookies,
            )
            assert saved.status_code == 200, saved.text
        _force_match(monkeypatch, "scene-board-bob")
        first = client.post("/api/battles/match", json={"mode": "solo", "scene_id": scene_id}, cookies=alice)
        second = client.post("/api/battles/match", json={"mode": "solo", "scene_id": scene_id}, cookies=alice)
        assert first.status_code == 200, first.text
        assert second.status_code == 200, second.text
        friend_id = _befriend(client, alice, bob)
        friend = client.post("/api/battles/friend", json={"friend_id": friend_id, "mode": "solo", "scene_id": scene_id}, cookies=alice)
        assert friend.status_code == 200, friend.text

        from backend.app.services.scene_leaderboard import refresh_scene_leaderboard

        with SessionLocal() as db:
            refresh_scene_leaderboard(db, scene_id)
            db.commit()
        board = client.get(f"/api/battle-scenes/{scene_id}/leaderboard", cookies=alice)
        assert board.status_code == 200, board.text
        entry = next(item for item in board.json()["entries"] if item["nickname"] == "场榜甲")
        assert entry["wins"] == 2
        assert board.json()["current_player"]["wins"] == 2


def test_casual_battle_audits_llm_and_hides_legacy_elo():
    with TestClient(app) as client:
        alice = _register(client, "casual-alice", "休闲甲")
        bob = _register(client, "casual-bob", "休闲乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        _keep_only_solo_loadouts("casual-alice", "casual-bob")
        before = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert "elo_ratings" not in before

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["attacker_elo_before"] is None
        assert battle["attacker_elo_after"] is None
        assert battle["llm_raw_response"]
        assert isinstance(battle["llm_latency_ms"], int)
        equipment_snapshot = battle["attacker_snapshot"]["members"][0]["equipment"][0]
        assert equipment_snapshot["inferred_background"] in {"现实", "历史", "幻想", "神话"}
        assert equipment_snapshot["battle_pool"] in {"现实", "历史", "幻想", "神话"}
        assert "usability_note" in equipment_snapshot
        history = client.get("/api/battles/mine", cookies=alice)
        assert history.status_code == 200, history.text
        history_item = history.json()[0]
        assert history_item["attacker_nickname"] == "休闲甲"
        assert history_item["defender_nickname"] == "休闲乙"
        assert history_item["created_at"] == battle["created_at"]
        after = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert "elo_ratings" not in after

        with SessionLocal() as db:
            row = db.get(Battle, battle["id"])
            assert row is not None
            assert row.llm_raw_response == battle["llm_raw_response"]
            assert row.llm_latency_ms == battle["llm_latency_ms"]


def test_battle_preflight_enriches_legacy_equipment_before_snapshot(monkeypatch):
    with TestClient(app) as client:
        alice = _register(client, "legacy-equip-alice", "旧装甲")
        bob = _register(client, "legacy-equip-bob", "旧装乙")
        alice_equipment_id = _prepare_solo_loadout_with_legacy_equipment(client, alice, "legacy-equip-alice", "旧式测试盾甲")
        _prepare_solo_loadout(client, bob)
        _force_match(monkeypatch, "legacy-equip-bob")

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        equipment_snapshot = battle["attacker_snapshot"]["members"][0]["equipment"][0]
        assert equipment_snapshot["id"] == alice_equipment_id
        assert equipment_snapshot["background"] in {"现实", "历史", "幻想", "神话"}
        assert equipment_snapshot["specialty"]
        assert equipment_snapshot["weakness"]

        with SessionLocal() as db:
            equipment = db.get(GameObject, alice_equipment_id)
            assert equipment is not None
            assert equipment.background in {"现实", "历史", "幻想", "神话"}
            assert equipment.specialty
            assert equipment.weakness
            audit = db.scalar(
                select(AdminAudit).where(
                    AdminAudit.action == equipment_enrichment_service.EQUIPMENT_ENRICHMENT_AUDIT_ACTION,
                    AdminAudit.target == f"object:{alice_equipment_id}",
                )
            )
            assert audit is not None


def test_battle_snapshot_reinfers_mislabeled_historical_fantasy_equipment(monkeypatch):
    label = _unique_label()
    with TestClient(app) as client:
        alice = _register(client, f"mislabeled-fantasy-alice-{label}", f"错装甲{label}")
        bob = _register(client, f"mislabeled-fantasy-bob-{label}", f"错装乙{label}")
        with SessionLocal() as db:
            alice_user = db.scalar(select(User).where(User.login == f"mislabeled-fantasy-alice-{label}"))
            bob_user = db.scalar(select(User).where(User.login == f"mislabeled-fantasy-bob-{label}"))
            assert alice_user is not None
            assert bob_user is not None
            alice_character = object_catalog.create_game_object(
                db,
                name=f"历史测试兵甲{label}",
                emoji="🧑",
                type="creature",
                description="历史记录中的普通士兵。",
                character_summary="历史士兵",
                background="历史",
                specialty="队列战斗",
                weakness="受装备和补给限制",
            )
            bob_character = object_catalog.create_game_object(
                db,
                name=f"历史测试兵乙{label}",
                emoji="🧑",
                type="creature",
                description="历史记录中的普通士兵。",
                character_summary="历史士兵",
                background="历史",
                specialty="防守阵地",
                weakness="受装备和补给限制",
            )
            equipment = object_catalog.create_game_object(
                db,
                name=f"错标历史魔法杖{label}",
                emoji="🪄",
                type="equipment",
                description="释放魔法的法杖。",
                background="历史",
                specialty="释放魔法",
                weakness="需要魔力适配",
            )
            for user, obj in (
                (alice_user, alice_character),
                (alice_user, equipment),
                (bob_user, bob_character),
            ):
                assert set_object(db, user.id, obj.id)
                db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method="test"))
            db.commit()
            alice_character_id = alice_character.id
            bob_character_id = bob_character.id
            equipment_id = equipment.id

        response = client.put(
            "/api/loadouts/solo",
            json={"members": [{"character_id": alice_character_id, "equipment_ids": [equipment_id]}]},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        response = client.put(
            "/api/loadouts/solo",
            json={"members": [{"character_id": bob_character_id, "equipment_ids": []}]},
            cookies=bob,
        )
        assert response.status_code == 200, response.text
        _force_match(monkeypatch, f"mislabeled-fantasy-bob-{label}")

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        equipment_snapshot = battle["attacker_snapshot"]["members"][0]["equipment"][0]
        assert battle["background_pool"] == "历史"
        assert equipment_snapshot["background"] == "历史"
        assert equipment_snapshot["inferred_background"] == "幻想"
        assert equipment_snapshot["effect_limited_by_background"] is True
        assert equipment_snapshot["effectiveness_hint"] == "limited"


def test_battle_preflight_equipment_enrichment_failure_does_not_spend_or_record(monkeypatch):
    async def fail_enrichment(_objects, **_kwargs):
        raise RuntimeError("mock enrichment failure")

    monkeypatch.setattr(battle_service, "generate_equipment_enrichment", fail_enrichment)
    with TestClient(app) as client:
        alice = _register(client, "legacy-fail-alice", "旧装失败甲")
        bob = _register(client, "legacy-fail-bob", "旧装失败乙")
        _prepare_solo_loadout_with_legacy_equipment(client, alice, "legacy-fail-alice", "失败旧装备")
        _prepare_solo_loadout(client, bob)
        _force_match(monkeypatch, "legacy-fail-bob")
        before = client.get("/api/auth/me", cookies=alice).json()["user"]

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=alice,
        )
        assert response.status_code == 502, response.text
        assert "装备词条补齐" in response.json()["detail"]
        after = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert after["battle_chances"] == before["battle_chances"]

        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "legacy-fail-alice"))
            assert attacker is not None
            battle_count = db.scalar(select(func.count(Battle.id)).where(Battle.attacker_id == attacker.id))
            assert battle_count == 0


def test_battle_accepts_500_char_summary(monkeypatch):
    async def long_judge(*_args, **_kwargs):
        result = _battle_result("attacker", "长" * 500)
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=8)

    monkeypatch.setattr(battle_service, "judge_battle", long_judge)
    with TestClient(app) as client:
        alice = _register(client, "long-battle-alice", "长战甲")
        bob = _register(client, "long-battle-bob", "长战乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert len(battle["summary"]) == 500
        detail = client.get(f"/api/battles/{battle['id']}", cookies=alice)
        assert detail.status_code == 200, detail.text
        assert detail.json()["summary"] == "长" * 500


def test_battle_llm_failure_rolls_back_chance(monkeypatch):
    async def fail_judge(*_args, **_kwargs):
        raise RuntimeError("mock battle failure")

    with TestClient(app) as client:
        alice = _register(client, "fail-battle-alice", "失败甲")
        bob = _register(client, "fail-battle-bob", "失败乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        before = client.get("/api/auth/me", cookies=alice).json()["user"]
        monkeypatch.setattr(battle_service, "judge_battle", fail_judge)

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "战斗判定暂时失败，请稍后重试"
        after = client.get("/api/auth/me", cookies=alice).json()["user"]
        assert after["battle_chances"] == before["battle_chances"]
        assert client.get("/api/battles/mine", cookies=alice).json() == []


def test_battle_llm_429_returns_ai_engine_busy_message(monkeypatch):
    async def fail_busy(*_args, **_kwargs):
        raise LLMProviderBusyError("upstream returned 429")

    with TestClient(app) as client:
        alice = _register(client, "busy-battle-alice", "战斗繁忙甲")
        bob = _register(client, "busy-battle-bob", "战斗繁忙乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        monkeypatch.setattr(battle_service, "judge_battle", fail_busy)

        response = client.post(
            "/api/battles/match",
            json={"mode": "solo", "scene_id": "casual"},
            cookies=alice,
        )
        assert response.status_code == 502, response.text
        assert response.json()["detail"] == "当前AI引擎忙，请稍后再试"


def test_battle_rejects_missing_loadout_and_no_chances():
    with TestClient(app) as client:
        no_loadout = _register(client, "no-loadout-player", "无阵容玩家")
        defender = _register(client, "no-chance-defender", "次数防守")
        _prepare_solo_loadout(client, defender)

        missing = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=no_loadout,
        )
        assert missing.status_code == 400, missing.text
        assert missing.json()["detail"] == "请先设置出战阵容"

        attacker = _register(client, "no-chance-attacker", "无次数玩家")
        _prepare_solo_loadout(client, attacker)
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "no-chance-attacker"))
            assert user is not None
            user.battle_chances = 0
            db.commit()

        exhausted = client.post(
            "/api/battles/match",
            json={"mode": "solo", "battle_type": "casual"},
            cookies=attacker,
        )
        assert exhausted.status_code == 400, exhausted.text
        assert exhausted.json()["detail"] == "今日对战次数已用完"
        assert client.get("/api/battles/mine", cookies=attacker).json() == []


def test_casual_matchmaking_ignores_legacy_elo_distance(monkeypatch):
    with TestClient(app) as client:
        attacker_cookies = _register(client, "match-range-attacker", "匹配范围甲")
        close_cookies = _register(client, "match-range-close", "匹配范围近")
        far_cookies = _register(client, "match-range-far", "匹配范围远")
        _prepare_solo_loadout(client, attacker_cookies)
        _prepare_solo_loadout(client, close_cookies)
        _prepare_solo_loadout(client, far_cookies)

        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "match-range-attacker"))
            close = db.scalar(select(User).where(User.login == "match-range-close"))
            far = db.scalar(select(User).where(User.login == "match-range-far"))
            assert attacker is not None
            assert close is not None
            assert far is not None
            attacker.solo_reality_elo = 2500
            close.solo_reality_elo = 2580
            far.solo_reality_elo = 2800
            db.commit()

            attacker_loadout = db.scalar(select(battle_service.Loadout).where(battle_service.Loadout.user_id == attacker.id, battle_service.Loadout.mode == "solo"))
            assert attacker_loadout is not None
            monkeypatch.setattr(battle_service.random, "choice", lambda rows: rows[-1])
            defender, _ = battle_service.find_match(db, attacker, "solo", attacker_loadout, battle_type="casual")
            assert defender.id == far.id


def test_concurrent_battles_from_same_attacker_only_spend_available_chance(monkeypatch):
    async def slow_judge(_attacker, _defender, **_kwargs):
        await asyncio.sleep(0.05)
        result = _battle_result("attacker", "并发战斗测试完成。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=25)

    with TestClient(app) as client:
        attacker_cookies = _register(client, "battle-race-attacker", "并发战斗甲")
        defender_cookies = _register(client, "battle-race-defender", "并发战斗乙")
        _prepare_solo_loadout(client, attacker_cookies)
        _prepare_solo_loadout(client, defender_cookies)
        attacker_id = client.get("/api/auth/me", cookies=attacker_cookies).json()["user"]["id"]
        with SessionLocal() as db:
            attacker = db.get(User, attacker_id)
            assert attacker is not None
            attacker.battle_chances = 1
            db.commit()

        monkeypatch.setattr(battle_service, "judge_battle", slow_judge)

        async def run_once() -> str | int:
            with SessionLocal() as db:
                attacker = db.get(User, attacker_id)
                assert attacker is not None
                try:
                    await battle_service.run_battle_transaction(db, attacker, "solo", "casual")
                    return "ok"
                except HTTPException as exc:
                    return exc.status_code

        async def run_pair():
            return await asyncio.gather(run_once(), run_once())

        results = asyncio.run(run_pair())
        assert sorted(results, key=str) == [400, "ok"]
        with SessionLocal() as db:
            attacker = db.get(User, attacker_id)
            assert attacker is not None
            battle_count = db.scalar(select(func.count(Battle.id)).where(Battle.attacker_id == attacker_id))
            assert attacker.battle_chances == 0
            assert battle_count == 1


def test_old_elo_leaderboard_and_season_routes_are_inactive():
    with TestClient(app) as client:
        player = _register(client, "season-player", "赛季玩家")
        admin = _register(client, "season-admin", "赛季管理员")
        _make_admin("season-admin")

        snapshot = client.get("/api/leaderboard/solo/snapshot", cookies=player)
        assert snapshot.status_code == 404

        refresh = client.post("/api/admin/leaderboard/solo/refresh", cookies=admin)
        assert refresh.status_code == 404

        standings = client.get("/api/seasons/standings?month=1999-01&mode=solo&background=现实")
        assert standings.status_code == 404


def test_background_maintenance_jobs_refresh_operational_state():
    with TestClient(app) as client:
        _register(client, "jobs-player", "任务玩家")

        refresh_scene_leaderboards_job()
        consistency_check_job()

        metrics = metrics_snapshot()
        assert metrics["counters"].get("tasks.scene_leaderboard_refresh.success", 0) >= 1
        assert metrics["counters"].get("tasks.consistency_check.success", 0) >= 1


def test_admin_recipe_management_updates_cache_and_requires_admin():
    with TestClient(app) as client:
        player = _register(client, "admin-recipe-player", "配方玩家")
        admin = _register(client, "admin-recipe-admin", "配方管理员")
        _make_admin("admin-recipe-admin")

        crafted = _craft(client, player, "火", "风")
        assert crafted["result"]["name"] == "烟"

        forbidden = client.get("/api/admin/recipes", cookies=player)
        assert forbidden.status_code == 403

        path_forbidden = client.get(f"/api/admin/objects/{crafted['result']['id']}/craft-path", cookies=player)
        assert path_forbidden.status_code == 403

        missing_path = client.get("/api/admin/objects/999999999/craft-path", cookies=admin)
        assert missing_path.status_code == 404

        reachable_path = client.get(f"/api/admin/objects/{crafted['result']['id']}/craft-path", cookies=admin)
        assert reachable_path.status_code == 200, reachable_path.text
        reachable_body = reachable_path.json()
        assert reachable_body["target"]["name"] == "烟"
        assert reachable_body["reachable"] is True
        assert reachable_body["elapsed_ms"] >= 0
        assert reachable_body["tree_step_count"] == 1
        assert reachable_body["unique_step_count"] == 1
        assert reachable_body["steps"][0]["operation"] == "add"
        assert reachable_body["tree"]["recipe_id"] == reachable_body["steps"][0]["recipe_id"]

        with SessionLocal() as db:
            unreachable = GameObject(name=f"不可达物-{_unique_label()}", emoji="🧭", type="item", description="用于路径分析测试。")
            db.add(unreachable)
            db.commit()
            unreachable_id = unreachable.id
        unreachable_path = client.get(f"/api/admin/objects/{unreachable_id}/craft-path", cookies=admin)
        assert unreachable_path.status_code == 200, unreachable_path.text
        assert unreachable_path.json()["reachable"] is False
        assert unreachable_path.json()["steps"] == []
        assert unreachable_path.json()["tree"] is None

        listing = client.get("/api/admin/recipes?q=烟", cookies=admin)
        assert listing.status_code == 200, listing.text
        recipe = listing.json()["items"][0]
        recipe_id = recipe["id"]
        assert recipe["llm_raw_response"]

        failed = client.patch(
            f"/api/admin/recipes/{recipe_id}",
            json={"failed": True, "failure_reason": "管理員測試失敗"},
            cookies=admin,
        )
        assert failed.status_code == 200, failed.text
        assert failed.json()["failed"] is True
        assert failed.json()["failure_reason"] == "管理员测试失败"

        english_failed = client.patch(
            f"/api/admin/recipes/{recipe_id}",
            json={"failed": True, "failure_reason": "manual failed reason"},
            cookies=admin,
        )
        assert english_failed.status_code == 400, english_failed.text
        assert english_failed.json()["detail"] == "失败原因必须使用简体中文"

        fire = _object_named(client, player, "火")
        wind = _object_named(client, player, "风")
        recraft = client.post("/api/craft", json={"ingredient_ids": [fire["id"], wind["id"]]}, cookies=player)
        assert recraft.status_code == 200, recraft.text
        assert recraft.json()["success"] is False
        assert recraft.json()["failure_reason"] == "管理员测试失败"

        regenerated = client.post(f"/api/admin/recipes/{recipe_id}/regenerate", cookies=admin)
        assert regenerated.status_code == 200, regenerated.text
        assert regenerated.json()["recipe"]["failed"] is False
        assert regenerated.json()["recipe"]["result"]["name"] == "烟"

        restored = client.post("/api/craft", json={"ingredient_ids": [fire["id"], wind["id"]]}, cookies=player)
        assert restored.status_code == 200, restored.text
        assert restored.json()["success"] is True
        assert restored.json()["result"]["name"] == "烟"

        water = _object_named(client, player, "水")
        manual = client.post(
            "/api/admin/recipes",
            json={
                "operation": "subtract",
                "ingredient_a_id": water["id"],
                "ingredient_b_id": fire["id"],
                "result_object_id": wind["id"],
            },
            cookies=admin,
        )
        assert manual.status_code == 200, manual.text
        assert manual.json()["operation"] == "subtract"
        assert manual.json()["result"]["id"] == wind["id"]
        key = recipe_cache_key("subtract", water["id"], fire["id"])
        assert recipe_cache_snapshot()[key].result_object_id == wind["id"]
        duplicate = client.post(
            "/api/admin/recipes",
            json={
                "operation": "subtract",
                "ingredient_a_id": water["id"],
                "ingredient_b_id": fire["id"],
                "result_object_id": wind["id"],
            },
            cookies=admin,
        )
        assert duplicate.status_code == 409

        failed_manual = client.post(
            "/api/admin/recipes",
            json={
                "operation": "subtract",
                "ingredient_a_id": fire["id"],
                "ingredient_b_id": water["id"],
                "failed": True,
                "failure_reason": "管理员手动标记失败",
            },
            cookies=admin,
        )
        assert failed_manual.status_code == 200, failed_manual.text
        assert failed_manual.json()["failed"] is True


def test_easter_egg_objects_require_manual_recipe_or_admin_grant(monkeypatch):
    with TestClient(app) as client:
        player = _register(client, "egg-player", "彩蛋玩家")
        admin = _register(client, "egg-admin", "彩蛋管理员")
        _make_admin("egg-admin")
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "egg-player"))
            assert user is not None
            egg = object_catalog.create_game_object(
                db,
                name=f"秘密钟{_unique_label()}",
                emoji="🔔",
                type="item",
                description="测试彩蛋对象。",
                source=EASTER_EGG_SOURCE,
                source_key=f"easter_egg:test-{_unique_label()}",
            )
            assert set_object(db, user.id, egg.id)
            db.add(PlayerDiscovery(user_id=user.id, object_id=egg.id, method="test"))
            db.commit()
            egg_id = egg.id

        fire = _object_named(client, player, "火")
        called = False

        async def fail_if_called(*_args, **_kwargs):
            nonlocal called
            called = True
            raise AssertionError("LLM should not be called for unopened easter egg recipes")

        monkeypatch.setattr(craft_service, "generate_craft_result", fail_if_called)
        blocked = client.post("/api/craft", json={"ingredient_ids": [egg_id, fire["id"]]}, cookies=player)
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["success"] is False
        assert blocked.json()["failure_reason"] == EASTER_EGG_UNOPENED_REASON
        assert called is False

        with SessionLocal() as db:
            recipe = db.scalar(select(Recipe).where(Recipe.ingredient_a_id == min(egg_id, fire["id"]), Recipe.ingredient_b_id == max(egg_id, fire["id"])))
            assert recipe is not None
            assert recipe.failed is True
            recipe_id = recipe.id

        water = _object_named(client, player, "水")
        manual = client.patch(
            f"/api/admin/recipes/{recipe_id}",
            json={"result_object_id": water["id"]},
            cookies=admin,
        )
        assert manual.status_code == 200, manual.text
        assert manual.json()["failed"] is False
        opened = client.post("/api/craft", json={"ingredient_ids": [egg_id, fire["id"]]}, cookies=player)
        assert opened.status_code == 200, opened.text
        assert opened.json()["success"] is True
        assert opened.json()["result"]["id"] == water["id"]


def test_redemption_code_management_and_redeem_failures():
    with TestClient(app) as client:
        player = _register(client, "redeem-player", "兑换玩家")
        admin = _register(client, "redeem-admin", "兑换管理员")
        _make_admin("redeem-admin")

        created = client.post(
            "/api/admin/codes/batches",
            json={
                "batch": "redeem-batch",
                "count": 2,
                "reward_diamonds": 4000,
                "note": "测试批次",
            },
            cookies=admin,
        )
        assert created.status_code == 200, created.text
        first_code = created.json()["codes"][0]

        batches = client.get("/api/admin/codes/batches", cookies=admin)
        assert batches.status_code == 200, batches.text
        assert any(row["batch"] == "redeem-batch" and row["note"] == "测试批次" for row in batches.json())

        listing = client.get("/api/admin/codes?batch=redeem-batch&status=available", cookies=admin)
        assert listing.status_code == 200, listing.text
        assert listing.json()["total"] == 2
        first_id = listing.json()["items"][0]["id"]

        disabled = client.patch(f"/api/admin/codes/{first_id}", json={"disabled": True}, cookies=admin)
        assert disabled.status_code == 200, disabled.text
        blocked = client.post("/api/codes/redeem", json={"code": disabled.json()["code"]}, cookies=player)
        assert blocked.status_code == 404

        active_code = next(item for item in listing.json()["items"] if item["id"] != first_id)["code"]
        before_redeem = client.get("/api/auth/me", cookies=player).json()["user"]
        redeemed = client.post("/api/codes/redeem", json={"code": active_code}, cookies=player)
        assert redeemed.status_code == 200, redeemed.text
        assert redeemed.json()["reward_diamonds"] == 4000
        assert redeemed.json()["diamonds"] == 4000
        assert redeemed.json()["battle_chances"] == before_redeem["battle_chances"]

        stamina_purchase = client.post(
            "/api/wallet/exchange",
            json={"target": "stamina", "amount": 1},
            cookies=player,
        )
        assert stamina_purchase.status_code == 200, stamina_purchase.text
        assert stamina_purchase.json()["cost_diamonds"] == 100
        assert stamina_purchase.json()["stamina"] == STAMINA_MAX
        assert stamina_purchase.json()["permanent_stamina"] == 101
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "redeem-player"))
            assert user is not None
            user.stamina = STAMINA_MAX - 2
            db.commit()
        stamina_purchase = client.post(
            "/api/wallet/exchange",
            json={"target": "stamina", "amount": 2},
            cookies=player,
        )
        assert stamina_purchase.status_code == 200, stamina_purchase.text
        assert stamina_purchase.json()["stamina"] == STAMINA_MAX - 2
        assert stamina_purchase.json()["permanent_stamina"] == 103
        assert stamina_purchase.json()["diamonds"] == 3700

        chance_purchase = client.post(
            "/api/wallet/exchange",
            json={"target": "battle_chance", "amount": 1},
            cookies=player,
        )
        assert chance_purchase.status_code == 200, chance_purchase.text
        assert chance_purchase.json()["diamonds"] == 2700
        assert chance_purchase.json()["battle_chances"] == before_redeem["battle_chances"] + 1
        repeated = client.post("/api/codes/redeem", json={"code": active_code}, cookies=player)
        assert repeated.status_code == 409

        expired = client.post(
            "/api/admin/codes/batches",
            json={
                "batch": "expired-batch",
                "count": 1,
                "reward_diamonds": 1000,
                "expires_at": "2000-01-01T00:00:00Z",
            },
            cookies=admin,
        )
        assert expired.status_code == 200, expired.text
        expired_code = expired.json()["codes"][0]
        expired_redeem = client.post("/api/codes/redeem", json={"code": expired_code}, cookies=player)
        assert expired_redeem.status_code == 400

        batch_disabled = client.patch("/api/admin/codes/batches/redeem-batch", json={"disabled": True}, cookies=admin)
        assert batch_disabled.status_code == 200, batch_disabled.text
        disabled_list = client.get("/api/admin/codes?batch=redeem-batch&status=disabled", cookies=admin)
        assert disabled_list.status_code == 200, disabled_list.text
        assert disabled_list.json()["total"] == 2


def test_concurrent_redeem_same_code_only_succeeds_once():
    with TestClient(app) as client:
        first = _register(client, "race-first", "并发甲")
        second = _register(client, "race-second", "并发乙")
        admin = _register(client, "race-admin", "并发管理员")
        _make_admin("race-admin")
        created = client.post(
            "/api/admin/codes/batches",
            json={"batch": "race-batch", "count": 1, "reward_diamonds": 2000},
            cookies=admin,
        )
        assert created.status_code == 200, created.text
        code = created.json()["codes"][0]
        barrier = threading.Barrier(2)
        results: list[int] = []

        def redeem(cookies) -> None:
            barrier.wait(timeout=5)
            response = client.post("/api/codes/redeem", json={"code": code}, cookies=cookies)
            results.append(response.status_code)

        threads = [threading.Thread(target=redeem, args=(first,)), threading.Thread(target=redeem, args=(second,))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert sorted(results) == [200, 409]


def test_friend_delete_and_fifty_friend_limit():
    with TestClient(app) as client:
        label = _unique_label()
        alice = _register(client, f"friend-limit-alice-{label}", f"好友上限甲{label}")
        bob = _register(client, f"friend-limit-bob-{label}", f"好友上限乙{label}")
        charlie = _register(client, f"friend-limit-charlie-{label}", f"好友上限丙{label}")
        alice_id = _current_user(client, alice)["id"]
        bob_id = _current_user(client, bob)["id"]
        charlie_id = _current_user(client, charlie)["id"]

        with SessionLocal() as db:
            fake_friends = [
                User(login=f"friend-limit-fake-{label}-{index}", nickname=f"上限好友{label}-{index}", password_hash="test")
                for index in range(49)
            ]
            db.add_all(fake_friends)
            db.flush()
            for fake in fake_friends:
                low, high = sorted((alice_id, fake.id))
                db.add(Friendship(user_a_id=low, user_b_id=high))
            db.commit()

        request = client.post("/api/friends/requests", json={"to_user_id": bob_id}, cookies=alice)
        assert request.status_code == 200, request.text
        accepted = client.post("/api/friends/requests/accept", json={"request_id": request.json()["request_id"]}, cookies=bob)
        assert accepted.status_code == 200, accepted.text

        full_list = client.get("/api/friends", cookies=alice)
        assert full_list.status_code == 200, full_list.text
        assert len(full_list.json()) == 50
        assert any(item["id"] == bob_id for item in full_list.json())

        overflow = client.post("/api/friends/requests", json={"to_user_id": charlie_id}, cookies=alice)
        assert overflow.status_code == 400
        assert overflow.json()["detail"] == "好友数量已达上限"

        deleted = client.delete(f"/api/friends/{bob_id}", cookies=alice)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json() == {"ok": True}
        after_delete = client.get("/api/friends", cookies=alice)
        assert after_delete.status_code == 200, after_delete.text
        assert len(after_delete.json()) == 49
        assert all(item["id"] != bob_id for item in after_delete.json())

        next_request = client.post("/api/friends/requests", json={"to_user_id": charlie_id}, cookies=alice)
        assert next_request.status_code == 200, next_request.text
        next_accepted = client.post(
            "/api/friends/requests/accept",
            json={"request_id": next_request.json()["request_id"]},
            cookies=charlie,
        )
        assert next_accepted.status_code == 200, next_accepted.text
        refilled_list = client.get("/api/friends", cookies=alice)
        assert refilled_list.status_code == 200, refilled_list.text
        assert len(refilled_list.json()) == 50
        assert any(item["id"] == charlie_id for item in refilled_list.json())


def test_friend_challenge_consumes_only_attacker_chance_and_battle_detail_is_private():
    with TestClient(app) as client:
        alice = _register(client, "friend-alice", "好友甲")
        bob = _register(client, "friend-bob", "好友乙")
        stranger = _register(client, "friend-stranger", "路人")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)

        bob_user = client.post("/api/auth/login", json={"login": "friend-bob", "password": "password123"}).json()["user"]
        request = client.post("/api/friends/requests", json={"to_user_id": bob_user["id"]}, cookies=alice)
        assert request.status_code == 200, request.text
        accepted = client.post("/api/friends/requests/accept", json={"request_id": request.json()["request_id"]}, cookies=bob)
        assert accepted.status_code == 200, accepted.text

        before_alice = client.get("/api/auth/me", cookies=alice).json()["user"]
        before_bob = client.get("/api/auth/me", cookies=bob).json()["user"]
        challenge = client.post("/api/battles/friend", json={"friend_id": bob_user["id"], "mode": "solo"}, cookies=alice)
        assert challenge.status_code == 200, challenge.text
        battle = challenge.json()
        assert battle["battle_type"] == "friend"
        assert battle["payment_method"] == "chance"
        assert battle["diamond_cost"] == 0
        assert battle["llm_total_tokens"] == 0
        assert battle["attacker_snapshot"]["members"]
        assert battle["defender_snapshot"]["members"]
        assert battle["attacker_elo_before"] is None
        assert battle["wish_points_awarded"] == 0

        after_alice = client.get("/api/auth/me", cookies=alice).json()["user"]
        after_bob = client.get("/api/auth/me", cookies=bob).json()["user"]
        assert after_alice["battle_chances"] == before_alice["battle_chances"] - 1
        assert after_alice["diamonds"] == before_alice["diamonds"]
        assert after_bob["battle_chances"] == before_bob["battle_chances"]
        assert after_alice["wish_points"] == before_alice["wish_points"]
        assert after_bob["wish_points"] == before_bob["wish_points"]

        detail = client.get(f"/api/battles/{battle['id']}", cookies=bob)
        assert detail.status_code == 200, detail.text
        denied = client.get(f"/api/battles/{battle['id']}", cookies=stranger)
        assert denied.status_code == 404

        messages = client.get("/api/messages", cookies=alice)
        assert messages.status_code == 200, messages.text
        battle_message = next(item for item in messages.json() if item["related_battle_id"] == battle["id"])
        read = client.post(f"/api/messages/{battle_message['id']}/read", cookies=alice)
        assert read.status_code == 200, read.text


def test_battle_image_generation_is_paid_private_idempotent_and_replaceable():
    label = _unique_label()
    owner_login = f"battle-image-owner-{label}"
    opponent_login = f"battle-image-opponent-{label}"
    with TestClient(app) as client:
        owner = _register(client, owner_login, f"画师甲{label}")
        opponent = _register(client, opponent_login, f"画师乙{label}")
        stranger = _register(client, f"battle-image-stranger-{label}", f"看客{label}")
        _set_diamonds(owner_login, 1_500)
        _record_battle(owner_login, opponent_login, "solo", owner_login)
        battle = client.get("/api/battles/mine", cookies=owner).json()[0]
        battle_id = battle["id"]
        assert battle["image_generation"] is None

        blank_style = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"blank-style-{label}", "style_prompt": "   "},
            cookies=owner,
        )
        assert blank_style.status_code == 422
        long_style = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"long-style-{label}", "style_prompt": "风" * 1001},
            cookies=owner,
        )
        assert long_style.status_code == 422
        assert _current_user(client, owner)["diamonds"] == 1_500

        denied = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"stranger-{label}"},
            cookies=stranger,
        )
        assert denied.status_code == 404

        first_token = f"battle-image-first-{label}"
        first_style = "写实照片风格，真实材质和自然光影。"
        generated = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": first_token, "style_prompt": first_style},
            cookies=owner,
        )
        assert generated.status_code == 202, generated.text
        assert generated.json()["image_generation"]["status"] == "pending"
        assert generated.json()["diamonds"] == 1_000

        ready = client.get(f"/api/battles/{battle_id}/image-generation", cookies=owner)
        assert ready.status_code == 200, ready.text
        ready_body = ready.json()
        assert ready_body["image_generation"]["status"] == "ready"
        assert ready_body["image_generation"]["has_image"] is True
        assert ready_body["image_generation"]["image_version"] == 1
        assert ready_body["diamonds"] == 1_000
        image_url = ready_body["image_generation"]["image_url"]
        image = client.get(image_url, cookies=owner)
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/webp"
        assert image.headers["cache-control"] == "private, max-age=31536000, immutable"
        assert client.get(image_url, cookies=opponent).status_code == 404

        duplicate = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": first_token, "style_prompt": "不应覆盖第一次提交"},
            cookies=owner,
        )
        assert duplicate.status_code == 202
        assert duplicate.json()["image_generation"]["status"] == "ready"
        assert _current_user(client, owner)["diamonds"] == 1_000
        with SessionLocal() as db:
            row = db.scalar(select(BattleImageGeneration).where(BattleImageGeneration.battle_id == battle_id))
            assert row is not None
            assert row.style_prompt == first_style

        repaint_style = "美式超级英雄漫画风格，粗犷墨线和网点阴影。"
        repainted = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"battle-image-repaint-{label}", "style_prompt": repaint_style},
            cookies=owner,
        )
        assert repainted.status_code == 202, repainted.text
        repainted_status = client.get(f"/api/battles/{battle_id}/image-generation", cookies=owner).json()
        assert repainted_status["image_generation"]["status"] == "ready"
        assert repainted_status["image_generation"]["image_version"] == 2
        assert repainted_status["image_generation"]["image_url"] != image_url
        assert repainted_status["diamonds"] == 500
        assert client.get(image_url, cookies=owner).status_code == 404

        _set_diamonds(owner_login, 499)
        insufficient = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"battle-image-poor-{label}"},
            cookies=owner,
        )
        assert insufficient.status_code == 400

        with SessionLocal() as db:
            row = db.scalar(
                select(BattleImageGeneration).where(
                    BattleImageGeneration.battle_id == battle_id,
                    BattleImageGeneration.user_id == _current_user(client, owner)["id"],
                )
            )
            assert row is not None
            assert row.image_version == 2
            assert row.charge_reserved is False
            assert row.style_prompt == repaint_style
            assert db.scalar(
                select(func.count(AdminAudit.id)).where(AdminAudit.action == "battle_image_generation_success")
            ) >= 2


def test_battle_image_failure_refunds_and_preserves_existing_image(monkeypatch):
    from backend.app.services import battle_images as battle_image_service

    label = _unique_label()
    owner_login = f"battle-image-refund-{label}"
    opponent_login = f"battle-image-refund-opponent-{label}"
    with TestClient(app) as client:
        owner = _register(client, owner_login, f"退款画师{label}")
        _register(client, opponent_login, f"退款对手{label}")
        _set_diamonds(owner_login, 1_000)
        _record_battle(owner_login, opponent_login, "solo", owner_login)
        battle_id = client.get("/api/battles/mine", cookies=owner).json()[0]["id"]

        original_provider = battle_image_service.request_battle_image_bytes

        def fail_provider(_prompt: str):
            raise battle_image_service.BattleImageProviderError("图片服务测试失败，本次钻石已退回")

        monkeypatch.setattr(battle_image_service, "request_battle_image_bytes", fail_provider)
        initial_failure = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"battle-image-initial-fail-{label}"},
            cookies=owner,
        )
        assert initial_failure.status_code == 202
        initial_status = client.get(f"/api/battles/{battle_id}/image-generation", cookies=owner).json()
        assert initial_status["image_generation"]["status"] == "failed"
        assert initial_status["image_generation"]["has_image"] is False
        assert initial_status["diamonds"] == 1_000

        monkeypatch.setattr(battle_image_service, "request_battle_image_bytes", original_provider)
        first = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"battle-image-ok-{label}"},
            cookies=owner,
        )
        assert first.status_code == 202
        original = client.get(f"/api/battles/{battle_id}/image-generation", cookies=owner).json()["image_generation"]
        assert original["status"] == "ready"
        assert _current_user(client, owner)["diamonds"] == 500

        monkeypatch.setattr(battle_image_service, "request_battle_image_bytes", fail_provider)
        failed = client.post(
            f"/api/battles/{battle_id}/image-generation",
            json={"request_token": f"battle-image-fail-{label}"},
            cookies=owner,
        )
        assert failed.status_code == 202
        status = client.get(f"/api/battles/{battle_id}/image-generation", cookies=owner).json()
        assert status["image_generation"]["status"] == "ready"
        assert status["image_generation"]["has_image"] is True
        assert status["image_generation"]["image_url"] == original["image_url"]
        assert "已退回" in status["image_generation"]["last_error"]
        assert status["diamonds"] == 500
        assert _current_user(client, owner)["diamonds"] == 500


def test_friend_diamond_challenge_bills_request_tokens_and_allows_negative_balance(monkeypatch):
    async def token_judge(*_args, **kwargs):
        usage = LLMTokenUsage(
            prompt_tokens=10_000,
            completion_tokens=2_345,
            total_tokens=12_345,
            raw={"prompt_tokens": 10_000, "completion_tokens": 2_345, "total_tokens": 12_345},
        )
        record_llm_usage(
            feature="battle",
            model="fake-battle",
            status="success",
            source="player",
            user_id=kwargs["user_id"],
            usage=usage,
            context={"test": "friend_diamond_challenge"},
        )
        result = _battle_result("attacker", "挑战方用钻石完成切磋。")
        fallback_usage = LLMTokenUsage(total_tokens=999, raw={"total_tokens": 999})
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=7, usage=fallback_usage)

    monkeypatch.setattr(battle_service, "judge_battle", token_judge)
    with TestClient(app) as client:
        alice = _register(client, "diamond-friend-alice", "钻石好友甲")
        bob = _register(client, "diamond-friend-bob", "钻石好友乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        bob_id = _befriend(client, alice, bob)
        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "diamond-friend-alice"))
            assert attacker is not None
            attacker.diamonds = 100
            attacker.battle_chances = 0
            attacker.battle_chances_date = date.today()
            db.commit()

        before = _current_user(client, alice)
        assert before["battle_chances"] == 0
        assert before["diamonds"] == 100
        response = client.post(
            "/api/battles/friend",
            json={"friend_id": bob_id, "mode": "solo", "payment_method": "diamonds"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["battle_type"] == "friend"
        assert battle["payment_method"] == "diamonds"
        assert battle["llm_total_tokens"] == 12_345
        assert battle["diamond_cost"] == 112

        after = _current_user(client, alice)
        assert after["battle_chances"] == before["battle_chances"]
        assert after["diamonds"] == -12

        with SessionLocal() as db:
            row = db.get(Battle, battle["id"])
            assert row is not None
            assert row.payment_method == "diamonds"
            assert row.llm_total_tokens == 12_345
            assert row.diamond_cost == 112
            audit = db.scalar(
                select(AdminAudit)
                .where(AdminAudit.action == battle_service.FRIEND_DIAMOND_CHALLENGE_BILLED_ACTION)
                .order_by(AdminAudit.id.desc())
            )
            assert audit is not None
            detail = json.loads(audit.detail_json)
            assert detail["battle_id"] == battle["id"]
            assert detail["attacker_id"] == before["id"]
            assert detail["defender_id"] == bob_id
            assert detail["llm_total_tokens"] == 12_345
            assert detail["diamond_cost"] == 112
            assert detail["diamonds_before"] == 100
            assert detail["diamonds_after"] == -12
            assert detail["request_id"]


def test_friend_diamond_challenge_requires_minimum_balance_before_llm(monkeypatch):
    called = False

    async def should_not_call_llm(*_args, **_kwargs):
        nonlocal called
        called = True
        result = _battle_result("attacker", "不应调用。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(battle_service, "judge_battle", should_not_call_llm)
    with TestClient(app) as client:
        alice = _register(client, "diamond-low-alice", "钻石不足甲")
        bob = _register(client, "diamond-low-bob", "钻石不足乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        bob_id = _befriend(client, alice, bob)
        _set_diamonds("diamond-low-alice", 99)
        before = _current_user(client, alice)

        response = client.post(
            "/api/battles/friend",
            json={"friend_id": bob_id, "mode": "solo", "payment_method": "diamonds"},
            cookies=alice,
        )
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "钻石不足，至少需要100钻石才能使用钻石挑战"
        assert called is False
        after = _current_user(client, alice)
        assert after["diamonds"] == before["diamonds"]
        assert after["battle_chances"] == before["battle_chances"]
        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "diamond-low-alice"))
            assert attacker is not None
            battle_count = db.scalar(select(func.count(Battle.id)).where(Battle.attacker_id == attacker.id))
            assert battle_count == 0


def test_friend_diamond_challenge_llm_failure_does_not_bill(monkeypatch):
    async def fail_judge(*_args, **_kwargs):
        raise RuntimeError("mock friend diamond failure")

    monkeypatch.setattr(battle_service, "judge_battle", fail_judge)
    with TestClient(app) as client:
        alice = _register(client, "diamond-fail-alice", "钻石失败甲")
        bob = _register(client, "diamond-fail-bob", "钻石失败乙")
        _prepare_solo_loadout(client, alice)
        _prepare_solo_loadout(client, bob)
        bob_id = _befriend(client, alice, bob)
        _set_diamonds("diamond-fail-alice", 100)
        before = _current_user(client, alice)

        response = client.post(
            "/api/battles/friend",
            json={"friend_id": bob_id, "mode": "solo", "payment_method": "diamonds"},
            cookies=alice,
        )
        assert response.status_code == 502, response.text
        after = _current_user(client, alice)
        assert after["diamonds"] == before["diamonds"]
        assert after["battle_chances"] == before["battle_chances"]
        with SessionLocal() as db:
            attacker = db.scalar(select(User).where(User.login == "diamond-fail-alice"))
            assert attacker is not None
            battle_count = db.scalar(select(func.count(Battle.id)).where(Battle.attacker_id == attacker.id))
            assert battle_count == 0


def test_friend_diamond_challenge_includes_equipment_preflight_tokens(monkeypatch):
    async def enrich_with_usage(objects, **_kwargs):
        result = LLMEquipmentEnrichmentResult(
            items=[
                {
                    "id": int(obj.id),
                    "background": "现实",
                    "specialty": "适合测试防护",
                    "weakness": "需要定期维护",
                }
                for obj in objects
            ]
        )
        usage = LLMTokenUsage(total_tokens=250, raw={"total_tokens": 250})
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=3, usage=usage)

    async def judge_with_usage(*_args, **_kwargs):
        result = _battle_result("attacker", "预检与判定都计入扣费。")
        usage = LLMTokenUsage(total_tokens=100, raw={"total_tokens": 100})
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=4, usage=usage)

    monkeypatch.setattr(battle_service, "generate_equipment_enrichment", enrich_with_usage)
    monkeypatch.setattr(battle_service, "judge_battle", judge_with_usage)
    with TestClient(app) as client:
        alice = _register(client, "diamond-preflight-alice", "钻石预检甲")
        bob = _register(client, "diamond-preflight-bob", "钻石预检乙")
        _prepare_solo_loadout_with_legacy_equipment(client, alice, "diamond-preflight-alice", "钻石预检旧盾")
        _prepare_solo_loadout(client, bob)
        bob_id = _befriend(client, alice, bob)
        _set_diamonds("diamond-preflight-alice", 1000)

        response = client.post(
            "/api/battles/friend",
            json={"friend_id": bob_id, "mode": "solo", "payment_method": "diamonds"},
            cookies=alice,
        )
        assert response.status_code == 200, response.text
        battle = response.json()
        assert battle["payment_method"] == "diamonds"
        assert battle["llm_total_tokens"] == 350
        assert battle["diamond_cost"] == 4
        after = _current_user(client, alice)
        assert after["diamonds"] == 996


def test_server_rejects_undiscovered_objects_for_craft_and_loadout():
    with TestClient(app) as client:
        alice = _register(client, "anti-alice", "校验甲")
        bob = _register(client, "anti-bob", "校验乙")
        _prepare_solo_loadout(client, bob)
        bob_character = _object_named(client, bob, "人")
        bob_equipment = _object_named(client, bob, "剑")

        water = _object_named(client, alice, "水")
        forbidden_craft = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], bob_character["id"]]},
            cookies=alice,
        )
        assert forbidden_craft.status_code == 403

        forbidden_loadout = client.put(
            "/api/loadouts/solo",
            json={"members": [{"character_id": bob_character["id"], "equipment_ids": [bob_equipment["id"]]}]},
            cookies=alice,
        )
        assert forbidden_loadout.status_code == 403

        non_creature_loadout = client.put(
            "/api/loadouts/solo",
            json={"members": [{"character_id": water["id"], "equipment_ids": []}]},
            cookies=alice,
        )
        assert non_creature_loadout.status_code == 400


def test_user_public_includes_object_storage_fields():
    with TestClient(app) as client:
        cookies = _register(client, "storage-public-player", "容量展示")
        response = client.get("/api/auth/me", cookies=cookies)
        assert response.status_code == 200, response.text
        user = response.json()["user"]
        assert user["object_storage_count"] == 4
        assert user["object_storage_limit"] == PLAYER_OBJECT_STORAGE_LIMIT
        assert user["craft_category_inheritance_enabled"] is True
        assert user["wish_points"] == 0


def test_craft_capacity_blocks_new_discovery_without_spending_stamina(monkeypatch):
    monkeypatch.setattr("backend.app.services.player_objects.PLAYER_OBJECT_STORAGE_LIMIT", 4)
    monkeypatch.setattr(craft_service, "recipe_cache", {})
    with TestClient(app) as client:
        cookies = _register(client, "full-storage-player", "满仓玩家")
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")

        response = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], fire["id"]]},
            cookies=cookies,
        )

        assert response.status_code == 400
        assert "对象库空间已满" in response.json()["detail"]
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == before["stamina"]
        assert after["object_storage_count"] == 4


def test_craft_capacity_allows_cached_failure_at_limit(monkeypatch):
    with TestClient(app) as client:
        cookies = _register(client, "full-failure-player", "失败缓存玩家")
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        key = craft_service.recipe_cache_key("add", water["id"], fire["id"])
        monkeypatch.setattr(
            craft_service,
            "recipe_cache",
            {key: craft_service.RecipeCacheValue(True, None, "该组合没有形成有依据的新对象。")},
        )
        monkeypatch.setattr("backend.app.services.player_objects.PLAYER_OBJECT_STORAGE_LIMIT", 4)
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]

        response = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], fire["id"]]},
            cookies=cookies,
        )

        assert response.status_code == 200, response.text
        assert response.json()["success"] is False
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["stamina"] == before["stamina"]


def test_craft_capacity_cached_success_depends_on_existing_discovery(monkeypatch):
    monkeypatch.setattr("backend.app.services.player_objects.PLAYER_OBJECT_STORAGE_LIMIT", 4)
    with TestClient(app) as client:
        cookies = _register(client, "full-cache-player", "缓存满仓")
        water = _object_named(client, cookies, "水")
        fire = _object_named(client, cookies, "火")
        key = craft_service.recipe_cache_key("add", water["id"], fire["id"])
        with SessionLocal() as db:
            owned = db.get(GameObject, water["id"])
            assert owned is not None
            new_obj = GameObject(name=f"满仓新物-{_unique_label()}", emoji="📦", type="item", description="用于容量测试。")
            db.add(new_obj)
            db.commit()
            new_id = new_obj.id
        monkeypatch.setattr(craft_service, "recipe_cache", {key: craft_service.RecipeCacheValue(False, new_id, None)})

        blocked = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], fire["id"]]},
            cookies=cookies,
        )
        assert blocked.status_code == 400
        assert "对象库空间已满" in blocked.json()["detail"]

        monkeypatch.setattr(craft_service, "recipe_cache", {key: craft_service.RecipeCacheValue(False, water["id"], None)})
        before = client.get("/api/auth/me", cookies=cookies).json()["user"]
        allowed = client.post(
            "/api/craft",
            json={"ingredient_ids": [water["id"], fire["id"]]},
            cookies=cookies,
        )
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["success"] is True
        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["object_storage_count"] == before["object_storage_count"]
        assert after["stamina"] == before["stamina"] - 1


def test_destroy_object_removes_player_discovery_bitmap_and_cleans_loadouts():
    with TestClient(app) as client:
        cookies = _register(client, "destroy-player", "销毁玩家")
        _prepare_solo_loadout(client, cookies)
        human = _object_named(client, cookies, "人")
        sword = _object_named(client, cookies, "剑")

        protected = client.delete(f"/api/objects/{_object_named(client, cookies, '水')['id']}", cookies=cookies)
        assert protected.status_code == 400

        removed_equipment = client.delete(f"/api/objects/{sword['id']}", cookies=cookies)
        assert removed_equipment.status_code == 200, removed_equipment.text
        body = removed_equipment.json()
        assert body["destroyed_object_id"] == sword["id"]
        assert body["wish_points"] == 1
        assert body["object_storage_count"] >= 4
        assert body["object_storage_limit"] == PLAYER_OBJECT_STORAGE_LIMIT

        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "destroy-player"))
            assert user is not None
            assert db.scalar(
                select(PlayerDiscovery).where(PlayerDiscovery.user_id == user.id, PlayerDiscovery.object_id == sword["id"])
            ) is None
            assert set_object(db, user.id, sword["id"]) is True
            db.rollback()
            loadout = db.scalar(select(Loadout).where(Loadout.user_id == user.id, Loadout.mode == "solo"))
            assert loadout is not None
            assert str(sword["id"]) not in loadout.data_json

        sword_detail = client.get(f"/api/objects/{sword['id']}", cookies=cookies)
        assert sword_detail.status_code == 403
        with SessionLocal() as db:
            assert db.get(GameObject, sword["id"]) is not None
            assert db.scalar(select(Recipe).where(Recipe.result_object_id == sword["id"])) is not None

        removed_creature = client.delete(f"/api/objects/{human['id']}", cookies=cookies)
        assert removed_creature.status_code == 200, removed_creature.text
        assert removed_creature.json()["wish_points"] == 2
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "destroy-player"))
            assert user is not None
            assert db.scalar(select(Loadout).where(Loadout.user_id == user.id, Loadout.mode == "solo")) is None


def test_wishing_lamp_success_spends_points_and_grants_twisted_object():
    with TestClient(app) as client:
        cookies = _register(client, "wish-player", "许愿玩家")
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "wish-player"))
            assert user is not None
            user.wish_points = 200
            db.commit()

        response = client.post("/api/wishing-lamp/wish", json={"wish": "龙"}, cookies=cookies)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["cost_wish_points"] == 200
        assert body["wish_points"] == 0
        assert body["object"]["name"] != "龙"
        assert body["object"]["discovery_method"] == "wish"
        assert body["twist_note"]

        after = client.get("/api/auth/me", cookies=cookies).json()["user"]
        assert after["wish_points"] == 0
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "wish-player"))
            assert user is not None
            discovery = db.scalar(
                select(PlayerDiscovery).where(
                    PlayerDiscovery.user_id == user.id,
                    PlayerDiscovery.object_id == body["object"]["id"],
                )
            )
            assert discovery is not None
            assert discovery.method == "wish"
            audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "wish_lamp_success"))
            assert audit is not None


def test_wishing_lamp_failures_do_not_spend_points(monkeypatch):
    async def untwisted_generate(wish: str, **_kwargs):
        result = LLMWishResult(
            success=True,
            name=wish,
            emoji="🐉",
            type="item",
            description="没有扭曲的测试对象。",
            basis_category="现实机制",
            basis_note="测试用结果。",
            twisted_from_original_intent=False,
            twist_note="没有扭曲。",
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=0)

    with TestClient(app) as client:
        poor = _register(client, "wish-poor-player", "缺值玩家")
        insufficient = client.post("/api/wishing-lamp/wish", json={"wish": "龙"}, cookies=poor)
        assert insufficient.status_code == 400
        assert client.get("/api/auth/me", cookies=poor).json()["user"]["wish_points"] == 0

        cookies = _register(client, "wish-invalid-player", "坏灯玩家")
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "wish-invalid-player"))
            assert user is not None
            user.wish_points = 200
            db.commit()
        monkeypatch.setattr("backend.app.services.wishing_lamp.generate_wish_result", untwisted_generate)

        failed = client.post("/api/wishing-lamp/wish", json={"wish": "龙"}, cookies=cookies)
        assert failed.status_code == 502, failed.text
        assert client.get("/api/auth/me", cookies=cookies).json()["user"]["wish_points"] == 200

        async def fail_generate(*_args, **_kwargs):
            raise RuntimeError("mock wish timeout")

        timeout_cookies = _register(client, "wish-timeout-player", "超时许愿玩家")
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "wish-timeout-player"))
            assert user is not None
            user.wish_points = 200
            db.commit()
        monkeypatch.setattr("backend.app.services.wishing_lamp.generate_wish_result", fail_generate)
        timeout = client.post("/api/wishing-lamp/wish", json={"wish": "龙"}, cookies=timeout_cookies)
        assert timeout.status_code == 502, timeout.text
        assert client.get("/api/auth/me", cookies=timeout_cookies).json()["user"]["wish_points"] == 200


def test_llm_token_usage_records_player_requests_and_admin_query():
    with TestClient(app) as client:
        player = _register(client, "usage-player", "用量玩家")
        admin = _register(client, "usage-admin", "用量管理员")
        _make_admin("usage-admin")
        user_id = client.get("/api/auth/me", cookies=player).json()["user"]["id"]
        with SessionLocal() as db:
            user = db.get(User, user_id)
            assert user is not None
            user.wish_points = 200
            user.diamonds = 1000
            first = object_catalog.create_game_object(
                db,
                name=f"用量原料甲{_unique_label()}",
                emoji="🧪",
                type="item",
                description="用量测试原料甲",
            )
            second = object_catalog.create_game_object(
                db,
                name=f"用量原料乙{_unique_label()}",
                emoji="🧫",
                type="item",
                description="用量测试原料乙",
            )
            for obj in (first, second):
                assert set_object(db, user_id, obj.id)
                db.add(PlayerDiscovery(user_id=user_id, object_id=obj.id, method="test"))
            ingredient_ids = [first.id, second.id]
            db.commit()

        craft_request_id = f"usage-craft-{uuid.uuid4().hex}"
        craft = client.post(
            "/api/craft",
            json={"ingredient_ids": ingredient_ids},
            cookies=player,
            headers={"x-request-id": craft_request_id},
        )
        assert craft.status_code == 200, craft.text

        wish_request_id = f"usage-wish-{uuid.uuid4().hex}"
        wish = client.post(
            "/api/wishing-lamp/wish",
            json={"wish": "龙"},
            cookies=player,
            headers={"x-request-id": wish_request_id},
        )
        assert wish.status_code == 200, wish.text

        category_request_id = f"usage-category-{uuid.uuid4().hex}"
        category = client.post(
            "/api/object-categories/auto-classify",
            json={"name": "用量分类", "requirement": "名字像元素"},
            cookies=player,
            headers={"x-request-id": category_request_id},
        )
        assert category.status_code == 200, category.text

        denied = client.get("/api/admin/llm-token-usage", cookies=player)
        assert denied.status_code == 403

        usage_response = client.get(f"/api/admin/llm-token-usage?user_id={user_id}&limit=20", cookies=admin)
        assert usage_response.status_code == 200, usage_response.text
        items = usage_response.json()["items"]
        features = {item["feature"] for item in items}
        assert {"craft", "wish_lamp", "object_category"}.issubset(features)
        request_ids = {item["request_id"] for item in items}
        assert craft_request_id in request_ids
        assert wish_request_id in request_ids
        assert category_request_id in request_ids
        assert all(item["is_mock"] is True for item in items if item["feature"] in {"craft", "wish_lamp", "object_category"})
        assert all(item["total_tokens"] == 0 for item in items)

        metrics = client.get("/api/admin/metrics", cookies=admin)
        assert metrics.status_code == 200, metrics.text
        usage_metrics = metrics.json()["llm_token_usage"]
        assert usage_metrics["total_tokens"] >= 0
        assert "craft" in usage_metrics["by_feature"]


def test_admin_can_switch_persisted_llm_provider_and_players_cannot():
    with TestClient(app) as client:
        player = _register(client, f"provider-player-{_unique_label()}", f"模型玩家{_unique_label()}")
        admin_login = f"provider-admin-{_unique_label()}"
        admin = _register(client, admin_login, f"模型管理员{_unique_label()}")
        _make_admin(admin_login)

        denied = client.get("/api/admin/llm-provider", cookies=player)
        assert denied.status_code == 403
        denied_update = client.patch("/api/admin/llm-provider", json={"provider": "qwen"}, cookies=player)
        assert denied_update.status_code == 403
        denied_profile = client.patch(
            "/api/admin/llm-provider/zhipu/profile",
            json={
                "model": "glm-5.3-flash",
                "request_parameters": {},
                "diamonds_per_million_tokens": 9000,
            },
            cookies=player,
        )
        assert denied_profile.status_code == 403

        initial = client.get("/api/admin/llm-provider", cookies=admin)
        assert initial.status_code == 200, initial.text
        assert {item["name"] for item in initial.json()["options"]} == {"deepseek", "qwen", "zhipu"}
        zhipu = next(item for item in initial.json()["options"] if item["name"] == "zhipu")
        assert zhipu["label"] == "智谱 GLM"
        assert zhipu["model"] == "glm-5.3-flash"
        assert zhipu["configured"] is True
        assert zhipu["request_parameters"] == {}
        assert zhipu["diamonds_per_million_tokens"] == 9000

        invalid_profile = client.patch(
            "/api/admin/llm-provider/zhipu/profile",
            json={
                "model": "glm-5.3-flash",
                "request_parameters": {"messages": []},
                "diamonds_per_million_tokens": 12000,
            },
            cookies=admin,
        )
        assert invalid_profile.status_code == 400

        updated_profile = client.patch(
            "/api/admin/llm-provider/zhipu/profile",
            json={
                "model": "glm-admin-flash",
                "request_parameters": {"temperature": 0.4},
                "diamonds_per_million_tokens": 12000,
            },
            cookies=admin,
        )
        assert updated_profile.status_code == 200, updated_profile.text
        updated_zhipu = next(item for item in updated_profile.json()["options"] if item["name"] == "zhipu")
        assert updated_zhipu["model"] == "glm-admin-flash"
        assert updated_zhipu["request_parameters"] == {"temperature": 0.4}
        assert updated_zhipu["diamonds_per_million_tokens"] == 12000
        assert updated_profile.json()["active_provider"] == "deepseek"

        switched = client.patch("/api/admin/llm-provider", json={"provider": "qwen"}, cookies=admin)
        assert switched.status_code == 200, switched.text
        assert switched.json()["active_provider"] == "qwen"
        assert next(item for item in switched.json()["options"] if item["name"] == "qwen")["model"] == "qwen38"

        switched_zhipu = client.patch("/api/admin/llm-provider", json={"provider": "zhipu"}, cookies=admin)
        assert switched_zhipu.status_code == 200, switched_zhipu.text
        assert switched_zhipu.json()["active_provider"] == "zhipu"

        persisted = client.get("/api/admin/llm-provider", cookies=admin)
        assert persisted.json()["active_provider"] == "zhipu"
        with SessionLocal() as db:
            setting = db.get(LLMProviderSetting, "primary")
            assert setting is not None
            assert setting.provider == "zhipu"
            audit = db.scalar(
                select(AdminAudit)
                .where(AdminAudit.action == "switch_llm_provider")
                .order_by(AdminAudit.id.desc())
            )
            assert audit is not None
            detail = json.loads(audit.detail_json)
            assert detail["after"] == "zhipu"
            profile = db.get(LLMProviderProfile, "zhipu")
            assert profile is not None
            assert profile.model == "glm-admin-flash"
            profile_audit = db.scalar(
                select(AdminAudit)
                .where(AdminAudit.action == "update_llm_provider_profile")
                .order_by(AdminAudit.id.desc())
            )
            assert profile_audit is not None
            profile_detail = json.loads(profile_audit.detail_json)
            assert profile_detail["after"]["diamonds_per_million_tokens"] == 12000
            assert profile_detail["after"]["request_parameter_keys"] == ["temperature"]

        restored = client.patch("/api/admin/llm-provider", json={"provider": "deepseek"}, cookies=admin)
        assert restored.status_code == 200, restored.text
        assert restored.json()["active_provider"] == "deepseek"
        reset_profile = client.patch(
            "/api/admin/llm-provider/zhipu/profile",
            json={
                "model": "glm-5.3-flash",
                "request_parameters": {},
                "diamonds_per_million_tokens": 9000,
            },
            cookies=admin,
        )
        assert reset_profile.status_code == 200, reset_profile.text


def test_admin_player_audit_and_consistency_reports():
    with TestClient(app) as client:
        player = _register(client, "ops-player", "运营玩家")
        admin = _register(client, "ops-admin", "运营管理员")
        _make_admin("ops-admin")
        _craft(client, player, "水", "火")

        players = client.get("/api/admin/players?q=运营玩家", cookies=admin)
        assert players.status_code == 200, players.text
        item = players.json()["items"][0]
        assert item["nickname"] == "运营玩家"
        assert item["discovered_count"] >= 5
        player_id = item["id"]

        denied_metrics = client.get("/api/admin/metrics", cookies=player)
        assert denied_metrics.status_code == 403
        denied_diamonds = client.post(
            f"/api/admin/players/{player_id}/diamonds",
            json={"amount": 100},
            cookies=player,
        )
        assert denied_diamonds.status_code == 403
        denied_wish_points = client.post(
            f"/api/admin/players/{player_id}/wish-points",
            json={"amount": 100},
            cookies=player,
        )
        assert denied_wish_points.status_code == 403

        added = client.post(
            f"/api/admin/players/{player_id}/diamonds",
            json={"amount": 1234, "note": "测试补发"},
            cookies=admin,
        )
        assert added.status_code == 200, added.text
        assert added.json()["player"]["diamonds"] == item["diamonds"] + 1234
        added_wish_points = client.post(
            f"/api/admin/players/{player_id}/wish-points",
            json={"amount": 77, "note": "测试许愿值"},
            cookies=admin,
        )
        assert added_wish_points.status_code == 200, added_wish_points.text
        assert added_wish_points.json()["player"]["wish_points"] == item["wish_points"] + 77

        reset = client.post(
            f"/api/admin/players/{player_id}/password/reset",
            json={"new_password": "newpassword123"},
            cookies=admin,
        )
        assert reset.status_code == 200, reset.text
        old_login = client.post("/api/auth/login", json={"login": "ops-player", "password": "password123"})
        assert old_login.status_code == 401
        new_login = client.post("/api/auth/login", json={"login": "ops-player", "password": "newpassword123"})
        assert new_login.status_code == 200, new_login.text

        metrics = client.get("/api/admin/metrics", cookies=admin)
        assert metrics.status_code == 200, metrics.text
        metrics_body = metrics.json()
        craft_requests = metrics_body["counters"].get("craft.cache_hits", 0) + metrics_body["counters"].get(
            "craft.cache_misses",
            0,
        )
        assert craft_requests >= 1
        assert metrics_body["counters"].get("llm.craft.calls", 0) >= 1
        assert "llm.craft_ms" in metrics_body["timers"]
        assert "db_pool" in metrics_body
        assert "status" in metrics_body["db_pool"]
        assert "checkout_wait_avg_ms" in metrics_body["db_pool"]
        assert "checkout_wait_max_ms" in metrics_body["db_pool"]
        assert "timeout_count" in metrics_body["db_pool"]
        assert "llm_token_usage" in metrics_body
        assert "by_feature" in metrics_body["llm_token_usage"]

        client.post(
            "/api/admin/codes/batches",
            json={"batch": "audit-batch", "count": 1, "reward_diamonds": 1000},
            cookies=admin,
        )
        audits = client.get("/api/admin/audits?action=create_code_batch", cookies=admin)
        assert audits.status_code == 200, audits.text
        assert audits.json()["items"]
        diamond_audits = client.get("/api/admin/audits?action=add_player_diamonds", cookies=admin)
        assert diamond_audits.status_code == 200, diamond_audits.text
        assert diamond_audits.json()["items"]
        wish_point_audits = client.get("/api/admin/audits?action=add_player_wish_points", cookies=admin)
        assert wish_point_audits.status_code == 200, wish_point_audits.text
        assert wish_point_audits.json()["items"]
        password_audits = client.get("/api/admin/audits?action=reset_player_password", cookies=admin)
        assert password_audits.status_code == 200, password_audits.text
        assert "newpassword123" not in password_audits.text

        with SessionLocal() as db:
            load_recipe_cache(db)
            report = combined_consistency_report(db)
        assert report.ok, report.errors
        assert report.stats["users"] >= 1


def test_admin_can_grant_existing_object_beyond_storage_limit(monkeypatch):
    monkeypatch.setattr("backend.app.services.player_objects.PLAYER_OBJECT_STORAGE_LIMIT", 4)
    with TestClient(app) as client:
        player = _register(client, "grant-object-player", "发放玩家")
        admin = _register(client, "grant-object-admin", "发放管理员")
        _make_admin("grant-object-admin")
        with SessionLocal() as db:
            obj = object_catalog.create_game_object(
                db,
                name=f"后台发放物{_unique_label()}",
                emoji="🎁",
                type="item",
                description="测试后台发放。",
            )
            db.commit()
            object_id = obj.id

        players = client.get("/api/admin/players?q=发放玩家", cookies=admin)
        assert players.status_code == 200, players.text
        player_id = players.json()["items"][0]["id"]
        denied = client.post(
            f"/api/admin/players/{player_id}/objects",
            json={"object_id": object_id},
            cookies=player,
        )
        assert denied.status_code == 403

        granted = client.post(
            f"/api/admin/players/{player_id}/objects",
            json={"object_id": object_id, "note": "容量外补发"},
            cookies=admin,
        )
        assert granted.status_code == 200, granted.text
        assert granted.json()["granted"] is True
        assert granted.json()["player"]["discovered_count"] == 5
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.login == "grant-object-player"))
            assert user is not None
            assert has_object(db, user.id, object_id)
            discovery = db.scalar(
                select(PlayerDiscovery).where(
                    PlayerDiscovery.user_id == user.id,
                    PlayerDiscovery.object_id == object_id,
                )
            )
            assert discovery is not None
            assert discovery.method == "admin_grant"

        repeated = client.post(
            f"/api/admin/players/{player_id}/objects",
            json={"object_id": object_id},
            cookies=admin,
        )
        assert repeated.status_code == 200, repeated.text
        assert repeated.json()["granted"] is False
        assert repeated.json()["player"]["discovered_count"] == 5

        audits = client.get("/api/admin/audits?action=grant_player_object", cookies=admin)
        assert audits.status_code == 200, audits.text
        assert len(audits.json()["items"]) >= 2


def test_admin_overview_object_search_and_player_nickname_ops():
    with TestClient(app) as client:
        _register(client, "admin-ops-target", "后台目标")
        _register(client, "admin-ops-inactive", "后台非活跃")
        admin = _register(client, "admin-ops-admin", "后台操作员")
        _make_admin("admin-ops-admin")

        with SessionLocal() as db:
            target = db.scalar(select(User).where(User.login == "admin-ops-target"))
            inactive_user = db.scalar(select(User).where(User.login == "admin-ops-inactive"))
            assert target is not None
            assert inactive_user is not None
            inactive_user.last_login_at = datetime.now(timezone.utc) - timedelta(days=2)
            first_object = object_catalog.create_game_object(
                db,
                name=f"后台对象{_unique_label()}",
                emoji="🛠️",
                type="equipment",
                description="后台测试装备。",
                background="现实",
                specialty="测试特长",
                weakness="测试弱点",
                first_discoverer_id=target.id,
                first_discoverer_nickname=target.nickname,
            )
            exact_search_name = f"后台精准对象{_unique_label()}"
            exact_search_object = object_catalog.create_game_object(
                db,
                name=exact_search_name,
                emoji="🎯",
                type="item",
                description="后台精准搜索测试对象。",
            )
            fuzzy_search_object = object_catalog.create_game_object(
                db,
                name=f"{exact_search_name}扩展",
                emoji="🔎",
                type="item",
                description="后台模糊搜索测试对象。",
            )
            assert set_object(db, target.id, first_object.id)
            db.add(PlayerDiscovery(user_id=target.id, object_id=first_object.id, method="test"))
            contest = DailyContest(
                contest_date=date(2100 + uuid.uuid4().int % 1000, uuid.uuid4().int % 12 + 1, uuid.uuid4().int % 20 + 1),
                title="后台日赛",
                description="后台测试描述",
                judging_goal="后台测试目标",
                constraints_json="[]",
            )
            season = Season(
                month=f"2099-{uuid.uuid4().int % 12 + 1:02d}",
                starts_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
                ends_at=datetime(2099, 2, 1, tzinfo=timezone.utc),
                status="active",
            )
            db.add_all([contest, season])
            db.flush()
            db.add(
                DailyContestSubmission(
                    contest_id=contest.id,
                    user_id=target.id,
                    user_nickname=target.nickname,
                    object_id=first_object.id,
                    object_snapshot_json="{}",
                    eligible=True,
                    entered_leaderboard=True,
                    final_rank=1,
                    judge_comment="测试",
                    comparison_json="[]",
                )
            )
            db.add(LeaderboardCache(season_id=season.id, mode="solo", background_pool="现实", entries_json="[]"))
            db.add(
                Recipe(
                    operation="add",
                    ingredient_a_id=first_object.id,
                    ingredient_b_id=first_object.id,
                    result_object_id=first_object.id,
                )
            )
            db.commit()
            target_id = target.id
            object_id = first_object.id
            exact_search_object_id = exact_search_object.id
            fuzzy_search_object_id = fuzzy_search_object.id

        overview = client.get("/api/admin/overview", cookies=admin)
        assert overview.status_code == 200, overview.text
        overview_body = overview.json()
        assert overview_body["registered_player_count"] >= 2
        assert overview_body["active_player_24h_count"] >= 1
        assert overview_body["object_count"] >= 1
        assert overview_body["recipe_count"] >= 1

        object_by_name = client.get("/api/admin/objects?q=后台对象", cookies=admin)
        assert object_by_name.status_code == 200, object_by_name.text
        assert any(item["id"] == object_id for item in object_by_name.json()["items"])
        exact_name_search = client.get(f"/api/admin/objects?q={exact_search_name}", cookies=admin)
        assert exact_name_search.status_code == 200, exact_name_search.text
        exact_items = exact_name_search.json()["items"]
        assert exact_items[0]["id"] == exact_search_object_id
        assert any(item["id"] == fuzzy_search_object_id for item in exact_items)
        object_by_id = client.get(f"/api/admin/objects?q={object_id}", cookies=admin)
        assert object_by_id.status_code == 200, object_by_id.text
        assert object_by_id.json()["items"][0]["id"] == object_id

        edited = client.patch(
            f"/api/admin/objects/{object_id}",
            json={
                "name": f"后台对象改名{_unique_label()}",
                "emoji": "🔧",
                "type": "equipment",
                "description": "后台改过的装备。",
                "background": "历史",
                "specialty": "改过的特长",
                "weakness": "改过的弱点",
            },
            cookies=admin,
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["background"] == "历史"

        renamed = client.patch(
            f"/api/admin/players/{target_id}/nickname",
            json={"nickname": "后台新昵称"},
            cookies=admin,
        )
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["player"]["nickname"] == "后台新昵称"
        duplicate = client.patch(
            f"/api/admin/players/{target_id}/nickname",
            json={"nickname": "后台操作员"},
            cookies=admin,
        )
        assert duplicate.status_code == 409
        sensitive = client.patch(
            f"/api/admin/players/{target_id}/nickname",
            json={"nickname": "色情玩家"},
            cookies=admin,
        )
        assert sensitive.status_code == 400

        with SessionLocal() as db:
            obj = db.get(GameObject, object_id)
            assert obj is not None
            assert obj.first_discoverer_nickname == "后台新昵称"
            submission = db.scalar(select(DailyContestSubmission).where(DailyContestSubmission.user_id == target_id))
            assert submission is not None
            assert submission.user_nickname == "后台新昵称"
            assert db.scalar(select(LeaderboardCache)) is None
            assert db.scalar(select(AdminAudit).where(AdminAudit.action == "update_player_nickname")) is not None


def test_object_catalog_capacity_and_continuity_checks(monkeypatch):
    with TestClient(app):
        with SessionLocal() as db:
            current_max = object_catalog.current_max_object_id(db)
            assert current_max >= 4
            monkeypatch.setattr(object_catalog, "MAX_OBJECT_ID", current_max)
            with pytest.raises(object_catalog.ObjectCatalogFull):
                object_catalog.create_game_object(
                    db,
                    name=f"容量测试{_unique_label()}",
                    emoji="✨",
                    type="item",
                    description="容量测试对象",
                )
            db.rollback()


def test_object_ban_blocks_usage_but_remains_visible(monkeypatch):
    with TestClient(app) as client:
        cookies = _register(client, "ban-flow-user", "封禁流程玩家")
        admin = _register(client, "ban-flow-admin", "封禁流程管理员")
        _make_admin("ban-flow-admin")
        user_id = client.get("/api/auth/me", cookies=cookies).json()["user"]["id"]
        with SessionLocal() as db:
            material = object_catalog.create_game_object(
                db,
                name=f"封禁材料{_unique_label()}",
                emoji="⛔",
                type="item",
                description="封禁测试材料",
            )
            result = object_catalog.create_game_object(
                db,
                name=f"封禁结果{_unique_label()}",
                emoji="🚫",
                type="item",
                description="封禁测试结果",
            )
            other = db.scalar(select(GameObject).where(GameObject.name == "水", GameObject.type == "element"))
            assert other is not None
            for obj in (material, result):
                assert set_object(db, user_id, obj.id)
                db.add(PlayerDiscovery(user_id=user_id, object_id=obj.id, method="test"))
            db.add(Recipe(operation="add", ingredient_a_id=min(other.id, result.id), ingredient_b_id=max(other.id, result.id), result_object_id=result.id))
            db.commit()
            material_id = material.id
            result_id = result.id
            other_id = other.id

        ban_material = client.patch(
            f"/api/admin/objects/{material_id}",
            json={"is_banned": True, "ban_reason": "测试封禁材料"},
            cookies=admin,
        )
        assert ban_material.status_code == 200, ban_material.text
        assert ban_material.json()["is_banned"] is True
        assert ban_material.json()["ban_reason"] == "测试封禁材料"

        detail = client.get(f"/api/objects/{material_id}", cookies=cookies)
        assert detail.status_code == 200, detail.text
        assert detail.json()["is_banned"] is True
        assert detail.json()["ban_reason"] == "测试封禁材料"

        blocked_material = client.post("/api/craft", json={"ingredient_ids": [material_id, other_id]}, cookies=cookies)
        assert blocked_material.status_code == 400
        assert "对象已被封禁" in blocked_material.json()["detail"]

        craft_service.recipe_cache[craft_service.recipe_cache_key("add", other_id, material_id)] = craft_service.RecipeCacheValue(False, result_id, None)
        ban_result = client.patch(
            f"/api/admin/objects/{result_id}",
            json={"is_banned": True, "ban_reason": "测试封禁结果"},
            cookies=admin,
        )
        assert ban_result.status_code == 200, ban_result.text
        unban_material = client.patch(f"/api/admin/objects/{material_id}", json={"is_banned": False}, cookies=admin)
        assert unban_material.status_code == 200, unban_material.text
        blocked_cached_result = client.post("/api/craft", json={"ingredient_ids": [other_id, material_id]}, cookies=cookies)
        assert blocked_cached_result.status_code == 200, blocked_cached_result.text
        assert blocked_cached_result.json()["success"] is False
        assert "作为合成结果" in blocked_cached_result.json()["failure_reason"]

        recipe = client.get("/api/admin/recipes?q=封禁结果", cookies=admin)
        assert recipe.status_code == 200, recipe.text
        recipe_id = recipe.json()["items"][0]["id"]
        rejected_recipe_update = client.patch(
            f"/api/admin/recipes/{recipe_id}",
            json={"result_object_id": result_id},
            cookies=admin,
        )
        assert rejected_recipe_update.status_code == 400
        assert "作为配方结果" in rejected_recipe_update.json()["detail"]


def test_banned_objects_are_rejected_by_loadout_daily_contest_and_trophies(monkeypatch):
    _clear_daily_contests()
    with TestClient(app) as client:
        attacker = _register(client, "ban-battle-attacker", "封禁挑战者")
        defender = _register(client, "ban-battle-defender", "封禁防守者")
        admin = _register(client, "ban-battle-admin", "封禁战斗管理员")
        _make_admin("ban-battle-admin")
        _prepare_solo_loadout(client, attacker)
        _prepare_solo_loadout(client, defender)
        defender_trophy_id = _grant_named_object("ban-battle-defender", f"封禁战利品{_unique_label()}")
        with SessionLocal() as db:
            attacker_user = db.scalar(select(User).where(User.login == "ban-battle-attacker"))
            assert attacker_user is not None
            banned_creature = object_catalog.create_game_object(
                db,
                name=f"封禁生物{_unique_label()}",
                emoji="🧍",
                type="creature",
                description="封禁测试生物。",
                character_summary="封禁生物",
                background="现实",
                specialty="测试",
                weakness="测试",
            )
            assert set_object(db, attacker_user.id, banned_creature.id)
            db.add(PlayerDiscovery(user_id=attacker_user.id, object_id=banned_creature.id, method="test"))
            db.commit()
            banned_creature_id = banned_creature.id

        ban_creature = client.patch(
            f"/api/admin/objects/{banned_creature_id}",
            json={"is_banned": True, "ban_reason": "测试封禁生物"},
            cookies=admin,
        )
        assert ban_creature.status_code == 200, ban_creature.text

        save_blocked = client.put(
            "/api/loadouts/solo",
            json={"members": [{"character_id": banned_creature_id, "equipment_ids": []}]},
            cookies=attacker,
        )
        assert save_blocked.status_code == 400
        assert "对象已被封禁" in save_blocked.json()["detail"]

        daily_blocked = client.post("/api/daily-contest/submit", json={"object_id": banned_creature_id}, cookies=attacker)
        assert daily_blocked.status_code == 400
        assert "提交日赛" in daily_blocked.json()["detail"]

        ban_trophy = client.patch(
            f"/api/admin/objects/{defender_trophy_id}",
            json={"is_banned": True, "ban_reason": "测试封禁战利品"},
            cookies=admin,
        )
        assert ban_trophy.status_code == 200, ban_trophy.text
        _force_match(monkeypatch, "ban-battle-defender")

        async def attacker_wins(_attacker, _defender, **_kwargs):
            result = _battle_result("attacker", "挑战方获胜。")
            return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

        monkeypatch.setattr(battle_service, "judge_battle", attacker_wins)
        battle = client.post("/api/battles/match", json={"mode": "solo", "scene_id": "casual"}, cookies=attacker)
        assert battle.status_code == 200, battle.text
        assert battle.json()["trophy"]["status"] == "not_applicable"
        assert battle.json()["wish_points_awarded"] == 1


def test_speedrun_bootstrap_and_admin_main_challenge():
    with TestClient(app) as client:
        login = f"speedrun-admin-{_unique_label()}"
        admin = _register(client, login, "竞速后台")
        _make_admin(login)
        with SessionLocal() as db:
            challenge = object_catalog.create_game_object(
                db,
                name=f"竞速目标{_unique_label()}",
                emoji="🏁",
                type="item",
                description="竞速后台测试目标。",
            )
            db.commit()
            challenge_id = challenge.id

        bootstrap = client.get("/api/speedruns/bootstrap", cookies=admin)
        assert bootstrap.status_code == 200, bootstrap.text
        assert bootstrap.json()["max_steps"] == 200
        assert bootstrap.json()["main_challenge"]["object_id"] == 96449
        assert len(bootstrap.json()["initial_objects"]) == 4

        current = client.get("/api/admin/speedruns/main-challenge", cookies=admin)
        assert current.status_code == 200, current.text
        assert current.json()["main_challenge"]["object_id"] == 96449

        missing = client.patch("/api/admin/speedruns/main-challenge", json={"object_id": 99999999}, cookies=admin)
        assert missing.status_code == 404

        updated = client.patch("/api/admin/speedruns/main-challenge", json={"object_id": challenge_id}, cookies=admin)
        assert updated.status_code == 200, updated.text
        assert updated.json()["main_challenge"]["object"]["id"] == challenge_id
        with SessionLocal() as db:
            setting = db.get(SpeedrunChallengeSetting, "main")
            assert setting is not None
            assert setting.object_id == challenge_id
            audit = db.scalar(
                select(AdminAudit).where(AdminAudit.action == "update_speedrun_main_challenge").order_by(AdminAudit.id.desc())
            )
            assert audit is not None


def test_speedrun_craft_submit_tokens_and_leaderboard(monkeypatch):
    with TestClient(app) as client:
        cookies = _register(client, f"speedrun-player-{_unique_label()}", "竞速玩家")
        bootstrap = client.get("/api/speedruns/bootstrap", cookies=cookies)
        assert bootstrap.status_code == 200, bootstrap.text
        initial = bootstrap.json()["initial_objects"]
        by_name = {item["name"]: item for item in initial}
        inventory_ids = [item["id"] for item in initial]
        water_id = by_name["水"]["id"]
        fire_id = by_name["火"]["id"]

        failure_key = craft_service.recipe_cache_key("add", water_id, water_id)
        monkeypatch.setitem(craft_service.recipe_cache, failure_key, craft_service.RecipeCacheValue(True, None, "没有形成新对象"))
        failed = client.post(
            "/api/speedruns/craft",
            json={
                "step_index": 1,
                "inventory_object_ids": inventory_ids,
                "previous_step_token": None,
                "ingredient_ids": [water_id, water_id],
                "operation": "add",
            },
            cookies=cookies,
        )
        assert failed.status_code == 200, failed.text
        assert failed.json()["success"] is False
        assert failed.json()["step_token"]

        crafted = client.post(
            "/api/speedruns/craft",
            json={
                "step_index": 1,
                "inventory_object_ids": inventory_ids,
                "previous_step_token": None,
                "ingredient_ids": [water_id, fire_id],
                "operation": "add",
            },
            cookies=cookies,
        )
        assert crafted.status_code == 200, crafted.text
        body = crafted.json()
        assert body["success"] is True
        token = body["step_token"]
        result_id = body["result"]["id"]
        assert result_id in body["inventory_object_ids"]
        result = next(item for item in _objects(client, cookies) if item["id"] == result_id)
        assert result["discovery_method"] == "speedrun"

        tampered = client.post(
            "/api/speedruns/submit",
            json={"result_object_id": result_id, "steps": [{"token": token + "x"}]},
            cookies=cookies,
        )
        assert tampered.status_code == 400

        submit = client.post(
            "/api/speedruns/submit",
            json={"result_object_id": result_id, "steps": [{"token": token}]},
            cookies=cookies,
        )
        assert submit.status_code == 200, submit.text
        submit_body = submit.json()
        assert submit_body["improved"] is True
        assert submit_body["record"]["step_count"] == 1
        assert submit_body["record"]["steps"][0]["result"]["id"] == result_id
        assert submit_body["leaderboard"]["current_player"]["step_count"] == 1
        assert submit_body["leaderboard"]["total_challenge_count"] >= 1

        repeat = client.post(
            "/api/speedruns/submit",
            json={"result_object_id": result_id, "steps": [{"token": token}]},
            cookies=cookies,
        )
        assert repeat.status_code == 200, repeat.text
        assert repeat.json()["improved"] is False
        assert repeat.json()["record"]["challenge_count"] == 2
        assert repeat.json()["leaderboard"]["current_player"]["challenge_count"] == 2

        with SessionLocal() as db:
            setting = db.get(SpeedrunChallengeSetting, "main")
            if setting is None:
                setting = SpeedrunChallengeSetting(key="main")
                db.add(setting)
            setting.object_id = result_id
            db.commit()

        id_query = client.get(f"/api/speedruns/leaderboard?object_id={result_id}", cookies=cookies)
        assert id_query.status_code == 400
        assert "不支持对象 ID 查询" in id_query.text

        leaderboard = client.get("/api/speedruns/leaderboard", cookies=cookies)
        assert leaderboard.status_code == 200, leaderboard.text
        assert leaderboard.json()["object"]["id"] == result_id
        assert leaderboard.json()["entries"][0]["step_count"] <= leaderboard.json()["current_player"]["step_count"]

        detail = client.get(f"/api/speedruns/records/{submit_body['record']['id']}", cookies=cookies)
        assert detail.status_code == 200, detail.text
        assert detail.json()["steps"][0]["ingredient_a"]["id"] == water_id

        over_limit = client.post(
            "/api/speedruns/craft",
            json={
                "step_index": 201,
                "inventory_object_ids": body["inventory_object_ids"],
                "previous_step_token": token,
                "ingredient_ids": [water_id, result_id],
                "operation": "add",
            },
            cookies=cookies,
        )
        assert over_limit.status_code == 400

        with SessionLocal() as db:
            record = db.scalar(select(SpeedrunRecord).where(SpeedrunRecord.user_id == submit_body["record"]["user_id"]))
            assert record is not None
            assert record.challenge_count == 2


def test_custom_battle_scene_charges_after_review_and_deduplicates_requests(monkeypatch):
    from backend.app.routers import scenes as scenes_router

    async def approve_review(*_args, **_kwargs):
        result = LLMCustomSceneReviewResult(
            approved=True,
            reason="场景边界清晰，可以用于严格战斗审核。",
            battle_background="幻想",
            review_rules=["只允许蒸汽技术和群岛航海体系内的对象。", "拒绝现代军械和无关神话力量。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def reject_review(*_args, **_kwargs):
        result = LLMCustomSceneReviewResult(
            approved=False,
            reason="场景以极端血腥细节作为核心展示。",
            battle_background="幻想",
            review_rules=["对象必须符合场景边界。", "拒绝无关对象。"],
            violation_category="extreme_gore",
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(scenes_router, "review_custom_battle_scene", approve_review)
    with TestClient(app) as client:
        login = f"custom-scene-create-{_unique_label()}"
        cookies = _register(client, login, f"造景者{_unique_label()}")
        _set_diamonds(login, 10_000)
        payload = {
            "icon": "🏝️",
            "title": "蒸汽群岛争夺战",
            "description": "浮空群岛由蒸汽舰队和机械工坊争夺，补给航线与高空风暴决定战局走向。",
        }
        invalid_icon = client.post("/api/battle-scenes/custom", json={**payload, "icon": "A"}, cookies=cookies)
        assert invalid_icon.status_code == 400
        assert _current_user(client, cookies)["diamonds"] == 10_000
        created = client.post("/api/battle-scenes/custom", json=payload, cookies=cookies)
        assert created.status_code == 200, created.text
        body = created.json()
        assert body["diamonds"] == 5_000
        assert body["scene"]["source"] == "custom"
        assert body["scene"]["revision"] == 1
        assert body["scene"]["status"] == "active"
        assert body["scene"]["in_description_edit_window"] is True
        assert body["scene"]["can_edit"] is True
        assert body["scene"]["description_edit_window_ends_at"] > body["scene"]["created_at"]

        duplicate = client.post("/api/battle-scenes/custom", json=payload, cookies=cookies)
        assert duplicate.status_code == 200, duplicate.text
        assert duplicate.json()["scene"]["id"] == body["scene"]["id"]
        assert duplicate.json()["diamonds"] == 5_000

        public = client.get("/api/battle-scenes", cookies=cookies)
        assert public.status_code == 200, public.text
        custom = next(item for item in public.json() if item["id"] == body["scene"]["id"])
        assert custom["creator_nickname"].startswith("造景者")
        assert custom["heat"] == 0

        monkeypatch.setattr(scenes_router, "review_custom_battle_scene", reject_review)
        rejected = client.post(
            "/api/battle-scenes/custom",
            json={**payload, "description": "场景把细致肢解、虐杀和器官展示作为核心卖点，并持续描写极端血腥过程。"},
            cookies=cookies,
        )
        assert rejected.status_code == 400
        assert _current_user(client, cookies)["diamonds"] == 5_000

        async def fail_review(*_args, **_kwargs):
            raise RuntimeError("provider unavailable")

        monkeypatch.setattr(scenes_router, "review_custom_battle_scene", fail_review)
        failed = client.post(
            "/api/battle-scenes/custom",
            json={**payload, "title": "另一座蒸汽群岛"},
            cookies=cookies,
        )
        assert failed.status_code == 502
        assert _current_user(client, cookies)["diamonds"] == 5_000


def test_custom_scene_update_invalidates_loadouts_and_archive_blocks_battle(monkeypatch):
    from backend.app.routers import loadouts as loadouts_router
    from backend.app.routers import scenes as scenes_router
    from backend.app.services.llm import LLMLoadoutReviewResult

    async def approve_scene(*_args, **_kwargs):
        result = LLMCustomSceneReviewResult(
            approved=True,
            reason="测试场景审核通过。",
            battle_background="幻想",
            review_rules=["只允许雾都工业时代能够承载的对象。", "拒绝现代和神话级对象。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def approve_loadout(*_args, **_kwargs):
        result = LLMLoadoutReviewResult(approved=True, reason="测试阵容审核通过。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(scenes_router, "review_custom_battle_scene", approve_scene)
    monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", approve_loadout)
    with TestClient(app) as client:
        login = f"custom-scene-update-{_unique_label()}"
        cookies = _register(client, login, f"改景者{_unique_label()}")
        _set_diamonds(login, 5_000)
        payload = {
            "icon": "🌫️",
            "title": "蒸汽雾都夜战",
            "description": "煤烟覆盖的雾都由齿轮警备队巡逻，蒸汽管网、狭窄街巷和钟楼构成战场。",
        }
        created = client.post("/api/battle-scenes/custom", json=payload, cookies=cookies)
        assert created.status_code == 200, created.text
        scene_id = created.json()["scene"]["id"]
        database_id = int(scene_id.removeprefix("custom-"))
        _prepare_solo_loadout(client, cookies)
        character = _object_named(client, cookies, "人")
        equipment = _object_named(client, cookies, "剑")
        saved = client.put(
            "/api/loadouts/solo",
            json={"scene_id": scene_id, "members": [{"character_id": character["id"], "equipment_ids": [equipment["id"]]}]},
            cookies=cookies,
        )
        assert saved.status_code == 200, saved.text

        with SessionLocal() as db:
            scene = db.get(CustomBattleScene, database_id)
            assert scene is not None
            cache = db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_id))
            assert cache is not None
            cache.entries_json = '[{"rank": 1}]'
            db.commit()

        title_blocked = client.patch(
            f"/api/battle-scenes/custom/{scene_id}",
            json={**payload, "title": "调试期内改名", "description": "煤烟覆盖的雾都进入宵禁，蒸汽警备队和地下管网重新划定战斗边界。"},
            cookies=cookies,
        )
        assert title_blocked.status_code == 429
        assert "可随时修改场景描述" in title_blocked.text

        updated = client.patch(
            f"/api/battle-scenes/custom/{scene_id}",
            json={**payload, "description": "煤烟覆盖的雾都进入宵禁，蒸汽警备队、地下管网和移动钟楼重新划定战斗边界。"},
            cookies=cookies,
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["scene"]["revision"] == 2
        assert updated.json()["scene"]["in_description_edit_window"] is True
        updated_again = client.patch(
            f"/api/battle-scenes/custom/{scene_id}",
            json={**payload, "description": "煤烟雾都切换到黎明宵禁，蒸汽警备队、地下管网与移动钟楼共同重塑战斗边界。"},
            cookies=cookies,
        )
        assert updated_again.status_code == 200, updated_again.text
        assert updated_again.json()["scene"]["revision"] == 3
        with SessionLocal() as db:
            loadout = db.scalar(select(Loadout).where(Loadout.scene_id == scene_id, Loadout.user_id == _current_user(client, cookies)["id"]))
            assert loadout is not None
            assert loadout.review_status == "stale"
            cache = db.scalar(select(SceneLeaderboardCache).where(SceneLeaderboardCache.scene_id == scene_id))
            assert cache is not None
            assert cache.entries_json == "[]"
            scene = db.get(CustomBattleScene, database_id)
            assert scene is not None
            scene.created_at = datetime.now(timezone.utc) - timedelta(days=2)
            db.commit()

        cooling_down = client.patch(
            f"/api/battle-scenes/custom/{scene_id}",
            json={**payload, "description": "调试窗口结束后，冷却期内的场景描述修改仍然应当被服务端拒绝。"},
            cookies=cookies,
        )
        assert cooling_down.status_code == 429

        archived = client.post(f"/api/battle-scenes/custom/{scene_id}/archive", cookies=cookies)
        assert archived.status_code == 200, archived.text
        assert archived.json()["scene"]["status"] == "archived"
        blocked = client.post("/api/battles/match", json={"mode": "solo", "scene_id": scene_id}, cookies=cookies)
        assert blocked.status_code == 400
        restore = client.post(f"/api/battle-scenes/custom/{scene_id}/restore", cookies=cookies)
        assert restore.status_code == 429


def test_admin_disabled_custom_scene_cannot_be_restored_by_owner(monkeypatch):
    from backend.app.routers import scenes as scenes_router

    async def approve_scene(*_args, **_kwargs):
        result = LLMCustomSceneReviewResult(
            approved=True,
            reason="测试场景审核通过。",
            battle_background="历史",
            review_rules=["只允许古代港口范围内的对象。", "拒绝现代科技。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(scenes_router, "review_custom_battle_scene", approve_scene)
    with TestClient(app) as client:
        owner_login = f"custom-scene-owner-{_unique_label()}"
        owner = _register(client, owner_login, f"港主{_unique_label()}")
        _set_diamonds(owner_login, 5_000)
        admin_login = f"custom-scene-admin-{_unique_label()}"
        admin = _register(client, admin_login, f"场景管理员{_unique_label()}")
        _make_admin(admin_login)
        created = client.post(
            "/api/battle-scenes/custom",
            json={
                "icon": "⛵",
                "title": "古港风暴争夺",
                "description": "季风抵达古代港口，商船、岸防弩炮、仓库守卫和狭窄水道共同限制交战方式。",
            },
            cookies=owner,
        )
        assert created.status_code == 200, created.text
        scene_id = created.json()["scene"]["id"]
        database_id = int(scene_id.removeprefix("custom-"))
        disabled = client.patch(
            f"/api/admin/battle-scenes/custom/{database_id}",
            json={"status": "admin_disabled", "reason": "测试强制下架"},
            cookies=admin,
        )
        assert disabled.status_code == 200, disabled.text
        assert disabled.json()["status"] == "admin_disabled"
        owner_restore = client.post(f"/api/battle-scenes/custom/{scene_id}/restore", cookies=owner)
        assert owner_restore.status_code == 403
        restored = client.patch(
            f"/api/admin/battle-scenes/custom/{database_id}",
            json={"status": "active", "reason": "测试恢复公开"},
            cookies=admin,
        )
        assert restored.status_code == 200, restored.text
        assert restored.json()["status"] == "active"


def test_custom_scene_matches_strict_battle_and_reports_unique_heat(monkeypatch):
    from backend.app.routers import loadouts as loadouts_router
    from backend.app.routers import scenes as scenes_router
    from backend.app.services.llm import LLMLoadoutReviewResult

    async def approve_scene(*_args, **_kwargs):
        result = LLMCustomSceneReviewResult(
            approved=True,
            reason="测试场景审核通过。",
            battle_background="幻想",
            review_rules=["只允许月面采矿城能够承载的对象。", "必须考虑真空和低重力。"],
        )
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def approve_loadout(*_args, **_kwargs):
        result = LLMLoadoutReviewResult(approved=True, reason="测试阵容审核通过。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    async def attacker_wins(*_args, **_kwargs):
        result = _battle_result("attacker", "挑战方控制了月面采矿城。")
        return TimedResult(data=result, raw=result.model_dump_json(), latency_ms=1)

    monkeypatch.setattr(scenes_router, "review_custom_battle_scene", approve_scene)
    monkeypatch.setattr(loadouts_router, "review_loadout_for_scene", approve_loadout)
    monkeypatch.setattr(battle_service, "judge_battle", attacker_wins)
    with TestClient(app) as client:
        owner_login = f"custom-heat-owner-{_unique_label()}"
        rival_login = f"custom-heat-rival-{_unique_label()}"
        owner = _register(client, owner_login, f"月城甲{_unique_label()}")
        rival = _register(client, rival_login, f"月城乙{_unique_label()}")
        _set_diamonds(owner_login, 5_000)
        created = client.post(
            "/api/battle-scenes/custom",
            json={
                "icon": "🌕",
                "title": "月面采矿城断电夜",
                "description": "月面采矿城突然断电，低重力隧道、氧气储备和工程车辆成为双方争夺的关键资源。",
            },
            cookies=owner,
        )
        assert created.status_code == 200, created.text
        scene_id = created.json()["scene"]["id"]
        for cookies in (owner, rival):
            _prepare_solo_loadout(client, cookies)
            character = _object_named(client, cookies, "人")
            saved = client.put(
                "/api/loadouts/solo",
                json={"scene_id": scene_id, "members": [{"character_id": character["id"], "equipment_ids": []}]},
                cookies=cookies,
            )
            assert saved.status_code == 200, saved.text
        _force_match(monkeypatch, rival_login)
        battle = client.post("/api/battles/match", json={"mode": "solo", "scene_id": scene_id}, cookies=owner)
        assert battle.status_code == 200, battle.text
        body = battle.json()
        assert body["scene"]["source"] == "custom"
        assert body["scene"]["revision"] == 1
        assert body["wish_points_awarded"] == 1
        scenes = client.get("/api/battle-scenes", cookies=owner)
        assert scenes.status_code == 200, scenes.text
        custom = next(item for item in scenes.json() if item["id"] == scene_id)
        assert custom["heat"] == 2


def test_object_ban_migration_fields_exist():
    with TestClient(app):
        inspector = inspect(engine)
        columns = {column["name"] for column in inspector.get_columns("objects")}
        assert {"is_banned", "ban_reason", "banned_at", "banned_by_user_id"}.issubset(columns)

        with SessionLocal() as db:
            current_max = object_catalog.current_max_object_id(db)
            db.add(
                GameObject(
                    id=current_max + 2,
                    name=f"缺口测试{_unique_label()}",
                    emoji="✨",
                    type="item",
                    description="缺口测试对象",
                )
            )
            db.flush()
            report = combined_consistency_report(db)
            assert report.ok
            assert any("object ids are not continuous" in warning for warning in report.warnings)
            db.rollback()
