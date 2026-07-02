import { useCallback, useEffect, useState } from "react";
import type { Tab } from "../shared/common";
import { hashForTab, tabFromHash } from "./tabs";

export function useHashTab(isAdmin = false): [Tab, (tab: Tab) => void] {
  const [activeTab, setActiveTabState] = useState<Tab>(() =>
    typeof window === "undefined" ? "craft" : tabFromHash(window.location.hash, isAdmin)
  );

  useEffect(() => {
    if (typeof window === "undefined") return;
    const update = () => setActiveTabState(tabFromHash(window.location.hash, isAdmin));
    update();
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, [isAdmin]);

  useEffect(() => {
    if (activeTab === "admin" && !isAdmin) setActiveTabState("craft");
  }, [activeTab, isAdmin]);

  const setActiveTab = useCallback((tab: Tab) => {
    const nextTab = tab === "admin" && !isAdmin ? "craft" : tab;
    setActiveTabState(nextTab);
    if (typeof window !== "undefined" && window.location.hash !== hashForTab(nextTab)) {
      window.location.hash = hashForTab(nextTab);
    }
  }, [isAdmin]);

  return [activeTab, setActiveTab];
}
