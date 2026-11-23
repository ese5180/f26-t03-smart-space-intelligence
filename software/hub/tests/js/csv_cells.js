// Takes app.js's csvCell and localDay alone, for tests/test_review15.py (review C5-21, B-131).
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync(process.argv[2], 'utf8');
function take(name) {
  const start = src.search(new RegExp(`^function ${name}\\b`, 'm'));
  if (start < 0) throw new Error(`no ${name}`);
  const rest = src.slice(start);
  const end = rest.search(/^\}\s*$/m);
  return rest.slice(0, end + 1);
}
const ctx = {console, JSON, String, Date, out: {}};
vm.createContext(ctx);
vm.runInContext(`${take('csvCell')}
${take('localDay')}
out.cells = ['=1+1', '+SUM(A1)', '-2', '@x', 'Fall, 2 "min"', 'Room 1'].map(csvCell);
out.day = localDay(new Date(2026, 10, 23, 23, 30));
console.log(JSON.stringify(out));
`, ctx);
