type Output = {
  output_type: string;
  data?: { "application/json"?: SignalData };
};
export type SignalData = {
  observed: number[];
  estimate: number[];
  clean: number[];
  mae: number;
  rmse: number;
  samples: number;
};
export type Cell = {
  cell_type: string;
  id: string;
  source: string[] | string;
  execution_count: number;
  outputs?: Output[];
  metadata: { execution?: { started: string; finished: string } };
};
export const question = "How well can smoothing recover a signal from noise?";
const files = import.meta.glob<string>(
  "../../../examples/signal-recovery/*.ipynb",
  { query: "?raw", import: "default", eager: true },
);
const definitions = [
  [
    "moving_average",
    "Moving average",
    "A centered window across the noisy signal.",
  ],
  [
    "exponential_smoothing",
    "Exponential smoothing",
    "A weighted estimate that favors recent samples.",
  ],
  [
    "rolling_median",
    "Rolling median",
    "A median window that rejects isolated spikes.",
  ],
];
export const branches = definitions.map(([id, title, description]) => {
  const file = id + ".ipynb";
  const raw = Object.entries(files).find(([path]) =>
    path.endsWith("/" + file),
  )![1];
  const book = JSON.parse(raw) as { cells: Cell[] };
  const cells = book.cells.filter((c) => c.cell_type === "code");
  const measurement = cells.find((cell) =>
    cell.outputs?.some((o) => o.data?.["application/json"]),
  )!;
  const output = measurement.outputs!.find(
    (o) => o.data?.["application/json"],
  )!;
  return {
    id,
    title,
    description,
    file,
    raw,
    cells,
    measurement,
    output,
    data: output.data!["application/json"]!,
  };
});
export type Branch = (typeof branches)[number];
export const codeOf = (cell: Cell) =>
  Array.isArray(cell.source) ? cell.source.join("") : cell.source;
export const metric = (n: number) => n.toFixed(3);
export const sampleSource = new URL(
  "../../../examples/signal-recovery/signal_lab.py",
  import.meta.url,
).href;
export function downloadNotebook(branch: Branch) {
  const url = URL.createObjectURL(
    new Blob([branch.raw], { type: "application/x-ipynb+json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = branch.file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export type Draft = {
  id: string;
  name: string;
  question: string;
  starter?: "sensor";
};
export function readDrafts(): Draft[] {
  try {
    const value: unknown = JSON.parse(
      localStorage.getItem("sift.projects.v1") || "[]",
    );
    return Array.isArray(value)
      ? value.filter(
          (d): d is Draft =>
            !!d &&
            ["id", "name", "question"].every((k) => typeof d[k] === "string"),
        )
      : [];
  } catch {
    return [];
  }
}
