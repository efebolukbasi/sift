import { invoke, isTauri } from "@tauri-apps/api/core";
export type Kind = "compatible" | "anthropic" | "gemini";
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
