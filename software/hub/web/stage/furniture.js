// Furniture for designed rooms. Each piece is drawn around the origin with its back toward +y, in the sample room's style.
import * as THREE from 'three';
import {M, ball, contact, cylinder, flat, glowTexture, lamp, oakPlanks, painting, patchwork, soft, stripedRug} from './model.js';

const once = (make) => {
  let made = null;
  return () => (made ??= make());
};
const quilt = once(() => painting(600, 440, patchwork));
const rugWeave = once(() => painting(512, 256, stripedRug));

function legs(parent, width, depth, height, material = M.walnut, radius = .03) {
  for (const x of [-width / 2, width / 2]) for (const y of [-depth / 2, depth / 2]) cylinder(parent, material, radius, radius, height, x, y);
}

export const FURNITURE = {
  bed(g) {
    contact(g, 2.5, 2.4, 0, .05, .5);
    soft(g, M.oak, 2.1, 1.1, .1, 0, 1.08, 0, .05);
    soft(g, M.walnut, 2.1, .05, .13, 0, 1.08, 1.08, .025);
    soft(g, M.oak, 2.04, .22, 2.16, 0, 0, .06, .04);
    legs(g, 1.9, 1.92, .08);
    soft(g, M.milk, 2, .28, 2.05, 0, 0, .26, .08);
    soft(g, M.mustard, 2.08, .11, 1.5, 0, -.38, .49, .05);
    flat(g, quilt(), 2, 1.44, 0, -.38, .606);
    for (const x of [-.5, .5]) soft(g, M.milk, .82, .2, .4, x, .65, .52, .09);
    soft(g, M.clay, .62, .17, .3, 0, .32, .53, .08);
  },
  nightstand(g) {
    contact(g, .5, .46, 0, 0);
    cylinder(g, M.walnut, .24, .24, .5, 0, 0);
    cylinder(g, M.clay, .04, .08, .16, 0, 0, .5);
    lamp(g, 0, 0, .66);
  },
  desk(g) {
    contact(g, 1.6, .66, 0, 0);
    soft(g, M.oak, 1.6, .06, .68, 0, 0, .72, .03);
    legs(g, 1.46, .54, .72);
    soft(g, M.milk, .36, .02, .26, .4, 0, .78, .008);
    soft(g, M.sky, .36, .24, .014, .4, .14, .79, .005);
  },
  chair(g) {
    contact(g, .46, .46, 0, 0);
    soft(g, M.sage, .46, .08, .46, 0, 0, .44, .04);
    soft(g, M.sage, .46, .42, .07, 0, .2, .5, .035);
    legs(g, .38, .38, .44, M.walnut, .025);
  },
  armchair(g) {
    contact(g, .82, .82, 0, 0);
    soft(g, M.clay, .8, .36, .78, 0, 0, .08, .1);
    soft(g, M.clay, .8, .5, .18, 0, .3, .4, .08);
    soft(g, M.mustard, .42, .13, .42, 0, -.03, .42, .06);
    legs(g, .6, .58, .08);
  },
  sofa(g) {
    contact(g, 1.9, .84, 0, 0);
    soft(g, M.sage, 1.9, .34, .82, 0, 0, .08, .1);
    soft(g, M.sage, 1.9, .46, .2, 0, .32, .4, .08);
    for (const x of [-.88, .88]) soft(g, M.sage, .16, .26, .82, x, 0, .4, .07);
    for (const x of [-.42, .42]) soft(g, M.mustard, .78, .1, .56, x, -.07, .42, .05);
    legs(g, 1.7, .62, .08);
  },
  wardrobe(g) {
    contact(g, 1.5, .6, 0, 0);
    soft(g, M.oak, 1.5, 2.1, .6, 0, 0, 0, .03);
    soft(g, M.walnut, .02, 1.9, .02, 0, -.3, .1, .005);
    for (const x of [-.07, .07]) cylinder(g, M.mustard, .012, .012, .18, x, -.31, 1);
  },
  table(g) {
    contact(g, .9, .9, 0, 0);
    cylinder(g, M.oak, .5, .5, .05, 0, 0, .7);
    cylinder(g, M.walnut, .04, .05, .7, 0, 0);
    cylinder(g, M.walnut, .24, .26, .03, 0, 0);
    cylinder(g, M.milk, .1, .08, .16, .14, -.1, .75);
  },
  tv(g) {
    contact(g, 1.6, .42, 0, 0);
    soft(g, M.oak, 1.6, .5, .42, 0, 0, .06, .04);
    legs(g, 1.4, .3, .06, M.walnut, .04);
    soft(g, M.ink, 1.1, .64, .04, 0, .06, .6, .012);
  },
  plant(g) {
    contact(g, .5, .5, 0, 0);
    cylinder(g, M.clay, .15, .11, .26, 0, 0);
    cylinder(g, M.moss, .02, .03, .3, 0, 0, .26);
    for (const [x, y, h, r, skin] of [[0, 0, .78, .21, M.leaf], [.14, .05, .62, .15, M.moss], [-.13, .06, .64, .16, M.leaf], [.05, -.13, .6, .14, M.sage], [-.04, -.06, .98, .13, M.sage]]) {
      ball(g, skin, r, x, y, h);
    }
  },
  lamp(g) {
    contact(g, .32, .32, 0, 0);
    cylinder(g, M.walnut, .13, .15, .03, 0, 0);
    cylinder(g, M.walnut, .014, .014, 1.5, 0, 0, .03);
    lamp(g, 0, 0, 1.5, 1.2);
  },
  rug(g) {
    soft(g, M.cream, 2.4, .02, 1.8, 0, 0, .002, .01);
    flat(g, rugWeave(), 2.36, 1.76, 0, 0, .024);
  },
  bath(g) {
    contact(g, 1.7, .8, 0, 0);
    soft(g, M.milk, 1.7, .55, .8, 0, 0, 0, .1);
    soft(g, M.sky, 1.46, .02, .56, 0, 0, .54, .06);
    cylinder(g, M.ink, .014, .014, .2, -.76, .3, .55);
  },
  shower(g) {
    soft(g, M.sky, 1, .06, 1, 0, 0, .01, .02);
    for (const [w, d, x, y] of [[1, .014, 0, -.5], [.014, 1, -.5, 0]]) {
      const pane = new THREE.Mesh(new THREE.BoxGeometry(w, 2, d), M.glass);
      pane.position.set(x, 1, -y);
      g.add(pane);
    }
    cylinder(g, M.ink, .014, .014, 1.9, .42, .42);
    cylinder(g, M.ink, .11, .11, .02, .3, .3, 1.9);
  },
  toilet(g) {
    contact(g, .42, .56, 0, 0);
    const bowl = cylinder(g, M.milk, .2, .15, .38, 0, -.08);
    bowl.scale.z = 1.25;
    soft(g, M.milk, .4, .42, .18, 0, .24, .3, .05);
  },
  sink(g) {
    contact(g, .9, .5, 0, 0);
    soft(g, M.oak, .9, .82, .5, 0, 0, 0, .03);
    soft(g, M.milk, .94, .05, .54, 0, 0, .82, .02);
    cylinder(g, M.milk, .2, .15, .08, 0, -.02, .87);
    cylinder(g, M.ink, .012, .012, .16, 0, .2, .87);
  },
};

export const WOOD_FLOOR = once(() => {
  const texture = painting(2048, 1536, oakPlanks);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(1 / 8, 1 / 6);
  return texture;
});

export {glowTexture};
