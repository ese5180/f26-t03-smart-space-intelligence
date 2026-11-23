// Runs web/stage/lines.js's disposeTree() on a small scene, with three.js from the Hub's own vendor folder, for
// tests/test_review15.py (review C5-20, B-130): shapes, paints and instanced buffers let go, shared pictures kept.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const web = process.argv[2];
const three = pathToFileURL(path.join(web, 'vendor', 'three-0.160.0', 'three.module.min.js')).href;
const folder = fs.mkdtempSync(path.join(os.tmpdir(), 's2i-lines-'));
const copy = path.join(folder, 'lines.mjs');
fs.writeFileSync(copy, fs.readFileSync(path.join(web, 'stage', 'lines.js'), 'utf8').replace(/from 'three'/g, `from '${three}'`));
const THREE = await import(three);
const {disposeTree} = await import(pathToFileURL(copy).href);
const let_go = {geometry: 0, material: 0, instanced: 0, texture: 0};
const watch = (thing, kind) => thing.addEventListener('dispose', () => { let_go[kind] += 1; });
const picture = new THREE.Texture();
watch(picture, 'texture');
const root = new THREE.Group();
const plain = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({map: picture}));
const two = new THREE.Mesh(new THREE.BoxGeometry(), [new THREE.MeshBasicMaterial(), new THREE.MeshBasicMaterial()]);
const many = new THREE.InstancedMesh(new THREE.CircleGeometry(1, 8), new THREE.MeshBasicMaterial(), 4);
for (const mesh of [plain, two, many]) {
  watch(mesh.geometry, 'geometry');
  for (const material of [mesh.material].flat()) watch(material, 'material');
}
watch(many, 'instanced');
const inner = new THREE.Group();
inner.add(two);
root.add(plain, inner, many);
disposeTree(root);
fs.rmSync(folder, {recursive: true, force: true});
console.log(JSON.stringify(let_go));
