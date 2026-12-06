import { useEffect, useRef, useState } from "react";

const BOOK_COLORS = [0x512b30, 0x343d35, 0x73503b, 0x29272e, 0x775b42, 0x4a3037];

function addTracked(resources, resource) {
  resources.add(resource);
  return resource;
}

function makeMaterial(THREE, resources, color, options = {}) {
  return addTracked(
    resources,
    new THREE.MeshStandardMaterial({
      color,
      roughness: 0.76,
      metalness: 0.08,
      ...options,
    }),
  );
}

function addBox(THREE, resources, parent, size, position, material, rotation = [0, 0, 0]) {
  const mesh = new THREE.Mesh(
    addTracked(resources, new THREE.BoxGeometry(...size)),
    material,
  );
  mesh.position.set(...position);
  mesh.rotation.set(...rotation);
  parent.add(mesh);
  return mesh;
}

function addBook(THREE, resources, parent, x, y, z, width, height, color, tilt = 0) {
  const book = new THREE.Group();
  book.position.set(x, y, z);
  book.rotation.z = tilt;
  parent.add(book);

  const cover = makeMaterial(THREE, resources, color, { roughness: 0.88 });
  const gilt = makeMaterial(THREE, resources, 0xb99a66, {
    metalness: 0.66,
    roughness: 0.42,
  });

  addBox(THREE, resources, book, [width, height, 0.2], [0, 0, 0], cover);
  addBox(THREE, resources, book, [width * 0.72, 0.018, 0.012], [0, height * 0.27, 0.108], gilt);
  addBox(THREE, resources, book, [width * 0.72, 0.018, 0.012], [0, -height * 0.27, 0.108], gilt);
  addBox(THREE, resources, book, [0.018, height * 0.8, 0.014], [-width * 0.31, 0, 0.109], gilt);

  return book;
}

function buildCabinet(THREE, scene, resources) {
  const wood = makeMaterial(THREE, resources, 0x21171b, { roughness: 0.82 });
  const darkWood = makeMaterial(THREE, resources, 0x100e13, { roughness: 0.9 });
  const redWood = makeMaterial(THREE, resources, 0x512c32, { roughness: 0.72 });
  const gold = makeMaterial(THREE, resources, 0xb99a66, {
    metalness: 0.72,
    roughness: 0.35,
  });
  const cabinet = new THREE.Group();
  cabinet.scale.setScalar(1.12);
  scene.add(cabinet);

  addBox(THREE, resources, cabinet, [4.3, 4.75, 0.22], [0, 0, -0.45], darkWood);
  addBox(THREE, resources, cabinet, [4.48, 0.2, 0.55], [0, -2.32, 0.08], wood);
  addBox(THREE, resources, cabinet, [0.17, 4.62, 0.48], [-2.13, 0, 0.06], wood);
  addBox(THREE, resources, cabinet, [0.17, 4.62, 0.48], [2.13, 0, 0.06], wood);

  const frameShape = new THREE.Shape();
  frameShape.moveTo(-2.02, -2.13);
  frameShape.lineTo(2.02, -2.13);
  frameShape.lineTo(2.02, 0.94);
  frameShape.quadraticCurveTo(2.02, 2.12, 0, 2.12);
  frameShape.quadraticCurveTo(-2.02, 2.12, -2.02, 0.94);
  frameShape.closePath();

  const opening = new THREE.Path();
  opening.moveTo(-1.24, -1.88);
  opening.lineTo(-1.24, 0.9);
  opening.quadraticCurveTo(-1.24, 1.55, 0, 1.55);
  opening.quadraticCurveTo(1.24, 1.55, 1.24, 0.9);
  opening.lineTo(1.24, -1.88);
  opening.lineTo(-1.24, -1.88);
  frameShape.holes.push(opening);

  const frame = new THREE.Mesh(
    addTracked(
      resources,
      new THREE.ExtrudeGeometry(frameShape, {
        depth: 0.3,
        bevelEnabled: true,
        bevelSegments: 2,
        steps: 1,
        bevelSize: 0.055,
        bevelThickness: 0.035,
        curveSegments: 12,
      }),
    ),
    wood,
  );
  frame.position.z = 0.06;
  cabinet.add(frame);

  const portal = new THREE.Mesh(
    addTracked(resources, new THREE.TorusGeometry(1.02, 0.045, 10, 64)),
    makeMaterial(THREE, resources, 0xc28b52, {
      emissive: 0x8b3b20,
      emissiveIntensity: 1.1,
      metalness: 0.7,
      roughness: 0.3,
    }),
  );
  portal.position.set(0.13, 0.02, -0.2);
  cabinet.add(portal);

  const outerPortal = new THREE.Mesh(
    addTracked(resources, new THREE.TorusGeometry(1.19, 0.026, 10, 88)),
    makeMaterial(THREE, resources, 0x9f4b4d, {
      emissive: 0x6c1c34,
      emissiveIntensity: 1.45,
      metalness: 0.58,
      roughness: 0.28,
    }),
  );
  outerPortal.position.set(0.13, 0.02, -0.12);
  cabinet.add(outerPortal);

  const innerPortal = new THREE.Mesh(
    addTracked(resources, new THREE.TorusGeometry(0.88, 0.022, 8, 88)),
    makeMaterial(THREE, resources, 0xe0b77d, {
      emissive: 0xb46a48,
      emissiveIntensity: 1.0,
      metalness: 0.74,
      roughness: 0.22,
    }),
  );
  innerPortal.position.set(0.13, 0.02, -0.08);
  cabinet.add(innerPortal);

  const innerLight = new THREE.PointLight(0xd38c4e, 2.6, 4.5, 1.8);
  innerLight.position.set(0.1, 0.0, 0.2);
  cabinet.add(innerLight);

  const doorShape = new THREE.Shape();
  doorShape.moveTo(-1.08, -1.83);
  doorShape.lineTo(1.08, -1.83);
  doorShape.lineTo(1.08, 1.05);
  doorShape.quadraticCurveTo(1.08, 1.72, 0, 1.72);
  doorShape.quadraticCurveTo(-1.08, 1.72, -1.08, 1.05);
  doorShape.closePath();

  const doorGeometry = addTracked(
    resources,
    new THREE.ExtrudeGeometry(doorShape, {
      depth: 0.16,
      bevelEnabled: true,
      bevelSegments: 3,
      bevelSize: 0.035,
      bevelThickness: 0.025,
      curveSegments: 12,
    }),
  );

  const hinge = new THREE.Group();
  hinge.position.set(-1.02, -0.02, 0.22);
  hinge.rotation.y = -0.23;
  cabinet.add(hinge);

  const door = new THREE.Group();
  door.position.x = 1.02;
  hinge.add(door);

  const leaf = new THREE.Mesh(doorGeometry, redWood);
  leaf.position.x = 0;
  door.add(leaf);

  const inset = makeMaterial(THREE, resources, 0x281a20, { roughness: 0.82 });
  addBox(THREE, resources, door, [0.72, 1.13, 0.065], [-0.02, 0.56, 0.18], inset);
  addBox(THREE, resources, door, [0.72, 0.76, 0.065], [-0.02, -0.86, 0.18], inset);
  addBox(THREE, resources, door, [0.018, 3.2, 0.025], [-1.01, -0.03, 0.19], gold);
  addBox(THREE, resources, door, [0.018, 3.2, 0.025], [0.98, -0.03, 0.19], gold);

  const knob = new THREE.Mesh(
    addTracked(resources, new THREE.SphereGeometry(0.075, 18, 14)),
    gold,
  );
  knob.position.set(0.88, -0.05, 0.28);
  door.add(knob);

  for (const y of [-1.25, -0.2, 0.95]) {
    const hingePlate = new THREE.Mesh(
      addTracked(resources, new THREE.BoxGeometry(0.09, 0.28, 0.045)),
      gold,
    );
    hingePlate.position.set(-1.03, y, 0.19);
    cabinet.add(hingePlate);
  }

  const shelfMaterial = wood;
  for (const side of [-1, 1]) {
    for (const y of [-1.34, -0.28, 0.78]) {
      addBox(
        THREE,
        resources,
        cabinet,
        [0.77, 0.1, 0.42],
        [side * 1.59, y, 0.16],
        shelfMaterial,
      );
    }

    const bookXs = [-1.86, -1.63, -1.4, -1.17];
    bookXs.forEach((bookX, index) => {
      const mirroredX = side < 0 ? bookX : -bookX;
      const shelfY = index % 2 === 0 ? -1.27 : -0.21;
      addBook(
        THREE,
        resources,
        cabinet,
        mirroredX,
        shelfY + 0.32,
        0.27,
        0.12 + (index % 2) * 0.025,
        0.56 + (index % 3) * 0.13,
        BOOK_COLORS[(index + (side > 0 ? 2 : 0)) % BOOK_COLORS.length],
        (index - 1.5) * 0.035,
      );
    });
  }

  const floaters = [];
  const floatingBooks = [
    [-2.46, 1.33, 1.05, 0.18, 0x743940],
    [2.4, 0.88, 1.28, -0.22, 0x3e5847],
    [-2.35, -1.32, 1.04, -0.16, 0x3f3c59],
    [2.34, -1.37, 1.16, 0.2, 0x76513a],
  ];
  floatingBooks.forEach((item, index) => {
    const book = addBook(
      THREE, resources, cabinet,
      item[0], item[1], item[2], 0.44, 0.62, item[4], item[3],
    );
    floaters.push({ object: book, y: item[1], phase: index * 1.2, speed: 0.44 + index * 0.06 });
  });

  const crystalMaterial = makeMaterial(THREE, resources, 0x8e4a42, {
    metalness: 0.28,
    roughness: 0.22,
    emissive: 0x3d111e,
    emissiveIntensity: 0.7,
  });
  const crystal = new THREE.Mesh(
    addTracked(resources, new THREE.OctahedronGeometry(0.34, 0)),
    crystalMaterial,
  );
  crystal.position.set(0.12, 0.22, 0.56);
  crystal.scale.set(0.82, 1.5, 0.82);
  cabinet.add(crystal);

  for (const [x, y, color] of [
    [-2.38, 0.2, 0x9b6b88],
    [2.34, 1.7, 0x6c98a2],
    [2.34, -1.72, 0x9a7359],
  ]) {
    const shard = new THREE.Mesh(
      addTracked(resources, new THREE.OctahedronGeometry(0.22, 1)),
      makeMaterial(THREE, resources, color, {
        emissive: color,
        emissiveIntensity: 0.42,
        metalness: 0.42,
        roughness: 0.18,
      }),
    );
    shard.position.set(x, y, 0.8);
    shard.scale.set(0.7, 1.45, 0.7);
    cabinet.add(shard);
    floaters.push({ object: shard, y, phase: x + y, speed: 0.58 });
  }

  const candleWax = makeMaterial(THREE, resources, 0xc2a77e, { roughness: 0.95 });
  addBox(THREE, resources, cabinet, [0.13, 0.38, 0.13], [-1.55, 1.05, 0.24], candleWax);
  const flame = new THREE.Mesh(
    addTracked(resources, new THREE.SphereGeometry(0.07, 14, 12)),
    makeMaterial(THREE, resources, 0xf1ad60, {
      emissive: 0xff8a36,
      emissiveIntensity: 2.6,
    }),
  );
  flame.scale.set(0.55, 1.8, 0.55);
  flame.position.set(-1.55, 1.3, 0.25);
  cabinet.add(flame);

  const candleLight = new THREE.PointLight(0xe49b55, 1.4, 2.4, 2);
  candleLight.position.set(-1.55, 1.38, 0.4);
  cabinet.add(candleLight);

  return { crystal, portal, outerPortal, innerPortal, flame, candleLight, hinge, floaters };
}

export default function CuriosityScene() {
  const mountRef = useRef(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let cleanup = () => {};

    async function startScene() {
      try {
        const THREE = await import("three");
        const mount = mountRef.current;
        if (cancelled || !mount) return;

        const width = Math.max(mount.clientWidth, 1);
        const height = Math.max(mount.clientHeight, 1);
        const compact = window.matchMedia("(max-width: 640px)").matches;
        const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const resources = new Set();

        const renderer = new THREE.WebGLRenderer({
          alpha: true,
          antialias: !compact,
          powerPreference: "low-power",
          failIfMajorPerformanceCaveat: true,
        });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, compact ? 1 : 1.5));
        renderer.setSize(width, height);
        renderer.outputColorSpace = THREE.SRGBColorSpace;
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.15;
        renderer.setClearColor(0x000000, 0);
        renderer.domElement.setAttribute("aria-hidden", "true");
        mount.appendChild(renderer.domElement);

        const scene = new THREE.Scene();
        const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 60);
        camera.position.set(0, 0.05, 8.7);
        camera.lookAt(0, 0, 0);

        scene.add(new THREE.HemisphereLight(0xc9a8a0, 0x161019, 1.6));
        const keyLight = new THREE.DirectionalLight(0xf1d1a0, 2.4);
        keyLight.position.set(-3.8, 4.5, 5);
        scene.add(keyLight);
        const rimLight = new THREE.PointLight(0x7d303d, 2.2, 7, 2);
        rimLight.position.set(2.6, 0.8, 2.2);
        scene.add(rimLight);

        const { crystal, portal, outerPortal, innerPortal, flame, candleLight, hinge, floaters } =
          buildCabinet(THREE, scene, resources);

        const dustCount = compact ? 34 : 78;
        const dustPositions = new Float32Array(dustCount * 3);
        const dustBase = [];
        for (let index = 0; index < dustCount; index += 1) {
          const x = (Math.random() - 0.5) * 4.8;
          const y = (Math.random() - 0.5) * 4.3;
          const z = (Math.random() - 0.5) * 1.6 + 0.9;
          dustPositions[index * 3] = x;
          dustPositions[index * 3 + 1] = y;
          dustPositions[index * 3 + 2] = z;
          dustBase.push({ x, y, z, phase: Math.random() * Math.PI * 2 });
        }
        const dustGeometry = addTracked(resources, new THREE.BufferGeometry());
        dustGeometry.setAttribute("position", new THREE.BufferAttribute(dustPositions, 3));
        const dust = new THREE.Points(
          dustGeometry,
          new THREE.PointsMaterial({
            color: 0xe7c99a,
            size: compact ? 0.025 : 0.032,
            transparent: true,
            opacity: 0.62,
            depthWrite: false,
          }),
        );
        resources.add(dust.material);
        scene.add(dust);

        const pointer = { x: 0, y: 0 };
        const target = { x: 0, y: 0 };
        const onPointerMove = (event) => {
          const bounds = mount.getBoundingClientRect();
          pointer.x = ((event.clientX - bounds.left) / bounds.width - 0.5) * 2;
          pointer.y = ((event.clientY - bounds.top) / bounds.height - 0.5) * 2;
        };
        const onPointerLeave = () => {
          pointer.x = 0;
          pointer.y = 0;
        };
        mount.addEventListener("pointermove", onPointerMove, { passive: true });
        mount.addEventListener("pointerleave", onPointerLeave);

        const resize = () => {
          const nextWidth = Math.max(mount.clientWidth, 1);
          const nextHeight = Math.max(mount.clientHeight, 1);
          camera.aspect = nextWidth / nextHeight;
          camera.updateProjectionMatrix();
          renderer.setSize(nextWidth, nextHeight);
        };
        const resizeObserver = new ResizeObserver(resize);
        resizeObserver.observe(mount);

        let frameId = 0;
        const render = (time = 0) => {
          const elapsed = time * 0.001;
          crystal.rotation.y = reducedMotion ? 0.25 : elapsed * 0.24;
          crystal.rotation.z = reducedMotion ? 0.08 : Math.sin(elapsed * 0.42) * 0.08;
          portal.rotation.z = reducedMotion ? 0 : Math.sin(elapsed * 0.16) * 0.06;
          outerPortal.rotation.z = reducedMotion ? 0 : -elapsed * 0.035;
          innerPortal.rotation.z = reducedMotion ? 0 : elapsed * 0.055;
          floaters.forEach((item) => {
            item.object.position.y = item.y + (reducedMotion ? 0 : Math.sin(elapsed * item.speed + item.phase) * 0.09);
            item.object.rotation.y = reducedMotion ? 0 : Math.sin(elapsed * 0.32 + item.phase) * 0.12;
          });
          flame.scale.y = 1.8 + (reducedMotion ? 0 : Math.sin(elapsed * 7) * 0.12);
          candleLight.intensity = 1.3 + (reducedMotion ? 0 : Math.sin(elapsed * 8) * 0.18);

          if (!reducedMotion && !compact) {
            target.x += (pointer.x - target.x) * 0.035;
            target.y += (pointer.y - target.y) * 0.035;
            camera.position.x = target.x * 0.22;
            camera.position.y = 0.05 - target.y * 0.14;
            camera.lookAt(target.x * 0.05, target.y * 0.04, 0);
            hinge.rotation.y = -0.23 + Math.sin(elapsed * 0.32) * 0.025;
          }

          const positions = dustGeometry.attributes.position.array;
          dustBase.forEach((particle, index) => {
            positions[index * 3 + 1] =
              particle.y + (reducedMotion ? 0 : Math.sin(elapsed * 0.34 + particle.phase) * 0.1);
            positions[index * 3] =
              particle.x + (reducedMotion ? 0 : Math.cos(elapsed * 0.22 + particle.phase) * 0.035);
          });
          dustGeometry.attributes.position.needsUpdate = true;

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

        cleanup = () => {
          window.cancelAnimationFrame(frameId);
          resizeObserver.disconnect();
          mount.removeEventListener("pointermove", onPointerMove);
          mount.removeEventListener("pointerleave", onPointerLeave);
          resources.forEach((resource) => {
            if (resource && typeof resource.dispose === "function") resource.dispose();
          });
          renderer.dispose();
          renderer.domElement.remove();
        };
      } catch {
        if (!cancelled) setFailed(true);
      }
    }

    startScene();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, []);

  return (
    <div
      ref={mountRef}
      className="hero-3d-stage"
      data-failed={failed ? "true" : "false"}
      aria-hidden="true"
    />
  );
}
