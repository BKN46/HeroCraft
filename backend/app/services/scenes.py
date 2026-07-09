from __future__ import annotations

from dataclasses import asdict, dataclass

from fastapi import HTTPException


CASUAL_SCENE_ID = "casual"


@dataclass(frozen=True)
class BattleScene:
    id: str
    icon: str
    title: str
    description: str
    kind: str
    battle_background: str
    review_rules: tuple[str, ...] = ()


BATTLE_SCENES: tuple[BattleScene, ...] = (
    BattleScene(
        id=CASUAL_SCENE_ID,
        icon="🎲",
        title="休闲模式",
        description="沿用现实、历史、幻想、神话背景池，适合自由试阵，不进行严格场景审核。",
        kind="casual",
        battle_background="现实",
    ),
    BattleScene(
        id="pacific_1943",
        icon="⚓",
        title="1943年太平洋",
        description="航母、潜艇、登陆舰与岛屿机场交错，装备和生物必须符合二战太平洋战场。",
        kind="strict",
        battle_background="现实",
        review_rules=("只允许二战时期可成立的人物、生物、装备、载具、补给和战术。",),
    ),
    BattleScene(
        id="europe_1944_summer",
        icon="🪖",
        title="1944年夏的欧洲",
        description="诺曼底后方、装甲推进、空降兵和抵抗组织并存，严格限定二战欧洲背景。",
        kind="strict",
        battle_background="现实",
        review_rules=("只允许1944年欧洲战场可成立的现实军械、人员、动物和战术条件。",),
    ),
    BattleScene(
        id="three_kingdoms_early",
        icon="🏯",
        title="三国鼎立初期",
        description="魏蜀吴刚形成鼎立，山川关隘、舟师骑兵和谋士兵法决定战局。",
        kind="strict",
        battle_background="历史",
        review_rules=("只允许东汉末至三国初期可解释的人物、器械、动物、术数和军政资源。",),
    ),
    BattleScene(
        id="ukraine_2024",
        icon="🛰️",
        title="2024年俄乌前线",
        description="无人机、电子战、炮兵、堑壕和卫星侦察主导，必须符合当代现实战场。",
        kind="strict",
        battle_background="现实",
        review_rules=("只允许2024年前后现实存在或合理部署的装备、生物、人员和补给。",),
    ),
    BattleScene(
        id="song_xianxia_nanjing",
        icon="🪷",
        title="宋代修仙背景的南京",
        description="宋代城市秩序与修仙门派共存，法器、符箓和凡人工艺必须有时代根基。",
        kind="strict",
        battle_background="幻想",
        review_rules=("允许宋代社会中的修仙设定，但对象必须能落入宋代南京与门派体系。",),
    ),
    BattleScene(
        id="cthulhu_antarctica",
        icon="🐙",
        title="克苏鲁世界南极",
        description="极夜冰原、古老遗迹和不可名状阴影笼罩，理智、寒冷与禁忌知识同样致命。",
        kind="strict",
        battle_background="幻想",
        review_rules=("允许克苏鲁母题与南极科考语境，拒绝不相关的常规奇幻或现代超武。",),
    ),
    BattleScene(
        id="caribbean_1718",
        icon="🏴‍☠️",
        title="1718年加勒比海",
        description="海盗黄金年代尾声，风帆炮舰、私掠许可证、港口要塞和热带风暴交织。",
        kind="strict",
        battle_background="历史",
        review_rules=("只允许18世纪初加勒比海盗、殖民海军、港口和航海技术可承载的对象。",),
    ),
    BattleScene(
        id="cyber_tokyo_2097",
        icon="🌃",
        title="2097年赛博东京",
        description="霓虹都市、义体改造、企业安保与黑客网络并行，科技必须服从赛博语境。",
        kind="strict",
        battle_background="幻想",
        review_rules=("允许近未来赛博科技和都市势力，拒绝无关魔法、古代军械或神话绝对力量。",),
    ),
    BattleScene(
        id="mars_colony_2149",
        icon="🪐",
        title="2149年火星殖民地",
        description="低重力穹顶、采矿车、生命维持系统和尘暴威胁并存，资源约束极强。",
        kind="strict",
        battle_background="幻想",
        review_rules=("允许硬科幻殖民装备和火星环境适配对象，必须考虑气压、辐射与补给。",),
    ),
    BattleScene(
        id="east_mediterranean_1200bce",
        icon="🏺",
        title="公元前1200年东地中海",
        description="青铜时代崩溃边缘，战车、城邦、海上民族和神庙经济牵动战斗。",
        kind="strict",
        battle_background="历史",
        review_rules=("只允许青铜时代东地中海可成立的人物、动物、青铜器和战争组织。",),
    ),
    BattleScene(
        id="cold_war_cuba_1962",
        icon="☢️",
        title="1962年古巴导弹危机",
        description="冷战核阴影、海上封锁、潜艇误判与谍报斡旋并存，任何越界都会失控。",
        kind="strict",
        battle_background="现实",
        review_rules=("只允许20世纪中叶冷战现实军备、情报设备、人员、舰艇和外交资源。",),
    ),
    BattleScene(
        id="eleven_dimensional_brane",
        icon="🌀",
        title="十一维膜宇宙边界",
        description="高维时空褶皱、因果错位和低维物理失稳并存，力量必须能自洽承载高维规则。",
        kind="strict",
        battle_background="神话",
        review_rules=("允许超科幻、神话和高概念对象，但必须解释其如何在高维膜宇宙中成立。",),
    ),
    BattleScene(
        id="historical_figures_mashup",
        icon="🏛️",
        title="历史真人跨时代会战",
        description="真实历史人物和可考据军械跨时代同台，拒绝虚构角色、神话生物与超自然装备。",
        kind="strict",
        battle_background="历史",
        review_rules=("生物必须是真实历史人物或现实动物；装备必须是可考据时代器物或军械。",),
    ),
)

SCENES_BY_ID = {scene.id: scene for scene in BATTLE_SCENES}
STRICT_SCENE_IDS = tuple(scene.id for scene in BATTLE_SCENES if scene.kind == "strict")


def scene_payload(scene: BattleScene) -> dict:
    payload = asdict(scene)
    payload.pop("battle_background", None)
    payload.pop("review_rules", None)
    return payload


def scene_review_payload(scene: BattleScene) -> dict:
    return {
        **scene_payload(scene),
        "battle_background": scene.battle_background,
        "review_rules": list(scene.review_rules),
    }


def battle_scene_snapshot(scene: BattleScene) -> dict:
    return scene_review_payload(scene)


def all_scene_payloads() -> list[dict]:
    return [scene_payload(scene) for scene in BATTLE_SCENES]


def get_battle_scene(scene_id: str | None) -> BattleScene | None:
    return SCENES_BY_ID.get((scene_id or CASUAL_SCENE_ID).strip() or CASUAL_SCENE_ID)


def require_battle_scene(scene_id: str | None) -> BattleScene:
    scene = get_battle_scene(scene_id)
    if scene is None:
        raise HTTPException(status_code=400, detail="战斗场景不存在")
    return scene


def is_strict_scene(scene: BattleScene | str | None) -> bool:
    if isinstance(scene, BattleScene):
        return scene.kind == "strict"
    found = get_battle_scene(scene)
    return bool(found and found.kind == "strict")
