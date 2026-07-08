from __future__ import annotations

from ..models import GameObject
from .mythic_scale import find_mythic_scale_text


BACKGROUND_LEVELS = {"现实": 0, "历史": 1, "幻想": 2, "神话": 3}
BACKGROUND_BY_LEVEL = {level: background for background, level in BACKGROUND_LEVELS.items()}
RANKED_BACKGROUNDS = ("现实", "历史", "幻想")
BATTLE_BACKGROUND_CORRECTION_ACTION = "battle_background_correction"

MYTHIC_EQUIPMENT_KEYWORDS = (
    "盘古",
    "女娲",
    "哪吒",
    "孙悟空",
    "元始",
    "天尊",
    "玉皇",
    "如来",
    "阎罗",
    "妈祖",
    "祝融",
    "共工",
    "玄冥",
    "金乌",
    "定海神针",
    "金箍棒",
    "风火轮",
    "神器",
    "神力",
    "神威",
    "神兵",
    "神针",
    "神斧",
    "神轮",
    "神焰",
    "龙宫",
    "天庭",
    "开天辟地",
    "创世",
    "灭世",
    "镇海",
    "龙王",
)
FANTASY_EQUIPMENT_KEYWORDS = (
    "反物质",
    "真空衰变",
    "黑洞",
    "奇点",
    "恒星",
    "歼星",
    "黑暗森林",
    "核脉冲",
    "超空间",
    "曲速",
    "星际",
    "高达",
    "飞船",
    "虚空",
    "混沌",
    "因果",
    "终焉",
    "寂灭",
    "多元宇宙",
    "概念湮灭",
    "魔法",
    "法杖",
    "灵镜",
    "鬼魂",
    "灵体",
    "幻境",
    "咒",
    "符",
    "妖",
    "魔",
    "亡灵",
    "灵",
    "圣",
)
ULTIMATE_EQUIPMENT_KEYWORDS = (
    "反物质",
    "真空衰变",
    "黑洞",
    "奇点",
    "恒星",
    "歼星",
    "黑暗森林",
    "超空间",
    "多元宇宙",
    "虚空",
    "混沌",
    "因果",
    "终焉",
    "寂灭",
    "概念湮灭",
    "盘古",
    "开天辟地",
    "神斧",
    "神针",
    "金箍棒",
    "定海神针",
    "创世",
    "灭世",
    "神力",
    "神威",
    "神器",
)
MODERN_REALITY_EQUIPMENT_KEYWORDS = (
    "现代",
    "近现代",
    "现役",
    "苏联",
    "苏制",
    "苏军",
    "俄制",
    "冷战",
    "一战",
    "二战",
    "坦克",
    "装甲车",
    "装甲",
    "步枪",
    "冲锋枪",
    "机枪",
    "手枪",
    "火箭筒",
    "导弹",
    "鱼雷",
    "雷达",
    "飞机",
    "战斗机",
    "轰炸机",
    "直升机",
    "无人机",
    "航空母舰",
    "航母",
    "潜艇",
    "核潜艇",
    "驱逐舰",
    "巡洋舰",
    "护卫舰",
    "战列舰",
    "舰艇",
    "军舰",
    "火炮",
)
HISTORICAL_EQUIPMENT_KEYWORDS = (
    "古代",
    "青铜",
    "汉代",
    "唐代",
    "宋代",
    "明代",
    "清代",
    "维京",
    "罗马",
    "武士",
    "骑士",
    "文物",
    "出土",
    "甲胄",
    "铠甲",
    "长矛",
    "战矛",
    "弓箭",
    "弩",
    "战船",
)
LARGE_SYSTEM_EQUIPMENT_KEYWORDS = (
    "航空母舰",
    "航母",
    "战列舰",
    "潜艇",
    "空间站",
    "飞船",
    "战舰",
    "轰炸机",
    "高达",
    "列车",
    "鱼雷",
    "导弹",
    "火炮",
    "炮台",
    "反应堆",
    "引擎",
    "电站",
    "核电站",
    "发电站",
)
EQUIPMENT_PREREQUISITE_KEYWORDS = (
    "多人",
    "舰员",
    "船员",
    "机组",
    "操作员",
    "驾驶员",
    "燃料",
    "弹药",
    "后勤",
    "基础设施",
    "权限",
    "启动码",
    "认证",
    "补给",
    "供电",
    "维护",
)
MYTHIC_CREATURE_KEYWORDS = (
    "盘古",
    "女娲",
    "哪吒",
    "孙悟空",
    "齐天大圣",
    "元始天尊",
    "太上老君",
    "玉皇",
    "如来",
    "阎罗",
    "妈祖",
    "祝融",
    "共工",
    "玄冥",
    "金乌",
    "龙王",
    "神话",
    "神明",
    "神灵",
    "神祇",
    "天尊",
    "创世",
    "开天辟地",
    "上古水神",
    "太阳神",
    "火神",
    "水神",
)
FANTASY_CREATURE_KEYWORDS = (
    "奥特曼",
    "超人",
    "蜘蛛侠",
    "蝙蝠侠",
    "赛亚人",
    "高达",
    "机甲",
    "三体人",
    "虚空",
    "混沌",
    "终焉",
    "深渊",
    "恶魔",
    "魔王",
    "魔神",
    "妖",
    "鬼",
    "幽灵",
    "亡灵",
    "精灵",
    "龙",
    "凤凰",
    "怪兽",
    "幻想",
    "梦魇",
    "火种",
    "赛博",
)
HISTORICAL_CREATURE_KEYWORDS = (
    "历史",
    "古代",
    "皇帝",
    "国王",
    "法老",
    "将军",
    "骑士",
    "武士",
    "维京",
    "罗马",
    "秦始皇",
    "凯撒",
    "拿破仑",
    "成吉思汗",
    "山本五十六",
)


def object_text(obj: GameObject) -> str:
    return " ".join(
        str(value or "")
        for value in (
            obj.name,
            obj.description,
            obj.character_summary,
            obj.specialty,
            obj.weakness,
        )
    )


def infer_creature_background(obj: GameObject) -> str | None:
    if obj.type != "creature":
        return None
    text = object_text(obj)
    if find_mythic_scale_text(
        {
            "name": obj.name,
            "description": obj.description,
            "character_summary": obj.character_summary,
            "specialty": obj.specialty,
            "weakness": obj.weakness,
        }
    ):
        return "神话"
    if any(keyword in text for keyword in MYTHIC_CREATURE_KEYWORDS):
        return "神话"
    if any(keyword in text for keyword in FANTASY_CREATURE_KEYWORDS):
        return "幻想"
    if any(keyword in text for keyword in HISTORICAL_CREATURE_KEYWORDS):
        return "历史"
    return None


def infer_equipment_background(equipment: GameObject) -> str:
    text = object_text(equipment)
    if any(keyword in text for keyword in MYTHIC_EQUIPMENT_KEYWORDS):
        return "神话"
    if any(keyword in text for keyword in FANTASY_EQUIPMENT_KEYWORDS):
        return "幻想"
    if any(keyword in text for keyword in MODERN_REALITY_EQUIPMENT_KEYWORDS):
        return "现实"
    if any(keyword in text for keyword in HISTORICAL_EQUIPMENT_KEYWORDS):
        return "历史"
    if equipment.background in BACKGROUND_LEVELS:
        return str(equipment.background)
    return "现实"
