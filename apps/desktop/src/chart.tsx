import { useId, useLayoutEffect, useRef, useState } from "react";
export type Trace = {
  name: string;
  values: number[];
  style: "bright" | "soft" | "dashed";
};
export function Legend({ series }: { series: Trace[] }) {
  return (
    <div className="legend">
      {series.map((t) => (
        <span key={t.name}>
          <i className={"sample " + t.style} />
          {t.name}
        </span>
      ))}
    </div>
  );
}
export function Chart({
  series,
  compact = false,
  label,
}: {
  series: Trace[];
  compact?: boolean;
  label: string;
}) {
  const id = useId();
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 760, h: compact ? 54 : 144 });
  useLayoutEffect(() => {
    if (!svg.current) return;
    const target = svg.current;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      if (width > 0 && height > 0)
        setSize((old) =>
          old.w === width && old.h === height ? old : { w: width, h: height },
        );
    });
    observer.observe(target);
    return () => observer.disconnect();
  }, []);
  const { w, h } = size;
  const left = compact ? 1 : 28,
    right = compact ? 1 : 14,
    top = compact ? 3 : 8,
    bottom = compact ? 3 : 20;
  const n = series[0]?.values.length ?? 0;
  const y = (v: number) => top + ((1.7 - v) / 3.4) * (h - top - bottom);
  const x = (i: number) => left + (i / Math.max(1, n - 1)) * (w - left - right);
  return (
    <figure className={compact ? "spark" : "plot"} aria-label={label}>
      {!compact && <span className="axis-y">Amplitude</span>}
      <svg
        ref={svg}
        role="img"
        aria-labelledby={id}
        viewBox={`0 0 ${w} ${h}`}
        preserveAspectRatio="none"
      >
        <title id={id}>{label}</title>
        {!compact &&
          [-1, 0, 1].map((t) => (
            <g key={t}>
              <line
                className="gridline"
                x1={left}
                y1={y(t)}
                x2={w - right}
                y2={y(t)}
              />
              <text x={left - 10} y={y(t) + 3} textAnchor="end">
                {t}
              </text>
            </g>
          ))}
        {series.map((t) => (
          <polyline
            key={t.name}
            className={"trace " + t.style}
            points={t.values
              .map((v, i) => x(i).toFixed(2) + "," + y(v).toFixed(2))
              .join(" ")}
            vectorEffect="non-scaling-stroke"
          />
        ))}
        {!compact &&
          [0, 32, 64, 96, n - 1].map((i) => (
            <text key={i} x={x(i)} y={h - 2} textAnchor="middle">
              {i}
            </text>
          ))}
      </svg>
      {!compact && <figcaption>Sample index</figcaption>}
    </figure>
  );
}
