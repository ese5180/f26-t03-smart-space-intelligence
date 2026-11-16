// Things that can stand in a designed room, with their footprint in metres.
export const ITEMS = {
  bed: {name: 'Bed', w: 2.1, d: 2.2},
  nightstand: {name: 'Nightstand', w: .5, d: .46},
  desk: {name: 'Desk', w: 1.6, d: .7},
  chair: {name: 'Chair', w: .5, d: .5},
  armchair: {name: 'Armchair', w: .85, d: .85},
  sofa: {name: 'Sofa', w: 1.9, d: .85},
  wardrobe: {name: 'Wardrobe', w: 1.5, d: .6},
  table: {name: 'Table', w: 1, d: 1},
  tv: {name: 'TV stand', w: 1.6, d: .42},
  plant: {name: 'Plant', w: .5, d: .5},
  lamp: {name: 'Floor lamp', w: .4, d: .4},
  rug: {name: 'Rug', w: 2.4, d: 1.8},
  bath: {name: 'Bath', w: 1.7, d: .8},
  shower: {name: 'Shower', w: 1, d: 1},
  toilet: {name: 'Toilet', w: .45, d: .7},
  sink: {name: 'Sink', w: .9, d: .5},
};

// The sample room's main pieces, so designing starts from something familiar.
export const SAMPLE_ROOM = {
  outline: [[-4, 0], [4, 0], [4, 6], [-4, 6]],
  radar: {x: 0, y: 0, heading: 0, range: 6.2, fov: 140, height: 1.63},
  openings: [{type: 'door', wall: 1, at: 1, width: .95}, {type: 'window', wall: 3, at: 1, width: 3.6}],
  lights: [],
  items: [
    {type: 'rug', x: -1.6, y: 3.4, turn: 0}, {type: 'bed', x: -1.6, y: 4.8, turn: 0},
    {type: 'nightstand', x: -3.05, y: 5.66, turn: 0}, {type: 'nightstand', x: -.14, y: 5.66, turn: 0},
    {type: 'desk', x: -3.62, y: 1.6, turn: 90}, {type: 'chair', x: -3.05, y: 1.6, turn: 90},
    {type: 'armchair', x: -3.3, y: 3.55, turn: -90}, {type: 'tv', x: 1.95, y: .24, turn: 180},
    {type: 'plant', x: 3.6, y: .4, turn: 0},
  ],
};

export const SHAPES = {
  rectangle: {name: 'Rectangle', outline: [[-3, 0], [3, 0], [3, 5], [-3, 5]]},
  long: {name: 'Long room', outline: [[-2, 0], [2, 0], [2, 7], [-2, 7]]},
  ell: {name: 'L shape', outline: [[-3, 0], [3, 0], [3, 3], [.5, 3], [.5, 6], [-3, 6]]},
  suite: {name: 'With a bathroom', outline: [[-4, 0], [4, 0], [4, 3.4], [1.4, 3.4], [1.4, 6], [-4, 6]]},
};
