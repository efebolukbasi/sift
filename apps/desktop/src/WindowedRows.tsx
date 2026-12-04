import { useRef, useImperativeHandle, type Ref, type ReactNode } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

type Props<T> = {
  reveal?: Ref<(index: number, focus: () => boolean) => void>;
  items: T[];
  itemKey: (value: T, index: number) => string;
  estimate: number;
  render: (value: T, index: number) => ReactNode;
  label: string;
  className: string;
};
/** Keep the normal page flow for short notebooks; measure variable-height rows for long runs. */
export function WindowedRows<T>({
  reveal,
  items,
  itemKey,
  estimate,
  render,
  label,
  className,
}: Props<T>) {
  const viewport = useRef<HTMLDivElement>(null);
  const windowed = items.length > 40;
  const list = useVirtualizer({
    count: items.length,
    getScrollElement: () => viewport.current,
    estimateSize: () => estimate,
    getItemKey: (i) => itemKey(items[i], i),
    enabled: windowed,
    overscan: 5,
  });
  useImperativeHandle(
    reveal,
    () => (index, focus) => {
      if (windowed) list.scrollToIndex(index, { align: "center" });
      let frames = 0;
      const mounted = () => {
        if (!focus() && ++frames < 30) requestAnimationFrame(mounted);
      };
      requestAnimationFrame(mounted);
    },
    [windowed, list],
  );
  if (!windowed)
    return (
      <div className={className} role="list" aria-label={label}>
        {items.map((item, i) => (
          <div role="listitem" key={itemKey(item, i)}>
            {render(item, i)}
          </div>
        ))}
      </div>
    );
  return (
    <div
      ref={viewport}
      className={className + " windowed"}
      tabIndex={0}
      aria-label={label}
      role="list"
    >
      <div className="virtual-canvas" style={{ height: list.getTotalSize() }}>
        {list.getVirtualItems().map((row) => (
          <div
            role="listitem"
            aria-posinset={row.index + 1}
            aria-setsize={items.length}
            data-index={row.index}
            key={String(row.key)}
            ref={list.measureElement}
            className="virtual-row"
            style={{ transform: `translateY(${row.start}px)` }}
          >
            {render(items[row.index], row.index)}
          </div>
        ))}
      </div>
    </div>
  );
}
