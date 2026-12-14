// La versión sale del archivo VERSION de la raíz, igual que el servidor y el cliente Windows.
const fs = require('fs');
const path = require('path');

module.exports = ({ config }) => ({
  ...config,
  version: fs.readFileSync(path.join(__dirname, '..', '..', 'VERSION'), 'utf8').trim(),
});
