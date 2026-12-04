import { invoke, isTauri } from "@tauri-apps/api/core";
import type { RunSetup } from "./researchTypes";
export type Kind = "openai" | "compatible" | "anthropic" | "gemini";
export type Profile = {
  id: string;
  name: string;
  kind: Kind;
  model: string;
  endpoint: string;
  has_key: boolean;
};
export type Config = Pick<Profile, "kind" | "name" | "model" | "endpoint">;
export const native = isTauri();
export const message = (error: unknown) =>
  typeof error === "string"
    ? error
    : error instanceof Error
      ? error.message
      : "The operation could not finish.";
export const profiles = () =>
  native ? invoke<Profile[]>("provider_list") : Promise.resolve([]);
export const saveProfile = (config: Config, key: string) =>
  invoke<Profile>("provider_save", { config, key });
export const removeProfile = (id: string) =>
  invoke<void>("provider_remove", { id });
export const useProvider = (id: string, project: string | null) =>
  invoke("provider_action", { id, project });
export const openAIProfile = (p: Profile) =>
  (p.kind === "compatible" || p.kind === "openai") &&
  p.endpoint.replace(/\/+$/, "") === "https://api.openai.com/v1" &&
  p.has_key;
export function localResearchProfile(p: Profile) {
  if (p.kind !== "compatible") return false;
  try {
    const url = new URL(p.endpoint);
    return (
      ["http:", "https:"].includes(url.protocol) &&
      ((url.hostname.startsWith("127.") &&
        /^127(?:\.\d{1,3}){3}$/.test(url.hostname)) ||
        url.hostname === "[::1]") &&
      !url.username &&
      !url.password
    );
  } catch {
    return false;
  }
}
export const researchProfile = (p: Profile) =>
  openAIProfile(p) || localResearchProfile(p);
export const startResearch = (
  id: string,
  project: string,
  research: RunSetup,
) => invoke("provider_action", { id, project, research });
export type Session = { url: string; token: string };
export const session = () => invoke<Session>("engine_session");
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const desktop = await session();
  const response = await fetch(desktop.url + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      Authorization: "Bearer " + desktop.token,
      "Content-Type": "application/json",
    },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  const data = await response.json();
  if (!response.ok)
    throw new Error(
      typeof data.detail === "string" ? data.detail : "Invalid request.",
    );
  return data;
}

export async function uploadProjectInput(project: string, file: File) {
  const desktop = await session();
  const res = await fetch(
    desktop.url +
      "/projects/" +
      project +
      "/inputs?name=" +
      encodeURIComponent(file.webkitRelativePath || file.name),
    {
      method: "POST",
      headers: {
        Authorization: "Bearer " + desktop.token,
        "Content-Type": "application/octet-stream",
      },
      body: file,
    },
  );
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      typeof err.detail === "string" ? err.detail : "Could not add this file.",
    );
  }
}

export async function downloadSource(
  base: string,
  id: string,
  filename: string,
) {
  const desktop = await session();
  const response = await fetch(
    desktop.url + base + "/source/" + encodeURIComponent(id) + "/file",
    {
      headers: { Authorization: "Bearer " + desktop.token },
      cache: "no-store",
    },
  );
  if (!response.ok)
    throw new Error("The saved source copy could not be retrieved.");
  const url = URL.createObjectURL(
    new Blob([await response.arrayBuffer()], {
      type: "application/octet-stream",
    }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = filename.replace(/[/\\]/g, "_");
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 60000);
}
