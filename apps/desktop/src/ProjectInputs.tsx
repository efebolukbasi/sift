import { useEffect, useRef, useState } from "react";
import { Paperclip } from "lucide-react";
import { api, message, uploadProjectInput } from "./native";
import { Button } from "./ui";

type InputList = { files: { name: string; bytes: number }[] };
export function ProjectInputs({
  project,
  connected,
}: {
  project: string;
  connected: boolean;
}) {
  const [files, setFiles] = useState<InputList["files"]>([]),
    [busy, setBusy] = useState(false),
    [notice, setNotice] = useState(""),
    [error, setError] = useState("");
  const picker = useRef<HTMLInputElement>(null),
    base = "/projects/" + project + "/inputs";
  useEffect(() => {
    let active = true;
    if (connected)
      void api<InputList>(base)
        .then((v) => {
          if (active) setFiles(v.files ?? []);
        })
        .catch((e) => {
          if (active) setError(message(e));
        });
    return () => {
      active = false;
    };
  }, [base, connected]);
  async function add(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setNotice("");
    setError("");
    const added: string[] = [];
    try {
      for (const f of Array.from(files)) {
        if (
          !/\.(csv|tsv|json|jsonl|txt)$/i.test(f.name) ||
          f.size > 16 * 1024 * 1024
        )
          throw new Error(
            "Choose a CSV, TSV, JSON, JSONL, or TXT file up to 16 MiB.",
          );
        await uploadProjectInput(project, f);
        added.push(f.name);
        setFiles((prev) => [
          ...prev.filter((v) => v.name !== f.name),
          { name: f.name, bytes: f.size },
        ]);
      }
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      if (added.length)
        setNotice(
          added.length === 1
            ? "Added " + added[0] + "."
            : "Added " + added.length + " files.",
        );
      if (picker.current) picker.current.value = "";
    }
  }
  return (
    <div className="project-inputs">
      <span className="sr-only" role="status">
        {notice}
      </span>
      <input
        hidden
        type="file"
        multiple
        accept=".csv,.tsv,.json,.jsonl,.txt"
        ref={picker}
        onChange={(e) => void add(e.target.files)}
      />
      <Button
        disabled={busy || !connected}
        onClick={() => picker.current?.click()}
      >
        <Paperclip />
        {busy ? "Adding data…" : "Add data"}
      </Button>
      {files.length > 0 && (
        <ul aria-label="Project data">
          {files.map((f) => (
            <li key={f.name}>{f.name}</li>
          ))}
        </ul>
      )}
      {error && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
    </div>
  );
}
