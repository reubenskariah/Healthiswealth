/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        paper: "#F7F5F0",
        surface: "#FFFFFF",
        ink: "#1F2120",
        muted: "#575955",
        line: "#DFDCD4",
        ok: {
          fg: "#235C42",
          bg: "#EDF4F0",
          border: "#BFD6C9",
        },
        limit: {
          fg: "#855312",
          bg: "#FBF3E4",
          border: "#E5CE9E",
        },
        avoid: {
          fg: "#912626",
          bg: "#FAECEB",
          border: "#E3B8B5",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "Segoe UI",
          "sans-serif",
        ],
        serif: ["Source Serif 4", "Georgia", "Times New Roman", "serif"],
      },
    },
  },
  plugins: [],
};
