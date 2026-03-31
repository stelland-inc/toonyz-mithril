"use client";

// Always imported via next/dynamic({ ssr: false }) — never import directly in server components.
import { Canvas } from "@react-three/fiber";
import { useGLTF, useAnimations, OrbitControls, Environment } from "@react-three/drei";
import { Suspense, useEffect, useState } from "react";

interface CharacterModelProps {
  url: string;
  activeAnimation: string;
}

function CharacterModel({ url, activeAnimation }: CharacterModelProps) {
  const { scene, animations } = useGLTF(url);
  const { actions } = useAnimations(animations, scene);

  useEffect(() => {
    Object.values(actions).forEach((a) => a?.stop());
    if (activeAnimation && actions[activeAnimation]) {
      actions[activeAnimation]!.play();
    }
  }, [actions, activeAnimation]);

  return <primitive object={scene} />;
}

interface CharacterViewerProps {
  glbUrl: string;
  animationIds: string[];
  defaultAnimation?: string;
}

export default function CharacterViewer({
  glbUrl,
  animationIds,
  defaultAnimation = "idle",
}: CharacterViewerProps) {
  const [activeAnim, setActiveAnim] = useState(
    animationIds.includes(defaultAnimation) ? defaultAnimation : (animationIds[0] ?? "")
  );

  return (
    <div className="relative w-full h-full">
      <Canvas camera={{ position: [0, 1, 3], fov: 45 }}>
        <ambientLight intensity={0.5} />
        <directionalLight position={[2, 4, 2]} intensity={1} />
        <Suspense fallback={null}>
          <CharacterModel url={glbUrl} activeAnimation={activeAnim} />
          <Environment preset="city" />
        </Suspense>
        <OrbitControls
          autoRotate={false}
          enablePan={false}
          minDistance={1}
          maxDistance={6}
        />
      </Canvas>

      {animationIds.length > 0 && (
        <div className="absolute bottom-4 left-1/2 -translate-x-1/2 flex gap-2 p-1 bg-[#211F21] border border-[#272727] rounded-lg">
          {animationIds.map((id) => (
            <button
              key={id}
              onClick={() => setActiveAnim(id)}
              className={`px-3 py-1 rounded text-xs font-medium transition-colors ${
                activeAnim === id
                  ? "bg-[#DB2777] text-white"
                  : "text-gray-400 hover:text-[#E8E8E8]"
              }`}
            >
              {id}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
