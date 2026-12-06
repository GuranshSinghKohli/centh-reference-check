"use client";

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, type RefObject } from "react";
import * as THREE from "three";

import type { NetworkModel } from "@/lib/activity";

import { evidencePosition, levelColor, ORBIT_RADIUS, refPosition, type Palette } from "./layout";

const IDLE_FRAME_MS = 1000 / 30;
const LIVE_FRAME_MS = 1000 / 60;
const PULSES_PER_LINE = 3;

export interface SceneProps {
  model: NetworkModel;
  palette: Palette;
  dark: boolean;
  active: boolean;
  dpr: number;
  pointer: RefObject<{ x: number; y: number }>;
  onReady: () => void;
  onFps?: (fps: number) => void;
}

/** Renders on demand from our own loop: 30fps when idle, 60fps only while call pulses move, stopped while `active` is false. */
function Driver({ active, live, onFps }: { active: boolean; live: boolean; onFps?: (fps: number) => void }) {
  const advance = useThree((state) => state.advance);
  useEffect(() => {
    advance(performance.now());
    if (!active) return;
    let raf = 0;
    let last = 0;
    let frames = 0;
    let windowStart = performance.now();
    const frameMs = live ? LIVE_FRAME_MS : IDLE_FRAME_MS;
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      if (now - last < frameMs - 1) return;
      last = now;
      advance(now);
      frames += 1;
      if (now - windowStart >= 1000) {
        onFps?.(Math.round((frames * 1000) / (now - windowStart)));
        frames = 0;
        windowStart = now;
      }
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [active, live, advance, onFps]);
  return null;
}

function glowTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const context = canvas.getContext("2d")!;
  const gradient = context.createRadialGradient(64, 64, 0, 64, 64, 64);
  gradient.addColorStop(0, "rgba(255,255,255,1)");
  gradient.addColorStop(0.22, "rgba(255,255,255,0.55)");
  gradient.addColorStop(1, "rgba(255,255,255,0)");
  context.fillStyle = gradient;
  context.fillRect(0, 0, 128, 128);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

function segments(points: [number, number, number][][], color: string, opacity: number) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(points.flat(2), 3));
  return new THREE.LineSegments(geometry, new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false }));
}

function ring(radius: number, color: string, opacity: number) {
  const points = Array.from({ length: 129 }, (_, i) => {
    const angle = (i / 128) * Math.PI * 2;
    return new THREE.Vector3(Math.cos(angle) * radius, 0, Math.sin(angle) * radius);
  });
  return new THREE.Line(new THREE.BufferGeometry().setFromPoints(points), new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false }));
}

function Network({ model, palette, dark, pointer }: Pick<SceneProps, "model" | "palette" | "dark" | "pointer">) {
  const root = useRef<THREE.Group>(null);
  const orbit = useRef<THREE.Group>(null);
  const halo = useRef<THREE.Sprite>(null);
  const satellites = useRef<(THREE.Group | null)[]>([]);
  const pulses = useRef<(THREE.Sprite | null)[]>([]);
  const glow = useMemo(() => glowTexture(), []);
  const blending = dark ? THREE.AdditiveBlending : THREE.NormalBlending;

  const positions = useMemo(() => model.refs.map((_, i) => refPosition(i, model.refs.length)), [model.refs]);
  const spokes = useMemo(() => segments(positions.map((p) => [[0, 0, 0], p]), palette.line, dark ? 0.4 : 0.45), [positions, palette.line, dark]);
  const orbitRing = useMemo(() => ring(ORBIT_RADIUS, palette.line, dark ? 0.14 : 0.18), [palette.line, dark]);
  const calling = useMemo(() => positions.flatMap((p, i) => (model.refs[i].calling ? Array.from({ length: PULSES_PER_LINE }, (_, k) => ({ p, phase: k / PULSES_PER_LINE })) : [])), [positions, model.refs]);

  const evidence = useMemo(() => model.refs.map((ref) => ref.evidence.map((_, j) => evidencePosition(j, ref.evidence.length))), [model.refs]);
  const evidenceLines = useMemo(() => evidence.map((points) => segments(points.map((p) => [[0, 0, 0], p]), palette.line, dark ? 0.22 : 0.25)), [evidence, palette.line, dark]);

  useEffect(() => () => glow.dispose(), [glow]);
  useEffect(() => {
    const owned = [spokes, orbitRing, ...evidenceLines];
    return () => {
      for (const line of owned) {
        line.geometry.dispose();
        (line.material as THREE.Material).dispose();
      }
    };
  }, [spokes, orbitRing, evidenceLines]);

  useFrame((state, rawDelta) => {
    const delta = Math.min(rawDelta, 0.1);
    const t = state.clock.elapsedTime;
    if (orbit.current) orbit.current.rotation.y += delta * 0.07;
    if (root.current) {
      const target = pointer.current ?? { x: 0, y: 0 };
      root.current.rotation.y += (target.x * 0.22 - root.current.rotation.y) * 0.05;
      root.current.rotation.x += (0.42 + target.y * 0.1 - root.current.rotation.x) * 0.05;
    }
    halo.current?.scale.setScalar(1.9 + Math.sin(t * 1.3) * 0.08);
    satellites.current.forEach((group, i) => {
      if (group) group.rotation.y = t * 0.22 + i * 1.7;
    });
    pulses.current.forEach((sprite, i) => {
      const pulse = calling[i];
      if (!sprite || !pulse) return;
      const progress = (t * 0.5 + pulse.phase) % 1;
      sprite.position.set(pulse.p[0] * progress, pulse.p[1] * progress, pulse.p[2] * progress);
      (sprite.material as THREE.SpriteMaterial).opacity = Math.sin(progress * Math.PI) * 0.95;
    });
  });

  return (
    <group ref={root} rotation={[0.42, 0, 0]}>
      <mesh>
        <sphereGeometry args={[0.3, 48, 48]} />
        <meshBasicMaterial color={palette.core} />
      </mesh>
      <sprite ref={halo} scale={1.9}>
        <spriteMaterial map={glow} color={palette.glow} transparent opacity={dark ? 0.55 : 0.4} depthWrite={false} blending={blending} />
      </sprite>
      <group ref={orbit}>
        <primitive object={orbitRing} />
        <primitive object={spokes} />
        {model.refs.map((ref, i) => {
          const color = levelColor(palette, ref.level);
          return (
            <group key={ref.id} position={positions[i]}>
              <mesh>
                <sphereGeometry args={[0.15, 32, 32]} />
                <meshBasicMaterial color={color} />
              </mesh>
              <sprite scale={0.95}>
                <spriteMaterial map={glow} color={color} transparent opacity={dark ? 0.5 : 0.32} depthWrite={false} blending={blending} />
              </sprite>
              <group
                ref={(group) => {
                  satellites.current[i] = group;
                }}
              >
                <primitive object={evidenceLines[i]} />
                {evidence[i].map((p, j) => (
                  <mesh key={j} position={p}>
                    <sphereGeometry args={[0.042, 12, 12]} />
                    <meshBasicMaterial color={ref.evidence[j] ? color : palette.missed} />
                  </mesh>
                ))}
              </group>
            </group>
          );
        })}
        {calling.map((_, i) => (
          <sprite
            key={i}
            scale={0.32}
            ref={(sprite) => {
              pulses.current[i] = sprite;
            }}
          >
            <spriteMaterial map={glow} color={palette.pulse} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} />
          </sprite>
        ))}
      </group>
    </group>
  );
}

export default function TrustNetworkScene({ model, palette, dark, active, dpr, pointer, onReady, onFps }: SceneProps) {
  return (
    <Canvas
      frameloop="never"
      dpr={dpr}
      camera={{ position: [0, 0, 6.1], fov: 40 }}
      gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}
      onCreated={onReady}
      aria-hidden
      style={{ position: "absolute", inset: 0 }}
    >
      <Driver active={active} live={model.refs.some((ref) => ref.calling)} onFps={onFps} />
      <Network model={model} palette={palette} dark={dark} pointer={pointer} />
    </Canvas>
  );
}
