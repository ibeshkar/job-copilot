// Mantine's PostCSS preset (rem/em helpers, light-dark(), breakpoint variables).
const config = {
  plugins: {
    "postcss-preset-mantine": {},
    "postcss-simple-vars": {
      variables: {
        "mantine-breakpoint-xs": "36em",
        "mantine-breakpoint-sm": "48em",
        "mantine-breakpoint-md": "60em",
        "mantine-breakpoint-lg": "75em",
        "mantine-breakpoint-xl": "88em",
        // The app shell: the sidebar becomes a drawer below 960 px and narrows below 1200 px.
        "jc-breakpoint-drawer": "60em",
        "jc-breakpoint-wide": "75em",
      },
    },
  },
};

export default config;
