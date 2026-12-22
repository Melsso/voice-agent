import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { viteStaticCopy } from "vite-plugin-static-copy";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    viteStaticCopy({
      targets: [
        {
          src: "node_modules/@ricky0123/vad-web/dist/vad.worklet.bundle.min.js",
          dest: "vad",
        },
        {
          src: "node_modules/@ricky0123/vad-web/dist/silero_vad_*.onnx",
          dest: "vad",
        },
        { src: "node_modules/onnxruntime-web/dist/*.wasm", dest: "vad" },
        { src: "node_modules/onnxruntime-web/dist/*.mjs", dest: "vad" },
      ],
    }),
  ],
  server: {
    proxy: {
      "/ws": { target: "ws://127.0.0.1:8000", ws: true },
      "/status": "http://127.0.0.1:8000",
    },
  },
});
