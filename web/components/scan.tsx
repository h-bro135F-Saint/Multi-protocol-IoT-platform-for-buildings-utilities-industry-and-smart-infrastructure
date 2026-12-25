"use client";

import jsQR from "jsqr";
import { useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";

/** The labels hold a full address. Only the asset's identifier is taken from it, so a foreign label leads nowhere. */
export const assetInLabel = (text: string) =>
  /\/assets\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i.exec(text)?.[1].toLowerCase();

export function Scan({ onAsset, onCancel }: { onAsset: (id: string) => void; onCancel: () => void }) {
  const { t } = useI18n();
  const video = useRef<HTMLVideoElement>(null);
  const [problem, setProblem] = useState<string>();
  const found = useRef(onAsset);
  found.current = onAsset;

  useEffect(() => {
    let stream: MediaStream | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let over = false;
    const canvas = document.createElement("canvas");
    const look = () => {
      const v = video.current;
      if (over || !v) return;
      if (v.videoWidth) {
        const scale = Math.min(1, 720 / Math.max(v.videoWidth, v.videoHeight));
        canvas.width = Math.round(v.videoWidth * scale);
        canvas.height = Math.round(v.videoHeight * scale);
        const g = canvas.getContext("2d", { willReadFrequently: true })!;
        g.drawImage(v, 0, 0, canvas.width, canvas.height);
        const label = jsQR(g.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height, { inversionAttempts: "dontInvert" });
        const asset = label && assetInLabel(label.data);
        if (asset) return found.current(asset);
        if (label) setProblem(t.notOurLabel);
      }
      timer = setTimeout(look, 150);
    };
    (async () => {
      try {
        // Missing on pages that are neither https nor on this computer.
        if (!navigator.mediaDevices) throw new Error("no camera access");
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
        if (over || !video.current) return stream.getTracks().forEach((track) => track.stop());
        video.current.srcObject = stream;
        await video.current.play();
        look();
      } catch {
        if (!over) setProblem(t.noCamera);
      }
    })();
    return () => {
      over = true;
      clearTimeout(timer);
      stream?.getTracks().forEach((track) => track.stop());
    };
  }, [t]);

  return (
    <div className="panel stack">
      <video ref={video} className="camera" muted playsInline aria-label={t.scanLabel} />
      <p className="row between"><span role="status">{problem ?? t.scanHint}</span><button type="button" onClick={onCancel}>{t.cancel}</button></p>
    </div>
  );
}
