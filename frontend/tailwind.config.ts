import type { Config } from "tailwindcss";

const token = (name: string) => `hsl(var(--${name}))`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: { sans: ["Geist Variable", "system-ui", "sans-serif"] },
      colors: Object.fromEntries(
        [
          "background",
          "foreground",
          "card",
          "primary",
          "primary-foreground",
          "secondary",
          "muted-foreground",
          "destructive",
          "destructive-foreground",
          "positive",
          "border",
          "input",
        ].map((name) => [name, token(name)]),
      ),
    },
  },
} satisfies Config;
