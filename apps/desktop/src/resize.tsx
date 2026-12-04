import type { KeyboardEvent, PointerEvent } from "react";
type Props = {
  side: "sidebar" | "activity";
  width: number;
  min: number;
  max: number;
  change: (w: number) => void;
};
export function ResizeHandle({ side, width, min, max, change }: Props) {
  const direction = side === "sidebar" ? 1 : -1;
  const update = (n: number) => change(Math.min(max, Math.max(min, n)));
  const key = (e: KeyboardEvent) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      update(width + (e.key === "ArrowRight" ? 16 : -16) * direction);
    }
    if (e.key === "Home") {
      e.preventDefault();
      update(min);
    }
    if (e.key === "End") {
      e.preventDefault();
      update(max);
    }
  };
  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const node = e.currentTarget,
      origin = e.clientX;
    node.setPointerCapture(e.pointerId);
    const move = (event: globalThis.PointerEvent) =>
      update(width + (event.clientX - origin) * direction);
    const done = () => {
      node.removeEventListener("pointermove", move);
      node.removeEventListener("lostpointercapture", done);
    };
    node.addEventListener("pointermove", move);
    node.addEventListener("lostpointercapture", done);
  };
  return (
    <div
      role="separator"
      tabIndex={0}
      aria-label={"Resize " + side}
      aria-controls={side}
      aria-orientation="vertical"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={width}
      className={"resize-handle " + side + "-handle"}
      onKeyDown={key}
      onPointerDown={down}
    />
  );
}
