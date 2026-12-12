/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      // text-xs implicit (0.75rem) ar ieși sub 14px echivalent cu html la 18px
      // (13.5px) -- pe proiector tot ce e vizibil trebuie să rămână lizibil.
      fontSize: {
        xs: ["0.8rem", { lineHeight: "1.1rem" }],
      },
    },
  },
  plugins: [],
};
