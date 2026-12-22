'use strict';

const path = require('node:path');
const release = require('./package.json').localRelease;
const root = release ? release.workspace : path.resolve(__dirname, '..');

module.exports = { root, release };
