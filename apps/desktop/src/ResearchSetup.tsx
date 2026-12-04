import { useState, type FormEvent } from "react";
import { ChevronRight, ShieldCheck } from "lucide-react";
import { Button, Dialog, Input } from "./ui";
import { KeychainHint } from "./Providers";
import {
  effectiveModels,
  modelGroups,
  modelNames,
  roleNames,
  type Research,
  type RunSetup,
  type Role,
  type ModelGroup,
  type ModelSelection,
} from "./researchTypes";
import {
  type Profile,
  startResearch,
  localResearchProfile,
  message,
} from "./native";
export function ResearchSetup({
  project,
  preference,
  sample,
  run,
  resuming,
  profiles,
  connected,
  close,
}: {
  project: string;
  preference?: ModelSelection | null;
  sample: boolean;
  run: Research | null;
  resuming: boolean;
  profiles: Profile[];
  connected: boolean;
  close: () => void;
}) {
  const [profile, setProfile] = useState(profiles[0]?.id ?? ""),
    [runCap, setRunCap] = useState(String(run?.run_cap ?? 5)),
    [projectCap, setProjectCap] = useState(String(run?.project_cap ?? 5)),
    [draftModel, setDraftModel] = useState<ModelSelection | null>(null),
    [error, setError] = useState(""),
    [pending, setPending] = useState(false);
  const chosen = profiles.find((p) => p.id === profile),
    local = !!chosen && localResearchProfile(chosen);
  const initial = modelNames.find((m) => m === chosen?.model) ?? "gpt-5.4-mini";
  const selection = (resuming
    ? run?.model_selection
    : (draftModel ?? preference ?? run?.model_selection)) ?? {
    model: initial,
    overrides: {},
  };
  const legacy = resuming && !run?.model_selection;
  const overrideCount = Object.keys(selection.overrides).length;
  function setOverride(group: ModelGroup, value: string) {
    const overrides = { ...selection.overrides };
    if (value) overrides[group] = value;
    else delete overrides[group];
    setDraftModel({ ...selection, overrides });
  }
  const caps = local
      ? [run?.run_cap ?? 5, run?.project_cap ?? 5]
      : [Number(runCap), Number(projectCap)],
    valid =
      caps.every((v) => Number.isFinite(v) && v > 0) && caps[0] <= caps[1];
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (pending || !profile || !valid || !connected) return;
    setPending(true);
    setError("");
    const options: RunSetup = {
      action: resuming ? "resume" : "start",
      sample,
      roles:
        resuming && run
          ? run.roles
          : effectiveModels(
              local && chosen
                ? { model: chosen.model, overrides: {} }
                : selection,
            ),
      ...(!resuming && !local && { model_selection: selection }),
      run_cap: caps[0],
      project_cap: caps[1],
    };
    try {
      await startResearch(profile, project, options);
      close();
    } catch (e) {
      setError(message(e));
      setPending(false);
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(v) => {
        if (!v && !pending) close();
      }}
      title={resuming ? "Resume research run" : "Start research run"}
      className="research-dialog run-setup"
    >
      <form onSubmit={submit} className="project-form">
        <label>
          Model connection
          <select
            className="input"
            value={profile}
            disabled={pending}
            onChange={(e) => setProfile(e.target.value)}
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        {!local && (
          <>
            {!legacy && (
              <label>
                Project model
                <select
                  className="input"
                  value={selection.model}
                  disabled={resuming || pending}
                  onChange={(e) =>
                    setDraftModel({ ...selection, model: e.target.value })
                  }
                >
                  {modelNames.map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </label>
            )}
            <div className="budget-fields">
              <label>
                Run limit (USD)
                <Input
                  type="number"
                  aria-invalid={!valid}
                  aria-describedby={valid ? undefined : "budget-error"}
                  min="0.01"
                  step="0.01"
                  required
                  max="1000"
                  value={runCap}
                  onChange={(e) => setRunCap(e.target.value)}
                />
              </label>
              <label>
                Project limit (USD)
                <Input
                  type="number"
                  aria-invalid={!valid}
                  aria-describedby={valid ? undefined : "budget-error"}
                  min="0.01"
                  step="0.01"
                  required
                  max="10000"
                  value={projectCap}
                  onChange={(e) => setProjectCap(e.target.value)}
                />
              </label>
            </div>
            {!valid && (
              <p className="form-error" role="alert" id="budget-error">
                Enter positive limits. The run limit must fit within the project
                limit.
              </p>
            )}
            <details className="model-disclosure">
              <summary>
                <ChevronRight />
                <span>
                  {legacy ? "Models used in this run" : "Role overrides"}
                </span>
                {!legacy && overrideCount > 0 && (
                  <span className="override-count">{overrideCount} active</span>
                )}
              </summary>
              <fieldset className="role-models">
                <legend className="sr-only">
                  {legacy
                    ? "Saved role assignments"
                    : "Model overrides by role"}
                </legend>
                {legacy && run
                  ? (Object.keys(roleNames) as Role[]).map((role) => (
                      <div className="saved-model" key={role}>
                        <span>{roleNames[role]}</span>
                        <strong>{run.roles[role] ?? run.roles.branch}</strong>
                      </div>
                    ))
                  : (Object.keys(modelGroups) as ModelGroup[]).map((group) => (
                      <label key={group}>
                        {modelGroups[group]}
                        <select
                          className="input"
                          aria-describedby={
                            group === "workers" ? "worker-roles" : undefined
                          }
                          value={selection.overrides[group] ?? ""}
                          disabled={resuming || pending}
                          onChange={(e) => setOverride(group, e.target.value)}
                        >
                          <option value="">Use project model</option>
                          {modelNames.map((m) => (
                            <option key={m}>{m}</option>
                          ))}
                        </select>
                      </label>
                    ))}
                {!legacy && (
                  <p id="worker-roles">
                    Workers include researchers, branch agents, the replicator
                    and the synthesizer.
                  </p>
                )}
              </fieldset>
            </details>
          </>
        )}
        <p className="spend-consent">
          <ShieldCheck />
          {local
            ? "This run uses your local model. Public source requests require your approval."
            : (resuming ? "Resuming" : "Starting") +
              " sends research context to OpenAI and authorizes charges within these limits."}
        </p>
        {error && (
          <p role="alert" className="form-error">
            {error}
          </p>
        )}
        <Button
          type="submit"
          variant="primary"
          aria-describedby={pending ? "run-keychain-hint" : undefined}
          disabled={!valid || !profile || pending || !connected}
        >
          {pending
            ? "Connecting…"
            : local
              ? resuming
                ? "Resume local run"
                : "Start local run"
              : resuming
                ? "Resume paid run"
                : "Start paid run"}
        </Button>
        <KeychainHint
          pending={pending}
          profile={chosen}
          id="run-keychain-hint"
        />
      </form>
    </Dialog>
  );
}
