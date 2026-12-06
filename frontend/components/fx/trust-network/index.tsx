"use client";

import dynamic from "next/dynamic";
import { useTheme } from "next-themes";
import { Component, useCallback, useRef, useState, useSyncExternalStore, type ReactNode } from "react";

import { useActive } from "@/components/fx/use-active";
import type { NetworkModel } from "@/lib/activity";
import { cn } from "@/lib/utils";

import { PALETTES } from "./layout";
import { TrustNetworkSvg } from "./trust-network-svg";

const Scene = dynamic(() => import("./trust-network-scene"), { ssr: false, loading: () => null });

/** Device pixel ratio ceiling for the canvas; 1.5 keeps Retina sharp without paying for 2x. */
export const MAX_DPR = 1.5;

let webgl: boolean | null = null;
function hasWebGL(): boolean {
  if (webgl === null) {
    try {
      const canvas = document.createElement("canvas");
      webgl = typeof WebGLRenderingContext !== "undefined" && !!(canvas.getContext("webgl2") || canvas.getContext("webgl"));
    } catch {
      webgl = false;
    }
  }
  return webgl;
}

const MOTION_QUERY = "(prefers-reduced-motion: reduce)";

function subscribeMotion(onChange: () => void) {
  if (typeof window.matchMedia !== "function") return () => {};
  const query = window.matchMedia(MOTION_QUERY);
  query.addEventListener("change", onChange);
  return () => query.removeEventListener("change", onChange);
}

/** 3D only when motion is welcome and WebGL exists; the server and first paint always get the SVG. */
function useCan3D(): boolean {
  return useSyncExternalStore(
    subscribeMotion,
    () => typeof window.matchMedia === "function" && !window.matchMedia(MOTION_QUERY).matches && hasWebGL(),
    () => false,
  );
}

class SceneBoundary extends Component<{ children: ReactNode; onError: () => void }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch() {
    this.props.onError();
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}

export function TrustNetwork({ model, className }: { model: NetworkModel; className?: string }) {
  const frame = useRef<HTMLDivElement>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const active = useActive(frame);
  const can3D = useCan3D();
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  const { resolvedTheme } = useTheme();
  const dark = resolvedTheme === "dark";
  const show3D = can3D && !failed;

  const onReady = useCallback(() => setReady(true), []);
  const onFps = useCallback((fps: number) => {
    frame.current?.setAttribute("data-fps", String(fps));
  }, []);

  const move = (event: React.PointerEvent) => {
    const box = event.currentTarget.getBoundingClientRect();
    pointer.current = { x: ((event.clientX - box.left) / box.width) * 2 - 1, y: ((event.clientY - box.top) / box.height) * 2 - 1 };
  };

  return (
    <div
      ref={frame}
      onPointerMove={move}
      onPointerLeave={() => (pointer.current = { x: 0, y: 0 })}
      className={cn("relative", className)}
      data-renderer={show3D && ready ? "webgl" : "svg"}
    >
      <TrustNetworkSvg model={model} className={cn("absolute inset-0 transition-opacity duration-500", show3D && ready && "opacity-0")} />
      {show3D && (
        <SceneBoundary onError={() => setFailed(true)}>
          <div className={cn("absolute inset-0 transition-opacity duration-500", ready ? "opacity-100" : "opacity-0")}>
            <Scene model={model} palette={PALETTES[dark ? "dark" : "light"]} dark={dark} active={active} maxDpr={MAX_DPR} pointer={pointer} onReady={onReady} onFps={onFps} />
          </div>
        </SceneBoundary>
      )}
    </div>
  );
}
