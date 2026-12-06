import { useEffect, useRef, useState } from "react";

const PALETTES = [
  { cover: "#4b252d", deep: "#21141b", glow: "#bd815c", accent: "#d7b783" },
  { cover: "#33443b", deep: "#17221d", glow: "#a9a16d", accent: "#d0bd8a" },
  { cover: "#343247", deep: "#171624", glow: "#8177a8", accent: "#c5b28a" },
  { cover: "#4b3b2b", deep: "#221912", glow: "#d49a54", accent: "#e5c78e" },
  { cover: "#354537", deep: "#17251f", glow: "#8da77a", accent: "#d3c59a" },
  { cover: "#273b50", deep: "#111b2b", glow: "#719bb8", accent: "#d1ba8c" },
];

function paletteForSku(sku = "") {
  const match = String(sku).match(/([0-9]{3})$/);
  const index = match ? Number(match[1]) - 1 : 0;
  return PALETTES[Math.min(Math.max(index, 0), PALETTES.length - 1)];
}

function wrapText(context, text, maxWidth) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean);
  const lines = [];
  let line = "";

  for (const word of words) {
    const candidate = line ? line + " " + word : word;
    if (line && context.measureText(candidate).width > maxWidth) {
      lines.push(line);
      line = word;
    } else {
      line = candidate;
    }
  }

  if (line) lines.push(line);
  return lines;
}

function createCoverTexture(THREE, product, palette, resources) {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 768;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Le navigateur ne permet pas de dessiner la couverture.");

  const background = context.createLinearGradient(0, 0, 512, 768);
  background.addColorStop(0, palette.cover);
  background.addColorStop(1, palette.deep);
  context.fillStyle = background;
  context.fillRect(0, 0, 512, 768);

  context.strokeStyle = palette.accent;
  context.lineWidth = 3;
  context.strokeRect(28, 28, 456, 712);
  context.lineWidth = 1;
  context.strokeRect(42, 42, 428, 684);

  context.fillStyle = palette.accent;
  context.globalAlpha = 0.9;
  context.beginPath();
  context.arc(256, 190, 62, 0, Math.PI * 2);
  context.fill();

  context.globalCompositeOperation = "destination-out";
  context.beginPath();
  context.arc(280, 172, 58, 0, Math.PI * 2);
  context.fill();
  context.globalCompositeOperation = "source-over";

  context.globalAlpha = 1;
  context.strokeStyle = palette.accent;
  context.lineWidth = 2;
  context.beginPath();
  context.moveTo(104, 306);
  context.lineTo(408, 306);
  context.moveTo(104, 558);
  context.lineTo(408, 558);
  context.stroke();

  context.textAlign = "center";
  context.fillStyle = palette.accent;
  context.font = "600 19px Georgia, serif";
  context.letterSpacing = "5px";
  context.fillText("LA PETITE MAISON", 256, 104);
  context.font = "15px Georgia, serif";
  context.fillText("DE L'ÉPOUVANTE", 256, 132);

  context.fillStyle = "#f0e2cd";
  context.font = "48px Georgia, serif";
  const titleLines = wrapText(context, product.name || "Livre mystérieux", 350).slice(0, 4);
  const titleStart = 390 - ((titleLines.length - 1) * 31);
  titleLines.forEach((line, index) => {
    context.fillText(line, 256, titleStart + index * 62);
  });

  context.fillStyle = palette.accent;
  context.font = "17px Georgia, serif";
  context.fillText(product.sku || "ÉDITION NOCTURNE", 256, 612);
  context.globalAlpha = 0.78;
  context.font = "italic 17px Georgia, serif";
  context.fillText("Une histoire attend son lecteur.", 256, 660);
  context.globalAlpha = 1;

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  resources.add(texture);
  return texture;
}

function addMesh(THREE, resources, parent, geometry, material, position) {
  resources.add(geometry);
  resources.add(material);
  const mesh = new THREE.Mesh(geometry, material);
  mesh.position.set(...position);
  parent.add(mesh);
  return mesh;
}

function buildArtifact(THREE, scene, product, resources) {
  const palette = paletteForSku(product.sku);
  const coverTexture = createCoverTexture(THREE, product, palette, resources);
  const gold = new THREE.MeshStandardMaterial({
    color: palette.accent,
    metalness: 0.76,
    roughness: 0.32,
  });
  const leather = new THREE.MeshStandardMaterial({
    color: palette.cover,
    metalness: 0.08,
    roughness: 0.68,
  });
  const pages = new THREE.MeshStandardMaterial({
    color: 0xd7c6a5,
    roughness: 0.95,
  });
  const ink = new THREE.MeshBasicMaterial({
    map: coverTexture,
    transparent: false,
  });
  const pedestalMaterial = new THREE.MeshStandardMaterial({
    color: 0x211920,
    metalness: 0.48,
    roughness: 0.5,
  });

  const artifact = new THREE.Group();
  scene.add(artifact);

  addMesh(
    THREE,
    resources,
    artifact,
    new THREE.BoxGeometry(1.34, 2.03, 0.25),
    pages,
    [0.035, 0, 0],
  );
  addMesh(
    THREE,
    resources,
    artifact,
    new THREE.BoxGeometry(1.47, 2.18, 0.09),
    leather,
    [0, 0, 0.18],
  );
  addMesh(
    THREE,
    resources,
    artifact,
    new THREE.BoxGeometry(1.47, 2.18, 0.09),
    leather,
    [0, 0, -0.18],
  );
  addMesh(
    THREE,
    resources,
    artifact,
    new THREE.BoxGeometry(0.18, 2.18, 0.38),
    leather,
    [-0.74, 0, 0],
  );
  addMesh(
    THREE,
    resources,
    artifact,
    new THREE.PlaneGeometry(1.28, 1.92),
    ink,
    [0, 0, 0.229],
  );

  for (const y of [-0.92, 0.92]) {
    addMesh(
      THREE,
      resources,
      artifact,
      new THREE.BoxGeometry(1.31, 0.018, 0.012),
      gold,
      [0.02, y, 0.236],
    );
  }
  for (const x of [-0.61, 0.61]) {
    addMesh(
      THREE,
      resources,
      artifact,
      new THREE.BoxGeometry(0.018, 1.86, 0.012),
      gold,
      [x, 0, 0.236],
    );
  }

  const emblem = addMesh(
    THREE,
    resources,
    artifact,
    new THREE.TorusGeometry(0.13, 0.012, 8, 36),
    gold,
    [0, -0.7, 0.24],
  );
  emblem.rotation.z = Math.PI / 4;

  const pedestal = new THREE.Group();
  pedestal.position.y = -1.32;
  scene.add(pedestal);

  const base = addMesh(
    THREE,
    resources,
    pedestal,
    new THREE.CylinderGeometry(1.12, 1.22, 0.16, 48),
    pedestalMaterial,
    [0, -0.12, 0],
  );
  base.rotation.x = 0.015;
  addMesh(
    THREE,
    resources,
    pedestal,
    new THREE.TorusGeometry(1.12, 0.025, 8, 64),
    gold,
    [0, -0.03, 0],
  );

  const label = addMesh(
    THREE,
    resources,
    pedestal,
    new THREE.BoxGeometry(0.76, 0.09, 0.025),
    gold,
    [0, -0.22, 1.05],
  );
  label.rotation.x = -0.12;

  return artifact;
}

export default function ProductArtifactScene({ product }) {
  const mountRef = useRef(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let cleanup = () => {};

    async function start() {
      const resources = new Set();
      let renderer = null;
      let observer = null;
      let frameId = 0;

      cleanup = () => {
        window.cancelAnimationFrame(frameId);
        observer?.disconnect();
        resources.forEach((resource) => {
          if (resource && typeof resource.dispose === "function") resource.dispose();
        });
        if (renderer) {
          renderer.dispose();
          renderer.domElement.remove();
        }
      };

      try {
        const THREE = await import("three");
        const mount = mountRef.current;
        if (cancelled || !mount) return;

        const compact = window.matchMedia("(max-width: 700px)").matches;
        const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const width = Math.max(mount.clientWidth, 1);
        const height = Math.max(mount.clientHeight, 1);

        renderer = new THREE.WebGLRenderer({
          alpha: true,
          antialias: !compact,
          powerPreference: "low-power",
          failIfMajorPerformanceCaveat: true,
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, compact ? 1 : 1.35));
        renderer.setSize(width, height);
        renderer.outputColorSpace = THREE.SRGBColorSpace;
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.12;
        renderer.setClearColor(0x000000, 0);
        renderer.domElement.setAttribute("aria-hidden", "true");
        mount.appendChild(renderer.domElement);

        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(34, width / height, 0.1, 50);
        camera.position.set(0, 0.02, 6.4);
        camera.lookAt(0, -0.08, 0);

        scene.add(new THREE.HemisphereLight(0xd5c4b5, 0x17121a, 1.7));
        const keyLight = new THREE.DirectionalLight(0xf2d5a5, 2.5);
        keyLight.position.set(-3.5, 4.2, 4.5);
        scene.add(keyLight);
        const rimLight = new THREE.PointLight(0x9a4c55, 1.8, 7, 2);
        rimLight.position.set(2.2, 0.6, 2);
        scene.add(rimLight);

        const artifact = buildArtifact(THREE, scene, product, resources);
        const dustCount = compact ? 14 : 28;
        const positions = new Float32Array(dustCount * 3);
        for (let index = 0; index < dustCount; index += 1) {
          positions[index * 3] = (Math.random() - 0.5) * 3.3;
          positions[index * 3 + 1] = (Math.random() - 0.5) * 3.1;
          positions[index * 3 + 2] = (Math.random() - 0.5) * 1.5;
        }
        const dustGeometry = new THREE.BufferGeometry();
        dustGeometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
        resources.add(dustGeometry);
        const dustMaterial = new THREE.PointsMaterial({
          color: 0xdcc49b,
          size: compact ? 0.018 : 0.026,
          transparent: true,
          opacity: 0.46,
          depthWrite: false,
        });
        resources.add(dustMaterial);
        scene.add(new THREE.Points(dustGeometry, dustMaterial));

        const resize = () => {
          const nextWidth = Math.max(mount.clientWidth, 1);
          const nextHeight = Math.max(mount.clientHeight, 1);
          camera.aspect = nextWidth / nextHeight;
          camera.updateProjectionMatrix();
          renderer.setSize(nextWidth, nextHeight);
        };
        observer = new ResizeObserver(resize);
        observer.observe(mount);

        const render = (time = 0) => {
          const elapsed = time * 0.001;
          artifact.rotation.y = reducedMotion
            ? -0.28
            : -0.28 + Math.sin(elapsed * 0.38) * 0.34;
          artifact.rotation.x = reducedMotion
            ? -0.045
            : -0.045 + Math.sin(elapsed * 0.27) * 0.035;
          renderer.render(scene, camera);
        };

        render(0);
        if (!reducedMotion && !compact) {
          const animate = (time) => {
            render(time);
            frameId = window.requestAnimationFrame(animate);
          };
          frameId = window.requestAnimationFrame(animate);
        }

        mount.dataset.ready = "true";
      } catch {
        cleanup();
        if (!cancelled) setFailed(true);
      }
    }

    start();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, [product.id, product.name, product.sku]);

  return (
    <div
      ref={mountRef}
      className="dialog-3d-stage"
      data-failed={failed ? "true" : "false"}
      aria-hidden="true"
    />
  );
}
