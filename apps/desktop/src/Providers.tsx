import { useEffect, useState, type FormEvent } from "react";
import { Cable, Check, KeyRound, Plus, Trash2 } from "lucide-react";
import {
  Badge,
  Button,
  Dialog,
  Heading,
  IconButton,
  Input,
  Panel,
  StatusDot,
} from "./ui";
import {
  message,
  native,
  profiles,
  removeProfile,
  saveProfile,
  useProvider,
  type Config,
  type Kind,
  type Profile,
} from "./native";
const names: Record<Kind, string> = {
  openai: "OpenAI",
  compatible: "Compatible endpoint",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
};
const endpoints: Record<Kind, string> = {
  openai: "https://api.openai.com/v1",
  compatible: "http://127.0.0.1:8080/v1",
  anthropic: "https://api.anthropic.com/v1",
  gemini: "https://generativelanguage.googleapis.com/v1beta",
};
export function KeychainHint({
  pending,
  profile,
  id,
}: {
  pending: boolean;
  profile?: Profile;
  id: string;
}) {
  const show = pending && profile?.has_key;
  return (
    <span
      role="status"
      id={id}
      className={show ? "keychain-guidance" : "sr-only"}
    >
      {show &&
        "If your system asks to use the saved API key, respond in the keychain dialog. It may be behind Sift."}
    </span>
  );
}
export function Settings() {
  const [items, setItems] = useState<Profile[]>([]),
    [open, setOpen] = useState(false),
    [removing, setRemoving] = useState<Profile | null>(null),
    [busy, setBusy] = useState(""),
    [error, setError] = useState(""),
    [testError, setTestError] = useState({ id: "", message: "" }),
    [announcement, announce] = useState(""),
    [tested, setTested] = useState<string[]>([]);
  const [config, setConfig] = useState<Config>({
      name: "",
      kind: "compatible",
      model: "",
      endpoint: endpoints.compatible,
    }),
    [key, setKey] = useState("");
  useEffect(() => {
    void profiles()
      .then(setItems)
      .catch((e) => setError(message(e)));
  }, []);
  const field = (k: keyof Config, v: string) =>
    setConfig((c) => ({ ...c, [k]: v }));
  function close() {
    if (busy === "save") return;
    setOpen(false);
    setKey("");
    setError("");
  }
  async function save(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy("save");
    try {
      const p = await saveProfile(config, key);
      setItems((v) => [...v, p]);
      setKey("");
      setOpen(false);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy("");
    }
  }
  async function test(p: Profile) {
    setBusy(p.id);
    setTestError({ id: "", message: "" });
    announce("");
    setError("");
    setTested((t) => t.filter((id) => id !== p.id));
    try {
      await useProvider(p.id, null);
      setTested((t) => [...t, p.id]);
      announce(p.name + " connected");
    } catch (e) {
      setTestError({ id: p.id, message: message(e) });
    } finally {
      setBusy("");
    }
  }
  async function remove() {
    if (!removing) return;
    setBusy("remove");
    try {
      await removeProfile(removing.id);
      setItems(items.filter((p) => p.id !== removing.id));
      setRemoving(null);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy("");
    }
  }
  return (
    <section className="page settings">
      <Heading
        title="Settings"
        description="Manage the model connections available to this workspace."
      />
      <span className="sr-only" role="status">
        {announcement}
      </span>
      <div className="settings-content">
        <div className="row spread provider-heading">
          <h2>Provider connections</h2>
          <Button
            data-command="Add provider"
            variant="primary"
            onClick={() => {
              setError("");
              setKey("");
              setConfig({
                name: "",
                kind: "compatible",
                endpoint: endpoints.compatible,
                model: "",
              });
              setOpen(true);
            }}
          >
            <Plus />
            Add provider
          </Button>
        </div>
        {!items.length && (
          <Panel className="provider-empty">
            <Cable />
            <h3>Connect a model</h3>
            <p>
              Use a local model or your own provider account to run an
              experiment.
            </p>
          </Panel>
        )}
        {items.map((p) => (
          <div className="provider" key={p.id}>
            <Cable />
            <div className="provider-info">
              <h3>{p.name}</h3>
              <p>
                {names[p.kind]} · {p.model}
              </p>
              <small>{p.endpoint}</small>
              <KeychainHint
                pending={busy === p.id}
                profile={p}
                id={"keychain-" + p.id}
              />
            </div>
            <div className="provider-actions">
              {testError.id === p.id && (
                <p className="form-error" role="alert">
                  {testError.message}
                </p>
              )}
              {tested.includes(p.id) && (
                <Badge>
                  <StatusDot />
                  Connected
                </Badge>
              )}
              <Button
                data-command={"Test " + p.name}
                aria-describedby={
                  busy === p.id ? "keychain-" + p.id : undefined
                }
                disabled={!!busy}
                onClick={() => test(p)}
              >
                {busy === p.id ? "Testing…" : "Test connection"}
              </Button>
              <IconButton
                data-command={"Remove " + p.name}
                label={"Remove " + p.name}
                onClick={() => setRemoving(p)}
              >
                <Trash2 />
              </IconButton>
            </div>
          </div>
        ))}
        {error && !open && !removing && (
          <p role="alert" className="form-error">
            {error}
          </p>
        )}
      </div>
      <Dialog
        open={open}
        onOpenChange={(v) => {
          if (!v) close();
        }}
        title="Add provider"
      >
        <form className="project-form provider-form" onSubmit={save}>
          <label>
            Interface
            <select
              className="input"
              value={config.kind}
              onChange={(e) => {
                const kind = e.target.value as Kind;
                setKey("");
                setConfig((c) => ({
                  ...c,
                  kind,
                  endpoint: endpoints[kind],
                  model: kind === "openai" ? "gpt-5.4-mini" : "",
                }));
              }}
            >
              {Object.entries(names).map(([v, n]) => (
                <option value={v} key={v}>
                  {n}
                </option>
              ))}
            </select>
          </label>
          <label>
            Connection name
            <Input
              value={config.name}
              onChange={(e) => field("name", e.target.value)}
              placeholder="Local research model"
              required
              maxLength={120}
            />
          </label>
          <label>
            Endpoint
            <Input
              type="url"
              readOnly={config.kind === "openai"}
              value={config.endpoint}
              onChange={(e) => field("endpoint", e.target.value)}
              required
            />
          </label>
          <label>
            Model
            <Input
              value={config.model}
              onChange={(e) => field("model", e.target.value)}
              placeholder="Model identifier"
              required
              maxLength={160}
            />
          </label>
          <label>
            API key
            <Input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={key}
              onChange={(e) => setKey(e.target.value)}
              required={config.kind === "openai"}
              placeholder={
                config.kind === "openai"
                  ? "Enter your API key"
                  : "Optional for local endpoints"
              }
              disabled={!native}
            />
          </label>
          <p className="key-hint">
            <KeyRound />
            {native
              ? "Keys are stored in your system keychain."
              : "Open the desktop app to save a connection."}
          </p>
          {error && (
            <p role="alert" className="form-error">
              {error}
            </p>
          )}
          <Button
            type="submit"
            variant="primary"
            disabled={
              !native ||
              !!busy ||
              !config.name.trim() ||
              !config.model.trim() ||
              (config.kind === "openai" && !key.trim())
            }
          >
            {busy === "save" ? "Saving…" : "Save connection"}
          </Button>
        </form>
      </Dialog>
      <Dialog
        open={!!removing}
        onOpenChange={(v) => {
          if (!v) setRemoving(null);
        }}
        title="Remove connection"
      >
        <p>
          Remove {removing?.name} and its saved credential from this device?
        </p>
        {error && <p role="alert">{error}</p>}
        <div className="actions confirm-actions">
          <Button onClick={() => setRemoving(null)}>Cancel</Button>
          <Button disabled={!!busy} onClick={remove}>
            Remove connection
          </Button>
        </div>
      </Dialog>
    </section>
  );
}
