import { defineConfig } from "vite";
import { viteStaticCopy } from "vite-plugin-static-copy";

const cesium = "node_modules/cesium/Build/Cesium";
export default defineConfig({
  define: { CESIUM_BASE_URL: JSON.stringify("/cesium") },
  plugins: [
    viteStaticCopy({
      targets: ["Workers", "Assets", "ThirdParty", "Widgets"].map((d) => ({
        src: `${cesium}/${d}/**/*`,
        dest: "cesium",
        rename: { stripBase: 4 },
      })),
    }),
  ],
  server: { port: 5173, proxy: { "/api": { target: "http://127.0.0.1:8010", ws: true } } },
  build: { chunkSizeWarningLimit: 6000 },
});
