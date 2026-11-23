// The live room: the toy house, the wooden figures in it and the camera around them.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/OrbitControls.js';
import {CSS2DObject, CSS2DRenderer} from 'three/addons/CSS2DRenderer.js';
import {RoomEnvironment} from 'three/addons/RoomEnvironment.js';
import {bounds, radarView} from '../geometry.js';
import {areaTexture, buildRoom, glowTexture, ROOM} from './model.js';
import {disposeTree, FLOOR_Y, outline, ribbon} from './lines.js';
import {buildShell} from './shell.js';
import {StripPlayer} from '../light-effects.js';
import {DisplayTracks} from './smooth.js';

const INK = {honey: 0xeec88a, cream: 0xfff6e4, clay: 0xc65d35, glow: 0xff8a3c, field: 0xfff2a8, point: 0x2f6b78};
const CLOTHES = [0xc65d35, 0x5f8a58, 0xe0a22c, 0x6fa5b0];
const WOOD = 0xefd4a4;
const HAIR = 0x7d4c30;

export const FRAME_EXPIRY_MS = 2000;  // matches the Hub: an old position is never drawn
const FLIGHT_MS = 1100;
const ARRIVAL_MS = 1900;
const REFIT_MS = 250;
const FIT_ASPECT = {model: 1.2, plan: .95};  // in a narrower window the camera moves back to keep the whole room in view
export const SAMPLE_OUTLINE = [[ROOM.x0, ROOM.y0], [ROOM.x1, ROOM.y0], [ROOM.x1, ROOM.y1], [ROOM.x0, ROOM.y1]];
export const SAMPLE_RADAR = {x: 0, y: 0, heading: 0, range: 6.2, fov: 140, height: 1.63};
const WAVE_MS = 2600;
const FIGURE_FORGET_MS = 10 * 60_000;   // a figure not seen this long is let go
const DOWN_EASE_S = .35;
const BED_TOP_M = .45;
const HIP_Y = .55;          // a seated figure bends at the hip and the knee, its thigh level and its shin down to the floor
const THIGH = .27;
const FOOT = [.08, .075, .17];  // a shoe's half width, height and half length...
const FOOT_X = .1;
const FOOT_Z = .22;             // ...set forward enough to show under the hem, so that the way a figure faces shows at its feet
const STRIDE = .2;              // how far a foot steps out per unit of walking swing (0.6 at a full pace)...
const FOOT_LIFT = .12;          // ...and is lifted on the way
const WALK_SWING = 1.1;
const FAINT = .65;             // how much of a figure a hollow track loses
const FAINT_EASE_S = .8;
const CARE_RING_S = 1.6;
const TRAIL_DOTS = 18;
const LONG_TRAIL_DOTS = 240;
const TRAIL_STEP_M = .26;
const PULSE_S = 3.2;
const GLOW_EASE_S = .35;
const AREA_GLOW = .36;
const POOL_GLOW = .26;
const FIGURE_SCALE = .86;
const FIGURE_LIGHTS = 3;
const FIGURE_LIGHT = 1.3;
const CLOUD_FRAMES = 6;        // one frame is a handful of points a person; the last few together show their shape
const CLOUD_POINTS = 100;      // TI sends no more a frame
const CLOUD_FADE_MS = 700;
const CLOUD_FAST_MM_S = 300;   // the node's fast points; slower ones are the body standing
const CLOUD_POINT_M = .08;
// A raised hand the Hub has found in the points (hands.py). The figure is a peg doll, so its arm takes the direction from
// a person's shoulder to the hand, not the place.
const HAND_STALE_MS = 1000;    // the Hub speaks of a raised hand with every frame; one it stops speaking of comes down
const HAND_SIDE_M = .12;       // a hand this far to one side of the body is on that side; nearer, the arm that is up stays up
const SHOULDER_M = 1.42;       // where a standing person's shoulder is...
const SEATED_SHOULDER_M = 1.0; // ...and a seated person's
const ARM_M = .65;
const LIFT_EASE_S = .16;
const REACH_EASE_S = .22;
const RIGHT = -1;              // a figure looks along +z, so its right hand is on -x; most people wave with that one
const DOWN = new THREE.Vector3(0, -1, 0);
const FORWARD = new THREE.Vector3(0, 0, 1);
const toward = new THREE.Vector3();
const aim = new THREE.Quaternion();
const sway = new THREE.Quaternion();
const rest = new THREE.Quaternion();
const restAngles = new THREE.Euler();
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

// Offsets from the middle of an 8 by 6 m room; larger rooms stretch them.
const VIEWS = {
  model: {position: [6.5, 12.1, 13.5], target: [-.3, 1.1, 0]},
  plan: {position: [0, 17.5, .001], target: [0, 0, 0]},
};
const ZONE_WORD = {occupied: 'someone here', empty: 'empty', unknown: 'not sure'};

function plate(text, className, onClick) {
  const element = document.createElement('button');
  element.type = 'button';
  element.className = `plate-3d ${className}`;
  element.textContent = text;
  element.addEventListener('click', onClick);
  return new CSS2DObject(element);
}

// A round dot for the radar's points: crisp, so that it reads as a measurement and not as light.
function dotTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 64;
  const context = canvas.getContext('2d');
  context.fillStyle = '#fff';
  context.beginPath();
  context.arc(32, 32, 27, 0, 2 * Math.PI);
  context.fill();
  return new THREE.CanvasTexture(canvas);
}

// A peg figure: a turned wooden body, a painted coat and a round head.
function makeFigure(scene, index) {
  const coat = new THREE.MeshStandardMaterial({color: CLOTHES[index % CLOTHES.length], roughness: .7, transparent: true, envMapIntensity: .3});
  const wood = new THREE.MeshStandardMaterial({color: WOOD, roughness: .62, transparent: true, envMapIntensity: .3});
  const hair = new THREE.MeshStandardMaterial({color: HAIR, roughness: .6, transparent: true, envMapIntensity: .3});
  const group = new THREE.Group();
  group.scale.setScalar(FIGURE_SCALE);
  // The body hangs from the hip, and the coat below it is a thigh and a shin, so that a seated figure bends
  const hips = new THREE.Group();
  hips.position.y = HIP_Y;
  const thigh = new THREE.Group();
  const shin = new THREE.Group();
  shin.position.y = -THIGH;
  group.add(hips);
  hips.add(thigh);
  thigh.add(shin);
  const part = (geometry, material, parent = hips) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = true;
    parent.add(mesh);
    return mesh;
  };
  const turned = (profile, material, parent) => part(new THREE.LatheGeometry(profile.map(([r, y]) => new THREE.Vector2(r, y)), 32), material, parent);
  // One turned coat from the floor to the neck, cut at the hip (0.55) and the knee (0.28): radius 0.198 and 0.241 there
  turned([[.001, 0], [.198, 0], [.18, .29], [.21, .53], [.2, .63], [.13, .71], [.001, .72]], coat);
  turned([[.001, -THIGH], [.241, -THIGH], [.198, 0], [.001, 0]], coat, thigh);
  turned([[.001, -.28], [.25, -.28], [.28, -.24], [.27, -.17], [.241, 0], [.001, 0]], coat, shin);
  // Two shoes, domes flat on the floor, poking out in front of the hem
  const feet = [-1, 1].map((side) => {
    const foot = part(new THREE.SphereGeometry(1, 20, 10, 0, 2 * Math.PI, 0, Math.PI / 2), hair, shin);
    foot.scale.set(...FOOT);
    foot.position.set(side * FOOT_X, -.28, FOOT_Z);
    return {foot, side};
  });
  turned([[.001, .7], [.1, .7], [.09, .76], [.001, .77]], wood);
  const arms = [-1, 1].map((side) => {
    const shoulder = new THREE.Group();
    shoulder.position.set(side * .235, 1.13 - HIP_Y, 0);
    shoulder.rotation.z = side * .1;
    hips.add(shoulder);
    const limb = (geometry, material, y) => {
      const mesh = new THREE.Mesh(geometry, material);
      mesh.position.y = y;
      mesh.castShadow = true;
      shoulder.add(mesh);
    };
    limb(new THREE.CapsuleGeometry(.062, .34, 6, 14), coat, -.2);
    limb(new THREE.SphereGeometry(.078, 18, 14), wood, -.45);
    return {shoulder, side, lift: 0, reach: new THREE.Vector3(side * .5, .87, 0)};
  });
  const head = part(new THREE.SphereGeometry(.22, 28, 20), wood);
  head.position.y = 1.5 - HIP_Y;
  const cap = part(new THREE.SphereGeometry(.23, 28, 14, 0, 2 * Math.PI, 0, 1.45), hair);
  cap.position.y = 1.51 - HIP_Y;
  cap.rotation.x = -.42;
  for (const side of [-1, 1]) {
    const eye = part(new THREE.SphereGeometry(.021, 10, 8), hair);
    eye.position.set(side * .08, 1.49 - HIP_Y, .205);
  }
  const pool = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.6), new THREE.MeshBasicMaterial({map: glowTexture, color: INK.glow, transparent: true,
    opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}));
  pool.rotation.x = -Math.PI / 2;
  pool.position.y = FLOOR_Y + .002;
  const dots = new THREE.InstancedMesh(new THREE.CircleGeometry(.055, 18), new THREE.MeshBasicMaterial({color: CLOTHES[index % CLOTHES.length], transparent: true, opacity: .55, toneMapped: false}), LONG_TRAIL_DOTS);
  dots.frustumCulled = false;
  dots.count = 0;
  scene.add(group, pool, dots);
  const ring = new THREE.Mesh(new THREE.RingGeometry(.55, .64, 48), new THREE.MeshBasicMaterial({color: INK.clay, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false, toneMapped: false}));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = FLOOR_Y + .004;
  scene.add(ring);
  return {group, hips, thigh, shin, feet, paints: [coat, wood, hair], pool, dots, trail: [], last: null, arms, ring, waveUntil: 0, down: 0, inBed: 0, seated: 0, posture: null, practiceDown: false, care: false,
    handSide: RIGHT, faint: 0};
}

export class RoomStage {
  constructor(host, overlayCanvas) {
    this.host = host;
    this.overlayCanvas = overlayCanvas;
    this.overlayContext = overlayCanvas.getContext('2d');
    this.overlay = null;
    this.onSelect = () => {};
    this.active = true;
    this.zoneKey = '';
    this.zoneViews = new Map();
    this.figures = new Map();
    this.trailDots = TRAIL_DOTS;
    this.display = new DisplayTracks();
    this.frame = null;
    this.arrived = -Infinity;
    this.flight = null;
    this.last = performance.now();
    this.point = new THREE.Vector3();
    this.ray = new THREE.Raycaster();
    this.ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    this.matrix = new THREE.Matrix4();

    const renderer = new THREE.WebGLRenderer({antialias: true, stencil: true, powerPreference: 'high-performance'});
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.VSMShadowMap;
    renderer.localClippingEnabled = true;
    host.prepend(renderer.domElement);
    this.renderer = renderer;
    // The graphics process can restart while the page runs: the room stops drawing until it is back, and says so; the
    // page, its alerts and sound go on (Codex's review of fac9b7a)
    renderer.domElement.addEventListener('webglcontextlost', (event) => {
      event.preventDefault();   // so the browser gives it back
      this.showLost(true);
    });
    renderer.domElement.addEventListener('webglcontextrestored', () => this.showLost(false));
    const labels = new CSS2DRenderer();
    labels.domElement.className = 'labels';
    host.append(labels.domElement);
    this.labels = labels;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(INK.honey);
    const environment = new THREE.PMREMGenerator(renderer);
    scene.environment = environment.fromScene(new RoomEnvironment(renderer), .04).texture;
    this.scene = scene;
    const camera = new THREE.PerspectiveCamera(30, 1.6, .1, 80);
    camera.position.set(...VIEWS.model.position);
    this.camera = camera;
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = .08;
    controls.minDistance = 4;
    controls.maxDistance = 30;
    controls.maxPolarAngle = 1.5;
    controls.target.set(...VIEWS.model.target);
    this.controls = controls;

    scene.add(new THREE.HemisphereLight(0xfff0d8, 0xd9a76a, 1.05));
    const key = new THREE.DirectionalLight(0xffe4bd, 1.9);
    key.position.set(-6, 11, 4);
    key.target.position.set(0, 0, -3);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.radius = 6;
    key.shadow.blurSamples = 16;
    key.shadow.bias = -.0002;
    Object.assign(key.shadow.camera, {left: -11, right: 11, top: 11, bottom: -11, near: 1, far: 32});
    const fill = new THREE.DirectionalLight(0xffd8bb, .4);
    fill.position.set(7, 5, 6);
    scene.add(key, key.target, fill);

    this.sampleOutline = SAMPLE_OUTLINE;
    this.outline = SAMPLE_OUTLINE;
    this.radar = SAMPLE_RADAR;
    this.fit = {center: [0, 3], scale: 1};
    this.model = buildRoom(scene);
    this.field = new THREE.Group();
    scene.add(this.field);
    this.buildField();
    this.lights = Array.from({length: FIGURE_LIGHTS}, () => {
      const light = new THREE.PointLight(0xffb769, 0, 5, 1.7);
      scene.add(light);
      return light;
    });
    const radarLabel = plate('Radar', 'device', () => this.onSelect('device', 'radar'));
    radarLabel.position.set(0, .22, -.12);
    scene.add(radarLabel);
    this.deviceLabel = radarLabel;
    this.zones = new THREE.Group();
    scene.add(this.zones);
    this.clouds = [];
    this.cloud = this.buildCloud();
    this.hands = new Map();

    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    renderer.setAnimationLoop(() => this.loop());
    if (!reducedMotion) {
      camera.position.set(10, 13, 14);
      this.setView('model', ARRIVAL_MS);
    }
  }

  // What the radar can see, stopped by the walls. Pulses are full rings masked to that shape by the stencil.
  buildField() {
    disposeTree(this.field);   // its paints too: made again at every move of the radar while it is dragged (B-130)
    this.field.clear();
    const view = radarView(this.outline, {...this.radar, range: this.seen});
    const geometry = new THREE.ShapeGeometry(new THREE.Shape(view.map(([x, y]) => new THREE.Vector2(x, y))));
    geometry.rotateX(-Math.PI / 2);
    const fan = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({color: this.fieldOpacity > .1 ? INK.field : INK.cream, transparent: true, opacity: this.fieldOpacity ?? .1, depthWrite: false, toneMapped: false,
      stencilWrite: true, stencilRef: 1, stencilZPass: THREE.ReplaceStencilOp}));
    fan.position.y = .012;
    fan.renderOrder = 1;
    this.fan = fan;
    const edge = ribbon([...view, view[0]], .035, INK.cream, {opacity: .6, y: .018, dashed: true});
    this.field.add(fan, edge);
    this.pulses = [0, 1, 2].map((index) => {
      const mesh = new THREE.Mesh(new THREE.RingGeometry(.975, 1, 72), new THREE.MeshBasicMaterial({color: INK.cream, transparent: true, opacity: 0, depthWrite: false, toneMapped: false,
        stencilWrite: true, stencilRef: 1, stencilFunc: THREE.EqualStencilFunc}));
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.set(this.radar.x, .014, -this.radar.y);
      mesh.renderOrder = 2;
      this.field.add(mesh);
      return {mesh, offset: index / 3};
    });
  }

  // The radar's own points, from nodes and gateways that send them.
  buildCloud() {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(new Float32Array(CLOUD_FRAMES * CLOUD_POINTS * 3), 3));
    geometry.setAttribute('color', new THREE.BufferAttribute(new Float32Array(CLOUD_FRAMES * CLOUD_POINTS * 4), 4));
    geometry.setDrawRange(0, 0);
    // three.js scales a point by distance but not by the field of view, so a narrow lens would shrink it to a speck
    const size = CLOUD_POINT_M / Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2));
    // Drawn over everything: the points sit on the person, and the figure standing for them would hide them
    const cloud = new THREE.Points(geometry, new THREE.PointsMaterial({size, map: dotTexture(), vertexColors: true, transparent: true,
      alphaTest: .02, depthTest: false, depthWrite: false, toneMapped: false}));
    cloud.frustumCulled = false;
    cloud.renderOrder = 10;
    this.scene.add(cloud);
    this.fast = new THREE.Color(INK.clay);
    this.slow = new THREE.Color(INK.point);
    return cloud;
  }

  setPoints(cloud) {
    const at = performance.now();
    this.clouds.push({points: cloud.points, at});
    if (this.clouds.length > CLOUD_FRAMES) this.clouds.shift();
    const height = this.radar.height ?? SAMPLE_RADAR.height;
    this.hands = new Map((cloud.hands ?? []).map((hand) => [hand.track, {x: hand.x_mm / 1000, y: hand.y_mm / 1000, z: height + hand.z_mm / 1000,
      nearer: hand.nearer_mm == null ? null : hand.nearer_mm / 1000, at}]));
  }

  updateCloud(now) {
    const {position, color} = this.cloud.geometry.attributes;
    const height = this.radar.height ?? SAMPLE_RADAR.height;
    let n = 0;
    for (const {points, at} of this.clouds) {
      const fade = 1 - (now - at) / CLOUD_FADE_MS;
      if (fade <= 0) continue;
      for (const [x, y, z, speed, snr] of points) {
        const tint = Math.abs(speed) >= CLOUD_FAST_MM_S ? this.fast : this.slow;
        position.setXYZ(n, x / 1000, height + z / 1000, -y / 1000);
        color.setXYZW(n, tint.r, tint.g, tint.b, fade * Math.min(1, .3 + snr / 160));  // in quarter dB: weak points are fainter
        n += 1;
      }
    }
    this.cloud.geometry.setDrawRange(0, n);
    position.needsUpdate = true;
    color.needsUpdate = true;
    this.cloud.visible = n > 0 && !this.overlay;
  }

  // null brings back the sample room.
  setShape(shape) {
    this.model.remove();
    this.outline = shape?.outline ?? SAMPLE_OUTLINE;
    this.radar = shape?.radar ?? SAMPLE_RADAR;
    const box = bounds(this.outline);
    this.fit = {center: [(box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2], scale: Math.max((box.x1 - box.x0) / 8, (box.y1 - box.y0) / 6, .7)};
    this.model = shape ? buildShell(this.scene, shape, box) : buildRoom(this.scene);
    this.model.showGrid(this.gridShown ?? false);
    this.display.placeRadar(this.radar.x, this.radar.y);
    this.deviceLabel.position.set(this.radar.x, .22, -this.radar.y - .12);
    this.buildField();
    this.setView(this.view ?? 'model', REFIT_MS);
  }

  // How far the radar really sees with the profile it runs, if less than the room says; null for the room's own range.
  setReach(reach) {
    if (reach === this.reach) return;
    this.reach = reach;
    this.buildField();
  }

  get seen() {
    return Math.min(this.radar.range, this.reach ?? Infinity);
  }

  // The radar alone moved or turned; the walls are unchanged.
  setRadar(radar) {
    this.radar = radar;
    this.display.placeRadar(radar.x, radar.y);
    this.deviceLabel.position.set(radar.x, .22, -radar.y - .12);
    this.buildField();
  }

  // Quiet on the live room, plain to see while designing.
  setFieldStrength(strong) {
    this.fieldOpacity = strong ? .34 : .1;
    this.fan.material.opacity = this.fieldOpacity;
    this.fan.material.color.setHex(strong ? INK.field : INK.cream);
  }

  resize() {
    const {clientWidth: width, clientHeight: height} = this.host;
    if (!width || !height) return;
    this.renderer.setSize(width, height);
    this.labels.setSize(width, height);
    const ratio = devicePixelRatio || 1;
    this.overlayCanvas.width = width * ratio;
    this.overlayCanvas.height = height * ratio;
    this.overlayContext.setTransform(ratio, 0, 0, ratio, 0, 0);
    const aspect = width / height;
    const reshaped = aspect !== this.camera.aspect;
    this.camera.aspect = aspect;
    this.camera.updateProjectionMatrix();
    if (reshaped && this.view in FIT_ASPECT) this.setView(this.view, REFIT_MS);
  }

  viewFor(name) {
    if (name === 'radar') {
      const look = (90 + this.radar.heading) * Math.PI / 180;
      const [dx, dy] = [Math.cos(look), Math.sin(look)];
      return {position: new THREE.Vector3(this.radar.x - dx * 2.2, 2.3, -(this.radar.y - dy * 2.2)),
        target: new THREE.Vector3(this.radar.x + dx * 4, .5, -(this.radar.y + dy * 4))};
    }
    const [x, y] = this.fit.center;
    const middle = new THREE.Vector3(x, 0, -y);
    const stretch = this.fit.scale * Math.max(1, FIT_ASPECT[name] / this.camera.aspect);
    return {position: new THREE.Vector3(...VIEWS[name].position).multiplyScalar(stretch).add(middle),
      target: new THREE.Vector3(...VIEWS[name].target).multiplyScalar(stretch).add(middle)};
  }

  setView(name, ms = FLIGHT_MS) {
    this.view = name;
    const to = this.viewFor(name);
    if (reducedMotion) {
      this.camera.position.copy(to.position);
      this.controls.target.copy(to.target);
      return;
    }
    this.flight = {from: {position: this.camera.position.clone(), target: this.controls.target.clone()}, to, ms, start: performance.now()};
  }

  setActive(active) {
    this.active = active;
    this.renderer.setAnimationLoop(active ? () => this.loop() : null);
    if (active) this.resize();
  }

  setGrid(shown) {
    this.gridShown = shown;
    this.model.showGrid(shown);
  }

  wave(track) {
    const figure = this.figures.get(track);
    if (figure) figure.waveUntil = performance.now() + WAVE_MS;
  }

  // A concern about one track: a ring on the floor, and in practice the figure is on the ground.
  setCare(care, lying) {
    for (const [id, figure] of this.figures) {
      figure.care = care?.track === id;
      figure.practiceDown = figure.care && lying;
    }
  }

  // What the light node is told to show; the strips drawn in the room show it too.
  setLights(command) {
    this.strip ??= new StripPlayer();
    this.strip.show(command);
  }

  setDevices(services) {
    const glow = services?.carried_out && services.light.on ? services.light.brightness / 100 : 0;
    this.pathLight = glow;
    this.model.setCurtain(services?.carried_out ? services.curtain.position : 1);
  }

  project(x, y) {
    this.point.set(x, 0, -y).project(this.camera);
    return [(this.point.x + 1) / 2 * this.host.clientWidth, (1 - this.point.y) / 2 * this.host.clientHeight];
  }

  toWorld(px, py) {
    const ndc = new THREE.Vector2(px / this.host.clientWidth * 2 - 1, 1 - py / this.host.clientHeight * 2);
    this.ray.setFromCamera(ndc, this.camera);
    const hit = this.ray.ray.intersectPlane(this.ground, new THREE.Vector3());
    return hit ? [hit.x, -hit.z] : [0, 0];
  }

  setFrame(frame) {
    this.frame = frame;
    this.arrived = performance.now();
    for (const t of frame.targets) {
      const figure = this.figures.get(t.id);
      if (figure) figure.posture = t.posture;
    }
    this.display.update(this.arrived / 1000, frame.targets.map((t) => ({id: t.id, x: t.x_mm / 1000, y: t.y_mm / 1000,
      vx: (t.vx_mm_s ?? 0) / 1000, vy: (t.vy_mm_s ?? 0) / 1000, seated: t.posture === 'sit' || t.posture === 'lie',
      down: t.posture === 'floor', facing: t.facing ?? null})),
      new Map(frame.targets.map((t) => [t.id, Boolean(t.hollow)])));
  }

  clear() {
    this.frame = null;
    this.arrived = -Infinity;
    this.display.reset();
    this.clouds = [];
    this.hands.clear();
  }

  fresh() {
    return performance.now() - this.arrived <= FRAME_EXPIRY_MS;
  }

  setZones(zones) {
    const key = JSON.stringify(zones.map((z) => [z.id, z.name, z.kind, z.x0, z.y0, z.x1, z.y1]));
    if (key !== this.zoneKey) this.buildZones(zones, key);
    for (const zone of zones) this.styleZone(zone);
  }

  buildZones(zones, key) {
    this.zoneKey = key;
    for (const view of this.zoneViews.values()) view.label.element.remove();
    disposeTree(this.zones);   // what the areas drawn before held (B-130)
    this.zones.clear();
    this.zoneViews.clear();
    for (const zone of zones) {
      const group = new THREE.Group();
      const width = zone.x1 - zone.x0;
      const depth = zone.y1 - zone.y0;
      const center = [(zone.x0 + zone.x1) / 2, (zone.y0 + zone.y1) / 2];
      const glow = new THREE.Mesh(new THREE.PlaneGeometry(width * 1.34, depth * 1.34), new THREE.MeshBasicMaterial({map: areaTexture, color: INK.glow,
        transparent: true, opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}));
      glow.rotation.x = -Math.PI / 2;
      glow.position.set(center[0], FLOOR_Y - .002, -center[1]);
      const edge = outline(zone.x0, zone.y0, zone.x1, zone.y1);
      const solid = ribbon(edge, .035, INK.cream, {opacity: .7});
      const dashed = ribbon(edge, .04, INK.cream, {dashed: true, opacity: .85});
      const label = plate('', 'zone', () => this.onSelect('zone', zone.id));
      label.position.set(center[0], .05, -(zone.y0 + .16));
      group.add(glow, solid, dashed, label);
      this.zones.add(group);
      label.visible = this.zonesShown !== false;
      this.zoneViews.set(zone.id, {glow, solid, dashed, label, target: 0, path: zone.kind === 'path' || zone.kind === 'door'});
    }
  }

  // A CSS label ignores its parent's visibility, so the area labels are hidden one by one.
  setZonesShown(shown) {
    if (shown === this.zonesShown) return;
    this.zonesShown = shown;
    this.zones.visible = shown;
    for (const view of this.zoneViews.values()) view.label.visible = shown;
  }

  styleZone(zone) {
    const view = this.zoneViews.get(zone.id);
    if (!view) return;
    const occupied = zone.state === 'occupied';
    view.target = occupied ? AREA_GLOW : 0;
    view.solid.visible = zone.state !== 'unknown';
    view.solid.material.color.setHex(occupied ? INK.clay : INK.cream);
    view.solid.material.opacity = occupied ? 1 : .7;
    view.dashed.visible = zone.state === 'unknown';
    const element = view.label.element;
    element.textContent = zone.name;
    element.title = `${zone.name}: ${ZONE_WORD[zone.state] ?? ZONE_WORD.unknown}`;
    element.dataset.state = zone.state;
  }

  // The night path, in practice only: a low warm glow on the floor of every walkway and door area.
  updateLight(dt) {
    const step = reducedMotion ? 1 : 1 - Math.exp(-dt / GLOW_EASE_S);
    this.pathGlow = (this.pathGlow ?? 0) + ((this.pathLight ?? 0) * 2.2 - (this.pathGlow ?? 0)) * step;
    for (const {glow, path} of this.zoneViews.values()) {
      if (path) glow.material.opacity = Math.max(glow.material.opacity, Math.min(.5, this.pathGlow));
    }
  }

  updateZones(dt) {
    const step = reducedMotion ? 1 : 1 - Math.exp(-dt / GLOW_EASE_S);
    for (const view of this.zoneViews.values()) {
      view.glow.material.opacity += (view.target - view.glow.material.opacity) * step;
    }
  }

  updateFigures(now, dt) {
    const shown = new Set();
    for (const view of this.display.view(now / 1000, dt)) {
      const light = this.lights[shown.size];  // Lights are shared, so the first few figures in view hold them.
      shown.add(view.id);
      if (!this.figures.has(view.id)) this.figures.set(view.id, makeFigure(this.scene, this.figures.size));
      const figure = this.figures.get(view.id);
      const swing = Math.sin(view.phase);
      figure.down += ((figure.practiceDown || figure.posture === 'floor' || figure.posture === 'lie' ? 1 : 0) - figure.down) * (1 - Math.exp(-dt / DOWN_EASE_S));
      figure.inBed += ((figure.posture === 'lie' ? 1 : 0) - figure.inBed) * (1 - Math.exp(-dt / DOWN_EASE_S));
      figure.seated += ((figure.posture === 'sit' ? 1 : 0) - figure.seated) * (1 - Math.exp(-dt / DOWN_EASE_S));
      figure.hips.position.y = HIP_Y - figure.seated * THIGH;
      figure.thigh.rotation.x = -figure.seated * Math.PI / 2;
      figure.shin.rotation.x = figure.seated * Math.PI / 2;
      // Each foot steps out as the arm on its side swings back, and comes forward off the floor
      for (const {foot, side} of figure.feet) {
        foot.position.z = FOOT_Z + side * swing * view.amp * STRIDE;
        foot.position.y = -.28 + Math.max(0, side * Math.cos(view.phase)) * view.amp * FOOT_LIFT;
      }
      figure.group.visible = view.opacity > .01;
      figure.group.position.set(view.x, Math.abs(swing) * view.amp * .1 + figure.down * .3 + figure.inBed * BED_TOP_M, -view.y);
      figure.group.rotation.set(-figure.down * Math.PI / 2, view.yaw, swing * view.amp * .22 * (1 - figure.down), 'YXZ');
      this.moveArms(figure, view, swing * view.amp, now, dt);
      figure.ring.visible = figure.care;
      if (figure.care) {
        figure.ring.position.x = view.x;
        figure.ring.position.z = -view.y;
        const beat = (now / 1000 / CARE_RING_S) % 1;
        figure.ring.scale.setScalar(1 + beat * .8);
        figure.ring.material.opacity = .9 * (1 - beat);
      }
      // A track the radar has heard nothing from for a while is very likely nobody: it stays, but faint
      figure.faint += ((view.state ? 1 : 0) - figure.faint) * (reducedMotion ? 1 : 1 - Math.exp(-dt / FAINT_EASE_S));
      const opacity = view.opacity * (1 - FAINT * figure.faint);
      for (const material of figure.paints) material.opacity = opacity;
      figure.pool.visible = true;
      figure.pool.position.x = view.x;
      figure.pool.position.z = -view.y;
      figure.pool.material.opacity = POOL_GLOW * opacity * (1 - figure.faint);
      light?.position.set(view.x, 1.5, -view.y);
      if (light) light.intensity = FIGURE_LIGHT * opacity * (1 - figure.faint);
      this.layTrail(figure, view);
    }
    for (const light of this.lights.slice(shown.size)) light.intensity = 0;
    for (const [id, figure] of this.figures) {
      if (shown.has(id)) {
        figure.hiddenSince = null;
        continue;
      }
      // a figure not seen for FIGURE_FORGET_MS goes, with what it holds: each track the radar ever made kept one,
      // drawn over at every frame (review C5-20, B-130)
      figure.hiddenSince ??= now;
      if (now - figure.hiddenSince > FIGURE_FORGET_MS) {
        for (const part of [figure.group, figure.pool, figure.dots, figure.ring]) {
          this.scene.remove(part);
          disposeTree(part);
        }
        this.figures.delete(id);
        continue;
      }
      figure.group.visible = false;
      figure.pool.visible = false;
      figure.ring.visible = false;
      figure.dots.count = 0;
      figure.trail = [];
      figure.last = null;
    }
  }

  // An arm goes up only to wave, once a wave is heard, toward where the raised hand is if the Hub sees one. A hand held
  // up without a wave is not drawn: on 11/9 the user asked for waves alone.
  moveArms(figure, view, walking, now, dt) {
    const hand = this.hands.get(view.id);
    const waving = now < figure.waveUntil;
    const seen = waving && hand && now - hand.at <= HAND_STALE_MS && figure.down < .5;
    if (seen) {
      // The hand is in front of the body, so the figure turns to the side it is on; nobody turns their chair to wave
      const facing = (figure.seated < .5 ? this.display.faceHand(view.id, hand.nearer) : null) ?? view.facing;
      // The hand in the figure's own frame: across it (+x its left) and ahead of it (+z). Which hand it is goes by the
      // way the figure is turning to, so that it does not swap arms on the way round.
      const dx = hand.x - view.x, dz = -(hand.y - view.y);
      const side = Math.cos(facing) * dx - Math.sin(facing) * dz;
      if (Math.abs(side) >= HAND_SIDE_M) figure.handSide = Math.sign(side);
      const across = Math.cos(view.yaw) * dx - Math.sin(view.yaw) * dz;
      const ahead = Math.sin(view.yaw) * dx + Math.cos(view.yaw) * dz;
      const shoulder = SHOULDER_M + (SEATED_SHOULDER_M - SHOULDER_M) * figure.seated;
      const rise = THREE.MathUtils.clamp((hand.z - shoulder) / ARM_M, -.9, .98);
      const out = Math.max(0, figure.handSide * across - .2);   // an arm never reaches across the body
      const flat = Math.hypot(out, ahead);
      const level = Math.sqrt(1 - rise * rise);
      if (flat < .05) toward.set(figure.handSide * level, rise, 0);
      else toward.set(figure.handSide * out / flat * level, rise, ahead / flat * level);
    } else if (waving) {
      toward.set(figure.handSide * .5, .87, 0);
    }
    const step = (ease) => reducedMotion ? 1 : 1 - Math.exp(-dt / ease);
    for (const arm of figure.arms) {
      const up = (seen || waving) && arm.side === figure.handSide;
      arm.lift += ((up ? 1 : 0) - arm.lift) * step(LIFT_EASE_S);
      if (up) arm.reach.lerp(toward, step(REACH_EASE_S)).normalize();
      rest.setFromEuler(restAngles.set(arm.side * walking * WALK_SWING, 0, arm.side * (.1 + figure.down * .3)));
      if (arm.lift > .001) {
        aim.setFromUnitVectors(DOWN, arm.reach);
        if (up && waving && !reducedMotion) aim.premultiply(sway.setFromAxisAngle(FORWARD, Math.sin(now / 130) * .4));
        rest.slerp(aim, arm.lift);
      }
      arm.shoulder.quaternion.copy(rest);
    }
  }

  // While someone walks the room, their whole path stays on the floor.
  setLongTrail(long) {
    this.trailDots = long ? LONG_TRAIL_DOTS : TRAIL_DOTS;
  }

  layTrail(figure, view) {
    if (!figure.last || Math.hypot(view.x - figure.last[0], view.y - figure.last[1]) >= TRAIL_STEP_M) {
      figure.last = [view.x, view.y];
      figure.trail.push(figure.last);
      while (figure.trail.length > this.trailDots) figure.trail.shift();
    }
    const position = new THREE.Vector3();
    const rotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
    const scale = new THREE.Vector3();
    figure.trail.forEach(([x, y], index) => {
      const size = .35 + .65 * index / this.trailDots;
      position.set(x, FLOOR_Y + .006, -y);
      scale.setScalar(size);
      figure.dots.setMatrixAt(index, this.matrix.compose(position, rotation, scale));
    });
    figure.dots.count = figure.trail.length;
    figure.dots.instanceMatrix.needsUpdate = true;
  }

  updatePulses(now) {
    for (const {mesh, offset} of this.pulses) {
      const phase = reducedMotion ? offset : (now / 1000 / PULSE_S + offset) % 1;
      mesh.scale.setScalar(.35 + phase * (this.seen - .35));
      mesh.material.opacity = reducedMotion ? .12 : .4 * (1 - phase);
    }
  }

  flightStep(now) {
    const flight = this.flight;
    const t = Math.min(1, (now - flight.start) / flight.ms);
    const eased = 1 - Math.pow(1 - t, 4);
    this.camera.position.lerpVectors(flight.from.position, flight.to.position, eased);
    this.controls.target.lerpVectors(flight.from.target, flight.to.target, eased);
    if (t === 1) this.flight = null;
  }

  showLost(lost) {
    this.lost = lost;
    let note = this.host.querySelector('.stage-flat');
    if (lost && !note) {
      note = document.createElement('p');
      note.className = 'stage-flat';
      note.setAttribute('role', 'status');
      note.textContent = 'The 3D room has stopped drawing: this computer\'s graphics restarted. Alerts, their sound and every page still work, and the room comes back by itself.';
      this.host.append(note);
    }
    if (note) note.hidden = !lost;
  }

  // Each frame on its own: one that fails is said once, and the next is drawn as usual
  loop() {
    try {
      this.draw();
    } catch (error) {
      if (!this.drawFailed) console.error('S2I: drawing the room failed', error);
      this.drawFailed = true;
    }
  }

  draw() {
    if (this.lost) return;
    const now = performance.now();
    const dt = Math.min(.1, (now - this.last) / 1000);
    this.last = now;
    if (this.flight) this.flightStep(now);
    this.controls.update();
    this.setZonesShown(!this.overlay);
    this.deviceLabel.visible = !this.overlay;
    this.updateLight(dt);
    this.model.update(this.camera, dt, now);
    if (this.strip) this.model.paintStrips?.(this.strip.frame(now));
    this.updateFigures(now, dt);
    this.updateCloud(now);
    this.updateZones(dt);
    this.updatePulses(now);
    this.renderer.render(this.scene, this.camera);
    this.labels.render(this.scene, this.camera);
    const context = this.overlayContext;
    context.clearRect(0, 0, this.host.clientWidth, this.host.clientHeight);
    this.overlay?.draw(context, this);
  }
}
