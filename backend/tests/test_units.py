from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault(
    "HEROCRAFT_DATABASE_URL",
    f"sqlite:///{Path(tempfile.gettempdir()) / f'herocraft-unit-{uuid.uuid4().hex}.db'}",
)
os.environ.setdefault("HEROCRAFT_LLM_MOCK", "true")

from backend.app.db import Base  # noqa: E402
from backend.app.models import DailyContestSubmission, GameObject, Loadout, PlayerBitmap, Recipe, User  # noqa: E402
from backend.app.services.battle import (  # noqa: E402
    elo_delta,
    equipment_effect_context,
    infer_equipment_background,
    loadout_background_pool,
    loadout_to_snapshot,
    reset_daily_counters,
)
from backend.app.services.bitmap import MAX_OBJECT_ID, bitmap_difference_ids, discovered_ids_from_bitmap, has_object, set_object  # noqa: E402
from backend.app.services import bootstrap as bootstrap_service  # noqa: E402
from backend.app.services.consistency import check_recipe_cache_consistency  # noqa: E402
from backend.app.services.craft import RecipeCacheValue, load_recipe_cache, normalize_pair, recipe_cache, recipe_cache_key  # noqa: E402
from backend.app.services.language import normalize_emoji_text  # noqa: E402
from backend.app.services.llm import (  # noqa: E402
    LLMBattleResult,
    LLMDailyContestJudgment,
    LLMDailyContestTheme,
    LLMObjectResult,
    build_battle_prompt,
    build_daily_contest_judgment_prompt,
    build_daily_contest_theme_prompt,
    _craft_prompt,
    _mock_craft_result,
)
from backend.app.services import runtime_logging  # noqa: E402
from backend.app.services.runtime_logging import sanitize_for_log  # noqa: E402
from backend.app.services.tasks import ScheduledJob, ScheduledTaskManager  # noqa: E402
from backend.app.services.economy import STAMINA_MAX, settle_stamina, stamina_next_recovery_at  # noqa: E402


def _memory_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)()


def test_bitmap_difference_ids_returns_source_only_bits():
    source = bytes([0b0010_1101, 0b0000_0010])
    excluded = bytes([0b0000_1001])

    assert bitmap_difference_ids(source, excluded) == [3, 6, 10]


def test_llm_object_schema_enforces_game_requirements():
    creature = LLMObjectResult(
        success=True,
        name="人",
        emoji="🧍",
        type="creature",
        description="普通人类。",
        character_summary="会学习、协作并使用工具的普通人。",
        background="现实",
        specialty="学习协作",
        weakness="需要休息",
        basis_category="现实机制",
        basis_note="现实存在的人类。",
    )
    creature.validate_for_game()
    LLMObjectResult(
        success=True,
        name="DNA",
        emoji="🧬",
        type="item",
        basis_category="现实机制",
        basis_note="DNA 是现实中的遗传物质缩写。",
    ).validate_for_game()
    LLMObjectResult(
        success=True,
        name="霍比特人",
        emoji="🧙",
        type="creature",
        description="出处：《霍比特人》，托尔金作品中的虚构族群。",
        character_summary="托尔金作品中的虚构族群。",
        background="幻想",
        specialty="隐秘行动",
        weakness="体型较小",
        basis_category="幻想作品",
        basis_note="出处：《霍比特人》，该族群有明确作品来源。",
    ).validate_for_game()
    LLMObjectResult(
        success=True,
        name="火之祭祀场",
        emoji="🔥",
        type="item",
        description="出处：《Dark Souls》，游戏中的关键场所意象。",
        basis_category="幻想作品",
        basis_note="出处：《Dark Souls》，该结果来自明确的游戏作品。",
    ).validate_for_game()
    LLMObjectResult(
        success=True,
        name="沙丘香料",
        emoji="✨",
        type="item",
        description="出处：Dune，科幻作品中的香料意象。",
        basis_category="幻想作品",
        basis_note="出处：Dune，该结果来自明确的科幻作品。",
    ).validate_for_game()
    LLMObjectResult(
        success=True,
        name="生命",
        emoji="🧬",
        type="concept",
        description="抽象生命概念。",
        basis_category="抽象概念",
        basis_note="由输入抽象出的概念。",
    ).validate_for_game()
    LLMObjectResult(
        success=True,
        name="盘古",
        emoji="🌍",
        type="creature",
        description="开天辟地的创世神。",
        character_summary="中国神话中的创世神。",
        background="神话",
        specialty="开天辟地",
        weakness="依赖神话叙事",
        basis_category="神话传统",
        basis_note="盘古有中国神话传统来源。",
    ).validate_for_game()
    traditional = LLMObjectResult(
        success=True,
        name="龍騎士",
        emoji="🐉",
        type="creature",
        description="駕馭龍的神話戰士。",
        character_summary="駕馭龍的戰士。",
        background="神话",
        specialty="龍騎突擊",
        weakness="依賴神話敘事",
        basis_category="神话传统",
        basis_note="龍騎士可視作穩定的神話母題。",
    )
    traditional.validate_for_game()
    assert traditional.name == "龙骑士"
    assert traditional.description == "驾驭龙的神话战士。"

    many_suns = LLMObjectResult(
        success=True,
        name="十日并出",
        emoji="☀️☀️☀️☀️☀️☀️☀️☀️☀️☀️",
        type="concept",
        description="后羿射日神话中的极端天象。",
        basis_category="神话传统",
        basis_note="十日并出有中国神话传统来源。",
    )
    many_suns.validate_for_game()
    assert many_suns.emoji == "☀️☀️☀️☀️"

    ghost = LLMObjectResult(
        success=True,
        name="鬼",
        emoji="👻",
        type="creature",
        description="怪谈和幻想作品中的灵体对象。",
        character_summary="怪谈中的灵体。",
        background="神话",
        specialty="惊吓与穿行",
        weakness="战斗力边界有限",
        basis_category="神话传统",
        basis_note="鬼怪类对象按稳定幻想母题处理。",
    )
    ghost.validate_for_game()
    assert ghost.background == "神话"
    assert ghost.basis_category == "神话传统"

    first_dragon = LLMObjectResult(
        success=True,
        name="始龙",
        emoji="🐉",
        type="creature",
        description="原初龙类与创世级龙祖形象。",
        character_summary="原初龙祖。",
        background="历史",
        specialty="原初龙威",
        weakness="依赖神话叙事",
        basis_category="历史记录",
        basis_note="始龙是原初龙祖式神话对象。",
    )
    first_dragon.validate_for_game()
    assert first_dragon.background == "历史"
    assert first_dragon.basis_category == "历史记录"

    ancestral_dragon = LLMObjectResult(
        success=True,
        name="祖龙",
        emoji="🐉",
        type="creature",
        description="龙族始祖式神话存在。",
        character_summary="龙族始祖。",
        background="历史",
        specialty="始祖龙威",
        weakness="依赖神话叙事",
        basis_category="历史记录",
        basis_note="祖龙是始祖龙式神话对象。",
    )
    ancestral_dragon.validate_for_game()
    assert ancestral_dragon.background == "历史"
    assert ancestral_dragon.basis_category == "历史记录"

    failed = LLMObjectResult(success=False, failure_reason="無法形成有依據的新對象。")
    failed.validate_for_game()
    assert failed.failure_reason == "无法形成有依据的新对象。"

    with pytest.raises(ValueError):
        LLMObjectResult(
            success=True,
            name="Storm Blade",
            emoji="🗡️",
            type="equipment",
            description="英文名测试",
            basis_category="幻想作品",
            basis_note="测试",
        ).validate_for_game()

    unsourced_fantasy = LLMObjectResult(
        success=True,
        name="无源幻想人",
        emoji="🧙",
        type="creature",
        description="一个虚构作品人物。",
        character_summary="虚构人物。",
        background="幻想",
        specialty="测试",
        weakness="测试",
        basis_category="幻想作品",
        basis_note="测试",
    )
    unsourced_fantasy.validate_for_game()
    assert unsourced_fantasy.background == "幻想"

    with pytest.raises(ValueError):
        LLMObjectResult(
            success=True,
            name="火剑",
            emoji="🗡️",
            type="equipment",
            description="A fire sword from nowhere.",
            basis_category="幻想作品",
            basis_note="测试",
        ).validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(success=False, failure_reason="No grounded result.").validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(success=False, failure_reason="无法形成有依据的新对象。\ufffd").validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(
            success=True,
            name="空甲",
            emoji="🛡️",
            type="equipment",
            basis_category="现实机制",
            basis_note="测试",
        ).validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(success=True, name="空概念", emoji="💡", type="concept").validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(success=False).validate_for_game()

    with pytest.raises(ValidationError):
        LLMObjectResult(
            success=True,
            name="长简述生物",
            emoji="🧙",
            type="creature",
            description="测试",
            character_summary="过长" * 30,
            background="幻想",
            specialty="测试",
            weakness="测试",
            basis_category="幻想作品",
            basis_note="测试",
        )


def test_craft_prompt_requires_simplified_chinese():
    water = GameObject(id=1, name="水", emoji="💧", type="element", description="水")
    fire = GameObject(id=2, name="火", emoji="🔥", type="element", description="火")
    add_prompt = _craft_prompt(water, fire, "add")
    subtract_prompt = _craft_prompt(water, fire, "subtract")
    assert "Simplified Chinese" in add_prompt
    assert "Never use Traditional Chinese characters" in add_prompt
    assert "game, song, film, TV work, book" in add_prompt
    assert "Professional and domain-specific results are welcome" in add_prompt
    assert "Avoid sensitive political content" in add_prompt
    assert "Chinese modern or contemporary political history" in add_prompt
    assert "real contemporary political figures" in add_prompt
    assert "出处：《作品名》" in add_prompt
    assert "over-synthesizing super objects" in add_prompt
    assert "鬼/幽灵" in add_prompt
    assert "始龙/祖龙" in add_prompt
    assert "Simplified Chinese" in subtract_prompt


def test_llm_battle_schema_limits_summary_length():
    result = LLMBattleResult(winner="attacker", battle_summary="短战报")
    assert result.winner == "attacker"
    LLMBattleResult(winner="attacker", battle_summary="长" * 500)
    with pytest.raises(ValidationError):
        LLMBattleResult(winner="defender", battle_summary="长" * 501)


def test_equipment_background_inference_and_effect_context():
    assert infer_equipment_background(GameObject(name="盘古斧", emoji="🪓", type="equipment", description="盘古开天辟地的巨斧")) == "神话"
    assert infer_equipment_background(GameObject(name="魔法杖", emoji="🪄", type="equipment", description="释放魔法的法杖")) == "幻想"
    assert infer_equipment_background(GameObject(name="灵镜", emoji="🪞", type="equipment", description="能映照鬼魂或灵体的镜子")) == "幻想"
    assert infer_equipment_background(GameObject(name="航空母舰", emoji="🚢", type="equipment", description="大型现代海军舰艇")) == "现实"
    assert infer_equipment_background(GameObject(name="钢剑", emoji="🗡️", type="equipment", description="锻造钢制剑")) in {"现实", "历史"}

    lin = GameObject(name="林则徐", emoji="🧑", type="creature", background="历史", character_summary="历史人物")
    carrier = GameObject(name="航空母舰", emoji="🚢", type="equipment", description="需要庞大舰员、燃料、弹药与海上后勤的现代复杂系统")
    carrier_context = equipment_effect_context(carrier, lin, "历史")
    assert carrier_context["effect_limited_by_background"] is False
    assert carrier_context["complex_equipment"] is True
    assert carrier_context["requires_operator_judgment"] is True
    assert "前置条件" in carrier_context["usability_note"]

    wand_context = equipment_effect_context(
        GameObject(name="魔法杖", emoji="🪄", type="equipment", description="释放魔法的法杖"),
        lin,
        "历史",
    )
    assert wand_context["inferred_background"] == "幻想"
    assert wand_context["effect_limited_by_background"] is False
    assert wand_context["complex_equipment"] is False
    assert wand_context["requires_operator_judgment"] is False
    assert "默认可发挥合理效用" in wand_context["usability_note"]

    mythic_context = equipment_effect_context(
        GameObject(name="盘古斧", emoji="🪓", type="equipment", description="盘古开天辟地的神斧"),
        lin,
        "历史",
    )
    assert mythic_context["inferred_background"] == "神话"
    assert mythic_context["effect_limited_by_background"] is True
    assert mythic_context["requires_operator_judgment"] is True
    assert "画风差距明显" in mythic_context["effect_note"]


def test_loadout_snapshot_adds_equipment_battle_context():
    db = _memory_session()
    try:
        character = GameObject(name="林则徐", emoji="🧑", type="creature", background="历史", character_summary="历史人物")
        equipment = GameObject(name="盘古斧", emoji="🪓", type="equipment", description="盘古开天辟地的神斧")
        db.add_all([character, equipment])
        db.flush()
        loadout = Loadout(
            user_id=1,
            mode="solo",
            data_json=json.dumps({"members": [{"character_id": character.id, "equipment_ids": [equipment.id]}]}),
        )
        db.add(loadout)
        db.flush()
        snapshot = loadout_to_snapshot(db, loadout, "历史")
        equipment_snapshot = snapshot["members"][0]["equipment"][0]
        assert snapshot["battle_pool"] == "历史"
        assert equipment_snapshot["inferred_background"] == "神话"
        assert equipment_snapshot["effect_limited_by_background"] is True
        assert "林则徐" in equipment_snapshot["usability_note"]
    finally:
        db.close()


def test_battle_prompt_includes_equipment_adaptation_rules():
    prompt = build_battle_prompt(
        {"mode": "solo", "battle_pool": "历史", "members": []},
        {"mode": "solo", "battle_pool": "历史", "members": []},
        "古代竞技场",
        "晴朗",
    )
    assert "装备必须按使用者" in prompt
    assert "能源" in prompt
    assert "前置条件" in prompt
    assert "现实 < 历史 < 幻想 < 神话" in prompt
    assert "现实或历史池中" in prompt
    assert "不能凭魔法、神力、因果律或传说设定直接获胜" in prompt
    assert "Chinese modern or contemporary political history" in prompt
    assert "500" in prompt


def test_mock_craft_generates_natural_result_then_classifies():
    water = GameObject(id=1, name="水", emoji="💧", type="element")
    earth = GameObject(id=2, name="土", emoji="🪨", type="element")
    fire = GameObject(id=3, name="火", emoji="🔥", type="element")
    wind = GameObject(id=4, name="风", emoji="🌬️", type="element")

    plant = _mock_craft_result(water, earth)
    assert plant.success is True
    assert plant.name == "植物"
    assert plant.type == "element"

    life = _mock_craft_result(_result_to_object(plant), water)
    assert life.name == "生命"
    assert life.type == "concept"
    assert life.basis_category == "抽象概念"

    human = _mock_craft_result(_result_to_object(life), earth)
    assert human.name == "人"
    assert human.type == "creature"
    assert human.background == "现实"

    lava = _mock_craft_result(earth, fire)
    stone = _mock_craft_result(_result_to_object(lava), water)
    metal = _mock_craft_result(_result_to_object(stone), fire)
    sword = _mock_craft_result(_result_to_object(metal), _result_to_object(human))
    assert sword.name == "剑"
    assert sword.type == "equipment"

    dust = _mock_craft_result(earth, wind)
    assert dust.name == "尘埃"
    loop = _mock_craft_result(earth, _result_to_object(dust))
    assert loop.success is False
    assert loop.failure_reason is not None
    assert "简单拼接" in loop.failure_reason


def _result_to_object(result: LLMObjectResult) -> GameObject:
    assert result.name is not None
    assert result.emoji is not None
    assert result.type is not None
    return GameObject(name=result.name, emoji=result.emoji, type=result.type, description=result.description)


def test_recipe_cache_key_and_loader_are_orderless():
    assert normalize_pair(9, 3) == (3, 9)
    assert recipe_cache_key("add", 9, 3) == ("add", 3, 9)
    assert recipe_cache_key("subtract", 9, 3) == ("subtract", 9, 3)
    db = _memory_session()
    try:
        first = GameObject(id=1, name="甲", emoji="A", type="item")
        second = GameObject(id=2, name="乙", emoji="B", type="item")
        result = GameObject(id=3, name="丙", emoji="C", type="item")
        db.add_all([first, second, result])
        db.flush()
        db.add(Recipe(ingredient_a_id=1, ingredient_b_id=2, result_object_id=3, failed=False))
        db.commit()
        recipe_cache.clear()
        load_recipe_cache(db)
        assert recipe_cache[("add", 1, 2)] == RecipeCacheValue(False, 3, None)
    finally:
        recipe_cache.clear()
        db.close()


def test_recipe_cache_consistency_reloads_stale_entries_with_database_wording():
    db = _memory_session()
    try:
        db.add_all(
            [
                GameObject(id=1, name="甲", emoji="A", type="item"),
                GameObject(id=2, name="乙", emoji="B", type="item"),
                GameObject(id=3, name="丙", emoji="C", type="item"),
            ]
        )
        db.flush()
        db.add(Recipe(ingredient_a_id=1, ingredient_b_id=2, result_object_id=3, failed=False))
        db.commit()
        recipe_cache.clear()
        recipe_cache[("subtract", 12, 2)] = RecipeCacheValue(False, 3, None)

        report = check_recipe_cache_consistency(db)

        assert report.ok
        assert any("stale pairs" in warning for warning in report.warnings)
        assert not any("sqlite recipes" in error for error in report.errors)
        assert ("subtract", 12, 2) not in recipe_cache
        assert ("add", 1, 2) in recipe_cache
    finally:
        recipe_cache.clear()
        db.close()


def test_normalize_emoji_text_limits_clusters():
    assert normalize_emoji_text("☀️☀️☀️☀️☀️☀️") == "☀️☀️☀️☀️"
    assert normalize_emoji_text("") == "✨"


def test_loadout_background_pool_uses_highest_member_background():
    db = _memory_session()
    try:
        db.add_all(
            [
                GameObject(
                    id=1,
                    name="人",
                    emoji="🧍",
                    type="creature",
                    background="现实",
                    description="现实人类",
                    character_summary="普通人",
                    specialty="协作",
                    weakness="需要休息",
                ),
                GameObject(
                    id=2,
                    name="林则徐",
                    emoji="📜",
                    type="creature",
                    background="历史",
                    description="清朝官员",
                    character_summary="历史人物",
                    specialty="禁烟",
                    weakness="凡人",
                ),
                GameObject(
                    id=3,
                    name="盘古",
                    emoji="🌍",
                    type="creature",
                    background="神话",
                    description="创世神",
                    character_summary="神话创世神",
                    specialty="开天辟地",
                    weakness="神话叙事",
                ),
            ]
        )
        loadout = Loadout(user_id=1, mode="team", data_json='{"members":[{"character_id":1},{"character_id":2},{"character_id":3}]}')
        db.add(loadout)
        db.flush()
        assert loadout_background_pool(db, loadout) == "神话"
    finally:
        db.close()


def test_elo_delta_rewards_lower_rated_winner_more():
    even = elo_delta(1000, 1000)
    favorite = elo_delta(1200, 1000)
    underdog = elo_delta(1000, 1200)
    assert even == 16
    assert 1 <= favorite < even < underdog


def test_daily_counter_reset_only_when_date_changes():
    yesterday = date.today() - timedelta(days=1)
    user = User(
        login="daily",
        nickname="每日",
        password_hash="x",
        battle_chances=0,
        battle_chances_date=yesterday,
        sync_count=2,
        sync_count_date=yesterday,
    )
    reset_daily_counters(user)
    assert user.battle_chances == 5
    assert user.sync_count == 0
    assert user.battle_chances_date == date.today()
    assert user.sync_count_date == date.today()

    user.battle_chances = 3
    user.sync_count = 1
    reset_daily_counters(user)
    assert user.battle_chances == 3
    assert user.sync_count == 1


def test_bitmap_set_has_and_range_checks():
    db = _memory_session()
    try:
        assert has_object(db, 1, 7) is False
        assert set_object(db, 1, 7) is True
        assert set_object(db, 1, 7) is False
        assert has_object(db, 1, 7) is True
        assert set_object(db, 1, MAX_OBJECT_ID) is True
        bitmap = db.get(PlayerBitmap, 1)
        assert bitmap is not None
        assert 7 in discovered_ids_from_bitmap(bitmap.bits)
        assert MAX_OBJECT_ID in discovered_ids_from_bitmap(bitmap.bits)
    finally:
        db.close()


def test_stamina_recovers_one_point_every_three_minutes_up_to_cap():
    now = datetime(2026, 6, 30, 12, 0, tzinfo=timezone.utc)
    user = User(
        login="stamina",
        nickname="体力",
        password_hash="x",
        stamina=10,
        stamina_updated_at=now - timedelta(minutes=25),
    )
    settle_stamina(user, now)
    assert user.stamina == 18
    assert user.stamina_updated_at == now - timedelta(minutes=1)
    assert stamina_next_recovery_at(user, now) == now + timedelta(minutes=2)

    user.stamina = STAMINA_MAX - 1
    user.stamina_updated_at = now - timedelta(minutes=3)
    settle_stamina(user, now)
    assert user.stamina == STAMINA_MAX
    assert user.stamina_updated_at == now
    assert stamina_next_recovery_at(user, now) is None


def test_bitmap_discovered_ids_and_invalid_ids():
    db = _memory_session()
    try:
        set_object(db, 2, 1)
        set_object(db, 2, 8)
        set_object(db, 2, 9)
        bitmap = db.get(PlayerBitmap, 2)
        assert bitmap is not None
        assert discovered_ids_from_bitmap(bitmap.bits) == [1, 8, 9]
        with pytest.raises(ValueError):
            has_object(db, 2, 0)
        with pytest.raises(ValueError):
            set_object(db, 2, MAX_OBJECT_ID + 1)
    finally:
        db.close()


def test_runtime_log_sanitizer_redacts_sensitive_fields_and_truncates_long_text():
    payload = sanitize_for_log(
        {
            "login": "player",
            "password": "secret",
            "headers": {"Authorization": "Bearer token", "Cookie": "session=value"},
            "long": "x" * 600,
        }
    )
    assert payload["login"] == "player"
    assert payload["password"] == "[redacted]"
    assert payload["headers"]["Authorization"] == "[redacted]"
    assert payload["headers"]["Cookie"] == "[redacted]"
    assert payload["long"].endswith("...")
    assert len(payload["long"]) < 600


def test_error_log_file_records_exception_traceback_and_redacts_fields(monkeypatch, tmp_path):
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        if getattr(handler, "name", None) == runtime_logging.ERROR_FILE_HANDLER_NAME:
            root_logger.removeHandler(handler)
            handler.close()

    log_path = tmp_path / "backend-errors.log"
    monkeypatch.setenv("HEROCRAFT_ERROR_LOG_PATH", str(log_path))
    runtime_logging.configure_logging()

    try:
        raise RuntimeError("sample failure")
    except RuntimeError as exc:
        runtime_logging.log_exception_event(
            "test.exception",
            exc,
            password="secret",
            context="visible",
        )

    for handler in root_logger.handlers:
        handler.flush()
    text = log_path.read_text(encoding="utf-8")
    assert "test.exception" in text
    assert "RuntimeError: sample failure" in text
    assert "Traceback" in text
    assert "[redacted]" in text
    assert "secret" not in text


def test_scheduled_task_manager_runs_jobs_and_stops_cleanly():
    calls = []

    async def scenario():
        manager = ScheduledTaskManager([ScheduledJob("fast", 1, lambda: calls.append("ran"))])
        manager.start()
        await asyncio.sleep(1.2)
        await manager.stop()

    asyncio.run(scenario())
    assert calls == ["ran"]


def test_bootstrap_admin_handles_existing_nickname_conflict(monkeypatch):
    db = _memory_session()
    try:
        db.add(User(login="taken", nickname="管理员", password_hash="x"))
        db.commit()
        monkeypatch.setattr(
            bootstrap_service,
            "settings",
            SimpleNamespace(
                admin_login="bootstrap-admin",
                admin_nickname="管理员",
                admin_password="password123",
            ),
        )

        bootstrap_service.bootstrap_database(db)
        db.commit()

        admin = db.query(User).filter_by(login="bootstrap-admin").one()
        assert admin.is_admin is True
        assert admin.nickname != "管理员"
        assert admin.nickname.startswith("管理员-bootstrap-admin")
    finally:
        db.close()


def test_model_metadata_declares_operational_indexes():
    db = _memory_session()
    try:
        inspector = inspect(db.bind)
        indexes = {
            table: {index["name"] for index in inspector.get_indexes(table)}
            for table in (
                "users",
                "objects",
                "recipes",
                "battles",
                "messages",
                "season_standings",
                "daily_contests",
                "daily_contest_submissions",
            )
        }
        assert "ix_users_solo_elo_id" in indexes["users"]
        assert "ix_users_team_elo_id" in indexes["users"]
        assert "ix_users_solo_reality_elo_id" in indexes["users"]
        assert "ix_users_solo_history_elo_id" in indexes["users"]
        assert "ix_users_solo_fantasy_elo_id" in indexes["users"]
        assert "ix_users_team_reality_elo_id" in indexes["users"]
        assert "ix_users_team_history_elo_id" in indexes["users"]
        assert "ix_users_team_fantasy_elo_id" in indexes["users"]
        assert "ix_objects_type_name" in indexes["objects"]
        assert "ix_recipes_updated_id" in indexes["recipes"]
        assert "ix_battles_attacker_created" in indexes["battles"]
        assert "ix_battles_defender_created" in indexes["battles"]
        assert "ix_battles_mode_created" in indexes["battles"]
        assert "ix_battles_background_pool" in indexes["battles"]
        assert "ix_messages_user_created" in indexes["messages"]
        assert "ix_season_standings_season_mode_background_rank" in indexes["season_standings"]
        assert "ix_daily_contests_date" in indexes["daily_contests"]
        assert "ix_daily_contest_submissions_contest_rank" in indexes["daily_contest_submissions"]
        assert "ix_daily_contest_submissions_user_contest" in indexes["daily_contest_submissions"]
    finally:
        db.close()


def test_daily_contest_llm_schema_and_prompt_require_structured_chinese():
    theme = LLMDailyContestTheme(
        title="吃得最多的非神话生物",
        description="比较对象在非神话限制下的进食能力。",
        judging_goal="比较食量、进食方式与可持续性。",
        constraints=["不能是神话背景对象", "必须是生物", "需要能解释进食能力"],
    )
    theme.validate_for_game()
    judgment = LLMDailyContestJudgment(
        eligible=True,
        ranked_submission_ids=[-1, 3, 2],
        candidate_rank=1,
        judge_comment="候选对象食量更明确，因此排在第一。",
        comparison=["候选对象比当前第一名更符合主题。"],
    )
    judgment.validate_for_game(-1, {2, 3})
    string_comparison = LLMDailyContestJudgment.model_validate(
        {
            "eligible": True,
            "ranked_submission_ids": [3, 2],
            "candidate_rank": 1,
            "judge_comment": "候选对象更符合主题。",
            "comparison": "候选对象比当前对象更强。",
        }
    )
    string_comparison.validate_for_game(-1, {2, 3})
    assert string_comparison.ranked_submission_ids[0] == -1
    assert string_comparison.comparison == ["候选对象比当前对象更强。"]
    assert "Simplified Chinese" in build_daily_contest_theme_prompt("2026-07-01")
    judgment_prompt = build_daily_contest_judgment_prompt(
        {"title": "最安全的日常用品", "constraints": ["必须是人类制造的日常用品"]},
        {"submission_id": -1, "object": {"name": "雾", "type": "element"}},
        [],
    )
    assert "ranked_submission_ids" in judgment_prompt
    assert "comparison must be a JSON array" in judgment_prompt
    assert "Eligibility is a hard gate" in judgment_prompt
    assert "雾" in judgment_prompt
    assert "Eligible object types are item or equipment only" in judgment_prompt
    assert "fantasy setting" in judgment_prompt
    assert "Chinese modern or contemporary political history" in judgment_prompt
    theme_prompt = build_daily_contest_theme_prompt("2026-07-01")
    assert "fantasy setting" in theme_prompt
    assert "natural phenomena" in theme_prompt
    assert "Chinese modern or contemporary political history" in theme_prompt
