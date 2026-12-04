module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  corePlugins: { preflight: false },
  theme: {
    extend: {
      fontFamily: { sans: ["var(--ui)"], mono: ["var(--mono)"] },
      colors: { panel: "var(--color-panel)", surface: "var(--color-surface)" },
    },
  },
};
