import { useRef, useState, type FormEvent } from "react";
import {
  ArrowRight,
  ArrowUp,
  File,
  Folder,
  FolderOpen,
  Link,
  Paperclip,
  X,
} from "lucide-react";
import { Button, Dialog, IconButton, Input } from "./ui";
import { type Draft } from "./data";
import { message, native } from "./native";
import { sensorStarter } from "./researchTypes";

export type Attachments = { files: File[]; urls: string[] };
export const attachmentName = (f: File) => f.webkitRelativePath || f.name;
export function ResearchHome({
  recent,
  start,
  open,
  starter = false,
}: {
  recent: Draft[];
  start: (d: Draft, a: Attachments) => Promise<void>;
  open: (d: Draft) => void;
  starter?: boolean;
}) {
  const [question, setQuestion] = useState(
      starter ? sensorStarter.question : "",
    ),
    [files, setFiles] = useState<File[]>([]),
    [urls, setUrls] = useState<string[]>([]),
    [url, setUrl] = useState(""),
    [urlDialog, setUrlDialog] = useState(false),
    [error, setError] = useState(""),
    [urlError, setUrlError] = useState(""),
    [pending, setPending] = useState(false);
  const filePicker = useRef<HTMLInputElement>(null),
    folderPicker = useRef<HTMLInputElement>(null),
    project = useRef(crypto.randomUUID()),
    menu = useRef<HTMLDetailsElement>(null);
  function choose(input: FileList | null, folder: boolean) {
    if (!input) return;
    const incoming = Array.from(input),
      usable = incoming.filter(
        (f) =>
          f.size <= 16 * 1024 * 1024 &&
          !attachmentName(f)
            .split("/")
            .some((p) => p.startsWith(".")),
      );
    const unique = new Map(files.map((f) => [attachmentName(f), f]));
    for (const f of usable) unique.set(attachmentName(f), f);
    setFiles(Array.from(unique.values()));
    setError(
      usable.length < incoming.length
        ? "Choose visible files up to 16 MiB each."
        : "",
    );
    const picker = folder ? folderPicker.current : filePicker.current;
    if (picker) picker.value = "";
  }
  function attachUrl(e: FormEvent) {
    e.preventDefault();
    try {
      const u = new URL(url.trim());
      if (!["http:", "https:"].includes(u.protocol) || u.username || u.password)
        throw Error();
      setUrls((v) => Array.from(new Set([...v, u.href])));
      setUrl("");
      setUrlError("");
      setUrlDialog(false);
    } catch {
      setUrlError("Enter a public HTTP or HTTPS URL without credentials.");
    }
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!question.trim() || pending) return;
    setPending(true);
    setError("");
    const q = question.trim(),
      sentence = q.replace(/\s+/g, " ");
    const name = starter
      ? sensorStarter.name
      : sentence.length < 64
        ? sentence
        : (sentence.slice(0, 62).replace(/\s+\S*$/, "") ||
            sentence.slice(0, 62)) + "…";
    try {
      await start(
        {
          id: project.current,
          question: q,
          name,
          ...(starter ? { starter: "sensor" as const } : {}),
        },
        { files, urls },
      );
    } catch (e) {
      setError(message(e));
      setPending(false);
    }
  }
  function pick(action: () => void) {
    if (menu.current) menu.current.open = false;
    action();
  }
  return (
    <section className="research-home">
      <div className="home-content">
        <h1>
          <label htmlFor="home-question">What do you want to research?</label>
        </h1>
        <form className="question-composer" onSubmit={submit}>
          <textarea
            id="home-question"
            maxLength={2000}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            disabled={pending}
            placeholder="Ask a question…"
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                e.currentTarget.form?.requestSubmit();
              }
            }}
          />
          {(files.length > 0 || urls.length > 0) && (
            <ul className="attachment-chips" aria-label="Attached sources">
              {files.map((f) => (
                <li key={attachmentName(f)}>
                  <File />
                  <span title={attachmentName(f)}>{attachmentName(f)}</span>
                  <IconButton
                    label={"Remove " + attachmentName(f)}
                    disabled={pending}
                    onClick={() =>
                      setFiles((all) => all.filter((a) => a !== f))
                    }
                  >
                    <X />
                  </IconButton>
                </li>
              ))}
              {urls.map((u) => (
                <li key={u}>
                  <Link />
                  <span title={u}>{u}</span>
                  <IconButton
                    label={"Remove " + u}
                    disabled={pending}
                    onClick={() => setUrls((all) => all.filter((a) => a !== u))}
                  >
                    <X />
                  </IconButton>
                </li>
              ))}
            </ul>
          )}
          <div className="composer-actions">
            <details ref={menu} className="attach-menu">
              <summary aria-label="Add attachments">
                <Paperclip />
                Attach
              </summary>
              <div className="attach-options">
                <button
                  type="button"
                  disabled={!native || pending}
                  onClick={() => pick(() => filePicker.current?.click())}
                >
                  <File />
                  Files
                </button>
                <button
                  type="button"
                  disabled={!native || pending}
                  onClick={() => pick(() => folderPicker.current?.click())}
                >
                  <FolderOpen />
                  Folder
                </button>
                <button
                  type="button"
                  disabled={!native || pending}
                  onClick={() =>
                    pick(() => {
                      setUrlDialog(true);
                      setUrlError("");
                    })
                  }
                >
                  <Link />
                  URL
                </button>
                {!native && (
                  <small>Attachments are available in the desktop app.</small>
                )}
              </div>
            </details>
            <Button
              variant="primary"
              type="submit"
              disabled={pending || !question.trim()}
            >
              {pending ? "Creating project…" : "Start research"}
              <ArrowUp />
            </Button>
          </div>
          <input
            hidden
            ref={filePicker}
            type="file"
            multiple
            onChange={(e) => choose(e.target.files, false)}
          />
          <input
            hidden
            ref={folderPicker}
            type="file"
            multiple
            {...{ webkitdirectory: "" }}
            onChange={(e) => choose(e.target.files, true)}
          />
        </form>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {recent.length > 0 && (
          <section className="recent-projects">
            <h2>Recent projects</h2>
            <ul>
              {recent.map((p) => (
                <li key={p.id}>
                  <button onClick={() => open(p)}>
                    <Folder />
                    <span>{p.name}</span>
                    <ArrowRight />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {urlDialog && (
        <Dialog open title="Attach a URL" onOpenChange={setUrlDialog}>
          <form className="project-form" onSubmit={attachUrl}>
            <label>
              Public URL
              <Input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://"
              />
            </label>
            <p>Lead asks for approval before fetching this source.</p>
            {urlError && (
              <p className="form-error" role="alert">
                {urlError}
              </p>
            )}
            <Button type="submit" variant="primary">
              Attach URL
            </Button>
          </form>
        </Dialog>
      )}
    </section>
  );
}
