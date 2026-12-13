/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // text-xs implicit (0.75rem) ar ieși sub 14px echivalent cu html la 18px
      // (13.5px) -- pe proiector tot ce e vizibil trebuie să rămână lizibil.
      // Valorile vin din index.css: 0.8rem în modul proiector, 0.75rem
      // (implicitul Tailwind, ca înainte de #20) în modul normal.
      fontSize: {
        xs: ["var(--text-xs)", { lineHeight: "var(--text-xs-lh)" }],
      },
    },
  },
  plugins: [
    // normal-ui:… = stil aplicat doar cu „Mod proiector” oprit (vezi uiScale.tsx).
    ({ addVariant }) => addVariant("normal-ui", 'html[data-ui-scale="normal"] &'),
  ],
};
