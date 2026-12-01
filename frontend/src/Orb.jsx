import { useEffect, useRef } from "react";
import * as THREE from "three";

const STATE_CONFIG = {
  idle:       { color: new THREE.Color(0x0a1a3a), emissive: new THREE.Color(0x0d2255), ring: new THREE.Color(0x1a3a7a), arc: new THREE.Color(0x2255cc), particle: new THREE.Color(0x1a44aa), speed: 0.28, pulse: 0.5 },
  listening:  { color: new THREE.Color(0x003d3d), emissive: new THREE.Color(0x007777), ring: new THREE.Color(0x00cccc), arc: new THREE.Color(0x00ffff), particle: new THREE.Color(0x00dddd), speed: 0.55, pulse: 1.1 },
  thinking:   { color: new THREE.Color(0x8ab4d4), emissive: new THREE.Color(0xaad4f4), ring: new THREE.Color(0xd0eeff), arc: new THREE.Color(0xeef8ff), particle: new THREE.Color(0xc0e8ff), speed: 1.4,  pulse: 1.8 },
  responding: { color: new THREE.Color(0x0033aa), emissive: new THREE.Color(0x0044cc), ring: new THREE.Color(0x0066ff), arc: new THREE.Color(0x44aaff), particle: new THREE.Color(0x2288ff), speed: 0.6,  pulse: 1.0 },
  alert:      { color: new THREE.Color(0x550000), emissive: new THREE.Color(0xaa0000), ring: new THREE.Color(0xff2200), arc: new THREE.Color(0xff6644), particle: new THREE.Color(0xff3300), speed: 1.6,  pulse: 2.0 },
  humor:      { color: new THREE.Color(0x0033aa), emissive: new THREE.Color(0x0044cc), ring: new THREE.Color(0x0066ff), arc: new THREE.Color(0x44aaff), particle: new THREE.Color(0x2288ff), speed: 0.6,  pulse: 1.0 },
};

const TRANSITION_MS = 1200;

function lerpColor(a, b, t) {
  return new THREE.Color(
    a.r + (b.r - a.r) * t,
    a.g + (b.g - a.g) * t,
    a.b + (b.b - a.b) * t
  );
}

function buildArcCurve(radius) {
  const axis = new THREE.Vector3(
    Math.random() - 0.5,
    Math.random() - 0.5,
    Math.random() - 0.5
  ).normalize();

  const perp = new THREE.Vector3();
  perp.crossVectors(axis, new THREE.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5)).normalize();

  const startAngle = Math.random() * Math.PI * 2;
  const arcSpan = (0.6 + Math.random() * 1.2);
  const pts = [];
  const segments = 48;
  const quat = new THREE.Quaternion();

  for (let i = 0; i <= segments; i++) {
    const t = i / segments;
    const angle = startAngle + t * arcSpan;
    const pt = perp.clone();
    quat.setFromAxisAngle(axis, angle);
    pt.applyQuaternion(quat);
    pt.multiplyScalar(radius * (1.0 + 0.04 * Math.sin(t * Math.PI)));
    pts.push(pt);
  }

  return new THREE.CatmullRomCurve3(pts);
}

export default function Orb({ state = "idle" }) {
  const mountRef = useRef(null);
  const stateRef = useRef(state);
  const sceneRef = useRef({});

  useEffect(() => { stateRef.current = state; }, [state]);

  useEffect(() => {
    const mount = mountRef.current;
    const W = mount.clientWidth;
    const H = mount.clientHeight;

    // --- Renderer ---
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(W, H);
    renderer.setClearColor(0x000000, 0);
    mount.appendChild(renderer.domElement);

    // --- Scene / Camera ---
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(50, W / H, 0.1, 100);
    camera.position.z = 3.8;

    // ---- Lights ----
    const ambientLight = new THREE.AmbientLight(0x112244, 2);
    scene.add(ambientLight);
    const pointLight = new THREE.PointLight(0x4488ff, 4, 10);
    pointLight.position.set(2, 2, 2);
    scene.add(pointLight);
    const rimLight = new THREE.PointLight(0x00ffff, 1.5, 10);
    rimLight.position.set(-2, -1, -1);
    scene.add(rimLight);

    // ---- Core sphere ----
    const coreGeo = new THREE.SphereGeometry(0.62, 64, 64);
    const coreMat = new THREE.MeshStandardMaterial({
      color: STATE_CONFIG.idle.color,
      emissive: STATE_CONFIG.idle.emissive,
      emissiveIntensity: 1.2,
      roughness: 0.15,
      metalness: 0.7,
      envMapIntensity: 1,
    });
    const core = new THREE.Mesh(coreGeo, coreMat);
    scene.add(core);

    // ---- Inner glow sphere ----
    const glowGeo = new THREE.SphereGeometry(0.72, 32, 32);
    const glowMat = new THREE.MeshBasicMaterial({
      color: STATE_CONFIG.idle.emissive,
      transparent: true,
      opacity: 0.13,
      side: THREE.BackSide,
    });
    const glowSphere = new THREE.Mesh(glowGeo, glowMat);
    scene.add(glowSphere);

    // ---- Outer shell (transparent solid) ----
    const outerGeo = new THREE.SphereGeometry(1.07, 48, 48);
    const outerMat = new THREE.MeshBasicMaterial({
      color: 0x112244,
      transparent: true,
      opacity: 0.06,
      side: THREE.FrontSide,
      depthWrite: false,
    });
    const outerShell = new THREE.Mesh(outerGeo, outerMat);
    outerShell.renderOrder = 0;
    scene.add(outerShell);

    // ---- Outer shell (wireframe) ----
    const shellGeo = new THREE.IcosahedronGeometry(1.05, 2);
    const shellMat = new THREE.MeshBasicMaterial({
      color: 0x3366ff,
      wireframe: true,
      transparent: true,
      opacity: 0.35,
    });
    const shell = new THREE.Mesh(shellGeo, shellMat);
    shell.renderOrder = 1;
    scene.add(shell);

    // ---- Rings ----
    const ringDefs = [
      { radius: 1.22, tube: 0.008, tilt: Math.PI * 0.18, tiltZ: 0,              speedMult: 1.0  },
      { radius: 1.38, tube: 0.006, tilt: Math.PI * 0.45, tiltZ: Math.PI * 0.2,  speedMult: -0.7 },
      { radius: 1.52, tube: 0.005, tilt: Math.PI * 0.72, tiltZ: Math.PI * 0.55, speedMult: 0.5  },
      { radius: 1.62, tube: 0.004, tilt: Math.PI * 0.12, tiltZ: Math.PI * 0.75, speedMult: -1.1 },
    ];

    const rings = ringDefs.map(({ radius, tube, tilt, tiltZ, speedMult }) => {
      const geo = new THREE.TorusGeometry(radius, tube, 12, 160);
      const mat = new THREE.MeshBasicMaterial({
        color: STATE_CONFIG.idle.ring,
        transparent: true,
        opacity: 0.75,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.rotation.x = tilt;
      mesh.rotation.z = tiltZ;
      mesh.userData.speedMult = speedMult;
      scene.add(mesh);
      return mesh;
    });

    // ---- Energy Arcs ----
    const NUM_ARCS = 10;
    const arcMeshes = [];
    const arcData = [];

    function createArc(index) {
      const curve = buildArcCurve(0.64);
      const pts = curve.getPoints(64);
      const geo = new THREE.BufferGeometry().setFromPoints(pts);
      const mat = new THREE.LineBasicMaterial({
        color: STATE_CONFIG.idle.arc,
        transparent: true,
        opacity: Math.random() * 0.6 + 0.3,
        linewidth: 1,
      });
      const line = new THREE.Line(geo, mat);
      scene.add(line);

      const data = {
        life: Math.random() * 3,
        maxLife: 2.5 + Math.random() * 3.5,
        targetOpacity: Math.random() * 0.6 + 0.3,
        rotSpeed: (Math.random() - 0.5) * 0.4,
        rotAxis: new THREE.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5).normalize(),
        quat: new THREE.Quaternion(),
        phaseOffset: Math.random() * Math.PI * 2,
      };

      return { line, data };
    }

    for (let i = 0; i < NUM_ARCS; i++) {
      const { line, data } = createArc(i);
      arcMeshes.push(line);
      arcData.push(data);
    }

    // ---- Particles ----
    const NUM_PARTICLES = 320;
    const particlePositions = new Float32Array(NUM_PARTICLES * 3);
    const particleSpeeds = [];
    const particleRadii = [];

    for (let i = 0; i < NUM_PARTICLES; i++) {
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      const r = 1.25 + Math.random() * 0.85;
      particlePositions[i * 3]     = r * Math.sin(phi) * Math.cos(theta);
      particlePositions[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta);
      particlePositions[i * 3 + 2] = r * Math.cos(phi);
      particleSpeeds.push((Math.random() - 0.5) * 0.008);
      particleRadii.push(r);
    }

    const particleGeo = new THREE.BufferGeometry();
    particleGeo.setAttribute("position", new THREE.BufferAttribute(particlePositions, 3));
    const particleMat = new THREE.PointsMaterial({
      color: STATE_CONFIG.idle.particle,
      size: 0.022,
      transparent: true,
      opacity: 0.7,
      sizeAttenuation: true,
    });
    const particles = new THREE.Points(particleGeo, particleMat);
    scene.add(particles);

    // ---- Transition state ----
    const transition = {
      from: STATE_CONFIG.idle,
      to:   STATE_CONFIG.idle,
      t: 1,
      duration: TRANSITION_MS / 1000,
    };

    let lastState = "idle";

    // ---- Store refs for animation loop ----
    sceneRef.current = {
      renderer, scene, camera,
      core, coreMat, glowSphere, glowMat,
      shell, shellMat, outerShell, outerMat,
      rings, arcMeshes, arcData,
      particles, particleMat, particlePositions, particleSpeeds, particleGeo,
      particleRadii,
      transition, lastState,
      pointLight, rimLight,
    };

    // ---- Animation Loop ----
    let animId;
    let prevTime = performance.now();

    const tick = () => {
      animId = requestAnimationFrame(tick);
      const now = performance.now();
      const dt = Math.min((now - prevTime) / 1000, 0.05);
      prevTime = now;

      const refs = sceneRef.current;
      const currentStateName = stateRef.current;
      const cfg = STATE_CONFIG[currentStateName] || STATE_CONFIG.idle;

      // State transition detection
      if (currentStateName !== refs.lastState) {
        refs.transition.from = STATE_CONFIG[refs.lastState] || STATE_CONFIG.idle;
        refs.transition.to   = cfg;
        refs.transition.t    = 0;
        refs.lastState       = currentStateName;
      }

      // Advance transition
      if (refs.transition.t < 1) {
        refs.transition.t = Math.min(refs.transition.t + dt / refs.transition.duration, 1);
      }
      const ease = refs.transition.t < 0.5
        ? 2 * refs.transition.t * refs.transition.t
        : -1 + (4 - 2 * refs.transition.t) * refs.transition.t;

      const tr = refs.transition;
      const curColor    = lerpColor(tr.from.color,    tr.to.color,    ease);
      const curEmissive = lerpColor(tr.from.emissive, tr.to.emissive, ease);
      const curRing     = lerpColor(tr.from.ring,     tr.to.ring,     ease);
      const curArc      = lerpColor(tr.from.arc,      tr.to.arc,      ease);
      const curParticle = lerpColor(tr.from.particle, tr.to.particle, ease);
      const curSpeed    = tr.from.speed + (tr.to.speed - tr.from.speed) * ease;
      const curPulse    = tr.from.pulse + (tr.to.pulse - tr.from.pulse) * ease;

      const T = now / 1000;

      // Core pulse
      const pulse = 1 + 0.04 * Math.sin(T * curPulse * 2.5);
      refs.core.scale.setScalar(pulse);
      refs.coreMat.color.copy(curColor);
      refs.coreMat.emissive.copy(curEmissive);
      refs.coreMat.emissiveIntensity = 1.1 + 0.5 * Math.sin(T * curPulse * 2.2);

      refs.glowMat.color.copy(curEmissive);
      refs.glowMat.opacity = 0.09 + 0.06 * Math.sin(T * curPulse * 2.0);
      refs.glowSphere.scale.setScalar(pulse * 1.05);

      // Shell
      refs.shellMat.color.copy(curRing);
      refs.shell.rotation.y += dt * curSpeed * 0.12;
      refs.shell.rotation.x += dt * curSpeed * 0.07;

      refs.outerMat.opacity = 0.05 + 0.03 * Math.sin(T * 0.8);

      // Rings
      refs.rings.forEach((ring, i) => {
        ring.material.color.copy(curRing);
        ring.rotation.y += dt * curSpeed * ring.userData.speedMult * 0.55;
        ring.material.opacity = 0.55 + 0.25 * Math.sin(T * curPulse + i * 1.1);
      });

      // Lights
      refs.pointLight.color.copy(curArc);
      refs.pointLight.intensity = 3 + 2 * Math.sin(T * curPulse * 1.8);
      refs.rimLight.color.copy(curRing);
      refs.rimLight.intensity = 1.2 + 0.8 * Math.sin(T * curPulse * 1.3 + 1);

      // Energy arcs
      refs.arcData.forEach((data, i) => {
        data.life += dt;

        const flicker = 0.5 + 0.5 * Math.sin(T * 6.5 + data.phaseOffset);
        const fadeIn  = Math.min(data.life / 0.4, 1);
        const fadeOut = Math.min((data.maxLife - data.life) / 0.5, 1);
        const alpha = fadeIn * fadeOut * flicker * data.targetOpacity;
        refs.arcMeshes[i].material.opacity = Math.max(0, alpha);
        refs.arcMeshes[i].material.color.copy(curArc);

        data.quat.setFromAxisAngle(data.rotAxis, data.rotSpeed * dt * curSpeed);
        refs.arcMeshes[i].quaternion.multiplyQuaternions(data.quat, refs.arcMeshes[i].quaternion);

        if (data.life >= data.maxLife) {
          scene.remove(refs.arcMeshes[i]);
          refs.arcMeshes[i].geometry.dispose();
          refs.arcMeshes[i].material.dispose();

          const curve = buildArcCurve(0.64);
          const pts = curve.getPoints(64);
          const geo = new THREE.BufferGeometry().setFromPoints(pts);
          const mat = new THREE.LineBasicMaterial({
            color: curArc,
            transparent: true,
            opacity: 0,
            linewidth: 1,
          });
          const line = new THREE.Line(geo, mat);
          scene.add(line);
          refs.arcMeshes[i] = line;

          data.life = 0;
          data.maxLife = 2.5 + Math.random() * 3.5;
          data.targetOpacity = Math.random() * 0.6 + 0.3;
          data.rotSpeed = (Math.random() - 0.5) * 0.4;
          data.rotAxis = new THREE.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5).normalize();
          data.phaseOffset = Math.random() * Math.PI * 2;
        }
      });

      // Particles — drift on spherical surface
      const pos = refs.particlePositions;
      for (let i = 0; i < NUM_PARTICLES; i++) {
        const ix = i * 3, iy = ix + 1, iz = ix + 2;
        const x = pos[ix], y = pos[iy], z = pos[iz];
        const r = Math.sqrt(x * x + y * y + z * z);
        const breathe = refs.particleRadii[i] + 0.06 * Math.sin(T * curPulse + i * 0.37);
        const scale = breathe / r;
        const tx = -z * refs.particleSpeeds[i] * curSpeed;
        const ty =  x * refs.particleSpeeds[i] * curSpeed;
        const tz = -y * refs.particleSpeeds[i] * curSpeed * 0.5;
        pos[ix] = (x + tx) * scale;
        pos[iy] = (y + ty) * scale;
        pos[iz] = (z + tz) * scale;
      }
      refs.particleGeo.attributes.position.needsUpdate = true;
      refs.particleMat.color.copy(curParticle);
      refs.particleMat.opacity = 0.55 + 0.2 * Math.sin(T * curPulse * 0.9);

      // Slow overall scene rotation
      scene.rotation.y += dt * curSpeed * 0.05;

      renderer.render(scene, camera);
    };

    tick();

    // Resize handler
    const onResize = () => {
      const w = mount.clientWidth;
      const h = mount.clientHeight;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    window.addEventListener("resize", onResize);

    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener("resize", onResize);
      mount.removeChild(renderer.domElement);
      renderer.dispose();
    };
  }, []);

  return (
    <div
      ref={mountRef}
      style={{
        width: "100%",
        height: "100%",
        background: "transparent",
        display: "block",
      }}
    />
  );
}
