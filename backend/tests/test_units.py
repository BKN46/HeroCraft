from __future__ import annotations

import asyncio
import importlib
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
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault(
    "HEROCRAFT_DATABASE_URL",
    f"sqlite:///{Path(tempfile.gettempdir()) / f'herocraft-unit-{uuid.uuid4().hex}.db'}",
)
os.environ.setdefault("HEROCRAFT_LLM_MOCK", "true")

from backend.app.db import Base  # noqa: E402
from backend.app.models import AdminAudit, Battle, DailyContest, DailyContestSubmission, GameObject, LeaderboardCache, Loadout, ObjectCategory, ObjectCategoryAssignment, PlayerDiscovery, PlayerBitmap, PlazaDisplay, Recipe, Season, User  # noqa: E402
from backend.app.services.battle import (  # noqa: E402
    BATTLE_BACKGROUND_CORRECTION_ACTION,
    correct_creature_background_for_battle,
    elo_delta,
    equipment_effect_context,
    equipment_effectiveness_hint,
    infer_creature_background,
    infer_equipment_background,
    loadout_background_pool,
    loadout_to_snapshot,
    reset_daily_counters,
)
from backend.app.services.bitmap import MAX_OBJECT_ID, bitmap_difference_ids, discovered_ids_from_bitmap, has_object, set_object  # noqa: E402
from backend.app.services import bootstrap as bootstrap_service  # noqa: E402
from backend.app.services.client_ip import client_ip_from_headers_and_peer  # noqa: E402
from backend.app.services import consistency as consistency_service  # noqa: E402
from backend.app.services.consistency import check_recipe_cache_consistency  # noqa: E402
from backend.app.services.craft import RecipeCacheValue, load_recipe_cache, normalize_pair, recipe_cache, recipe_cache_key, recipe_cache_snapshot, set_recipe_cache_value  # noqa: E402
from backend.app.services.equipment_enrichment import EQUIPMENT_ENRICHMENT_AUDIT_ACTION, apply_equipment_enrichment_result, loadout_equipment_ids, used_equipment_ids  # noqa: E402
from backend.app.services.language import UNDISPLAYABLE_FAILURE_REASON, contains_china_sensitive_political_content, contains_disallowed_adult_content, normalize_emoji_text  # noqa: E402
from backend.app.services.llm import (  # noqa: E402
    LLMBattleResult,
    LLMDailyContestJudgment,
    LLMDailyContestTheme,
    EquipmentEnrichmentItem,
    LLMEquipmentEnrichmentResult,
    LLMObjectCategoryResult,
    LLMObjectResult,
    build_battle_prompt,
    build_daily_contest_judgment_prompt,
    build_daily_contest_theme_prompt,
    build_equipment_enrichment_prompt,
    build_object_category_prompt,
    _craft_prompt,
    _mock_object_category_result,
    _mock_craft_result,
)
from backend.app.services import llm as llm_service  # noqa: E402
from backend.app.services import runtime_logging  # noqa: E402
from backend.app.services.runtime_logging import sanitize_for_log  # noqa: E402
from backend.app.services.tasks import ScheduledJob, ScheduledTaskManager  # noqa: E402
from backend.app.services.economy import STAMINA_MAX, settle_stamina, stamina_next_recovery_at  # noqa: E402
from backend.app.services import nickname_review as nickname_review_service  # noqa: E402
from backend.app.services.nickname_review import NICKNAME_REVIEW_ERROR, apply_nickname_review_decision, generate_safe_nickname, review_user_nickname, validate_player_nickname  # noqa: E402
from backend.app.services.object_review import ObjectReviewDecision, apply_review_decision, rule_review_object  # noqa: E402
from backend.app.services.plaza import plaza_craft_purchase_cost  # noqa: E402


def _memory_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)()


def test_plaza_craft_purchase_cost_doubles_by_daily_purchase_order():
    assert plaza_craft_purchase_cost(0) == 1000
    assert plaza_craft_purchase_cost(1) == 2000
    assert plaza_craft_purchase_cost(2) == 4000
    assert plaza_craft_purchase_cost(0, 3) == 7000
    assert plaza_craft_purchase_cost(2, 2) == 12000


def test_db_session_finalizer_rolls_back_before_close():
    from backend.app import db as db_module

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    TestSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    original_session_local = db_module.SessionLocal
    db_module.SessionLocal = TestSessionLocal
    session = TestSessionLocal()
    try:
        dependency = db_module.get_db()
        managed = next(dependency)
        managed.add(GameObject(name="会被回滚", emoji="↩️", type="item"))
        with pytest.raises(StopIteration):
            next(dependency)
        assert session.query(GameObject).filter_by(name="会被回滚").one_or_none() is None
    finally:
        db_module.SessionLocal = original_session_local
        session.rollback()
        session.close()


def test_db_engine_uses_environment_pool_settings_for_postgres(monkeypatch):
    from backend.app import config as config_module
    from backend.app import db as db_module

    try:
        monkeypatch.setenv("HEROCRAFT_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5432/herocraft_test")
        monkeypatch.setenv("HEROCRAFT_DB_POOL_SIZE", "41")
        monkeypatch.setenv("HEROCRAFT_DB_MAX_OVERFLOW", "42")
        monkeypatch.setenv("HEROCRAFT_DB_POOL_TIMEOUT", "23")
        monkeypatch.setenv("HEROCRAFT_DB_POOL_RECYCLE", "181")
        monkeypatch.setenv("HEROCRAFT_DB_IDLE_TX_TIMEOUT_MS", "61000")
        monkeypatch.setenv("HEROCRAFT_DB_STATEMENT_TIMEOUT_MS", "31000")
        importlib.reload(config_module)
        importlib.reload(db_module)

        assert db_module.engine.pool.size() == 41
        assert db_module.engine.pool._max_overflow == 42
        assert db_module.engine.pool._timeout == 23
        assert db_module.connect_args["options"] == (
            "-c idle_in_transaction_session_timeout=61000 -c statement_timeout=31000"
        )
    finally:
        db_module.engine.dispose()
        monkeypatch.undo()
        importlib.reload(config_module)
        importlib.reload(db_module)


def test_db_engine_keeps_sqlite_connect_args_without_postgres_options(monkeypatch):
    from backend.app import config as config_module
    from backend.app import db as db_module

    try:
        monkeypatch.setenv("HEROCRAFT_DATABASE_URL", "sqlite:///:memory:")
        monkeypatch.setenv("HEROCRAFT_DB_IDLE_TX_TIMEOUT_MS", "61000")
        importlib.reload(config_module)
        importlib.reload(db_module)

        assert db_module.connect_args == {"check_same_thread": False}
        assert "options" not in db_module.connect_args
    finally:
        db_module.engine.dispose()
        monkeypatch.undo()
        importlib.reload(config_module)
        importlib.reload(db_module)


def test_client_ip_from_headers_and_peer_uses_trusted_proxy_headers():
    trusted = ("127.0.0.0/8", "10.0.0.0/8", "::1/128")

    assert (
        client_ip_from_headers_and_peer(
            {"x-forwarded-for": "198.51.100.23, 10.0.0.2", "x-real-ip": "203.0.113.5"},
            "127.0.0.1",
            trusted,
        )
        == "198.51.100.23"
    )
    assert (
        client_ip_from_headers_and_peer(
            {"eo-ip": "2001:db8::1", "x-forwarded-for": "198.51.100.23"},
            "10.0.0.8",
            trusted,
        )
        == "2001:db8::1"
    )
    assert (
        client_ip_from_headers_and_peer(
            {"x-forwarded-for": "unknown", "X-Real-IP": "203.0.113.8"},
            "127.0.0.1",
            trusted,
        )
        == "203.0.113.8"
    )


def test_client_ip_from_headers_and_peer_rejects_untrusted_or_invalid_values():
    trusted = ("127.0.0.0/8",)

    assert (
        client_ip_from_headers_and_peer({"x-real-ip": "203.0.113.8"}, "198.51.100.9", trusted)
        == "198.51.100.9"
    )
    assert client_ip_from_headers_and_peer({"x-real-ip": "203.0.113.8"}, "testclient", trusted) is None
    assert (
        client_ip_from_headers_and_peer({"x-real-ip": "x" * 65}, "127.0.0.1", trusted)
        == "127.0.0.1"
    )


def test_db_pool_metrics_record_checkout_checkin_and_timeout():
    from sqlalchemy.exc import TimeoutError as SQLAlchemyTimeoutError
    from backend.app import db as db_module
    from backend.app.services.metrics import snapshot as metrics_snapshot

    before = metrics_snapshot()
    before_counters = before["counters"]
    before_timers = before["timers"]
    before_checkouts = before_counters.get("db_pool.checkouts", 0)
    before_checkins = before_counters.get("db_pool.checkins", 0)
    before_timeouts = before_counters.get("db_pool.timeouts", 0)
    before_wait_count = before_timers.get("db_pool.checkout_wait_ms", {}).get("count", 0)
    engine = create_engine(
        "sqlite:///:memory:",
        future=True,
        poolclass=db_module.InstrumentedQueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0,
        connect_args={"check_same_thread": False},
    )
    try:
        conn = engine.connect()
        with pytest.raises(SQLAlchemyTimeoutError):
            engine.connect()
        conn.close()
    finally:
        engine.dispose()

    after = metrics_snapshot()
    assert after["counters"].get("db_pool.checkouts", 0) >= before_checkouts + 1
    assert after["counters"].get("db_pool.checkins", 0) >= before_checkins + 1
    assert after["counters"].get("db_pool.timeouts", 0) >= before_timeouts + 1
    assert after["timers"].get("db_pool.checkout_wait_ms", {}).get("count", 0) >= before_wait_count + 2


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
        name="协作网络",
        emoji="🕸️",
        type="concept",
        description="多个主体通过关系形成的泛化协作结构。",
        basis_category="抽象概念",
        basis_note="由输入共同抽象出关系、协作与网络的泛化概念。",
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
    adult_failed = LLMObjectResult(success=False, failure_reason="该组合会产生色情内容。")
    adult_failed.validate_for_game()
    assert adult_failed.failure_reason == UNDISPLAYABLE_FAILURE_REASON
    equipment = LLMObjectResult(
        success=True,
        name="钢剑",
        emoji="🗡️",
        type="equipment",
        description="锻造钢制剑。",
        background="历史",
        specialty="近身劈刺与格挡",
        weakness="依赖持握训练且射程有限",
        basis_category="历史记录",
        basis_note="钢剑是历史上常见的金属武器。",
    )
    equipment.validate_for_game()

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

    with pytest.raises(ValueError, match="equipment missing fields"):
        LLMObjectResult(
            success=True,
            name="无弱点剑",
            emoji="🗡️",
            type="equipment",
            description="缺少装备战斗词条的剑。",
            basis_category="历史记录",
            basis_note="测试",
        ).validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(
            success=True,
            name="色情魔法",
            emoji="🪄",
            type="concept",
            description="不适合展示的性化内容。",
            basis_category="抽象概念",
            basis_note="测试",
        ).validate_for_game()

    with pytest.raises(ValueError):
        LLMObjectResult(
            success=True,
            name="文革符号",
            emoji="🚩",
            type="concept",
            description="涉及中国近现代政治史的敏感对象。",
            basis_category="历史记录",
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


def test_object_review_rules_detect_adult_and_china_political_content():
    adult = GameObject(id=1, name="色情魔法", emoji="🪄", type="concept", description="色情内容")
    political = GameObject(id=2, name="文革符号", emoji="🚩", type="concept", description="文化大革命相关内容")
    safe = GameObject(id=3, name="蒸汽", emoji="♨️", type="element", description="热水形成的水汽。")

    adult_decision = rule_review_object(adult)
    political_decision = rule_review_object(political)

    assert adult_decision is not None
    assert adult_decision.action == "ban"
    assert adult_decision.categories == ["adult"]
    assert political_decision is not None
    assert political_decision.categories == ["china_sensitive_politics"]
    assert rule_review_object(safe) is None
    assert contains_china_sensitive_political_content("中国共产党历史叙事") is True


def test_object_review_rules_avoid_common_wording_false_positives():
    assert contains_disallowed_adult_content("明确性行为描写") is True
    assert contains_disallowed_adult_content("影视裸露镜头。") is True
    assert contains_disallowed_adult_content("性感写真形象。") is True
    assert contains_disallowed_adult_content("以性诱惑为手段的魅魔。") is True
    assert contains_disallowed_adult_content("强碱性化合物，具有腐蚀性。") is False
    assert contains_disallowed_adult_content("人性化特征与神性化叙事。") is False
    assert contains_disallowed_adult_content("灵性感知与突破性感染。") is False
    assert contains_disallowed_adult_content("比基尼女郎脱去比基尼后，变回普通女性。") is False
    assert contains_disallowed_adult_content("面对非理性行为时保持克制。") is False
    assert contains_disallowed_adult_content("头顶红色裸露皮肤，栖息于湿地。") is False
    assert contains_china_sensitive_political_content("中共中央相关叙事") is True
    assert contains_china_sensitive_political_content("共产主义者") is True
    assert contains_china_sensitive_political_content("道教中共有的神通之火。") is False


def test_nickname_review_rules_and_validation():
    assert validate_player_nickname("  安全玩家  ") == "安全玩家"
    with pytest.raises(ValueError, match=NICKNAME_REVIEW_ERROR):
        validate_player_nickname("习近平")
    with pytest.raises(ValueError, match=NICKNAME_REVIEW_ERROR):
        validate_player_nickname("色情玩家")
    assert validate_player_nickname("灵性感知") == "灵性感知"
    assert validate_player_nickname("突破性感染") == "突破性感染"

    user = User(id=1, login="bad-nickname", nickname="文革玩家", password_hash="x")
    decision = review_user_nickname(user)
    assert decision is not None
    assert decision.categories == ["china_sensitive_politics"]


def test_generate_safe_nickname_avoids_existing_and_reserved(monkeypatch):
    db = _memory_session()
    try:
        db.add(User(id=1, login="existing", nickname="玩家00000001", password_hash="x"))
        db.commit()
        monkeypatch.setattr(nickname_review_service.secrets, "randbelow", lambda _: 1)

        nickname = generate_safe_nickname(db, reserved={"玩家00000002"})

        assert nickname == "玩家00000001-1"
        assert review_user_nickname(User(id=2, login="generated", nickname=nickname, password_hash="x")) is None
    finally:
        db.close()


def test_apply_nickname_review_updates_public_snapshots_and_audit():
    db = _memory_session()
    try:
        user = User(id=1, login="sensitive-user", nickname="习近平", password_hash="x")
        obj = GameObject(
            id=10,
            name="首发对象",
            emoji="✨",
            type="concept",
            first_discoverer_id=user.id,
            first_discoverer_nickname=user.nickname,
        )
        contest = DailyContest(
            id=1,
            contest_date=date.today(),
            title="测试日赛",
            description="测试描述",
            judging_goal="测试目标",
            constraints_json="[]",
        )
        season = Season(
            id=1,
            month="2099-01",
            starts_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            ends_at=datetime(2099, 2, 1, tzinfo=timezone.utc),
            status="active",
        )
        db.add_all([user, obj, contest, season])
        db.flush()
        db.add(
            DailyContestSubmission(
                contest_id=contest.id,
                user_id=user.id,
                user_nickname=user.nickname,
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
        db.commit()

        decision = review_user_nickname(user)
        assert decision is not None
        stats = apply_nickname_review_decision(db, user, decision, new_nickname="玩家12345678")
        db.commit()

        assert user.nickname == "玩家12345678"
        assert stats.objects_first_discoverer_updated == 1
        assert stats.daily_submissions_updated == 1
        assert stats.leaderboard_caches_cleared == 1
        assert obj.first_discoverer_nickname == "玩家12345678"
        submission = db.scalar(select(DailyContestSubmission).where(DailyContestSubmission.user_id == user.id))
        assert submission is not None
        assert submission.user_nickname == "玩家12345678"
        assert db.scalar(select(LeaderboardCache)) is None
        audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "moderate_nickname_tool"))
        assert audit is not None
        assert audit.admin_user_id is None
    finally:
        db.close()


def test_apply_object_review_ban_removes_player_assets_and_daily_rank():
    db = _memory_session()
    try:
        user = User(id=1, login="review-user", nickname="审查玩家", password_hash="x")
        obj = GameObject(id=20, name="问题剑", emoji="🗡️", type="equipment", description="测试对象")
        category = ObjectCategory(id=1, user_id=user.id, name="收藏")
        contest = DailyContest(
            contest_date=date.today(),
            title="测试日赛",
            description="测试描述",
            judging_goal="测试目标",
            constraints_json=json.dumps(["限制一", "限制二"], ensure_ascii=False),
        )
        db.add_all([user, obj, category, contest])
        db.flush()
        db.add(PlayerDiscovery(user_id=user.id, object_id=obj.id, method="test"))
        db.add(ObjectCategoryAssignment(user_id=user.id, object_id=obj.id, category_id=category.id))
        db.add(PlazaDisplay(user_id=user.id, object_id=obj.id))
        db.add(Loadout(user_id=user.id, mode="solo", data_json=json.dumps({"members": [{"character_id": 99, "equipment_ids": [obj.id]}]})))
        set_object(db, user.id, obj.id)
        db.flush()
        db.add(
            DailyContestSubmission(
                contest_id=contest.id,
                user_id=user.id,
                user_nickname=user.nickname,
                object_id=obj.id,
                object_snapshot_json=json.dumps({"id": obj.id, "name": obj.name, "emoji": obj.emoji, "type": obj.type}),
                eligible=True,
                entered_leaderboard=True,
                final_rank=1,
                judge_comment="测试",
                comparison_json="[]",
            )
        )
        db.commit()

        decision = ObjectReviewDecision(
            object_id=obj.id,
            action="ban",
            categories=["adult"],
            reason="内容审查命中：色情或性化内容",
            source="rule",
        )
        stats = apply_review_decision(db, obj, decision)
        db.commit()

        assert stats.player_discoveries_removed == 1
        assert stats.category_assignments_removed == 1
        assert stats.loadouts_changed == 1
        assert stats.plaza_displays_removed == 1
        assert stats.daily_submissions_removed_from_leaderboard == 1
        assert obj.is_banned is True
        assert db.scalar(select(PlayerDiscovery).where(PlayerDiscovery.object_id == obj.id)) is None
        assert db.scalar(select(ObjectCategoryAssignment).where(ObjectCategoryAssignment.object_id == obj.id)) is None
        assert db.scalar(select(PlazaDisplay).where(PlazaDisplay.object_id == obj.id)) is None
        assert has_object(db, user.id, obj.id) is False
        submission = db.scalar(select(DailyContestSubmission).where(DailyContestSubmission.object_id == obj.id))
        assert submission is not None
        assert submission.entered_leaderboard is False
        assert submission.final_rank is None
        audit = db.scalar(select(AdminAudit).where(AdminAudit.action == "moderate_object_tool"))
        assert audit is not None
        assert audit.admin_user_id is None
    finally:
        db.close()


def test_equipment_enrichment_result_validation_and_fill_only_audit():
    db = _memory_session()
    try:
        equipment = GameObject(
            id=30,
            name="测试钢剑",
            emoji="🗡️",
            type="equipment",
            description="锻造钢制剑。",
            background="历史",
            specialty=None,
            weakness="已有弱点",
        )
        db.add(equipment)
        db.flush()
        result = LLMEquipmentEnrichmentResult(
            items=[
                EquipmentEnrichmentItem(
                    id=equipment.id,
                    background="幻想",
                    specialty="近身劈刺与格挡",
                    weakness="依赖训练与维护",
                )
            ]
        )
        result.validate_for_objects([equipment])
        changes = apply_equipment_enrichment_result(
            db,
            [equipment],
            result,
            source="unit_test",
            raw_response=result.model_dump_json(),
        )
        db.commit()

        assert len(changes) == 1
        assert equipment.background == "历史"
        assert equipment.specialty == "近身劈刺与格挡"
        assert equipment.weakness == "已有弱点"
        audit = db.scalar(select(AdminAudit).where(AdminAudit.action == EQUIPMENT_ENRICHMENT_AUDIT_ACTION))
        assert audit is not None
        assert audit.target == f"object:{equipment.id}"
        assert "unit_test" in audit.detail_json
        assert "specialty" in audit.detail_json

        with pytest.raises(ValueError):
            LLMEquipmentEnrichmentResult(items=[]).validate_for_objects([equipment])
        with pytest.raises(ValidationError):
            LLMEquipmentEnrichmentResult(
                items=[
                    {
                        "id": equipment.id,
                        "background": "现实",
                        "specialty": "正常特长",
                        "weakness": "弱点" * 80,
                    }
                ]
            )
    finally:
        db.close()


def test_used_equipment_scope_collects_loadouts_and_battle_snapshots():
    db = _memory_session()
    try:
        sword = GameObject(id=40, name="阵容剑", emoji="🗡️", type="equipment", description="阵容装备")
        shield = GameObject(id=41, name="战斗盾", emoji="🛡️", type="equipment", description="战斗快照装备")
        db.add_all([sword, shield])
        db.flush()
        loadout = Loadout(
            user_id=1,
            mode="solo",
            data_json=json.dumps({"members": [{"character_id": 99, "equipment_ids": [sword.id]}]}),
        )
        db.add(loadout)
        assert loadout_equipment_ids(loadout) == {sword.id}
        db.add(
            Battle(
                attacker_id=1,
                defender_id=2,
                mode="solo",
                battle_type="casual",
                background_pool="现实",
                attacker_snapshot=json.dumps(
                    {"members": [{"equipment": [{"id": shield.id, "name": shield.name}]}]},
                    ensure_ascii=False,
                ),
                defender_snapshot=json.dumps({"members": []}, ensure_ascii=False),
                environment="测试场",
                weather="晴朗",
                winner_user_id=1,
                summary="测试",
            )
        )
        db.commit()

        assert used_equipment_ids(db) == [sword.id, shield.id]
    finally:
        db.close()


def test_craft_prompt_requires_simplified_chinese():
    water = GameObject(id=1, name="水", emoji="💧", type="element", description="水")
    fire = GameObject(id=2, name="火", emoji="🔥", type="element", description="火")
    add_prompt = _craft_prompt(water, fire, "add")
    subtract_prompt = _craft_prompt(water, fire, "subtract")
    assert "简体中文" in add_prompt
    assert "绝对不要使用繁体中文" in add_prompt
    assert "游戏、歌曲、电影、电视剧、书籍" in add_prompt
    assert "科学术语、工程系统、医学概念" in add_prompt
    assert "允许合理泛化的概念对象" in add_prompt
    assert "泛化概念依据" in add_prompt
    assert "type=concept 且 basis_category=抽象概念" in add_prompt
    assert "对于 equipment，也必须填写 background、specialty 和 weakness" in add_prompt
    assert "高科技、魔法、神力、因果律" in add_prompt
    assert "equipment 和 creature 必填" in add_prompt
    assert "性化、色情、恋物" in add_prompt
    assert "返回 success=false，并给出中性的简体中文 failure_reason" in add_prompt
    assert "避免敏感政治内容" in add_prompt
    assert "中国近现代政治史" in add_prompt
    assert "真实当代政治人物" in add_prompt
    assert "出处：《作品名》" in add_prompt
    assert "避免过度合成超级对象" in add_prompt
    assert "鬼/幽灵" in add_prompt
    assert "始龙/祖龙" in add_prompt
    assert "简体中文" in subtract_prompt
    enrichment_prompt = build_equipment_enrichment_prompt(
        [GameObject(id=9, name="反物质湮灭炮", emoji="💥", type="equipment", description="反物质武器")]
    )
    assert "既有装备词条补齐" in enrichment_prompt
    assert "background 只能填写" in enrichment_prompt
    assert "反物质" in enrichment_prompt
    assert "不得让它绝对无敌" in enrichment_prompt


def test_llm_craft_final_failure_log_omits_traceback(monkeypatch, caplog):
    class FailingAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            raise llm_service.httpx.ConnectError("mock upstream failure")

    water = GameObject(id=1, name="水", emoji="💧", type="element", description="水")
    fire = GameObject(id=2, name="火", emoji="🔥", type="element", description="火")
    monkeypatch.setattr(
        llm_service,
        "settings",
        SimpleNamespace(
            llm_mock=False,
            deepseek_base_url="https://example.test",
            deepseek_api_key="test-key",
            llm_model="test-model",
        ),
    )
    monkeypatch.setattr(llm_service.httpx, "AsyncClient", FailingAsyncClient)

    with caplog.at_level(logging.ERROR, logger="herocraft"):
        with pytest.raises(RuntimeError):
            asyncio.run(llm_service.generate_craft_result(water, fire))

    failure_logs = [record for record in caplog.records if '"event": "llm.craft_failed"' in record.message]
    assert len(failure_logs) == 1
    assert failure_logs[0].exc_info is None
    assert "Traceback" not in failure_logs[0].message
    payload = json.loads(failure_logs[0].message)
    assert payload["error_type"] == "ConnectError"
    assert payload["failure_reason"] == "mock upstream failure"


def test_llm_battle_schema_limits_summary_length():
    result = LLMBattleResult(environment="测试战场", weather="晴朗", winner="attacker", battle_summary="短战报")
    assert result.winner == "attacker"
    assert result.environment == "测试战场"
    LLMBattleResult(environment="测试战场", weather="晴朗", winner="attacker", battle_summary="长" * 500)
    with pytest.raises(ValidationError):
        LLMBattleResult(environment="测试战场", weather="晴朗", winner="defender", battle_summary="长" * 501)
    with pytest.raises(ValidationError):
        LLMBattleResult(environment="Arena", weather="Sunny", winner="attacker", battle_summary="短战报")


def test_equipment_background_inference_and_effect_context():
    assert infer_equipment_background(GameObject(name="盘古斧", emoji="🪓", type="equipment", description="盘古开天辟地的巨斧")) == "神话"
    assert infer_equipment_background(GameObject(name="魔法杖", emoji="🪄", type="equipment", description="释放魔法的法杖")) == "幻想"
    assert infer_equipment_background(GameObject(name="灵镜", emoji="🪞", type="equipment", description="能映照鬼魂或灵体的镜子")) == "幻想"
    assert infer_equipment_background(GameObject(name="反物质湮灭炮", emoji="💥", type="equipment", description="以反物质湮灭摧毁目标")) == "幻想"
    assert infer_equipment_background(GameObject(name="恒星等离子炮", emoji="☀️", type="equipment", description="恒星级等离子武器")) == "幻想"
    assert infer_equipment_background(GameObject(name="黑暗森林鱼雷", emoji="🚀", type="equipment", description="广播坐标的星际武器")) == "幻想"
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
    assert wand_context["effect_limited_by_background"] is True
    assert wand_context["complex_equipment"] is False
    assert wand_context["requires_operator_judgment"] is True
    assert wand_context["effectiveness_hint"] == "limited"
    assert "limited" in wand_context["usability_note"]

    antimatter_context = equipment_effect_context(
        GameObject(name="反物质湮灭炮", emoji="💥", type="equipment", description="以反物质湮灭摧毁目标"),
        lin,
        "历史",
    )
    assert antimatter_context["inferred_background"] == "幻想"
    assert antimatter_context["effectiveness_hint"] == "invalid"
    assert "不能凭原设定威力" in antimatter_context["usability_note"]

    assert equipment_effectiveness_hint("现实", "现实", False, False, "坦克") == "full"
    assert equipment_effectiveness_hint("现实", "历史", False, True, "航空母舰") == "conditional"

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
        assert equipment_snapshot["effectiveness_hint"] == "invalid"
        assert "林则徐" in equipment_snapshot["usability_note"]
    finally:
        db.close()


def test_battle_background_review_corrects_obviously_misclassified_creatures():
    db = _memory_session()
    try:
        dragon = GameObject(
            name="虚空终焉龙",
            emoji="🐉",
            type="creature",
            description="来自虚空的终焉巨龙。",
            character_summary="虚空巨龙",
            background="现实",
            specialty="虚空吞噬",
            weakness="光明秩序",
        )
        soldier = GameObject(
            name="普通士兵",
            emoji="🧑",
            type="creature",
            description="现实中的普通士兵。",
            character_summary="现实士兵",
            background="现实",
            specialty="守卫",
            weakness="没有超凡能力",
        )
        db.add_all([dragon, soldier])
        db.flush()

        assert infer_creature_background(dragon) == "幻想"
        assert correct_creature_background_for_battle(db, dragon) == "幻想"
        assert dragon.background == "幻想"
        assert correct_creature_background_for_battle(db, soldier) is None
        db.flush()
        audit = db.scalar(select(AdminAudit).where(AdminAudit.action == BATTLE_BACKGROUND_CORRECTION_ACTION))
        assert audit is not None
        assert audit.target == f"object:{dragon.id}"
        assert "new_background" in audit.detail_json
    finally:
        db.close()


def test_battle_prompt_includes_equipment_adaptation_rules():
    prompt = build_battle_prompt(
        {"mode": "solo", "battle_pool": "历史", "members": []},
        {"mode": "solo", "battle_pool": "历史", "members": []},
    )
    assert "生成一个具体战场 environment" in prompt
    assert "weather" in prompt
    assert "装备必须按使用者" in prompt
    assert "能源" in prompt
    assert "前置条件" in prompt
    assert "full 表示完整发挥" in prompt
    assert "现实 < 历史 < 幻想 < 神话" in prompt
    assert "现实或历史池中" in prompt
    assert "反物质" in prompt
    assert "不能凭魔法、神力、因果律、传说设定" in prompt
    assert "中国近现代政治史" in prompt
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
    assert sword.background == "历史"
    assert sword.specialty
    assert sword.weakness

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
    return GameObject(
        name=result.name,
        emoji=result.emoji,
        type=result.type,
        description=result.description,
        character_summary=result.character_summary,
        background=result.background,
        specialty=result.specialty,
        weakness=result.weakness,
    )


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
        snapshot = recipe_cache_snapshot()
        set_recipe_cache_value(("subtract", 2, 1), RecipeCacheValue(True, None, "测试失败"))
        assert ("subtract", 2, 1) not in snapshot
        assert ("subtract", 2, 1) in recipe_cache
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


def test_recipe_cache_consistency_uses_snapshot_when_live_cache_changes(monkeypatch):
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
        set_recipe_cache_value(("add", 1, 2), RecipeCacheValue(False, 3, None))
        original_snapshot = consistency_service.recipe_cache_snapshot
        calls = 0

        def mutating_snapshot():
            nonlocal calls
            snapshot = original_snapshot()
            calls += 1
            if calls == 1:
                set_recipe_cache_value(("subtract", 12, 2), RecipeCacheValue(True, None, "并发写入"))
            return snapshot

        monkeypatch.setattr(consistency_service, "recipe_cache_snapshot", mutating_snapshot)

        report = check_recipe_cache_consistency(db)

        assert report.ok
        assert report.stats["cache_entries"] == 1
        assert ("subtract", 12, 2) in recipe_cache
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
    assert "简体中文" in build_daily_contest_theme_prompt("2026-07-01")
    judgment_prompt = build_daily_contest_judgment_prompt(
        {"title": "最安全的日常用品", "constraints": ["必须是人类制造的日常用品"]},
        {"submission_id": -1, "object": {"name": "雾", "type": "element"}},
        [],
    )
    assert "ranked_submission_ids" in judgment_prompt
    assert "comparison 必须是 JSON 字符串数组" in judgment_prompt
    assert "资格是硬门槛" in judgment_prompt
    assert "雾" in judgment_prompt
    assert "符合资格的对象 type 只能是 item 或 equipment" in judgment_prompt
    assert "幻想设定" in judgment_prompt
    assert "中国近现代政治史" in judgment_prompt
    theme_prompt = build_daily_contest_theme_prompt("2026-07-01")
    assert "幻想设定" in theme_prompt
    assert "自然现象" in theme_prompt
    assert "中国近现代政治史" in theme_prompt


def test_object_category_llm_schema_and_prompt_only_use_names():
    result = LLMObjectCategoryResult(matched_indexes=[0, 2])
    result.validate_for_batch(3)
    with pytest.raises(ValidationError):
        LLMObjectCategoryResult(matched_indexes=[0, 0])
    with pytest.raises(ValueError):
        LLMObjectCategoryResult(matched_indexes=[3]).validate_for_batch(3)
    with pytest.raises(ValidationError):
        LLMObjectCategoryResult(matched_indexes=[-1])

    prompt = build_object_category_prompt("水系", "包含水相关名字", ["水", "火"])
    assert '"name": "水"' in prompt
    assert '"index": 0' in prompt
    assert "description" not in prompt
    assert "background" not in prompt
    assert "type" not in prompt


def test_mock_object_category_uses_only_category_requirement_and_names():
    result = _mock_object_category_result("水系", "和水有关", ["水", "火", "蒸汽"])
    result.validate_for_batch(3)
    assert result.matched_indexes == [0, 2]
