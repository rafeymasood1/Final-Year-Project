// Execute the real ES3 probe against an Illustrator-shaped object model.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert/strict');
const script = fs.readFileSync(process.argv[2], 'utf8');
const setup = `
var path = {
 uuid: 'stable-id', closed: true, selected: true, filled: true,
 fillColor: {typename:'RGBColor',red:15,green:40,blue:250},
 geometricBounds: [10,100,110,20],
 pathPoints: [[10,100],[110,100],[110,20],[10,20]].map(function(a) {
  return {anchor:a,leftDirection:a.slice(),rightDirection:a.slice()};
 })
};
var doc = {name:'Untitled-1',saved:false,fullName:{fsName:'C:/practice/color-study.ai',exists:false},
 views:[{zoom:1,centerPoint:[300,250],bounds:[0,500,600,0]}],pathItems:[path]};
doc.artboards=[{artboardRect:[0,500,600,0]}];
doc.activeView=doc.views[0];
doc.artboards.getActiveArtboardIndex=function(){return 0;};
var app={documents:[doc],activeDocument:doc};
`;
function run(change = '') {
 const context = vm.createContext({});
 vm.runInContext(setup + change, context);
 const before = vm.runInContext('JSON.stringify(app)', context);
 const state = JSON.parse(vm.runInContext(script, context));
 assert.equal(vm.runInContext('JSON.stringify(app)', context), before, 'probe must not mutate artwork');
 return state;
}
let s = run();
assert.equal(s.paths[0].rectangle, true);
assert.equal(s.paths[0].id, 'stable-id');
assert.equal(s.paths[0].fill, 'rgb:15,40,250');
assert.equal(s.file_exists, false);
assert.deepEqual(s.view.center, [300,250]);
assert.equal(run('doc.activeView={zoom:2,centerPoint:[20,30],bounds:[0,100,100,0]};').view.zoom, 2);
assert.equal(run('path.pathPoints[0].leftDirection=[5,100];').paths[0].rectangle, false);
assert.equal(run('path.hidden=true;').paths.length, 0);
assert.equal(run('app.documents=[];').document_count, 0);
assert.equal(run('doc.fullName.exists=true;doc.saved=true;').document, 'C:/practice/color-study.ai');
assert.equal(run('doc.pathItems=Array(201).fill(path);').truncated, true);
assert.throws(() => run('path.uuid="";'), /UUIDs/);
console.log('Read-only snapshot contract passed.');
