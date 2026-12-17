const fs = require('fs');
const s = fs.readFileSync('src/App.tsx', 'utf8');
const i = s.indexOf('flex items-center gap-3');
const section = s.slice(i, i + 200);
const hasLit = section.includes(String.fromCharCode(92, 110)); // \n
console.log('LITERAL_BACKSLASH_N_IN_SECTION=' + hasLit);
console.log('SECTION=' + JSON.stringify(section));