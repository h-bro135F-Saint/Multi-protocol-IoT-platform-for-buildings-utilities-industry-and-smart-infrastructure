"use client";

/** The technician's jobs and unsent work, kept on the phone so that work goes on without signal.
 *
 * Everything a technician does is written to the outbox first and then sent in order. The server knows each entry by its
 * identifier, so sending one twice does no harm. An entry the server refuses stays here, with the reason, until the
 * technician deals with it. */

import { openDB, type IDBPDatabase } from "idb";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, call, subscribe } from "./api";
import type { JobNote, Me, WorkOrder } from "./types";

export type JobAction = {
  kind: "assign" | "accept" | "reject" | "start" | "hold" | "resume" | "close" | "reopen" | "check" | "uncheck" | "note";
  note?: string; assignee_id?: string; check_id?: string; scanned_asset_id?: string; signed_by?: string;
};
export type Entry = {
  key?: number; id: string; user: string; job: string; at: number; problem?: string; title: Pick<WorkOrder, "number" | "title_en" | "title_ar">;
  action?: JobAction; picture?: { blob: Blob; kind: "photo" | "signature" };
};
type Kept = { user: Me; jobs: WorkOrder[]; at: number };

/** crypto.randomUUID exists only on https pages. */
export function uuid(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  return [...b].map((x, i) => ([4, 6, 8, 10].includes(i) ? "-" : "") + x.toString(16).padStart(2, "0")).join("");
}

export async function sendPicture(job: string, id: string, blob: Blob, kind: "photo" | "signature", ageS = 0): Promise<WorkOrder> {
  const response = await fetch(`/api/v1/work-orders/${job}/pictures?${new URLSearchParams({ id, kind, age_s: String(ageS) })}`, {
    method: "POST", headers: { "Content-Type": blob.type || "image/jpeg" }, body: blob,
  });
  if (!response.ok) throw new ApiError(response.status, (await response.json().catch(() => undefined))?.detail);
  return response.json();
}

/** Makes a camera photo small enough for a weak connection. */
export async function shrink(file: Blob): Promise<Blob> {
  const image = await createImageBitmap(file, { imageOrientation: "from-image" });
  const scale = Math.min(1, 1600 / Math.max(image.width, image.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(image.width * scale);
  canvas.height = Math.round(image.height * scale);
  canvas.getContext("2d")!.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return new Promise((done, failed) => canvas.toBlob((b) => (b ? done(b) : failed(new Error("no picture"))), "image/jpeg", 0.8));
}

let opened: Promise<IDBPDatabase> | undefined;
const db = () => (opened ??= openDB("technician", 1, {
  upgrade(d) {
    d.createObjectStore("kept");
    d.createObjectStore("outbox", { keyPath: "key", autoIncrement: true });
  },
}));

const outbox = async (user: string): Promise<Entry[]> => ((await (await db()).getAll("outbox")) as Entry[]).filter((e) => e.user === user);
export const unsent = async (user: string) => (await outbox(user).catch(() => [])).length;

/** Leaves nothing of this person on a shared phone. */
export async function forget(user: string) {
  const d = await db();
  await d.clear("kept");
  for (const entry of await outbox(user)) await d.delete("outbox", entry.key!);
}

async function deliver(user: string): Promise<void> {
  const d = await db();
  for (const entry of await outbox(user)) {
    if (entry.problem) continue;
    const age = Math.min(Math.max((Date.now() - entry.at) / 1000, 0), 14 * 86400);
    try {
      if (entry.action) await call(`work-orders/${entry.job}/actions`, { id: entry.id, age_s: age, ...entry.action });
      else if (entry.picture) await sendPicture(entry.job, entry.id, entry.picture.blob, entry.picture.kind, age);
      await d.delete("outbox", entry.key!);
    } catch (e) {
      // Without an answer, or with one that says "not now", the entry waits. Later ones wait too, to keep the order.
      if (!(e instanceof ApiError) || e.status >= 500 || [401, 408, 429].includes(e.status)) throw e;
      await d.put("outbox", { ...entry, problem: typeof e.detail === "string" ? e.detail : "refused" });
    }
  }
}

/** The job as it will be once the waiting entries have arrived. */
export function foresee(job: WorkOrder, waiting: Entry[], me: Me): WorkOrder {
  const next = structuredClone(job);
  for (const { id, at, action, picture, problem } of waiting) {
    if (problem) continue;
    const when = new Date(at).toISOString();
    const note = (kind: JobNote["kind"], body: string) => next.notes.push({ id: `${id}-${kind}`, kind, body, author: me.name, done_at: when, created_at: when });
    if (picture) {
      next.attachments.push({ id, kind: picture.kind, taken_at: when, blob: picture.blob });
      if (picture.kind === "photo") note("photo", id);
    }
    if (!action) continue;
    const become = (status: WorkOrder["status"]) => {
      next.status = status;
      note("status", status);
    };
    const take = () => {
      next.accepted_at ??= when;
      next.assignee_id ??= me.id;
      next.assignee ??= me.name;
    };
    switch (action.kind) {
      case "accept": take(); become("accepted"); break;
      case "start": take(); next.arrived_at = when; next.arrival_scanned = !!action.scanned_asset_id; become("in_progress"); break;
      case "hold": become("on_hold"); break;
      case "resume": become(next.arrived_at ? "in_progress" : next.accepted_at ? "accepted" : "open"); break;
      case "close": if (action.signed_by) note("signature", action.signed_by); next.signed_by = action.signed_by ?? null; next.closed_at = when; become("closed"); break;
      case "reject": next.assignee_id = next.assignee = null; next.status = "open"; note("rejection", action.note ?? ""); break;
      case "check": case "uncheck": {
        const step = next.checks.find((c) => c.id === action.check_id);
        if (step) step.done = action.kind === "check";
        note(action.kind, action.check_id ?? "");
      }
    }
    if (action.note && action.kind !== "reject") note("note", action.note);
  }
  return next;
}

/** Jobs of the signed-in technician, with what is waiting to be sent already applied. */
export function usePhone() {
  const [kept, setKept] = useState<Kept>();
  const [waiting, setWaiting] = useState<Entry[]>([]);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState<unknown>();
  const running = useRef<Promise<void> | null>(null);
  const again = useRef(false);

  const show = useCallback(async () => {
    const saved = (await (await db()).get("kept", "jobs")) as Kept | undefined;
    setKept(saved);
    setWaiting(saved ? await outbox(saved.user.id) : []);
  }, []);

  /** Sends, then loads. One run at a time, so an answer from before a change never replaces one from after it. */
  const sync = useCallback((): Promise<void> => {
    if (running.current) {
      again.current = true;
      return running.current;
    }
    const round = async () => {
      try {
        const me = await call<Me>("auth/me");
        const all = () => deliver(me.id);
        await (navigator.locks ? navigator.locks.request("outbox", all) : all());
        const jobs = await call<WorkOrder[]>("work-orders?mine=true");
        await (await db()).put("kept", { user: me, jobs, at: Date.now() } satisfies Kept, "jobs");
        setOffline(false);
        setError(undefined);
      } catch (e) {
        setOffline(!(e instanceof ApiError) || e.status >= 500);
        setError(e);
      }
      await show().catch(setError);
    };
    running.current = (async () => {
      do {
        again.current = false;
        await round();
      } while (again.current);
    })().finally(() => { running.current = null; });
    return running.current;
  }, [show]);

  useEffect(() => {
    void show().catch(setError).then(sync);
    // The browser may otherwise clear unsent work when the phone runs short of space.
    void navigator.storage?.persist?.();
    const back = () => document.visibilityState === "visible" && void sync();
    const poll = setInterval(back, 15000);
    const stop = subscribe((changes) => changes.some((c) => c !== "telemetry") && void sync());
    window.addEventListener("online", back);
    document.addEventListener("visibilitychange", back);
    return () => {
      clearInterval(poll);
      stop();
      window.removeEventListener("online", back);
      document.removeEventListener("visibilitychange", back);
    };
  }, [show, sync]);

  const write = useCallback(async (job: string, what: Pick<Entry, "action" | "picture">) => {
    const of = kept?.jobs.find((j) => j.id === job);
    if (!kept || !of) return;
    const title = { number: of.number, title_en: of.title_en, title_ar: of.title_ar };
    await (await db()).add("outbox", { id: uuid(), user: kept.user.id, job, title, at: Date.now(), ...what } satisfies Entry);
    await show();
    void sync();
  }, [kept, show, sync]);

  const discard = useCallback(async (entry: Entry) => {
    await (await db()).delete("outbox", entry.key!);
    await show();
  }, [show]);

  const jobs = kept?.jobs.map((job) => foresee(job, waiting.filter((e) => e.job === job.id), kept.user));
  return { me: kept?.user, jobs, savedAt: kept?.at, waiting, offline, error, write, discard, sync };
}
