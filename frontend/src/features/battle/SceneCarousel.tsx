import { ChevronLeft, ChevronRight, Flame, Map } from "lucide-react";
import { useRef } from "react";
import type { BattleScene } from "../../types";

export function SceneCarousel({
  scenes,
  selectedId,
  onSelect
}: {
  scenes: BattleScene[];
  selectedId: string;
  onSelect: (sceneId: string) => void;
}) {
  const railRef = useRef<HTMLDivElement>(null);
  const selected = scenes.find((scene) => scene.id === selectedId) ?? scenes[0] ?? null;

  function scroll(direction: -1 | 1) {
    railRef.current?.scrollBy({ left: direction * Math.max(280, railRef.current.clientWidth * 0.7), behavior: "smooth" });
  }

  return (
    <div className="compact-scene-selector">
      <div className="compact-scene-rail-wrap">
        <button className="icon-button scene-scroll-button" onClick={() => scroll(-1)} title="向左浏览场景" aria-label="向左浏览场景">
          <ChevronLeft size={17} />
        </button>
        <div className="compact-scene-rail" ref={railRef}>
          {scenes.map((scene) => (
            <button
              key={scene.id}
              className={scene.id === selectedId ? "compact-scene-card active" : "compact-scene-card"}
              onClick={() => onSelect(scene.id)}
              type="button"
            >
              <span className="compact-scene-icon">{scene.icon}</span>
              <span className="compact-scene-copy">
                <strong>{scene.title}</strong>
                <small><Flame size={12} /> {scene.heat}人</small>
              </span>
            </button>
          ))}
        </div>
        <button className="icon-button scene-scroll-button" onClick={() => scroll(1)} title="向右浏览场景" aria-label="向右浏览场景">
          <ChevronRight size={17} />
        </button>
      </div>
      {selected && (
        <div className="scene-summary compact-scene-summary">
          <Map size={17} />
          <span>
            <strong>{selected.icon} {selected.title}</strong>
            <small>
              {selected.description} · {selected.kind === "strict" ? "严格场景" : "休闲模式"}
              {selected.source === "custom" && selected.creator_nickname ? ` · 创建者 ${selected.creator_nickname}` : ""}
            </small>
          </span>
        </div>
      )}
    </div>
  );
}
