"use client";

import { call } from "./api";

export type Phone = "on" | "off" | "blocked" | "unsupported";

const ready = async () => {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return undefined;
  return navigator.serviceWorker.getRegistration();
};

export async function subscription(): Promise<Phone> {
  const worker = await ready();
  if (!worker) return "unsupported";
  if (Notification.permission === "denied") return "blocked";
  return (await worker.pushManager.getSubscription()) ? "on" : "off";
}

export async function switchOn(key: string): Promise<Phone> {
  const worker = await ready();
  if (!worker) return "unsupported";
  if ((await Notification.requestPermission()) !== "granted") return "blocked";
  const bytes = Uint8Array.from(atob(key.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  const made = await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes });
  const { endpoint, keys } = made.toJSON();
  try {
    await call("notifications/phones", { endpoint, p256dh: keys!.p256dh, auth: keys!.auth });
  } catch (e) {
    await made.unsubscribe();
    throw e;
  }
  return "on";
}

/** Also at sign-out: messages for one person must not appear on a phone that someone else uses next. */
export async function switchOff(): Promise<Phone> {
  const made = await (await ready())?.pushManager.getSubscription();
  if (made) {
    await call("notifications/phones/remove", { endpoint: made.endpoint });
    await made.unsubscribe();
  }
  return "off";
}
