import { useEffect, useRef } from "react";

import type { FrameRenderer } from "../lib/screen";

type Props = {
  renderer: FrameRenderer;
  visible: boolean;
};

export default function ScreenView({ renderer, visible }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    renderer.attach(canvas);
    return () => renderer.detach();
  }, [renderer]);

  return (
    <canvas
      ref={canvasRef}
      width={1280}
      height={720}
      aria-label="Live view of the browser the agent is operating"
      className={`absolute inset-0 h-full w-full rounded-xl bg-black object-contain ${visible ? "" : "hidden"}`}
    />
  );
}
