// The live room: the toy house, the wooden figures in it and the camera around them.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/OrbitControls.js';
import {CSS2DObject, CSS2DRenderer} from 'three/addons/CSS2DRenderer.js';
import {RoomEnvironment} from 'three/addons/RoomEnvironment.js';
import {areaTexture, buildRoom, glowTexture, ROOM} from './model.js';
import {FLOOR_Y, outline, ribbon} from './lines.js';
import {DisplayTracks} from './smooth.js';

const INK = {honey: 0xeec88a, cream: 0xfff6e4, clay: 0xc65d35, glow: 0xff8a3c};
const CLOTHES = [0xc65d35, 0x5f8a58, 0xe0a22c, 0x6fa5b0];
const WOOD = 0xefd4a4;
const HAIR = 0x7d4c30;

const FRAME_EXPIRY_MS = 2000;  // matches the Hub: an old position is never drawn
const FLIGHT_MS = 1100;
const ARRIVAL_MS = 1900;
const REFIT_MS = 250;
const FIT_ASPECT = {model: 1.2, plan: .95};  // in a narrower window the camera moves back to keep the whole room in view
const TRAIL_DOTS = 18;
const TRAIL_STEP_M = .26;
const PULSE_S = 3.2;
const GLOW_EASE_S = .35;
const AREA_GLOW = .36;
const POOL_GLOW = .26;
const FIGURE_SCALE = .86;
const FIGURE_LIGHTS = 3;
const FIGURE_LIGHT = 1.3;
const FOV_DEG = 70;            // aoaFovCfg in the radar configuration
const REACH_M = 6.2;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

const VIEWS = {
  model: {position: [6.2, 12.1, 10.5], target: [-.3, 1.1, -3]},
  plan: {position: [0, 17.5, -3.099], target: [0, 0, -3.1]},
  radar: {position: [0, 2.3, 2.2], target: [0, .5, -4]},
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

// A peg figure: a turned wooden body, a painted coat and a round head.
function makeFigure(scene, index) {
  const coat = new THREE.MeshStandardMaterial({color: CLOTHES[index % CLOTHES.length], roughness: .7, transparent: true, envMapIntensity: .3});
  const wood = new THREE.MeshStandardMaterial({color: WOOD, roughness: .62, transparent: true, envMapIntensity: .3});
  const hair = new THREE.MeshStandardMaterial({color: HAIR, roughness: .6, transparent: true, envMapIntensity: .3});
  const group = new THREE.Group();
  group.scale.setScalar(FIGURE_SCALE);
  const part = (geometry, material) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = true;
    group.add(mesh);
    return mesh;
  };
  const turned = (profile, material) => part(new THREE.LatheGeometry(profile.map(([r, y]) => new THREE.Vector2(r, y)), 32), material);
  turned([[.001, 0], [.25, 0], [.28, .04], [.27, .11], [.2, .52], [.18, .84], [.21, 1.08], [.2, 1.18], [.13, 1.26], [.001, 1.27]], coat);
  turned([[.001, 1.25], [.1, 1.25], [.09, 1.31], [.001, 1.32]], wood);
  const head = part(new THREE.SphereGeometry(.22, 28, 20), wood);
  head.position.y = 1.5;
  const cap = part(new THREE.SphereGeometry(.23, 28, 14, 0, 2 * Math.PI, 0, 1.45), hair);
  cap.position.y = 1.51;
  cap.rotation.x = -.42;
  for (const side of [-1, 1]) {
    const eye = part(new THREE.SphereGeometry(.021, 10, 8), hair);
    eye.position.set(side * .08, 1.49, .205);
  }
  const pool = new THREE.Mesh(new THREE.PlaneGeometry(2.6, 2.6), new THREE.MeshBasicMaterial({map: glowTexture, color: INK.glow, transparent: true,
    opacity: 0, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}));
  pool.rotation.x = -Math.PI / 2;
  pool.position.y = FLOOR_Y + .002;
  const dots = new THREE.InstancedMesh(new THREE.CircleGeometry(.055, 18), new THREE.MeshBasicMaterial({color: CLOTHES[index % CLOTHES.length], transparent: true, opacity: .55, toneMapped: false}), TRAIL_DOTS);
  dots.frustumCulled = false;
  dots.count = 0;
  scene.add(group, pool, dots);
  return {group, paints: [coat, wood, hair], pool, dots, trail: [], last: null};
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
    this.display = new DisplayTracks();
    this.frame = null;
    this.arrived = -Infinity;
    this.flight = null;
    this.last = performance.now();
    this.point = new THREE.Vector3();
    this.ray = new THREE.Raycaster();
    this.ground = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
    this.matrix = new THREE.Matrix4();

    const renderer = new THREE.WebGLRenderer({antialias: true, powerPreference: 'high-performance'});
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.VSMShadowMap;
    renderer.localClippingEnabled = true;
    host.prepend(renderer.domElement);
    this.renderer = renderer;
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

    this.model = buildRoom(scene);
    this.buildField();
    this.lights = Array.from({length: FIGURE_LIGHTS}, () => {
      const light = new THREE.PointLight(0xffb769, 0, 5, 1.7);
      scene.add(light);
      return light;
    });
    const radarLabel = plate('Radar', 'device', () => this.onSelect('device', 'radar'));
    radarLabel.position.set(0, .22, .12);
    scene.add(radarLabel);
    this.deviceLabel = radarLabel;
    this.zones = new THREE.Group();
    scene.add(this.zones);

    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    renderer.setAnimationLoop(() => this.loop());
    if (!reducedMotion) {
      camera.position.set(10, 13, 14);
      this.setView('model', ARRIVAL_MS);
    }
  }

  buildField() {
    const clip = [new THREE.Plane(new THREE.Vector3(1, 0, 0), -ROOM.x0), new THREE.Plane(new THREE.Vector3(-1, 0, 0), ROOM.x1),
      new THREE.Plane(new THREE.Vector3(0, 0, 1), ROOM.y1)];
    const start = (90 - FOV_DEG) * Math.PI / 180;
    const sweep = 2 * FOV_DEG * Math.PI / 180;
    const fan = new THREE.Mesh(new THREE.CircleGeometry(REACH_M, 64, start, sweep),
      new THREE.MeshBasicMaterial({color: INK.cream, transparent: true, opacity: .08, depthWrite: false, clippingPlanes: clip, toneMapped: false}));
    fan.rotation.x = -Math.PI / 2;
    fan.position.set(0, .012, -.13);
    this.scene.add(fan);
    this.pulses = [0, 1, 2].map((index) => {
      const mesh = new THREE.Mesh(new THREE.RingGeometry(.975, 1, 64, 1, start, sweep),
        new THREE.MeshBasicMaterial({color: INK.cream, transparent: true, opacity: 0, depthWrite: false, clippingPlanes: clip, toneMapped: false}));
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.set(0, .014, -.13);
      this.scene.add(mesh);
      return {mesh, offset: index / 3};
    });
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

  setView(name, ms = FLIGHT_MS) {
    this.view = name;
    const view = VIEWS[name];
    const to = {position: new THREE.Vector3(...view.position), target: new THREE.Vector3(...view.target)};
    const back = Math.max(1, (FIT_ASPECT[name] ?? 0) / this.camera.aspect);
    to.position.sub(to.target).multiplyScalar(back).add(to.target);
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
    this.model.showGrid(shown);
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
    this.display.update(this.arrived / 1000, frame.targets.map((t) => ({id: t.id, x: t.x_mm / 1000, y: t.y_mm / 1000,
      vx: (t.vx_mm_s ?? 0) / 1000, vy: (t.vy_mm_s ?? 0) / 1000})));
  }

  clear() {
    this.frame = null;
    this.arrived = -Infinity;
    this.display.reset();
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
      this.zoneViews.set(zone.id, {glow, solid, dashed, label, target: 0});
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
      figure.group.visible = view.opacity > .01;
      figure.group.position.set(view.x, Math.abs(swing) * view.amp * .1, -view.y);
      figure.group.rotation.set(0, view.yaw, swing * view.amp * .22);
      for (const material of figure.paints) material.opacity = view.opacity;
      figure.pool.visible = true;
      figure.pool.position.x = view.x;
      figure.pool.position.z = -view.y;
      figure.pool.material.opacity = POOL_GLOW * view.opacity;
      light?.position.set(view.x, 1.5, -view.y);
      if (light) light.intensity = FIGURE_LIGHT * view.opacity;
      this.layTrail(figure, view);
    }
    for (const light of this.lights.slice(shown.size)) light.intensity = 0;
    for (const [id, figure] of this.figures) {
      if (shown.has(id)) continue;
      figure.group.visible = false;
      figure.pool.visible = false;
      figure.dots.count = 0;
      figure.trail = [];
      figure.last = null;
    }
  }

  layTrail(figure, view) {
    if (!figure.last || Math.hypot(view.x - figure.last[0], view.y - figure.last[1]) >= TRAIL_STEP_M) {
      figure.last = [view.x, view.y];
      figure.trail.push(figure.last);
      if (figure.trail.length > TRAIL_DOTS) figure.trail.shift();
    }
    const position = new THREE.Vector3();
    const rotation = new THREE.Quaternion().setFromEuler(new THREE.Euler(-Math.PI / 2, 0, 0));
    const scale = new THREE.Vector3();
    figure.trail.forEach(([x, y], index) => {
      const size = .35 + .65 * index / TRAIL_DOTS;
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
      mesh.scale.setScalar(.35 + phase * (REACH_M - .35));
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

  loop() {
    const now = performance.now();
    const dt = Math.min(.1, (now - this.last) / 1000);
    this.last = now;
    if (this.flight) this.flightStep(now);
    this.controls.update();
    this.setZonesShown(!this.overlay);
    this.deviceLabel.visible = !this.overlay;
    this.model.update(this.camera, dt, now);
    this.updateFigures(now, dt);
    this.updateZones(dt);
    this.updatePulses(now);
    this.renderer.render(this.scene, this.camera);
    this.labels.render(this.scene, this.camera);
    const context = this.overlayContext;
    context.clearRect(0, 0, this.host.clientWidth, this.host.clientHeight);
    this.overlay?.draw(context, this);
  }
}
