import "@testing-library/jest-dom";

// jsdom has no ResizeObserver, which Recharts needs.
globalThis.ResizeObserver = globalThis.ResizeObserver || class { observe() {} unobserve() {} disconnect() {} };
