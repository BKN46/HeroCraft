import { Bell, FlaskConical, GalleryHorizontalEnd, Gift, Lamp, ScrollText, Settings, Shield, Swords, Timer, Trophy, Users, type LucideIcon } from "lucide-react";
import type { Tab } from "../shared/common";

export const navItems: Array<{ tab: Tab; label: string; icon: LucideIcon }> = [
  { tab: "craft", label: "合成", icon: FlaskConical },
  { tab: "speedrun", label: "竞速", icon: Timer },
  { tab: "plaza", label: "广场", icon: GalleryHorizontalEnd },
  { tab: "bounties", label: "悬赏", icon: ScrollText },
  { tab: "lamp", label: "神灯", icon: Lamp },
  { tab: "loadouts", label: "阵容", icon: Shield },
  { tab: "battle", label: "战斗", icon: Swords },
  { tab: "daily", label: "日赛", icon: Trophy },
  { tab: "social", label: "好友", icon: Users },
  { tab: "messages", label: "消息", icon: Bell },
  { tab: "redeem", label: "兑换", icon: Gift },
  { tab: "account", label: "账号", icon: Settings }
];

export function isTab(value: string): value is Tab {
  return ["craft", "speedrun", "plaza", "bounties", "lamp", "loadouts", "battle", "daily", "social", "messages", "redeem", "account", "admin"].includes(value);
}

export function tabFromHash(hash: string, isAdmin = false): Tab {
  const raw = hash.replace(/^#\/?/, "");
  if (!isTab(raw)) return "craft";
  if (raw === "admin" && !isAdmin) return "craft";
  return raw;
}

export function hashForTab(tab: Tab): string {
  return `#/${tab}`;
}
