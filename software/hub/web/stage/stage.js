// The live room: model, lines, tracks and the camera around them.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/OrbitControls.js';
import {CSS2DObject, CSS2DRenderer} from 'three/addons/CSS2DRenderer.js';
import {RoomEnvironment} from 'three/addons/RoomEnvironment.js';
import {buildRoom, ROOM} from './model.js';
import {disc, FLOOR_Y, ribbon, ring, route, sections, Trains} from './lines.js';
import {DisplayTracks} from './smooth.js';

export const INK = {midnight: 0x0b1434, porcelain: 0xf6f3ea, scarlet: 0xe5282f, cobalt: 0x3f7bff, amber: 0xffc20e, green: 0x22b14c};

const FRAME_EXPIRY_MS = 2000;  // matches the Hub: an old position is never drawn
const FLIGHT_MS = 1100;
const TRAIL_DOTS = 22;
const TRAIL_STEP_M = .22;
const PULSE_S = 2.6;
const FOV_DEG = 70;            // aoaFovCfg in the radar configuration
const REACH_M = 6.2;
const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

const VIEWS = {
  model: {position: [5.9, 11.2, 9.1], target: [0, .2, -3.05]},
  plan: {position: [0, 17.5, -3.099], target: [0, 0, -3.1]},
  radar: {position: [0, 2.3, 2.2], target: [0, .5, -4]},
};
const DATA_STATIONS = [['radar', 'Radar', [0, .5]], ['xiao', 'XIAO', [-.75, .95]], ['gateway', 'Gateway', [-1.85, .95]], ['hub', 'Hub', [-3.1, .95]]];
const ZONE_STYLE = {
  occupied: {line: INK.scarlet, fill: INK.scarlet, opacity: .22, word: 'Occupied'},
  empty: {line: INK.porcelain, fill: INK.porcelain, opacity: .04, word: 'Empty'},
  unknown: {line: INK.porcelain, fill: INK.porcelain, opacity: .02, word: 'Unknown'},
};

function plate(html, className, onClick) {
  const element = document.createElement('button');
  element.type = 'button';
  element.className = `plate-3d ${className}`;
  element.innerHTML = html;
  if (onClick) element.addEventListener('click', onClick);
  else element.disabled = true;
  return new CSS2DObject(element);
}

function floorRect(x0, y0, x1, y1) {
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
}

function makeFigure(scene) {
  const material = new THREE.MeshStandardMaterial({color: INK.scarlet, roughness: .5, transparent: true});
  const group = new THREE.Group();
  const capsule = (radius, length) => {
    const mesh = new THREE.Mesh(new THREE.CapsuleGeometry(radius, length, 6, 12), material);
    mesh.castShadow = true;
    return mesh;
  };
  const limb = (radius, length, x, y) => {
    const pivot = new THREE.Object3D();
    pivot.position.set(x, y, 0);
    const mesh = capsule(radius, length);
    mesh.position.y = -(length / 2 + radius);
    pivot.add(mesh);
    group.add(pivot);
    return pivot;
  };
  const legs = [limb(.08, .68, -.1, .9), limb(.08, .68, .1, .9)];
  const arms = [limb(.058, .5, -.26, 1.48), limb(.058, .5, .26, 1.48)];
  const torso = capsule(.18, .42);
  torso.position.y = 1.2;
  const head = new THREE.Mesh(new THREE.SphereGeometry(.13, 24, 18), material);
  head.position.y = 1.7;
  head.castShadow = true;
  group.add(torso, head, ring(.26, .34, INK.scarlet, .02));
  const tag = plate('', 'track');
  tag.position.set(0, 2.15, 0);
  group.add(tag);
  const dots = new THREE.InstancedMesh(new THREE.CircleGeometry(.06, 20), new THREE.MeshBasicMaterial({color: INK.scarlet, toneMapped: false}), TRAIL_DOTS);
  dots.frustumCulled = false;
  dots.count = 0;
  scene.add(group, dots);
  return {group, material, legs, arms, tag, dots, trail: [], last: null};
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
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.localClippingEnabled = true;
    host.prepend(renderer.domElement);
    this.renderer = renderer;
    const labels = new CSS2DRenderer();
    labels.domElement.className = 'labels';
    host.append(labels.domElement);
    this.labels = labels;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(INK.midnight);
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
    controls.maxPolarAngle = 1.62;
    controls.target.set(...VIEWS.model.target);
    this.controls = controls;

    scene.add(new THREE.HemisphereLight(0xffffff, 0x27346e, .9));
    const key = new THREE.DirectionalLight(0xfff5ea, 2.3);
    key.position.set(-5, 11, 3);
    key.target.position.set(0, 0, -3);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.radius = 5;
    key.shadow.bias = -.0004;
    Object.assign(key.shadow.camera, {left: -8, right: 8, top: 8, bottom: -8, near: 1, far: 30});
    scene.add(key, key.target);

    this.model = buildRoom(scene);
    this.buildField();
    this.buildDataLine();
    this.lines = new THREE.Group();
    this.zones = new THREE.Group();
    scene.add(this.lines, this.zones);

    new ResizeObserver(() => this.resize()).observe(host);
    this.resize();
    renderer.setAnimationLoop(() => this.loop());
  }

  buildField() {
    const clip = [new THREE.Plane(new THREE.Vector3(1, 0, 0), -ROOM.x0), new THREE.Plane(new THREE.Vector3(-1, 0, 0), ROOM.x1),
      new THREE.Plane(new THREE.Vector3(0, 0, 1), ROOM.y1)];
    const start = (90 - FOV_DEG) * Math.PI / 180;
    const sweep = 2 * FOV_DEG * Math.PI / 180;
    const fan = new THREE.Mesh(new THREE.CircleGeometry(REACH_M, 64, start, sweep),
      new THREE.MeshBasicMaterial({color: 0x9db8ff, transparent: true, opacity: .07, depthWrite: false, clippingPlanes: clip, toneMapped: false}));
    fan.rotation.x = -Math.PI / 2;
    fan.position.set(0, .006, -.13);
    this.scene.add(fan);
    this.pulses = [0, 1, 2].map((index) => {
      const mesh = new THREE.Mesh(new THREE.RingGeometry(.975, 1, 64, 1, start, sweep),
        new THREE.MeshBasicMaterial({color: INK.porcelain, transparent: true, opacity: 0, depthWrite: false, clippingPlanes: clip, toneMapped: false}));
      mesh.rotation.x = -Math.PI / 2;
      mesh.position.set(0, .008, -.13);
      this.scene.add(mesh);
      return {mesh, offset: index / 3};
    });
  }

  buildDataLine() {
    const stations = DATA_STATIONS.map((s) => s[2]);
    const points = route([stations[0], [-.45, .95], ...stations.slice(1)]);
    this.dataSolid = ribbon(points, .11, INK.cobalt);
    this.dataDashed = ribbon(points, .11, INK.cobalt, {dashed: true});
    this.dataDashed.visible = false;
    this.scene.add(this.dataSolid, this.dataDashed);
    this.trains = new Trains(this.scene, points, INK.porcelain);
    for (const [id, name, [x, y]] of DATA_STATIONS) {
      const big = id === 'gateway';
      const group = new THREE.Group();
      group.position.set(x, 0, -y);
      group.add(disc(big ? .15 : .1, INK.porcelain), ring(big ? .15 : .1, big ? .2 : .135, INK.midnight));
      const label = plate(name, 'station', () => this.onSelect('device', id));
      label.position.set(0, .05, .4);
      group.add(label);
      this.scene.add(group);
    }
  }

  // Dashed is how a map draws a line that is not running: planned, or down right now.
  setDataLine(running) {
    this.dataSolid.visible = running;
    this.dataDashed.visible = !running;
    if (!running) this.trains.clear();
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
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
  }

  setView(name) {
    const view = VIEWS[name];
    const to = {position: new THREE.Vector3(...view.position), target: new THREE.Vector3(...view.target)};
    if (reducedMotion) {
      this.camera.position.copy(to.position);
      this.controls.target.copy(to.target);
      return;
    }
    this.flight = {from: {position: this.camera.position.clone(), target: this.controls.target.clone()}, to, start: performance.now()};
  }

  setActive(active) {
    this.active = active;
    this.renderer.setAnimationLoop(active ? () => this.loop() : null);
    if (active) this.resize();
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
    if (!reducedMotion) this.trains.depart();
  }

  clear() {
    this.frame = null;
    this.arrived = -Infinity;
    this.display.reset();
    this.trains.clear();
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
    this.lines.clear();
    this.zoneViews.clear();
    for (const zone of zones) {
      const group = new THREE.Group();
      const width = zone.x1 - zone.x0;
      const depth = zone.y1 - zone.y0;
      const fill = new THREE.Mesh(new THREE.PlaneGeometry(width, depth), new THREE.MeshBasicMaterial({transparent: true, depthWrite: false, toneMapped: false}));
      fill.rotation.x = -Math.PI / 2;
      fill.position.set((zone.x0 + zone.x1) / 2, FLOOR_Y - .004, -(zone.y0 + zone.y1) / 2);
      const outline = floorRect(zone.x0, zone.y0, zone.x1, zone.y1);
      const solid = ribbon(outline, .03, INK.porcelain);
      const dashed = ribbon(outline, .025, INK.porcelain, {dashed: true, opacity: .6});
      const center = [(zone.x0 + zone.x1) / 2, (zone.y0 + zone.y1) / 2];
      const marker = disc(.12, INK.porcelain);
      const band = ring(.12, .17, INK.midnight);
      for (const mesh of [marker, band]) mesh.position.set(center[0], mesh.position.y, -center[1]);
      const label = plate('', 'station zone', () => this.onSelect('zone', zone.id));
      label.position.set(center[0], .05, -center[1] + .5);
      group.add(fill, solid, dashed, marker, band, label);
      this.zones.add(group);
      label.visible = this.zonesShown !== false;
      this.zoneViews.set(zone.id, {fill, solid, dashed, marker, label});
    }
    const centre = (zone) => [(zone.x0 + zone.x1) / 2, (zone.y0 + zone.y1) / 2];
    const ofKind = (kind) => zones.filter((z) => z.kind === kind).map(centre);
    const night = [...ofKind('bed'), ...ofKind('path'), ...ofKind('bathroom')];
    if (night.length > 1) {
      const points = route(night);
      this.lines.add(ribbon(points, .1, INK.amber, {dashed: true}));
      for (const section of sections(points, 4, .55, .17)) this.lines.add(ribbon(section, .05, INK.porcelain, {opacity: .55}));
    }
    const curtain = ofKind('curtain');
    if (curtain.length) this.lines.add(ribbon(route([DATA_STATIONS[2][2], curtain[0]]), .1, INK.green, {dashed: true}));
  }

  // A CSS label ignores its parent's visibility, so the zone labels are hidden one by one.
  setZonesShown(shown) {
    if (shown === this.zonesShown) return;
    this.zonesShown = shown;
    this.zones.visible = shown;
    for (const view of this.zoneViews.values()) view.label.visible = shown;
  }

  styleZone(zone) {
    const view = this.zoneViews.get(zone.id);
    if (!view) return;
    const style = ZONE_STYLE[zone.state] ?? ZONE_STYLE.unknown;
    view.fill.material.color.setHex(style.fill);
    view.fill.material.opacity = style.opacity;
    view.solid.visible = zone.state !== 'unknown';
    view.solid.material.color.setHex(style.line);
    view.dashed.visible = zone.state === 'unknown';
    view.marker.material.color.setHex(zone.state === 'occupied' ? INK.scarlet : INK.porcelain);
    const element = view.label.element;
    const signature = `${zone.name}|${style.word}`;
    if (element.dataset.signature !== signature) {
      element.dataset.signature = signature;
      element.replaceChildren(zone.name, Object.assign(document.createElement('small'), {textContent: style.word}));
    }
    element.dataset.state = zone.state;
  }

  updateFigures(now, dt) {
    const shown = new Set();
    for (const view of this.display.view(now / 1000, dt)) {
      shown.add(view.id);
      if (!this.figures.has(view.id)) this.figures.set(view.id, makeFigure(this.scene));
      const figure = this.figures.get(view.id);
      figure.group.visible = view.opacity > .01;
      figure.group.position.set(view.x, 0, -view.y);
      figure.group.rotation.y = view.yaw;
      const swing = Math.sin(view.phase) * view.amp;
      figure.legs[0].rotation.x = swing;
      figure.legs[1].rotation.x = -swing;
      figure.arms[0].rotation.x = -swing * .8;
      figure.arms[1].rotation.x = swing * .8;
      figure.material.opacity = view.opacity;
      figure.tag.element.textContent = `Track ${view.id}`;
      figure.tag.element.style.opacity = view.opacity;
      this.layTrail(figure, view);
    }
    for (const [id, figure] of this.figures) {
      if (shown.has(id)) continue;
      figure.group.visible = false;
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
      position.set(x, FLOOR_Y + .004, -y);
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
      mesh.material.opacity = reducedMotion ? .1 : .3 * (1 - phase);
    }
  }

  flightStep(now) {
    const flight = this.flight;
    const t = Math.min(1, (now - flight.start) / FLIGHT_MS);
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
    this.model.update(this.camera, dt);
    this.updateFigures(now, dt);
    this.updatePulses(now);
    this.trains.update(dt);
    this.renderer.render(this.scene, this.camera);
    this.labels.render(this.scene, this.camera);
    const context = this.overlayContext;
    context.clearRect(0, 0, this.host.clientWidth, this.host.clientHeight);
    this.overlay?.draw(context, this);
  }
}
