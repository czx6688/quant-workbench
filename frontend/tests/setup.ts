import '@testing-library/jest-dom/vitest';
import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

afterEach(cleanup);
// jsdom does not implement pseudo-element geometry; Ant Table probes it for scrollbars.
// DOM assertions use normal element styles; actual layout is checked in the browser.
const elementComputedStyle = window.getComputedStyle.bind(window);
window.getComputedStyle = (element) => elementComputedStyle(element);
Object.defineProperty(window, 'matchMedia', { writable: true, value: (query: string) => ({ matches: false, media: query, onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return false; } }) });
