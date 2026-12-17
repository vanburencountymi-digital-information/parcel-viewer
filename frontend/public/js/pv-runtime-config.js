/**
 * pv-runtime-config.js — where the viewer's own services live (was an inline script in
 * demo/index.html; moved to a file so the CSP's script-src needs no 'unsafe-inline',
 * DIC-2556). Loads in <head>, before anything that reads window.PS_CONFIG / API_BASE.
 *
 * Every service is same-origin behind nginx: /api (Django), /tiles (Martin). WS_URL is
 * empty (no live-update socket). The old build-time knobs (%VITE_API_BASE% etc. in the
 * HTML) were never set by any build or deploy, so these are the values the viewer always
 * had; a deploy that needs others sets them here.
 *
 * OBLIQUE_URL is the oblique imagery viewer (tools/oblique-viewer), which reads the
 * imagery library from a local drive. It is set only when the viewer itself is opened on
 * this machine, where that service runs on port 8150; anywhere else it is empty and the
 * map's right-click menu has no "Oblique imagery here". The imagery is licensed to the
 * county, so a deploy sets this only for an audience allowed to see it.
 *
 * PV_CONFIG_SOURCE starts as 'fallback' (the baked county-config.js); the served
 * /api/config.js sets it to 'api' when it loads. This replaces the onerror attribute that
 * used to mark the fallback, which a CSP without 'unsafe-inline' wouldn't run.
 */
(function (root) {
  'use strict';
  var host = root.location ? root.location.hostname : '';
  var local = host === 'localhost' || host === '127.0.0.1' || host === '[::1]';
  root.PS_CONFIG = {
    API_BASE: '/api',
    MARTIN_URL: '/tiles',
    WS_URL: '',
    OBLIQUE_URL: local ? 'http://127.0.0.1:8150/' : '',
  };
  root.API_BASE = root.PS_CONFIG.API_BASE;
  root.PV_CONFIG_SOURCE = 'fallback';
})(window);
